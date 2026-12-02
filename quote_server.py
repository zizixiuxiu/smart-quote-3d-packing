#!/usr/bin/env python3
"""Zero-external-framework HTTP server & multi-backend DB persistence for Cabinetry Smart Quoting Workbench."""

from __future__ import annotations

import argparse
import base64
import copy
import gzip
import hashlib
import json
import os
import sys
import threading
import urllib.parse
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import calc_engine  # noqa: E402
import carton_packer  # noqa: E402
import db_store  # noqa: E402
import excel_io  # noqa: E402
import presets  # noqa: E402
import sku_parser  # noqa: E402
import template_extractor  # noqa: E402

_DB_ENV = os.environ.get("QUOTE_DB_PATH", "").strip()
DB_PATH = Path(_DB_ENV).expanduser() if _DB_ENV else APP_DIR / "data" / "quote_system.db"
DB_TARGET: str | Path = db_store.resolve_default_target(DB_PATH)
INDEX_PATH = APP_DIR / "index.html"

# Optional HTTP access guard. Enabled only when a password is provided via
# QUOTE_ACCESS_PASSWORD env var or an `access.txt` file next to this script
# (first non-empty line = password, optional second line = username).
ACCESS_USER = os.environ.get("QUOTE_ACCESS_USER", "shjiang").strip() or "shjiang"


def _load_access_password() -> str:
    pwd = os.environ.get("QUOTE_ACCESS_PASSWORD", "").strip()
    if pwd:
        return pwd
    guard_file = APP_DIR / "access.txt"
    if guard_file.exists():
        try:
            lines = [
                ln.strip()
                for ln in guard_file.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
        except OSError:
            return ""
        if len(lines) >= 2:
            global ACCESS_USER
            ACCESS_USER = lines[1]
        return lines[0] if lines else ""
    return ""


ACCESS_PASSWORD = _load_access_password()
AUTH_TOKEN = (
    hashlib.sha256(f"{ACCESS_USER}:{ACCESS_PASSWORD}".encode("utf-8")).hexdigest()[:32]
    if ACCESS_PASSWORD
    else ""
)
AUTH_COOKIE = "qz_auth"
_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: dict[str, Any] = {}

EDITION_TO_QUOTE_MODE: dict[str, str] = {
    "xz": "project_whole",
    "eg": "catalog_split",
    "lg": "lg_batch_cost",
}


def init_db(db_path: str | Path | None = None) -> None:
    """Create tables if needed and seed demo/master projects non-destructively."""
    db_store.init_db(db_path if db_path is not None else DB_TARGET)


def list_projects(db_path: str | Path | None = None, edition: str | None = None) -> list[dict[str, Any]]:
    return db_store.list_projects(
        db_path if db_path is not None else DB_TARGET,
        edition=edition,
        edition_to_quote_mode=EDITION_TO_QUOTE_MODE,
    )


def load_project(proj_id: str, db_path: str | Path | None = None) -> dict[str, Any] | None:
    return db_store.load_project(proj_id, db_path if db_path is not None else DB_TARGET)


def save_project(
    proj: dict[str, Any],
    db_path: str | Path | None = None,
    expected_updated_at: str | None = None,
) -> str:
    return db_store.save_project(
        proj,
        db_path if db_path is not None else DB_TARGET,
        expected_updated_at=expected_updated_at,
    )


def list_templates(db_path: str | Path | None = None) -> list[dict[str, Any]]:
    return db_store.list_templates(db_path if db_path is not None else DB_TARGET)


def load_template(tpl_id: str, db_path: str | Path | None = None) -> dict[str, Any] | None:
    return db_store.load_template(tpl_id, db_path if db_path is not None else DB_TARGET)


def save_template(payload: dict[str, Any], db_path: str | Path | None = None) -> dict[str, Any]:
    return db_store.save_template(payload, db_path if db_path is not None else DB_TARGET)


def update_template(
    tpl_id: str,
    payload: dict[str, Any],
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    return db_store.update_template(tpl_id, payload, db_path if db_path is not None else DB_TARGET)


def delete_template(tpl_id: str, db_path: str | Path | None = None) -> bool:
    return db_store.delete_template(tpl_id, db_path if db_path is not None else DB_TARGET)


def create_project(payload: dict[str, Any], db_path: str | Path | None = None) -> dict[str, Any]:
    return db_store.create_project(payload, db_path if db_path is not None else DB_TARGET)


def _build_semi_digest(bom_lines: list[dict[str, Any]]) -> dict[str, str]:
    """Summarize 5 mind-map semi-finished dimension groups from calculated BOM lines."""
    buckets: dict[str, list[dict[str, Any]]] = {
        "frame": [],
        "door": [],
        "drawer_face": [],
        "drawer_box": [],
        "carcass": [],
    }
    for ln in bom_lines or []:
        sec = str(ln.get("section", ""))
        part = str(ln.get("part", ""))
        if sec == "前框":
            buckets["frame"].append(ln)
        elif sec == "门抽":
            buckets["drawer_face" if "抽" in part else "door"].append(ln)
        elif sec == "抽盒":
            buckets["drawer_box"].append(ln)
        elif sec == "柜体":
            buckets["carcass"].append(ln)

    def _fmt(items: list[dict[str, Any]]) -> str:
        if not items:
            return ""
        chunks = []
        for it in items[:2]:
            p = str(it.get("part", "")).replace("(一片式)", "")
            l_mm = int(round(float(it.get("l_mm", 0) or 0)))
            w_mm = int(round(float(it.get("w_mm", 0) or 0)))
            q_raw = float(it.get("qty", 0) or 0)
            q_str = str(int(round(q_raw))) if abs(q_raw - round(q_raw)) < 1e-6 else f"{q_raw:g}"
            chunks.append(f"{p} {l_mm}×{w_mm}×{q_str}")
        res = "；".join(chunks)
        if len(items) > 2:
            res += f" 等{len(items)}项"
        return res

    return {k: _fmt(v) for k, v in buckets.items()}


def _load_index_asset() -> tuple[bytes, bytes, str]:
    """Return cached (raw_bytes, gzip_bytes, etag) for index.html, refreshing on mtime/size change."""
    stat = INDEX_PATH.stat()
    sig = (stat.st_mtime_ns, stat.st_size)
    with _INDEX_CACHE_LOCK:
        if _INDEX_CACHE.get("sig") == sig:
            return _INDEX_CACHE["raw"], _INDEX_CACHE["gz"], _INDEX_CACHE["etag"]
    raw = INDEX_PATH.read_bytes()
    gz = gzip.compress(raw, compresslevel=5)
    etag = f'"{hashlib.md5(raw).hexdigest()[:16]}"'
    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE["sig"] = sig
        _INDEX_CACHE["raw"] = raw
        _INDEX_CACHE["gz"] = gz
        _INDEX_CACHE["etag"] = etag
    return raw, gz, etag


def _slim_calc_result(calc_res: dict[str, Any]) -> dict[str, Any]:
    """Keep lightweight waterfall & semi-finished digest per row; omit heavy nesting_patterns."""
    slim_rows = []
    for row in calc_res["rows"]:
        r_copy = {k: v for k, v in row.items() if k != "bom_preview"}
        bom = row.get("bom_preview")
        r_copy["waterfall"] = bom.get("waterfall") if bom else None
        r_copy["semi_digest"] = _build_semi_digest(bom.get("bom_lines") or []) if bom else None
        slim_rows.append(r_copy)
    bp = calc_res.get("batch_procurement")
    if isinstance(bp, dict):
        slim_bp = dict(bp)
        slim_bp["boards"] = [
            {k: v for k, v in b.items() if k != "nesting_patterns"}
            for b in (bp.get("boards") or [])
        ]
    else:
        slim_bp = bp
    return {
        "currency": calc_res["currency"],
        "quote_mode": calc_res["quote_mode"],
        "active_profile_id": calc_res["active_profile_id"],
        "profiles": calc_res["profiles"],
        "rows": slim_rows,
        "summary": calc_res["summary"],
        "batch_procurement": slim_bp,
    }


def _reparse_row_if_needed(row: dict[str, Any], default_depths: dict[str, float]) -> dict[str, Any]:
    """Normalize and fill parsed metadata when user edits/adds a SKU inline."""
    sku = str(row.get("sku", "")).strip()
    if row.get("_reparse") or ("archetype" not in row) or ("category" not in row):
        parsed = sku_parser.parse_sku(sku, default_depths=default_depths)
        # Preserve manually entered dims if present and not forcing reparse
        if not row.get("_reparse"):
            for k in ("w_in", "h_in", "d_in", "remark"):
                if row.get(k) not in (None, ""):
                    parsed[k] = row[k]
        for k in ("custom_bom_mode", "custom_bom_lines", "custom_box", "irregular_verified", "overrides"):
            if k in row and row[k] not in (None, ""):
                parsed[k] = row[k]
        parsed["qty"] = row.get("qty")
        is_unknown = (parsed.get("archetype") == "unknown")
        parsed["unknown_sku"] = is_unknown
        parsed["parsed_ok"] = (
            parsed["w_in"] is not None and parsed["h_in"] is not None and parsed["d_in"] is not None
        ) and (not is_unknown)
        return parsed
    out = dict(row)
    out.pop("_reparse", None)
    is_unknown = (out.get("archetype") == "unknown")
    out["unknown_sku"] = is_unknown
    out["parsed_ok"] = (
        out.get("w_in") is not None and out.get("h_in") is not None and out.get("d_in") is not None
    ) and (not is_unknown)
    return out


def build_project_response(proj: dict[str, Any]) -> dict[str, Any]:
    calc_res = calc_engine.calculate_project(proj)
    return {
        "ok": True,
        "project": {
            "id": proj["id"],
            "name": proj["name"],
            "customer_code": proj["customer_code"],
            "updated_at": proj.get("updated_at", ""),
            "config": proj["config"],
            "materials": proj["materials"],
        },
        "calc": _slim_calc_result(calc_res),
    }


class QuoteHandler(BaseHTTPRequestHandler):
    """REST + static HTML handler for Cabinetry Smart Quoting Workbench."""

    protocol_version = "HTTP/1.1"
    db_path: str | Path = DB_TARGET

    def log_message(self, fmt: str, *args: Any) -> None:
        return  # Keep daemon stdout clean

    def _accepts_gzip(self) -> bool:
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    @staticmethod
    def _is_compressible(content_type: str) -> bool:
        ct = content_type.split(";", 1)[0].strip().lower()
        return ct.startswith("text/") or ct in (
            "application/json",
            "application/javascript",
            "image/svg+xml",
        )

    def _safe_write(self, data: bytes) -> None:
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        use_gzip = len(raw) >= 1024 and self._accepts_gzip()
        body = gzip.compress(raw, compresslevel=5) if use_gzip else raw
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._safe_write(body)

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        headers: dict[str, str] | None = None,
        *,
        cache_control: str = "no-store",
        precompressed_gzip: bytes | None = None,
    ) -> None:
        use_gzip = False
        body = data
        if precompressed_gzip is not None and self._accepts_gzip():
            body = precompressed_gzip
            use_gzip = True
        elif len(data) >= 1024 and self._accepts_gzip() and self._is_compressible(content_type):
            body = gzip.compress(data, compresslevel=5)
            use_gzip = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self._safe_write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    LOGIN_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>智能算料报价工作台 · 访问验证</title>
<style>
  body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
       background:#f5f6f8;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;color:#1f2329}
  .card{width:340px;padding:28px 26px;background:#fff;border-radius:14px;
        box-shadow:0 8px 30px rgba(15,23,42,.10)}
  h1{margin:0 0 6px;font-size:18px;font-weight:600}
  p{margin:0 0 18px;font-size:13px;color:#6b7280}
  input{width:100%;box-sizing:border-box;padding:10px 12px;font-size:14px;border:1px solid #d7dbe0;
        border-radius:8px;outline:none}
  input:focus{border-color:#2563eb;box-shadow:0 0 0 3px rgba(37,99,235,.12)}
  button{margin-top:14px;width:100%;padding:10px;font-size:14px;font-weight:600;color:#fff;
         background:#2563eb;border:0;border-radius:8px;cursor:pointer}
  button:hover{background:#1d4ed8}
  .err{margin-top:10px;font-size:12px;color:#dc2626;display:none}
</style></head>
<body><form class="card" method="get" action="/">
  <h1>智能算料报价工作台</h1>
  <p>请输入访问口令</p>
  <input type="password" name="pwd" placeholder="访问口令" autofocus required>
  <input type="hidden" name="sharecode" value="{{SHARECODE}}">
  <button type="submit">进入工作台</button>
  <div class="err" id="err">口令不正确</div>
</form>
<script>
  var q = new URLSearchParams(location.search);
  if (q.has('pwd')) document.getElementById('err').style.display = 'block';
</script></body></html>"""

    def _auth_pwd(self) -> str:
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("pwd", [""])[0]

    def _cookie_token(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == AUTH_COOKIE:
                return value
        return ""

    def _check_auth(self) -> bool:
        """Password gate. No-op when no access password is configured."""
        if not ACCESS_PASSWORD:
            return True
        if self._auth_pwd() == ACCESS_PASSWORD or self._cookie_token() == AUTH_TOKEN:
            return True
        if self.headers.get("X-Quote-Auth") == ACCESS_PASSWORD:
            return True
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/"):
            self._send_json({"ok": False, "error": "访问口令无效"}, HTTPStatus.UNAUTHORIZED)
            return False
        sharecode = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("sharecode", [""])[0]
        page = self.LOGIN_PAGE.replace("{{SHARECODE}}", sharecode)
        self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
        return False

    def do_GET(self) -> None:
        try:
            if not self._check_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path in ("/", "/index.html", "/xz", "/xz/", "/eg", "/eg/", "/lg", "/lg/"):
                if ACCESS_PASSWORD and self._auth_pwd() == ACCESS_PASSWORD:
                    # Valid password in URL: drop it from the address bar via a redirect
                    # and remember the session with a cookie.
                    keep = {k: v[0] for k, v in qs.items() if k != "pwd"}
                    target = path + ("?" + urllib.parse.urlencode(keep) if keep else "")
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", target)
                    self.send_header(
                        "Set-Cookie",
                        f"{AUTH_COOKIE}={AUTH_TOKEN}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax",
                    )
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                raw_html, gz_html, etag = _load_index_asset()
                inm = (self.headers.get("If-None-Match") or "").strip()
                if inm and (etag in inm or inm.lstrip("W/").strip() == etag):
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Vary", "Accept-Encoding")
                    self.end_headers()
                    return
                self._send_bytes(
                    raw_html,
                    "text/html; charset=utf-8",
                    headers={"ETag": etag},
                    cache_control="no-cache",
                    precompressed_gzip=gz_html,
                )
                return

            if path == "/api/health":
                self._send_json({"ok": True, **db_store.get_db_status(self.db_path)})
                return

            if path == "/api/admin/backup":
                snap = db_store.export_backup(self.db_path)
                raw_json = json.dumps(snap, ensure_ascii=False, indent=2).encode("utf-8")
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                self._send_bytes(
                    raw_json,
                    "application/json; charset=utf-8",
                    {
                        "Content-Disposition": f'attachment; filename="cabinet-quote-backup-{stamp}.json"',
                    },
                )
                return

            if path == "/api/bootstrap":
                edition = qs.get("edition", [None])[0]
                projs = list_projects(self.db_path, edition=edition)
                req_id = qs.get("project_id", [None])[0]
                valid_ids = {p["id"] for p in projs}
                if req_id not in valid_ids:
                    req_id = None
                target_id = req_id or (projs[0]["id"] if projs else None)
                active = load_project(target_id, self.db_path) if target_id else None
                resp = {
                    "ok": True,
                    "projects": projs,
                    "templates": list_templates(self.db_path),
                    "db_status": db_store.get_db_status(self.db_path),
                    "active": build_project_response(active) if active else None,
                }
                self._send_json(resp)
                return

            if path == "/api/templates":
                self._send_json({"ok": True, "templates": list_templates(self.db_path)})
                return

            if path.startswith("/api/templates/"):
                parts_t = [p for p in path.split("/") if p]
                if len(parts_t) == 3:
                    tpl = load_template(parts_t[2], self.db_path)
                    if not tpl:
                        self._send_json({"ok": False, "error": "Template not found"}, HTTPStatus.NOT_FOUND)
                        return
                    self._send_json({"ok": True, "template": tpl})
                    return

            if path.startswith("/api/projects/"):
                parts = [p for p in path.split("/") if p]
                # /api/projects/<id>
                if len(parts) == 3:
                    proj = load_project(parts[2], self.db_path)
                    if not proj:
                        self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                        return
                    self._send_json(build_project_response(proj))
                    return

                # /api/projects/<id>/boards/<mat_id>/patterns
                if len(parts) == 6 and parts[3] == "boards" and parts[5] == "patterns":
                    mat_id = urllib.parse.unquote(parts[4])
                    proj = load_project(parts[2], self.db_path)
                    if not proj:
                        self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                        return
                    calc_res = calc_engine.calculate_project(proj)
                    boards = (calc_res.get("batch_procurement") or {}).get("boards") or []
                    board = next((b for b in boards if b.get("mat_id") == mat_id), None)
                    if not board:
                        self._send_json({"ok": False, "error": "Board material not found"}, HTTPStatus.NOT_FOUND)
                        return
                    self._send_json({
                        "ok": True,
                        "mat_id": mat_id,
                        "pattern_count": board.get("pattern_count", 0),
                        "oversize_notes": board.get("oversize_notes", []),
                        "nesting_patterns": board.get("nesting_patterns", []),
                    })
                    return

                # /api/projects/<id>/sku/<idx>/bom
                if len(parts) == 6 and parts[3] == "sku" and parts[5] == "bom":
                    proj = load_project(parts[2], self.db_path)
                    if not proj:
                        self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                        return
                    idx = int(parts[4])
                    cfg = proj.get("config") or {}
                    qmode = cfg.get("quote_mode", "project_whole")
                    pbasis = (cfg.get("finance") or {}).get("pricing_basis", "eg_rough")
                    need_batch = qmode == "project_whole" and pbasis == "lg_batch"
                    calc_res = calc_engine.calculate_project(proj, include_batch_procurement=need_batch)
                    if idx < 0 or idx >= len(calc_res["rows"]):
                        self._send_json({"ok": False, "error": "Row index out of range"}, HTTPStatus.NOT_FOUND)
                        return
                    row = calc_res["rows"][idx]
                    self._send_json({
                        "ok": True,
                        "row": row,
                        "currency": calc_res["currency"],
                    })
                    return

                # /api/projects/<id>/export.xlsx
                if len(parts) == 4 and parts[3] == "export.xlsx":
                    proj = load_project(parts[2], self.db_path)
                    if not proj:
                        self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                        return
                    exp_type = qs.get("type", ["customer"])[0]
                    calc_res = calc_engine.calculate_project(proj)
                    if exp_type == "lg_procurement":
                        xlsx_bytes = excel_io.export_lg_procurement_excel(proj, calc_res)
                        tag = "LG细算备料采购核价母表"
                    elif exp_type == "cutting_plan":
                        xlsx_bytes = excel_io.export_cutting_plan_excel(proj, calc_res)
                        tag = "2D电子锯排板开料清单"
                    else:
                        include_bom = exp_type == "internal"
                        xlsx_bytes = excel_io.export_quote_excel(proj, calc_res, include_bom=include_bom)
                        tag = "拆单核价明细" if include_bom else "报价单"
                    fname = f"{proj['customer_code']}-{tag}.xlsx"
                    quoted = urllib.parse.quote(fname)
                    self._send_bytes(
                        xlsx_bytes,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        {
                            "Content-Disposition": f'attachment; filename="quote.xlsx"; filename*=UTF-8\'\'{quoted}',
                        },
                    )
                    return

                # /api/projects/<id>/cutting-plan.html
                if len(parts) == 4 and parts[3] == "cutting-plan.html":
                    proj = load_project(parts[2], self.db_path)
                    if not proj:
                        self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                        return
                    calc_res = calc_engine.calculate_project(proj)
                    html_str = excel_io.export_cutting_plan_html(proj, calc_res)
                    self._send_bytes(html_str.encode("utf-8"), "text/html; charset=utf-8")
                    return

            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        try:
            if not self._check_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            body = self._read_json()

            if path == "/api/admin/restore":
                edition = qs.get("edition", [None])[0] or body.get("edition")
                mode = str(body.get("mode") or "merge").strip()
                backup_obj = body.get("backup") if isinstance(body.get("backup"), dict) else body
                res_bak = db_store.import_backup(backup_obj, self.db_path, mode=mode)
                self._send_json({
                    **res_bak,
                    "projects": list_projects(self.db_path, edition=edition),
                    "templates": list_templates(self.db_path),
                    "db_status": db_store.get_db_status(self.db_path),
                })
                return

            if path == "/api/templates/extract-excel":
                b64 = str(body.get("file_base64") or "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                if not b64:
                    self._send_json({"ok": False, "error": "缺少上传文件"}, HTTPStatus.BAD_REQUEST)
                    return
                raw_bytes = base64.b64decode(b64)
                filename = str(body.get("filename") or "costing.xlsx")
                tpl_name = body.get("name")
                draft = template_extractor.extract_template_from_excel(raw_bytes, filename, tpl_name)
                self._send_json({"ok": True, "draft": draft})
                return

            if path == "/api/templates":
                tpl = save_template(body, self.db_path)
                self._send_json({
                    "ok": True,
                    "template": tpl,
                    "templates": list_templates(self.db_path),
                })
                return

            if path == "/api/projects":
                edition = qs.get("edition", [None])[0] or body.get("edition")
                proj = create_project(body, self.db_path)
                if edition in EDITION_TO_QUOTE_MODE:
                    proj["config"]["quote_mode"] = EDITION_TO_QUOTE_MODE[edition]
                    save_project(proj, self.db_path)
                self._send_json({
                    "ok": True,
                    "projects": list_projects(self.db_path, edition=edition),
                    **build_project_response(proj),
                })
                return

            parts = [p for p in path.split("/") if p]
            # /api/projects/<id>/import
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "import":
                proj = load_project(parts[2], self.db_path)
                if not proj:
                    self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                    return
                depths = proj["config"].get("tier1", {}).get("default_depths", sku_parser.DEFAULT_DEPTHS)
                mode = body.get("mode", "append")
                imported: list[dict[str, Any]] = []
                if body.get("file_base64"):
                    b64 = str(body["file_base64"])
                    if "," in b64:
                        b64 = b64.split(",", 1)[1]
                    raw_bytes = base64.b64decode(b64)
                    filename = str(body.get("filename") or "import.xlsx")
                    imported = excel_io.parse_uploaded_excel(raw_bytes, filename, depths)
                elif body.get("text"):
                    imported = excel_io.parse_pasted_text(str(body["text"]), depths)

                if mode == "replace":
                    proj["rows"] = imported
                else:
                    proj["rows"].extend(imported)

                save_project(proj, self.db_path)
                resp = build_project_response(proj)
                resp["imported_count"] = len(imported)
                self._send_json(resp)
                return

            # /api/projects/<id>/preview-impact (read-only dry-run diff)
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "preview-impact":
                proj = load_project(parts[2], self.db_path)
                if not proj:
                    self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                    return
                impact = calc_engine.preview_impact(
                    proj,
                    target_row_idxs=body.get("target_row_idxs"),
                    row_overrides_patch=body.get("row_overrides_patch"),
                    row_dim_patch=body.get("row_dim_patch"),
                    global_config_patch=body.get("global_config_patch"),
                    focus_row_idx=body.get("focus_row_idx"),
                )
                self._send_json({"ok": True, "impact": impact})
                return

            # /api/projects/<id>/sku/<idx>/pack-carton (3D flat-pack carton optimizer)
            if len(parts) == 6 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "sku" and parts[5] == "pack-carton":
                proj = load_project(parts[2], self.db_path)
                if not proj:
                    self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                    return
                idx = int(parts[4])
                if idx < 0 or idx >= len(proj.get("rows", [])):
                    self._send_json({"ok": False, "error": "Row index out of range"}, HTTPStatus.NOT_FOUND)
                    return
                proj_copy = copy.deepcopy(proj)
                row_patch = body.get("row_patch")
                if isinstance(row_patch, dict):
                    proj_copy["rows"][idx].update(row_patch)
                    depths = proj_copy["config"].get("tier1", {}).get("default_depths", sku_parser.DEFAULT_DEPTHS)
                    proj_copy["rows"][idx] = _reparse_row_if_needed(proj_copy["rows"][idx], depths)
                calc_res = calc_engine.calculate_project(proj_copy, include_batch_procurement=False)
                row_calc = calc_res["rows"][idx]
                cfg = proj_copy.get("config") or {}
                profiles = cfg.get("finish_profiles", [])
                active_pid = cfg.get("active_profile_id") or (profiles[0]["id"] if profiles else "default")
                active_prof = next((p for p in profiles if p["id"] == active_pid), profiles[0] if profiles else {})
                _, _, _, _, _, row_pkg, _ = calc_engine._resolve_row_configs(
                    row_calc,
                    cfg.get("tier1", {}),
                    cfg.get("carcass", {}),
                    profiles,
                    active_prof,
                    cfg.get("hardware", {}),
                    cfg.get("packaging", {}),
                    cfg.get("finance", {}),
                    materials=proj_copy.get("materials", {}),
                )
                curr = calc_res["currency"]
                pack_res = carton_packer.optimize_carton_for_sku(
                    row_calc,
                    row_pkg,
                    proj_copy.get("materials", {}),
                    curr["base_currency"],
                    float(curr.get("divisor", 1.0) or 1.0),
                    options=body.get("options") or {},
                )
                self._send_json({
                    "ok": True,
                    "pack": pack_res,
                    "currency": curr,
                })
                return

            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_PUT(self) -> None:
        try:
            if not self._check_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            qs = urllib.parse.parse_qs(parsed.query)
            body = self._read_json()

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "templates":
                updated = update_template(parts[2], body, self.db_path)
                if not updated:
                    self._send_json({"ok": False, "error": "Template not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({
                    "ok": True,
                    "template": updated,
                    "templates": list_templates(self.db_path),
                })
                return

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "projects":
                edition = qs.get("edition", [None])[0] or body.get("edition")
                proj = load_project(parts[2], self.db_path)
                if not proj:
                    self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                    return
                if "name" in body:
                    proj["name"] = str(body["name"]).strip() or proj["name"]
                if "customer_code" in body:
                    proj["customer_code"] = str(body["customer_code"]).strip() or proj["customer_code"]
                if "config" in body:
                    proj["config"] = body["config"]
                if edition in EDITION_TO_QUOTE_MODE:
                    proj["config"]["quote_mode"] = EDITION_TO_QUOTE_MODE[edition]
                if "materials" in body:
                    proj["materials"] = body["materials"]
                if "rows" in body:
                    depths = proj["config"].get("tier1", {}).get("default_depths", sku_parser.DEFAULT_DEPTHS)
                    proj["rows"] = [_reparse_row_if_needed(r, depths) for r in body["rows"]]

                expected_updated_at = (
                    None if body.get("force_overwrite") else str(body.get("expected_updated_at") or "").strip() or None
                )
                try:
                    save_project(proj, self.db_path, expected_updated_at=expected_updated_at)
                except db_store.ConflictError as ce:
                    self._send_json(
                        {
                            "ok": False,
                            "conflict": True,
                            "server_updated_at": ce.server_updated_at,
                            "error": "该报价单已被其他同事修改保存，请刷新加载最新版或选择强制覆盖。",
                        },
                        HTTPStatus.CONFLICT,
                    )
                    return
                resp = build_project_response(proj)
                resp["projects"] = list_projects(self.db_path, edition=edition)
                self._send_json(resp)
                return

            # /api/projects/<id>/materials
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "materials":
                proj = load_project(parts[2], self.db_path)
                if not proj:
                    self._send_json({"ok": False, "error": "Project not found"}, HTTPStatus.NOT_FOUND)
                    return
                if "materials" in body:
                    proj["materials"] = body["materials"]
                save_project(proj, self.db_path)
                self._send_json(build_project_response(proj))
                return

            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_DELETE(self) -> None:
        try:
            if not self._check_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "templates":
                ok = delete_template(parts[2], self.db_path)
                if not ok:
                    self._send_json({"ok": False, "error": "Template not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "templates": list_templates(self.db_path)})
                return
            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)


def main() -> None:
    parser = argparse.ArgumentParser(description="Start Cabinetry Smart Quoting Workbench.")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8792")))
    args = parser.parse_args()

    init_db(DB_TARGET)
    db_stat = db_store.get_db_status(DB_TARGET)
    server = ThreadingHTTPServer((args.host, args.port), QuoteHandler)
    print(
        f"Quote Workbench listening on http://{args.host}:{args.port} "
        f"[db={db_stat['backend']} target={db_stat['target_masked']}]",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
