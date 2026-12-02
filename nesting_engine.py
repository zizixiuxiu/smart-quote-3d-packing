"""2D Guillotine Panel-Saw Optimizer with Clockwise Grain Locking & Cutting Plan Generator."""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Any

DEFAULT_NESTING_CFG: dict[str, Any] = {
    "grain_mode": "locked",      # "locked" (侧竖↑ 盖横→ 禁转90°) | "free" (素色无纹 可90°旋转混拼)
    "drawer_grain": "vertical",  # "vertical" | "horizontal"
    "sheet_l_mm": 2440.0,
    "sheet_w_mm": 1220.0,
    "trim_mm": 10.0,
    "kerf_mm": 4.5,
    "min_offcut_l_mm": 300.0,
    "min_offcut_w_mm": 200.0,
}

_EPS = 1e-6

_NEST_CACHE: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
_NEST_CACHE_LOCK = threading.Lock()
_NEST_CACHE_MAX = 256


def clear_nesting_cache() -> None:
    """Clear the bounded 2D nesting LRU cache."""
    with _NEST_CACHE_LOCK:
        _NEST_CACHE.clear()


def normalize_nesting_cfg(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = dict(DEFAULT_NESTING_CFG)
    if raw:
        for k, v in raw.items():
            if v is not None and v != "":
                cfg[k] = v
    cfg["grain_mode"] = "free" if str(cfg.get("grain_mode", "locked")) == "free" else "locked"
    cfg["drawer_grain"] = "horizontal" if str(cfg.get("drawer_grain", "vertical")) == "horizontal" else "vertical"
    cfg["sheet_l_mm"] = max(float(cfg.get("sheet_l_mm", 2440.0) or 2440.0), 300.0)
    cfg["sheet_w_mm"] = max(float(cfg.get("sheet_w_mm", 1220.0) or 1220.0), 300.0)
    cfg["trim_mm"] = max(min(float(cfg.get("trim_mm", 10.0) or 0.0), 100.0), 0.0)
    cfg["kerf_mm"] = max(min(float(cfg.get("kerf_mm", 4.5) or 0.0), 20.0), 0.0)
    cfg["min_offcut_l_mm"] = max(float(cfg.get("min_offcut_l_mm", 300.0) or 300.0), 50.0)
    cfg["min_offcut_w_mm"] = max(float(cfg.get("min_offcut_w_mm", 200.0) or 200.0), 50.0)
    return cfg


class _SheetState:
    """Single 2440x1220 sheet state tracked via disjoint guillotine free rectangles."""

    def __init__(
        self,
        sheet_l: float,
        sheet_w: float,
        margin: float,
        kerf: float,
        has_full_len_zone: bool = False,
    ) -> None:
        self.sheet_l = sheet_l
        self.sheet_w = sheet_w
        self.margin = margin
        self.kerf = kerf
        self.usable_l = max(sheet_l - 2.0 * margin, 1.0)
        self.usable_w = max(sheet_w - 2.0 * margin, 1.0)
        self.full_len_mode = has_full_len_zone
        if has_full_len_zone:
            # Start with full length [0 .. sheet_l] along Y=[margin .. sheet_w-margin]
            self.free_rects: list[tuple[float, float, float, float]] = [
                (0.0, margin, sheet_l, self.usable_w)
            ]
        else:
            self.free_rects = [(margin, margin, self.usable_l, self.usable_w)]
        self.placements: list[dict[str, Any]] = []
        self.cut_lines: list[dict[str, Any]] = []
        self.used_area = 0.0
        self.pat_counts: dict[int, int] = {}

    def _effective_box(self, rx: float, ry: float, rl: float, rw: float, full_len_ok: bool) -> tuple[float, float, float, float] | None:
        """Keep non-full-length parts strictly inside [margin, sheet_l - margin]."""
        if full_len_ok or not self.full_len_mode:
            return rx, ry, rl, rw
        x0 = max(rx, self.margin)
        x1 = min(rx + rl, self.sheet_l - self.margin)
        if x1 - x0 <= 1.0:
            return None
        return x0, ry, x1 - x0, rw

    def find_best_rect(
        self,
        pl: float,
        pw: float,
        full_len_ok: bool,
        allow_rot: bool,
        fit_mode: str,
    ) -> tuple[tuple[float, float, float, float], int, float, float, bool] | None:
        best_score: tuple[float, float, float, float] | None = None
        best_pick: tuple[int, float, float, bool, tuple[float, float, float, float]] | None = None

        cands: list[tuple[float, float, bool]] = [(pl, pw, False)]
        if allow_rot and abs(pl - pw) > 1e-4:
            cands.append((pw, pl, True))

        for r_idx, (rx, ry, rl, rw) in enumerate(self.free_rects):
            if max(rl, rw) + _EPS < min(pl, pw):
                continue
            eff = self._effective_box(rx, ry, rl, rw, full_len_ok)
            if eff is None:
                continue
            ex, ey, el, ew = eff
            for ul, uw, rot in cands:
                if ul <= el + _EPS and uw <= ew + _EPS:
                    rem_l = max(el - ul, 0.0)
                    rem_w = max(ew - uw, 0.0)
                    if fit_mode == "baf":
                        sc = (el * ew - ul * uw, min(rem_l, rem_w), ey, ex)
                    elif fit_mode == "blsf":
                        sc = (max(rem_l, rem_w), min(rem_l, rem_w), ey, ex)
                    else:
                        # Best Short Side Fit (default & strong pairer for same-depth strips)
                        sc = (min(rem_l, rem_w), max(rem_l, rem_w), ey, ex)
                    if best_score is None or sc < best_score:
                        best_score = sc
                        best_pick = (r_idx, ul, uw, rot, eff)

        if best_pick is None:
            return None
        r_idx, ul, uw, rot, eff = best_pick
        return eff, r_idx, ul, uw, rot

    def place(
        self,
        item: dict[str, Any],
        eff_rect: tuple[float, float, float, float],
        r_idx: int,
        ul: float,
        uw: float,
        rotated: bool,
        split_mode: str,
    ) -> None:
        rx, ry, rl, rw = self.free_rects.pop(r_idx)
        ex, ey, el, ew = eff_rect
        k = self.kerf

        # If clipping shifted ex > rx (e.g. non-full-len placed under trimmed margin),
        # keep any unused strip inside trimmed margins only if width > 1mm.
        if ex > rx + 0.5 and ex >= self.margin - 0.1:
            # Left sliver lies inside trim zone [0, margin], ignored cleanly.
            pass

        self.placements.append({
            "x": round(ex, 2),
            "y": round(ey, 2),
            "l": round(ul, 2),
            "w": round(uw, 2),
            "sku": item["sku"],
            "part": item["part"],
            "section": item["section"],
            "grain_dir": item["grain_dir"],
            "rotated": rotated,
        })
        self.used_area += ul * uw
        tid = item["tid"]
        self.pat_counts[tid] = self.pat_counts.get(tid, 0) + 1

        rem_l = max(el - ul, 0.0)
        rem_w = max(ew - uw, 0.0)

        # Decide guillotine split axis: True = Horizontal rip cut first across full width el
        if item.get("full_len_ok") and rem_w > k + 1.0:
            h_first = True
        elif rem_l <= k + 1.0:
            h_first = True
        elif rem_w <= k + 1.0:
            h_first = False
        elif split_mode == "rip_first":
            h_first = True
        elif split_mode == "shorter_leftover":
            h_first = (rem_w <= rem_l)
        else:
            # MAX_AREA: pick split producing the single largest leftover rectangle
            area_h = max(el * max(rem_w - k, 0.0), max(rem_l - k, 0.0) * uw)
            area_v = max(ul * max(rem_w - k, 0.0), max(rem_l - k, 0.0) * ew)
            h_first = area_h >= area_v

        if h_first:
            if rem_w > k + 0.5:
                cut_y = ey + uw
                self.cut_lines.append({
                    "axis": "H",
                    "pos": round(cut_y + k * 0.5, 1),
                    "start": round(ex, 1),
                    "end": round(ex + el, 1),
                })
                child_w = rem_w - k
                if el >= 5.0 and child_w >= 5.0:
                    self.free_rects.append((ex, cut_y + k, el, child_w))
            if rem_l > k + 0.5:
                cut_x = ex + ul
                self.cut_lines.append({
                    "axis": "V",
                    "pos": round(cut_x + k * 0.5, 1),
                    "start": round(ey, 1),
                    "end": round(ey + uw, 1),
                })
                child_l = rem_l - k
                if child_l >= 5.0 and uw >= 5.0:
                    self.free_rects.append((cut_x + k, ey, child_l, uw))
        else:
            if rem_l > k + 0.5:
                cut_x = ex + ul
                self.cut_lines.append({
                    "axis": "V",
                    "pos": round(cut_x + k * 0.5, 1),
                    "start": round(ey, 1),
                    "end": round(ey + ew, 1),
                })
                child_l = rem_l - k
                if child_l >= 5.0 and ew >= 5.0:
                    self.free_rects.append((cut_x + k, ey, child_l, ew))
            if rem_w > k + 0.5:
                cut_y = ey + uw
                self.cut_lines.append({
                    "axis": "H",
                    "pos": round(cut_y + k * 0.5, 1),
                    "start": round(ex, 1),
                    "end": round(ex + ul, 1),
                })
                child_w = rem_w - k
                if ul >= 5.0 and child_w >= 5.0:
                    self.free_rects.append((ex, cut_y + k, ul, child_w))

    def finalize_pattern(
        self,
        repeat_qty: int,
        min_off_l: float,
        min_off_w: float,
        allow_rot: bool,
    ) -> dict[str, Any]:
        gross_area = self.sheet_l * self.sheet_w
        yield_pct = round((self.used_area / gross_area) * 100.0, 2) if gross_area > 0 else 0.0
        offcuts: list[dict[str, Any]] = []
        for rx, ry, rl, rw in self.free_rects:
            # Clip offcuts against trim margin if sheet started full_len_mode
            x0 = max(rx, self.margin) if self.full_len_mode else rx
            x1 = min(rx + rl, self.sheet_l - self.margin) if self.full_len_mode else (rx + rl)
            ol = x1 - x0
            ow = rw
            if ol < 15.0 or ow < 15.0:
                continue
            reusable = (ol >= min_off_l and ow >= min_off_w) or (
                allow_rot and ow >= min_off_l and ol >= min_off_w
            ) or (max(ol, ow) >= min_off_l and min(ol, ow) >= min_off_w)
            offcuts.append({
                "x": round(x0, 1),
                "y": round(ry, 1),
                "l": round(ol, 1),
                "w": round(ow, 1),
                "area_m2": round((ol * ow) / 1e6, 4),
                "reusable": bool(reusable),
            })

        # Compact placements list sorted top-to-bottom, left-to-right for visual order
        placements_sorted = sorted(self.placements, key=lambda p: (p["y"], p["x"]))
        cut_len_m = sum(abs(c["end"] - c["start"]) / 1000.0 for c in self.cut_lines)
        return {
            "repeat_qty": int(repeat_qty),
            "used_area_m2": round(self.used_area / 1e6, 4),
            "yield_pct": yield_pct,
            "part_count": len(placements_sorted),
            "cut_length_m": round(cut_len_m, 2),
            "reusable_offcuts": [o for o in offcuts if o["reusable"]],
            "offcuts": offcuts,
            "cut_lines": self.cut_lines,
            "placements": placements_sorted,
            "pat_counts": dict(self.pat_counts),
        }


def _prepare_part_types(
    parts: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    sheet_l = cfg["sheet_l_mm"]
    sheet_w = cfg["sheet_w_mm"]
    margin = cfg["trim_mm"] / 2.0
    usable_l = max(sheet_l - cfg["trim_mm"], 1.0)
    usable_w = max(sheet_w - cfg["trim_mm"], 1.0)
    allow_rot = cfg["grain_mode"] == "free"

    grouped: dict[tuple[str, str, str, str, float, float], dict[str, Any]] = {}
    oversize_notes: list[str] = []
    seen_notes: set[str] = set()

    for p in parts:
        q_raw = float(p.get("qty", 0) or 0)
        q = int(math.ceil(q_raw - 1e-6)) if q_raw > 0 else 0
        if q <= 0:
            continue
        pl = round(max(float(p.get("grain_l_mm", 0) or 0), 1.0), 1)
        pw = round(max(float(p.get("grain_w_mm", 0) or 0), 1.0), 1)
        gdir = str(p.get("grain_dir", "L") or "L")
        sku = str(p.get("sku", ""))
        part_name = str(p.get("part", ""))
        section = str(p.get("section", ""))

        # Oversize splitting checks
        segs_l = 1
        segs_w = 1
        full_len_ok = False

        fits_normal = (pl <= usable_l + _EPS and pw <= usable_w + _EPS)
        fits_rot = allow_rot and (pw <= usable_l + _EPS and pl <= usable_w + _EPS)
        if not fits_normal and fits_rot:
            pl, pw = pw, pl
            fits_normal = True
        if not fits_normal:
            fits_full = (pl <= sheet_l + _EPS and pw <= usable_w + _EPS)
            fits_full_rot = allow_rot and (pw <= sheet_l + _EPS and pl <= usable_w + _EPS)
            if not fits_full and fits_full_rot:
                pl, pw = pw, pl
                fits_full = True
            if fits_full:
                full_len_ok = True
                note = f"{sku} {part_name} ({pl:.1f}×{pw:.1f}mm): 长度超出净修边幅面({usable_l:.0f}mm)未超整板({sheet_l:.0f}mm)，按免端修边通长切配"
                if note not in seen_notes:
                    seen_notes.add(note)
                    oversize_notes.append(note)
            else:
                if allow_rot and (pw > usable_l + _EPS and pl <= usable_w + _EPS):
                    pass
                if pl > usable_l + _EPS:
                    segs_l = max(1, int(math.ceil(pl / usable_l)))
                if pw > usable_w + _EPS:
                    segs_w = max(1, int(math.ceil(pw / usable_w)))
                if allow_rot and (segs_l * segs_w) > 1:
                    r_sl = max(1, int(math.ceil(pw / usable_l)))
                    r_sw = max(1, int(math.ceil(pl / usable_w)))
                    if (r_sl * r_sw) < (segs_l * segs_w):
                        pl, pw = pw, pl
                        segs_l, segs_w = r_sl, r_sw
                note = f"{sku} {part_name} ({pl:.1f}×{pw:.1f}mm): 超出整板尺寸，已自动拆分为 {segs_l * segs_w} 段拼接"
                if note not in seen_notes:
                    seen_notes.add(note)
                    oversize_notes.append(note)
                pl = round(pl / segs_l, 1)
                pw = round(pw / segs_w, 1)
                q = q * segs_l * segs_w

        key = (sku, part_name, section, gdir, pl, pw)
        if key not in grouped:
            grouped[key] = {
                "tid": 0,
                "sku": sku,
                "part": part_name,
                "section": section,
                "grain_dir": gdir,
                "pl": pl,
                "pw": pw,
                "area": pl * pw,
                "qty": q,
                "full_len_ok": full_len_ok,
            }
        else:
            grouped[key]["qty"] += q

    items = list(grouped.values())
    for idx, it in enumerate(items):
        it["tid"] = idx
    return items, oversize_notes


def _pack_tail_pool(
    rem: dict[int, int],
    items_by_tid: dict[int, dict[str, Any]],
    sorted_tids: list[int],
    cfg: dict[str, Any],
    fit_mode: str,
    split_mode: str,
    allow_rot: bool,
) -> list[dict[str, Any]]:
    sheet_l = cfg["sheet_l_mm"]
    sheet_w = cfg["sheet_w_mm"]
    margin = cfg["trim_mm"] / 2.0
    kerf = cfg["kerf_mm"]
    min_off_l = cfg["min_offcut_l_mm"]
    min_off_w = cfg["min_offcut_w_mm"]

    open_sheets: list[_SheetState] = []
    # Expand in sorted item order
    for tid in sorted_tids:
        q = rem.get(tid, 0)
        if q <= 0:
            continue
        it = items_by_tid[tid]
        pl, pw = it["pl"], it["pw"]
        fl_ok = it["full_len_ok"]
        for _ in range(q):
            best_sheet: _SheetState | None = None
            best_pick: tuple[tuple[float, float, float, float], int, float, float, bool] | None = None
            best_score_val: float | None = None

            # Scan all open tail sheets so leftover strips get consolidated cleanly
            for sh in open_sheets:
                found = sh.find_best_rect(pl, pw, fl_ok, allow_rot, fit_mode)
                if found is not None:
                    eff, r_idx, ul, uw, rot = found
                    el, ew = eff[2], eff[3]
                    sc = min(el - ul, ew - uw)
                    if best_score_val is None or sc < best_score_val:
                        best_score_val = sc
                        best_sheet = sh
                        best_pick = found

            if best_sheet is None:
                best_sheet = _SheetState(sheet_l, sheet_w, margin, kerf, has_full_len_zone=fl_ok)
                open_sheets.append(best_sheet)
                best_pick = best_sheet.find_best_rect(pl, pw, fl_ok, allow_rot, fit_mode)
                assert best_pick is not None

            eff, r_idx, ul, uw, rot = best_pick
            best_sheet.place(it, eff, r_idx, ul, uw, rot, split_mode)
        rem[tid] = 0

    return [sh.finalize_pattern(1, min_off_l, min_off_w, allow_rot) for sh in open_sheets]


def _run_strategy(
    items: list[dict[str, Any]],
    cfg: dict[str, Any],
    sort_key_fn: Any,
    fit_mode: str,
    split_mode: str,
    allow_rot: bool,
) -> list[dict[str, Any]]:
    sheet_l = cfg["sheet_l_mm"]
    sheet_w = cfg["sheet_w_mm"]
    margin = cfg["trim_mm"] / 2.0
    kerf = cfg["kerf_mm"]
    min_off_l = cfg["min_offcut_l_mm"]
    min_off_w = cfg["min_offcut_w_mm"]
    usable_area = max((sheet_l - cfg["trim_mm"]) * (sheet_w - cfg["trim_mm"]), 1.0)

    items_by_tid = {it["tid"]: it for it in items}
    rem: dict[int, int] = {it["tid"]: it["qty"] for it in items}
    sorted_tids = [it["tid"] for it in sorted(items, key=sort_key_fn)]

    patterns: list[dict[str, Any]] = []

    while True:
        total_rem_cnt = sum(rem.values())
        if total_rem_cnt <= 0:
            break
        total_rem_area = sum(rem[tid] * items_by_tid[tid]["area"] for tid, q in rem.items() if q > 0)

        # Tail consolidation only when remaining parts are truly a small tail (<= 16 sheets & <= 300 parts)
        if patterns and total_rem_area <= usable_area * 16.0 and total_rem_cnt <= 300:
            patterns.extend(_pack_tail_pool(rem, items_by_tid, sorted_tids, cfg, fit_mode, split_mode, allow_rot))
            break

        need_full_len = any(rem[tid] > 0 and items_by_tid[tid]["full_len_ok"] for tid in sorted_tids)
        sh = _SheetState(sheet_l, sheet_w, margin, kerf, has_full_len_zone=need_full_len)
        pat_rem = dict(rem)

        # Iteratively select items in strategy order that fit remaining free rects
        while True:
            placed_any = False
            for tid in sorted_tids:
                if pat_rem.get(tid, 0) <= 0:
                    continue
                it = items_by_tid[tid]
                found = sh.find_best_rect(it["pl"], it["pw"], it["full_len_ok"], allow_rot, fit_mode)
                if found is not None:
                    eff, r_idx, ul, uw, rot = found
                    sh.place(it, eff, r_idx, ul, uw, rot, split_mode)
                    pat_rem[tid] -= 1
                    placed_any = True
                    # Greedily keep packing same tid on this sheet while a copy fits
                    while pat_rem[tid] > 0:
                        again = sh.find_best_rect(it["pl"], it["pw"], it["full_len_ok"], allow_rot, fit_mode)
                        if again is None:
                            break
                        e2, ri2, ul2, uw2, rot2 = again
                        sh.place(it, e2, ri2, ul2, uw2, rot2, split_mode)
                        pat_rem[tid] -= 1
            if not placed_any:
                break

        assert sh.pat_counts, "At least one part must fit on empty sheet"
        repeat_k = min(rem[tid] // cnt for tid, cnt in sh.pat_counts.items())
        for tid, cnt in sh.pat_counts.items():
            rem[tid] -= repeat_k * cnt

        pat = sh.finalize_pattern(repeat_k, min_off_l, min_off_w, allow_rot)
        patterns.append(pat)

    # Merge identical tail patterns (same placement signature & cut lines) cleanly
    merged: dict[tuple[tuple[str, str, float, float, float, float, bool], ...], dict[str, Any]] = {}
    for p in patterns:
        sig = tuple(
            (pl["sku"], pl["part"], pl["x"], pl["y"], pl["l"], pl["w"], pl["rotated"])
            for pl in p["placements"]
        )
        if sig in merged:
            merged[sig]["repeat_qty"] += p["repeat_qty"]
        else:
            merged[sig] = p

    out_pats = list(merged.values())
    out_pats.sort(key=lambda p: (-p["repeat_qty"], -p["yield_pct"]))
    for idx, p in enumerate(out_pats, start=1):
        p["pattern_id"] = idx
        p.pop("pat_counts", None)
    return out_pats


def nest_board_parts(
    parts: list[dict[str, Any]],
    nesting_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run multi-strategy 2D Guillotine cutting-stock optimization for one board material."""
    cfg = normalize_nesting_cfg(nesting_cfg)
    items, oversize_notes = _prepare_part_types(parts, cfg)
    sheet_l = cfg["sheet_l_mm"]
    sheet_w = cfg["sheet_w_mm"]
    gross_sheet_m2 = (sheet_l * sheet_w) / 1e6

    if not items:
        return {
            "actual_sheets": 0,
            "yield_pct": 0.0,
            "pattern_count": 0,
            "total_parts": 0,
            "total_cut_length_m": 0.0,
            "reusable_offcut_count": 0,
            "reusable_offcut_m2": 0.0,
            "oversize_notes": [],
            "strategy_used": "none",
            "sheet_l_mm": sheet_l,
            "sheet_w_mm": sheet_w,
            "trim_mm": cfg["trim_mm"],
            "kerf_mm": cfg["kerf_mm"],
            "grain_mode": cfg["grain_mode"],
            "drawer_grain": cfg["drawer_grain"],
            "patterns": [],
        }

    cfg_key = (
        cfg["grain_mode"],
        cfg["drawer_grain"],
        cfg["sheet_l_mm"],
        cfg["sheet_w_mm"],
        cfg["trim_mm"],
        cfg["kerf_mm"],
        cfg["min_offcut_l_mm"],
        cfg["min_offcut_w_mm"],
    )
    items_key = tuple(
        (it["sku"], it["part"], it["section"], it["grain_dir"], it["pl"], it["pw"], it["qty"], it["full_len_ok"])
        for it in items
    )
    cache_key = (cfg_key, items_key, tuple(oversize_notes))

    with _NEST_CACHE_LOCK:
        cached = _NEST_CACHE.get(cache_key)
        if cached is not None:
            _NEST_CACHE.move_to_end(cache_key)
            return dict(cached)

    total_parts = sum(it["qty"] for it in items)
    total_net_m2 = sum((it["area"] * it["qty"]) / 1e6 for it in items)

    strategies = [
        (
            "cross_desc_rip",
            lambda it: (-it["pw"], -it["pl"], -it["qty"], it["tid"]),
            "bssf",
            "rip_first",
        ),
        (
            "cross_desc_maxarea",
            lambda it: (-it["pw"], -it["pl"], -it["qty"], it["tid"]),
            "bssf",
            "max_area",
        ),
        (
            "area_desc_rip",
            lambda it: (-it["area"], -it["pl"], -it["qty"], it["tid"]),
            "bssf",
            "rip_first",
        ),
        (
            "length_desc_baf",
            lambda it: (-it["pl"], -it["pw"], -it["qty"], it["tid"]),
            "baf",
            "max_area",
        ),
        (
            "maxside_desc_shortaxis",
            lambda it: (-max(it["pl"], it["pw"]), -it["area"], -it["qty"], it["tid"]),
            "blsf",
            "shorter_leftover",
        ),
    ]

    best_tuple: tuple[int, float, int] | None = None
    best_pats: list[dict[str, Any]] = []
    best_name = ""

    # Under grain_mode="free", also evaluate unrotated layouts so free <= locked monotonically.
    rot_modes = [True, False] if cfg["grain_mode"] == "free" else [False]
    for arot in rot_modes:
        for s_name, s_key, f_mode, sp_mode in strategies:
            pats = _run_strategy(items, cfg, s_key, f_mode, sp_mode, arot)
            sh_cnt = sum(p["repeat_qty"] for p in pats)
            y_pct = (total_net_m2 / (sh_cnt * gross_sheet_m2) * 100.0) if sh_cnt > 0 else 0.0
            # Minimize actual sheets strictly; tie-break by highest yield, fewest cutting patterns
            score = (sh_cnt, -round(y_pct, 4), len(pats))
            if best_tuple is None or score < best_tuple:
                best_tuple = score
                best_pats = pats
                best_name = s_name + ("_norot" if (cfg["grain_mode"] == "free" and not arot) else "")

    actual_sheets = sum(p["repeat_qty"] for p in best_pats)
    overall_yield = round((total_net_m2 / (actual_sheets * gross_sheet_m2) * 100.0) if actual_sheets > 0 else 0.0, 2)
    tot_cut_m = round(sum(p["repeat_qty"] * p["cut_length_m"] for p in best_pats), 1)
    tot_reusable_cnt = sum(p["repeat_qty"] * len(p["reusable_offcuts"]) for p in best_pats)
    tot_reusable_m2 = round(
        sum(p["repeat_qty"] * sum(o["area_m2"] for o in p["reusable_offcuts"]) for p in best_pats),
        2,
    )

    result = {
        "actual_sheets": int(actual_sheets),
        "yield_pct": overall_yield,
        "pattern_count": len(best_pats),
        "total_parts": int(total_parts),
        "total_cut_length_m": tot_cut_m,
        "reusable_offcut_count": int(tot_reusable_cnt),
        "reusable_offcut_m2": tot_reusable_m2,
        "oversize_notes": oversize_notes,
        "strategy_used": best_name,
        "sheet_l_mm": sheet_l,
        "sheet_w_mm": sheet_w,
        "trim_mm": cfg["trim_mm"],
        "kerf_mm": cfg["kerf_mm"],
        "grain_mode": cfg["grain_mode"],
        "drawer_grain": cfg["drawer_grain"],
        "patterns": best_pats,
    }
    with _NEST_CACHE_LOCK:
        _NEST_CACHE[cache_key] = result
        _NEST_CACHE.move_to_end(cache_key)
        while len(_NEST_CACHE) > _NEST_CACHE_MAX:
            _NEST_CACHE.popitem(last=False)
    return dict(result)
