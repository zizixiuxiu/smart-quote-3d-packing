#!/usr/bin/env python3
"""Multi-backend persistence layer (SQLite / PostgreSQL / MySQL) for Cabinetry Smart Quoting Workbench.

Resolution priority:
1. Explicit `Path` argument (always uses that SQLite file, keeping tests & isolated tools safe).
2. Explicit `postgresql://`, `postgres://`, `mysql://`, `mysql+pymysql://`, or `sqlite:///` string.
3. Environment variables `DATABASE_URL` or `QUOTE_DATABASE_URL` (via `resolve_default_target`).
4. Local fallback SQLite file (`data/quote_system.db`).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sqlite3
import sys
import threading
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import presets  # noqa: E402

_SQLITE_WRITE_LOCK = threading.Lock()

_EDITION_TO_QUOTE_MODE_DEFAULT: dict[str, str] = {
    "xz": "project_whole",
    "eg": "catalog_split",
    "lg": "lg_batch_cost",
}


class ConflictError(Exception):
    """Raised when optimistic concurrency check detects a newer server version."""

    def __init__(self, server_updated_at: str, message: str | None = None) -> None:
        self.server_updated_at = server_updated_at
        super().__init__(
            message or f"报价单已被其他同事更新（服务器版本时间：{server_updated_at}），请刷新或选择强制覆盖。"
        )


def resolve_default_target(sqlite_fallback: Path) -> str | Path:
    """Return external DATABASE_URL / QUOTE_DATABASE_URL if set, else the SQLite fallback Path."""
    env_url = (os.environ.get("DATABASE_URL") or os.environ.get("QUOTE_DATABASE_URL") or "").strip()
    return env_url if env_url else sqlite_fallback


def detect_backend(target: str | Path) -> str:
    """Detect database backend type ('sqlite', 'postgresql', or 'mysql') from Path or URL."""
    if isinstance(target, Path):
        return "sqlite"
    raw = str(target or "").strip().lower()
    if raw.startswith("postgresql://") or raw.startswith("postgres://") or raw.startswith("postgresql+"):
        return "postgresql"
    if raw.startswith("mysql://") or raw.startswith("mysql+"):
        return "mysql"
    return "sqlite"


def mask_target(target: str | Path) -> str:
    """Return a credential-safe display string for status endpoints and UI."""
    if isinstance(target, Path):
        return str(target.name if target.parent.name != "data" else f"data/{target.name}")
    raw = str(target or "").strip()
    backend = detect_backend(raw)
    if backend == "sqlite":
        if raw.startswith("sqlite:///"):
            p = Path(raw[len("sqlite:///"):])
            return str(p.name if p.parent.name != "data" else f"data/{p.name}")
        p = Path(raw)
        return str(p.name if p.parent.name != "data" else f"data/{p.name}")
    parsed = urllib.parse.urlparse(raw)
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path or ""
    if parsed.username:
        auth = f"{parsed.username}:***@" if parsed.password is not None else f"{parsed.username}@"
    else:
        auth = ""
    return f"{parsed.scheme}://{auth}{host}{port}{db_name}"


def _adapt_sql(sql: str, backend: str) -> str:
    """Translate `?` parameter placeholders to `%s` for PostgreSQL / MySQL drivers."""
    if backend in ("postgresql", "mysql"):
        return sql.replace("?", "%s")
    return sql


def _now_iso(prev: str | None = None) -> str:
    """Return UTC timestamp with millisecond precision, guaranteed distinct from `prev`."""
    dt = datetime.now(timezone.utc)
    ts = dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"
    if prev and ts <= prev:
        # Handle identical millisecond or clock skew cleanly
        try:
            clean = prev.rstrip("Z")
            base_dt = datetime.fromisoformat(clean).replace(tzinfo=timezone.utc) + timedelta(milliseconds=1)
            ts = base_dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{base_dt.microsecond // 1000:03d}Z"
        except Exception:
            ts = (dt + timedelta(milliseconds=2)).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"
    return ts


def _sqlite_path_from_target(target: str | Path) -> Path:
    if isinstance(target, Path):
        return target
    raw = str(target).strip()
    if raw.startswith("sqlite:///"):
        return Path(raw[len("sqlite:///"):]).expanduser()
    return Path(raw).expanduser()


def _normalize_pg_url(raw: str) -> str:
    if raw.startswith("postgres://"):
        return "postgresql://" + raw[len("postgres://"):]
    if raw.startswith("postgresql+psycopg2://") or raw.startswith("postgresql+psycopg://"):
        return "postgresql://" + raw.split("://", 1)[1]
    return raw


def _parse_mysql_kwargs(raw: str) -> dict[str, Any]:
    norm = raw
    if norm.startswith("mysql+pymysql://"):
        norm = "mysql://" + norm[len("mysql+pymysql://"):]
    parsed = urllib.parse.urlparse(norm)
    qs = urllib.parse.parse_qs(parsed.query)
    kwargs: dict[str, Any] = {
        "host": parsed.hostname or "127.0.0.1",
        "port": int(parsed.port or 3306),
        "user": urllib.parse.unquote(parsed.username or "root"),
        "password": urllib.parse.unquote(parsed.password or ""),
        "database": parsed.path.lstrip("/") or "cabinet_quote",
        "charset": "utf8mb4",
        "autocommit": False,
        "connect_timeout": 10,
    }
    ssl_mode = (qs.get("ssl-mode") or qs.get("ssl") or [None])[0]
    if ssl_mode and str(ssl_mode).lower() not in ("0", "false", "disabled", "off"):
        kwargs["ssl"] = {"ssl_mode": str(ssl_mode)}
    return kwargs


class _DBSession:
    """Unified connection/cursor/transaction context manager across SQLite, PostgreSQL, and MySQL."""

    def __init__(self, target: str | Path, *, write: bool = False) -> None:
        self.target = target
        self.backend = detect_backend(target)
        self.write = write
        self._lock_acquired = False
        self._conn: Any = None
        self._driver: str = "sqlite3"

    def __enter__(self) -> "_DBSession":
        if self.backend == "sqlite":
            if self.write:
                _SQLITE_WRITE_LOCK.acquire()
                self._lock_acquired = True
            db_file = _sqlite_path_from_target(self.target)
            db_file.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(db_file), timeout=8.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            self._conn = conn
            self._driver = "sqlite3"
            return self

        if self.backend == "postgresql":
            pg_url = _normalize_pg_url(str(self.target).strip())
            try:
                import psycopg  # type: ignore
                from psycopg.rows import dict_row  # type: ignore

                self._conn = psycopg.connect(pg_url, connect_timeout=10, row_factory=dict_row)
                self._driver = "psycopg"
                return self
            except ImportError:
                pass
            try:
                import psycopg2  # type: ignore
                import psycopg2.extras  # type: ignore

                self._conn = psycopg2.connect(
                    pg_url,
                    connect_timeout=10,
                    cursor_factory=psycopg2.extras.RealDictCursor,
                )
                self._driver = "psycopg2"
                return self
            except ImportError as exc:
                raise RuntimeError(
                    "检测到 PostgreSQL DATABASE_URL，但缺少驱动。请安装 psycopg2-binary>=2.9.9 或 psycopg>=3.1。"
                ) from exc

        if self.backend == "mysql":
            try:
                import pymysql  # type: ignore
                import pymysql.cursors  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "检测到 MySQL DATABASE_URL，但缺少驱动。请安装 PyMySQL>=1.1.0。"
                ) from exc
            kwargs = _parse_mysql_kwargs(str(self.target).strip())
            kwargs["cursorclass"] = pymysql.cursors.DictCursor
            self._conn = pymysql.connect(**kwargs)
            self._driver = "pymysql"
            return self

        raise ValueError(f"Unsupported database backend: {self.backend}")

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        adapted = _adapt_sql(sql, self.backend)
        if self.backend == "sqlite":
            return self._conn.execute(adapted, params)
        cur = self._conn.cursor()
        cur.execute(adapted, params)
        return cur

    def fetchall(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[dict[str, Any]]:
        cur = self.execute(sql, params)
        try:
            rows = cur.fetchall()
            return [dict(r) for r in rows]
        finally:
            if self.backend != "sqlite":
                cur.close()

    def fetchone(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> dict[str, Any] | None:
        cur = self.execute(sql, params)
        try:
            row = cur.fetchone()
            return dict(row) if row is not None else None
        finally:
            if self.backend != "sqlite":
                cur.close()

    def commit(self) -> None:
        self._conn.commit()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        try:
            if self._conn is not None:
                if exc_type is not None:
                    try:
                        self._conn.rollback()
                    except Exception:
                        pass
                elif self.write:
                    self._conn.commit()
                self._conn.close()
        finally:
            if self._lock_acquired:
                _SQLITE_WRITE_LOCK.release()


def _ddl_statements(backend: str) -> list[str]:
    if backend == "mysql":
        return [
            """
            CREATE TABLE IF NOT EXISTS projects (
                id VARCHAR(128) PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                customer_code VARCHAR(128) NOT NULL,
                config_json LONGTEXT NOT NULL,
                materials_json LONGTEXT NOT NULL,
                rows_json LONGTEXT NOT NULL,
                sort_order INT NOT NULL DEFAULT 0,
                updated_at VARCHAR(64) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS custom_templates (
                id VARCHAR(128) PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                source_filename VARCHAR(512) NOT NULL DEFAULT '',
                summary_json LONGTEXT NOT NULL,
                config_json LONGTEXT NOT NULL,
                materials_json LONGTEXT NOT NULL,
                created_at VARCHAR(64) NOT NULL,
                updated_at VARCHAR(64) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
        ]
    # SQLite & PostgreSQL
    return [
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            customer_code TEXT NOT NULL,
            config_json TEXT NOT NULL,
            materials_json TEXT NOT NULL,
            rows_json TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS custom_templates (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            source_filename TEXT NOT NULL DEFAULT '',
            summary_json TEXT NOT NULL DEFAULT '{}',
            config_json TEXT NOT NULL,
            materials_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    ]


def _upsert_project_sql(backend: str) -> str:
    if backend == "mysql":
        return """
            INSERT INTO projects (id, name, customer_code, config_json, materials_json, rows_json, sort_order, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE
                name = VALUES(name),
                customer_code = VALUES(customer_code),
                config_json = VALUES(config_json),
                materials_json = VALUES(materials_json),
                rows_json = VALUES(rows_json),
                sort_order = VALUES(sort_order),
                updated_at = VALUES(updated_at)
        """
    return """
        INSERT INTO projects (id, name, customer_code, config_json, materials_json, rows_json, sort_order, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            customer_code = excluded.customer_code,
            config_json = excluded.config_json,
            materials_json = excluded.materials_json,
            rows_json = excluded.rows_json,
            sort_order = excluded.sort_order,
            updated_at = excluded.updated_at
    """


def _upsert_template_sql(backend: str) -> str:
    if backend == "mysql":
        return """
            INSERT INTO custom_templates (id, name, source_filename, summary_json, config_json, materials_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE
                name = VALUES(name),
                source_filename = VALUES(source_filename),
                summary_json = VALUES(summary_json),
                config_json = VALUES(config_json),
                materials_json = VALUES(materials_json),
                created_at = VALUES(created_at),
                updated_at = VALUES(updated_at)
        """
    return """
        INSERT INTO custom_templates (id, name, source_filename, summary_json, config_json, materials_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            source_filename = excluded.source_filename,
            summary_json = excluded.summary_json,
            config_json = excluded.config_json,
            materials_json = excluded.materials_json,
            created_at = excluded.created_at,
            updated_at = excluded.updated_at
    """


def init_db(target: str | Path) -> None:
    """Create schema tables if missing and seed default master/demo projects non-destructively."""
    with _DBSession(target, write=True) as sess:
        if sess.backend == "sqlite":
            sess.execute("PRAGMA journal_mode=WAL;")
            sess.execute("PRAGMA synchronous=NORMAL;")
        for ddl in _ddl_statements(sess.backend):
            sess.execute(ddl)

        cnt_row = sess.fetchone("SELECT COUNT(*) AS cnt FROM projects")
        cnt = int((cnt_row or {}).get("cnt", 0))
        now = _now_iso()
        if cnt == 0:
            for idx, proj in enumerate(presets.get_seed_projects()):
                sess.execute(
                    """
                    INSERT INTO projects (id, name, customer_code, config_json, materials_json, rows_json, sort_order, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        proj["id"],
                        proj["name"],
                        proj["customer_code"],
                        json.dumps(proj["config"], ensure_ascii=False),
                        json.dumps(proj["materials"], ensure_ascii=False),
                        json.dumps(proj["rows"], ensure_ascii=False),
                        idx,
                        now,
                    ),
                )
        else:
            has_std = sess.fetchone("SELECT 1 AS ok FROM projects WHERE id = ?", ("proj_std_framed",))
            if not has_std:
                std_proj = next((p for p in presets.get_seed_projects() if p["id"] == "proj_std_framed"), None)
                if std_proj:
                    sess.execute(
                        """
                        INSERT INTO projects (id, name, customer_code, config_json, materials_json, rows_json, sort_order, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            std_proj["id"],
                            std_proj["name"],
                            std_proj["customer_code"],
                            json.dumps(std_proj["config"], ensure_ascii=False),
                            json.dumps(std_proj["materials"], ensure_ascii=False),
                            json.dumps(std_proj["rows"], ensure_ascii=False),
                            -1,
                            now,
                        ),
                    )


def _row_to_project(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "customer_code": r["customer_code"],
        "config": json.loads(r["config_json"]),
        "materials": json.loads(r["materials_json"]),
        "rows": json.loads(r["rows_json"]),
        "updated_at": r["updated_at"],
    }


def list_projects(
    target: str | Path,
    edition: str | None = None,
    edition_to_quote_mode: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    qmode_map = edition_to_quote_mode or _EDITION_TO_QUOTE_MODE_DEFAULT
    with _DBSession(target, write=False) as sess:
        rows = sess.fetchall(
            "SELECT id, name, customer_code, config_json, updated_at FROM projects ORDER BY sort_order ASC, updated_at DESC"
        )
    target_qmode = qmode_map.get(edition or "")
    out: list[dict[str, Any]] = []
    for r in rows:
        if target_qmode:
            try:
                qmode = json.loads(r["config_json"]).get("quote_mode", "project_whole")
            except Exception:
                qmode = "project_whole"
            if qmode != target_qmode:
                continue
        out.append({
            "id": r["id"],
            "name": r["name"],
            "customer_code": r["customer_code"],
            "updated_at": r["updated_at"],
        })
    return out


def load_project(proj_id: str, target: str | Path) -> dict[str, Any] | None:
    with _DBSession(target, write=False) as sess:
        r = sess.fetchone("SELECT * FROM projects WHERE id = ?", (proj_id,))
        return _row_to_project(r) if r else None


def save_project(
    proj: dict[str, Any],
    target: str | Path,
    expected_updated_at: str | None = None,
) -> str:
    """Persist a project; raises ConflictError when expected_updated_at mismatches server state."""
    exp = str(expected_updated_at or "").strip()
    new_ts = _now_iso(exp or str(proj.get("updated_at") or ""))
    with _DBSession(target, write=True) as sess:
        params = (
            proj["name"],
            proj["customer_code"],
            json.dumps(proj["config"], ensure_ascii=False),
            json.dumps(proj["materials"], ensure_ascii=False),
            json.dumps(proj["rows"], ensure_ascii=False),
            new_ts,
            proj["id"],
        )
        if exp:
            cur = sess.execute(
                """
                UPDATE projects
                SET name = ?, customer_code = ?, config_json = ?, materials_json = ?, rows_json = ?, updated_at = ?
                WHERE id = ? AND updated_at = ?
                """,
                (*params, exp),
            )
            rc = int(getattr(cur, "rowcount", 0) or 0)
            if sess.backend != "sqlite":
                cur.close()
            if rc == 0:
                existing = sess.fetchone("SELECT updated_at FROM projects WHERE id = ?", (proj["id"],))
                if existing is not None:
                    raise ConflictError(str(existing["updated_at"]))
        else:
            cur = sess.execute(
                """
                UPDATE projects
                SET name = ?, customer_code = ?, config_json = ?, materials_json = ?, rows_json = ?, updated_at = ?
                WHERE id = ?
                """,
                params,
            )
            if sess.backend != "sqlite":
                cur.close()
    proj["updated_at"] = new_ts
    return new_ts


def list_templates(target: str | Path) -> list[dict[str, Any]]:
    with _DBSession(target, write=False) as sess:
        rows = sess.fetchall(
            "SELECT id, name, source_filename, summary_json, config_json, created_at, updated_at FROM custom_templates ORDER BY updated_at DESC"
        )
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            cfg = json.loads(r["config_json"])
        except Exception:
            cfg = {}
        try:
            summary = json.loads(r["summary_json"] or "{}")
        except Exception:
            summary = {}
        out.append({
            "id": r["id"],
            "name": r["name"],
            "source_filename": r["source_filename"] or "",
            "summary": summary,
            "structure": (cfg.get("tier1") or {}).get("structure", "frameless"),
            "factory_mode": cfg.get("factory_mode", "VN_VND_USD"),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        })
    return out


def load_template(tpl_id: str, target: str | Path) -> dict[str, Any] | None:
    with _DBSession(target, write=False) as sess:
        r = sess.fetchone("SELECT * FROM custom_templates WHERE id = ?", (tpl_id,))
        if not r:
            return None
        return {
            "id": r["id"],
            "name": r["name"],
            "source_filename": r["source_filename"] or "",
            "summary": json.loads(r["summary_json"] or "{}"),
            "config": json.loads(r["config_json"]),
            "materials": json.loads(r["materials_json"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }


def save_template(payload: dict[str, Any], target: str | Path) -> dict[str, Any]:
    name = str(payload.get("name") or "自定义核价模板").strip()
    src_file = str(payload.get("source_filename") or "").strip()
    summary = payload.get("summary") or {}

    if payload.get("source_project_id"):
        proj = load_project(str(payload["source_project_id"]), target)
        if not proj:
            raise ValueError("Source project not found")
        cfg = copy.deepcopy(proj["config"])
        mats = copy.deepcopy(proj["materials"])
        if not src_file:
            src_file = f"项目: {proj['name']}"
    else:
        cfg = payload.get("config")
        mats = payload.get("materials")
        if not isinstance(cfg, dict) or not isinstance(mats, dict):
            raise ValueError("Missing config or materials for template")

    now = _now_iso()
    tpl = {
        "id": f"tpl_{uuid.uuid4().hex[:8]}",
        "name": name,
        "source_filename": src_file,
        "summary": summary,
        "config": cfg,
        "materials": mats,
        "created_at": now,
        "updated_at": now,
    }
    with _DBSession(target, write=True) as sess:
        cur = sess.execute(
            """
            INSERT INTO custom_templates (id, name, source_filename, summary_json, config_json, materials_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tpl["id"],
                tpl["name"],
                tpl["source_filename"],
                json.dumps(tpl["summary"], ensure_ascii=False),
                json.dumps(tpl["config"], ensure_ascii=False),
                json.dumps(tpl["materials"], ensure_ascii=False),
                tpl["created_at"],
                tpl["updated_at"],
            ),
        )
        if sess.backend != "sqlite":
            cur.close()
    return tpl


def update_template(tpl_id: str, payload: dict[str, Any], target: str | Path) -> dict[str, Any] | None:
    cur = load_template(tpl_id, target)
    if not cur:
        return None
    if "name" in payload:
        cur["name"] = str(payload["name"]).strip() or cur["name"]
    if "source_filename" in payload:
        cur["source_filename"] = str(payload["source_filename"])
    if "summary" in payload and isinstance(payload["summary"], dict):
        cur["summary"] = payload["summary"]
    if "config" in payload and isinstance(payload["config"], dict):
        cur["config"] = payload["config"]
    if "materials" in payload and isinstance(payload["materials"], dict):
        cur["materials"] = payload["materials"]
    cur["updated_at"] = _now_iso(str(cur.get("updated_at") or ""))
    with _DBSession(target, write=True) as sess:
        c = sess.execute(
            """
            UPDATE custom_templates
            SET name = ?, source_filename = ?, summary_json = ?, config_json = ?, materials_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                cur["name"],
                cur["source_filename"],
                json.dumps(cur["summary"], ensure_ascii=False),
                json.dumps(cur["config"], ensure_ascii=False),
                json.dumps(cur["materials"], ensure_ascii=False),
                cur["updated_at"],
                tpl_id,
            ),
        )
        if sess.backend != "sqlite":
            c.close()
    return cur


def delete_template(tpl_id: str, target: str | Path) -> bool:
    with _DBSession(target, write=True) as sess:
        c = sess.execute("DELETE FROM custom_templates WHERE id = ?", (tpl_id,))
        rc = int(getattr(c, "rowcount", 0) or 0)
        if sess.backend != "sqlite":
            c.close()
        return rc > 0


def create_project(payload: dict[str, Any], target: str | Path) -> dict[str, Any]:
    preset_key = str(payload.get("preset") or "frameless_project_vn")
    name = str(payload.get("name") or "新建工程报价单").strip()
    cust = str(payload.get("customer_code") or "NEW-CUST").strip()

    if preset_key.startswith("tpl_"):
        ct = load_template(preset_key, target)
        if ct:
            tpl = {
                "name": name,
                "customer_code": cust,
                "config": copy.deepcopy(ct["config"]),
                "materials": copy.deepcopy(ct["materials"]),
                "rows": [],
            }
        else:
            tpl = presets.build_new_project_template("frameless_project_vn", name, cust)
    elif preset_key == "clone" and payload.get("source_id"):
        src = load_project(str(payload["source_id"]), target)
        if src:
            tpl = {
                "name": name,
                "customer_code": cust,
                "config": copy.deepcopy(src["config"]),
                "materials": copy.deepcopy(src["materials"]),
                "rows": copy.deepcopy(src["rows"]),
            }
        else:
            tpl = presets.build_new_project_template("frameless_project_vn", name, cust)
    else:
        tpl = presets.build_new_project_template(preset_key, name, cust)

    new_id = f"proj_{uuid.uuid4().hex[:8]}"
    proj = {"id": new_id, **tpl, "updated_at": _now_iso()}
    with _DBSession(target, write=True) as sess:
        max_row = sess.fetchone("SELECT COALESCE(MAX(sort_order), 0) AS max_sort FROM projects")
        max_sort = int((max_row or {}).get("max_sort", 0) or 0)
        c = sess.execute(
            """
            INSERT INTO projects (id, name, customer_code, config_json, materials_json, rows_json, sort_order, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proj["id"],
                proj["name"],
                proj["customer_code"],
                json.dumps(proj["config"], ensure_ascii=False),
                json.dumps(proj["materials"], ensure_ascii=False),
                json.dumps(proj["rows"], ensure_ascii=False),
                max_sort + 1,
                proj["updated_at"],
            ),
        )
        if sess.backend != "sqlite":
            c.close()
    return proj


def get_db_status(target: str | Path) -> dict[str, Any]:
    """Return active database backend metadata and record counts without exposing secrets."""
    backend = detect_backend(target)
    with _DBSession(target, write=False) as sess:
        p_row = sess.fetchone("SELECT COUNT(*) AS cnt FROM projects")
        t_row = sess.fetchone("SELECT COUNT(*) AS cnt FROM custom_templates")
    return {
        "backend": backend,
        "target_masked": mask_target(target),
        "projects_count": int((p_row or {}).get("cnt", 0)),
        "templates_count": int((t_row or {}).get("cnt", 0)),
        "durable_external": backend in ("postgresql", "mysql"),
    }


def export_backup(target: str | Path) -> dict[str, Any]:
    """Export all projects (with sort_order) and custom templates as a portable JSON snapshot."""
    with _DBSession(target, write=False) as sess:
        proj_rows = sess.fetchall("SELECT * FROM projects ORDER BY sort_order ASC, updated_at DESC")
        tpl_rows = sess.fetchall("SELECT * FROM custom_templates ORDER BY updated_at DESC")

    projects = [
        {
            "id": r["id"],
            "name": r["name"],
            "customer_code": r["customer_code"],
            "config": json.loads(r["config_json"]),
            "materials": json.loads(r["materials_json"]),
            "rows": json.loads(r["rows_json"]),
            "sort_order": int(r.get("sort_order", 0) or 0),
            "updated_at": r["updated_at"],
        }
        for r in proj_rows
    ]
    templates = [
        {
            "id": r["id"],
            "name": r["name"],
            "source_filename": r.get("source_filename") or "",
            "summary": json.loads(r.get("summary_json") or "{}"),
            "config": json.loads(r["config_json"]),
            "materials": json.loads(r["materials_json"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in tpl_rows
    ]
    return {
        "schema_version": 1,
        "exported_at": _now_iso(),
        "backend": detect_backend(target),
        "projects": projects,
        "custom_templates": templates,
    }


def import_backup(payload: dict[str, Any], target: str | Path, mode: str = "merge") -> dict[str, Any]:
    """Restore or merge a JSON backup snapshot into `target`."""
    if not isinstance(payload, dict):
        raise ValueError("备份数据格式无效：顶层必须为 JSON 对象。")
    projects = payload.get("projects")
    templates = payload.get("custom_templates")
    if not isinstance(projects, list) or not isinstance(templates, list):
        raise ValueError("备份文件缺少 projects 或 custom_templates 列表。")
    if mode not in ("merge", "replace"):
        raise ValueError("恢复模式必须为 merge 或 replace。")

    now = _now_iso()
    with _DBSession(target, write=True) as sess:
        for ddl in _ddl_statements(sess.backend):
            sess.execute(ddl)
        if mode == "replace":
            sess.execute("DELETE FROM projects")
            sess.execute("DELETE FROM custom_templates")

        up_proj = _upsert_project_sql(sess.backend)
        for idx, p in enumerate(projects):
            if not isinstance(p, dict) or not p.get("id"):
                raise ValueError(f"第 {idx + 1} 个项目缺少有效 id。")
            cfg = p.get("config")
            mats = p.get("materials")
            rows = p.get("rows")
            if not isinstance(cfg, dict) or not isinstance(mats, dict) or not isinstance(rows, list):
                raise ValueError(f"项目 {p['id']} 的 config / materials / rows 结构不完整。")
            c = sess.execute(
                up_proj,
                (
                    str(p["id"]),
                    str(p.get("name") or "未命名项目"),
                    str(p.get("customer_code") or "CUST"),
                    json.dumps(cfg, ensure_ascii=False),
                    json.dumps(mats, ensure_ascii=False),
                    json.dumps(rows, ensure_ascii=False),
                    int(p.get("sort_order", idx) or 0),
                    str(p.get("updated_at") or now),
                ),
            )
            if sess.backend != "sqlite":
                c.close()

        up_tpl = _upsert_template_sql(sess.backend)
        for idx, t in enumerate(templates):
            if not isinstance(t, dict) or not t.get("id"):
                raise ValueError(f"第 {idx + 1} 个模板缺少有效 id。")
            cfg = t.get("config")
            mats = t.get("materials")
            if not isinstance(cfg, dict) or not isinstance(mats, dict):
                raise ValueError(f"模板 {t['id']} 的 config / materials 结构不完整。")
            c = sess.execute(
                up_tpl,
                (
                    str(t["id"]),
                    str(t.get("name") or "自定义模板"),
                    str(t.get("source_filename") or ""),
                    json.dumps(t.get("summary") or {}, ensure_ascii=False),
                    json.dumps(cfg, ensure_ascii=False),
                    json.dumps(mats, ensure_ascii=False),
                    str(t.get("created_at") or now),
                    str(t.get("updated_at") or now),
                ),
            )
            if sess.backend != "sqlite":
                c.close()

    return {
        "ok": True,
        "mode": mode,
        "projects_imported": len(projects),
        "templates_imported": len(templates),
    }


def migrate_database(src_target: str | Path, dst_target: str | Path, mode: str = "merge") -> dict[str, Any]:
    """Migrate all projects & templates from `src_target` (e.g. SQLite) to `dst_target` (e.g. PostgreSQL/MySQL)."""
    init_db(dst_target)
    snapshot = export_backup(src_target)
    res = import_backup(snapshot, dst_target, mode=mode)
    return {
        **res,
        "source_backend": detect_backend(src_target),
        "target_backend": detect_backend(dst_target),
    }


def _parse_target_arg(raw: str | None, fallback: Path) -> str | Path:
    if not raw or not raw.strip():
        return resolve_default_target(fallback)
    val = raw.strip()
    if "://" in val:
        return val
    return Path(val).expanduser()


def main() -> None:
    default_sqlite = APP_DIR / "data" / "quote_system.db"
    parser = argparse.ArgumentParser(description="Cabinet Quote DB management & migration CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_stat = sub.add_parser("status", help="Show active DB backend and record counts.")
    p_stat.add_argument("--target", help="SQLite file path or DATABASE_URL")

    p_bak = sub.add_parser("backup", help="Export full database to a JSON file.")
    p_bak.add_argument("-o", "--output", required=True, help="Output JSON file path")
    p_bak.add_argument("--target", help="SQLite file path or DATABASE_URL")

    p_res = sub.add_parser("restore", help="Restore JSON backup into target database.")
    p_res.add_argument("input", help="Input JSON backup file")
    p_res.add_argument("--target", help="SQLite file path or DATABASE_URL")
    p_res.add_argument("--mode", choices=["merge", "replace"], default="merge")

    p_mig = sub.add_parser("migrate", help="Migrate data from source DB to destination DB.")
    p_mig.add_argument("--from", dest="src", required=True, help="Source SQLite path or DB URL")
    p_mig.add_argument("--to", dest="dst", required=True, help="Destination SQLite path or DB URL")
    p_mig.add_argument("--mode", choices=["merge", "replace"], default="merge")

    args = parser.parse_args()
    if args.cmd == "status":
        tgt = _parse_target_arg(args.target, default_sqlite)
        init_db(tgt)
        print(json.dumps(get_db_status(tgt), ensure_ascii=False, indent=2))
    elif args.cmd == "backup":
        tgt = _parse_target_arg(args.target, default_sqlite)
        init_db(tgt)
        snap = export_backup(tgt)
        Path(args.output).write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Backed up {len(snap['projects'])} projects & {len(snap['custom_templates'])} templates -> {args.output}")
    elif args.cmd == "restore":
        tgt = _parse_target_arg(args.target, default_sqlite)
        init_db(tgt)
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        out = import_backup(payload, tgt, mode=args.mode)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "migrate":
        src = _parse_target_arg(args.src, default_sqlite)
        dst = _parse_target_arg(args.dst, default_sqlite)
        out = migrate_database(src, dst, mode=args.mode)
        print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
