"""Extract reusable costing templates directly from internal Excel formula workbooks."""

from __future__ import annotations

import copy
import re
import statistics
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Any

import openpyxl

import calc_engine
import excel_io
import presets
import sku_parser

INCH_TO_MM = 25.4

SHEET_SUMMARY_SECTIONS = [
    ("报价材料", "1.报价材料 (单价与出材率)"),
    ("前框", "2.前框 (框型尺寸与涂装)"),
    ("门抽", "3.门抽 (门型/分抽/封边漆面)"),
    ("柜体", "4.柜体 (板厚/封边/拉条/层板)"),
    ("抽盒", "5.抽盒 (滑轨扣隙/抽厚/材质)"),
    ("五金", "6.五金 (铰链门槛/连接件/配件包)"),
    ("纸箱", "7.纸箱 (箱型/箱高/EPE/CBM)"),
    ("辅料", "8.辅料 (出材率/杂项系数/利润)"),
    ("汇总", "9.汇总 (人工/利润口径/汇率)"),
]


def _col_letter_to_idx(col_str: str) -> int:
    return openpyxl.utils.column_index_from_string(col_str)


def _find_sheet(
    wb: openpyxl.Workbook,
    exact: list[str],
    contains: list[str] | None = None,
    suffix: list[str] | None = None,
    exclude_contains: list[str] | None = None,
) -> Any | None:
    by_norm = {s.strip(): s for s in wb.sheetnames}
    for name in exact:
        if name in by_norm:
            return wb[by_norm[name]]
    if suffix:
        for norm, orig in by_norm.items():
            if exclude_contains and any(ex in norm for ex in exclude_contains):
                continue
            if any(norm.endswith(sf) for sf in suffix):
                return wb[orig]
    if contains:
        for norm, orig in by_norm.items():
            if exclude_contains and any(ex in norm for ex in exclude_contains):
                continue
            if any(sub in norm for sub in contains):
                return wb[orig]
    return None


def _to_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        s = val.strip().replace(",", "")
        if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
            return float(s)
    return None


def _count_live_formulas(ws: Any, max_rows: int = 80, max_cols: int = 30) -> int:
    if ws is None:
        return 0
    cnt = 0
    for row in ws.iter_rows(max_row=min(ws.max_row, max_rows), max_col=min(ws.max_column, max_cols)):
        for cell in row:
            v = cell.value
            if isinstance(v, str) and v.startswith("="):
                cnt += 1
    return cnt


def _col_headers(ws: Any) -> tuple[dict[str, str], dict[int, str]]:
    """Return {ColLetter: header_text} and {1based_idx: header_text} combining Row 1 & Row 2."""
    by_letter: dict[str, str] = {}
    by_idx: dict[int, str] = {}
    for c in range(1, min(ws.max_column + 1, 45)):
        h1 = str(ws.cell(1, c).value or "").strip()
        h2 = str(ws.cell(2, c).value or "").strip()
        # Avoid mixing numeric Row 2 rates into header names
        h2_clean = "" if _to_float(ws.cell(2, c).value) is not None else h2
        combined = h1 if h1 else h2_clean
        if h1 and h2_clean and h2_clean not in h1:
            combined = f"{h1}/{h2_clean}"
        if combined:
            ltr = openpyxl.utils.get_column_letter(c)
            by_letter[ltr] = combined
            by_idx[c] = combined
    return by_letter, by_idx


def _parse_yield_from_sheet(ws: Any, default: float = 0.85) -> float:
    if ws is None:
        return default
    for c in range(1, min(ws.max_column + 1, 25)):
        h1 = str(ws.cell(1, c).value or "")
        if "利用率" in h1 or "出材率" in h1:
            v = _to_float(ws.cell(2, c).value)
            if v is not None and 0.10 <= v <= 1.0:
                return round(v, 4)
    # Fallback common columns (M=13, Q=17)
    for c in (13, 17):
        if c <= ws.max_column:
            v = _to_float(ws.cell(2, c).value)
            if v is not None and 0.15 <= v <= 1.0:
                return round(v, 4)
    return default


def _parse_thickness_from_text(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm|MM|厘)", str(text or ""))
    return float(m.group(1)) if m else None


def _detect_carton_style_from_formula(fml: str) -> tuple[str | None, float | None]:
    """Detect carton expansion style & optional width allowance from 纸箱 price formula."""
    clean = re.sub(r"\s+", "", str(fml or "")).upper()
    if not clean or "/10" not in clean:
        return None, None
    expr = clean.split("/10", 1)[0]
    if "+80)*2" in expr:
        return "a1_carton", None
    if re.search(r"(?:^|[*+])3\*|\*3(?=[+*)])", expr):
        w_allow = 60.0 if ("+60)" in expr or "+60)" in clean) else 50.0
        return "side_flap", w_allow
    if clean.startswith("=2*") or expr.endswith("*2"):
        return "lid_tray", None
    if re.search(r"(?:2\*|\*2)", expr):
        return "center_seal", None
    return None, None


def _detect_mat_unit(
    unit_cn: str,
    role: str,
    name: str,
    price: float,
    fml: str,
    base_currency: str,
) -> tuple[str, bool]:
    """Detect material unit ('m2'/'m3'/'m'/'pcs') and whether unit_cn explicitly specified it."""
    u_raw = str(unit_cn or "").strip()
    u = u_raw.lower()
    if (
        role in ("五金", "包材", "封边条")
        or "封边" in role
        or "每米" in u_raw
        or u in ("m", "米", "pcs", "个", "套", "副", "支", "只", "pair")
    ):
        if "封边" in role or "米" in u or u == "m":
            return "m", True
        return "pcs", True

    is_sheet_div = ("2.44" in fml and "1.22" in fml)
    m3_thr = 2000.0 if base_currency == "RMB" else 2000000.0

    # Check area tokens BEFORE "方" because "平方" contains "方".
    if is_sheet_div or any(tok in u for tok in ("平方", "平米", "㎡", "m²", "m2", "张")):
        return "m2", True
    if any(tok in u for tok in ("立方", "m³", "m3", "cbm")) or u == "方" or u.endswith("/方") or u.endswith("每方"):
        if price >= m3_thr:
            return "m3", True
        return "m2", False
    return "m2", False


def _detect_sheet_formula_unit(
    ws_f: Any,
    ws_v: Any,
    part_keywords: tuple[str, ...] | None = None,
) -> str | None:
    """Infer 'm3' vs 'm2' by inspecting division denominators (/10^9 vs /10^6) on sheet rows."""
    if ws_f is None or ws_v is None:
        return None
    m3_pat = re.compile(r"(?:10\s*\^\s*9|10\s*\*\*\s*9|1000000000|1e9|1000\s*\^\s*3)", re.IGNORECASE)
    m2_pat = re.compile(r"(?:10\s*\^\s*6|10\s*\*\*\s*6|1000000|1e6|1000\s*\^\s*2)", re.IGNORECASE)
    m3_rows = 0
    m2_rows = 0
    max_r = min(ws_f.max_row + 1, 200)
    max_c = min(ws_f.max_column + 1, 22)
    for r in range(3, max_r):
        sku_s = str(ws_v.cell(r, 1).value or "").strip().upper()
        part_s = str(ws_v.cell(r, 2).value or "").strip()
        if not part_s or sku_s.endswith("汇总"):
            continue
        if part_keywords and not any(kw in part_s for kw in part_keywords):
            continue
        row_has_m3 = False
        row_has_m2 = False
        for c in range(10, max_c):
            val = ws_f.cell(r, c).value
            if not isinstance(val, str) or not val.startswith("="):
                continue
            if m3_pat.search(val):
                row_has_m3 = True
                break
            if m2_pat.search(val):
                row_has_m2 = True
        if row_has_m3:
            m3_rows += 1
        elif row_has_m2:
            m2_rows += 1
    if m3_rows > m2_rows:
        return "m3"
    if m2_rows > m3_rows:
        return "m2"
    return None


def _make_material(
    mid: str,
    category: str,
    name: str,
    unit: str,
    price_in_base: float,
    base_currency: str,
    rmb_to_vnd: float,
    yield_rate: float = 1.0,
    note: str = "",
) -> dict[str, Any]:
    if base_currency == "RMB":
        p_rmb = float(price_in_base)
        p_vnd = p_rmb * rmb_to_vnd
    else:
        p_vnd = float(price_in_base)
        p_rmb = p_vnd / rmb_to_vnd
    sheet_vnd = round(p_vnd * 1.22 * 2.44, 2) if (category == "board" and unit == "m2") else None
    return {
        "id": mid,
        "category": category,
        "name": name,
        "unit": unit,
        "price_vnd": round(p_vnd, 4),
        "price_rmb": round(p_rmb, 5),
        "sheet_price_vnd": sheet_vnd,
        "yield_rate": round(float(yield_rate), 4),
        "note": note,
    }


def _resolve_mat_cell(mat_f: Any, mat_v: Any, ref_str: str) -> tuple[float | None, str | None]:
    """Resolve `报价材料!C$11` or `$C$22` -> (numeric value, raw formula)."""
    s = str(ref_str or "")
    m = re.search(r"![$]?(?:[A-Z]+)[$]?(\d+)", s)
    if m:
        m = re.search(r"!([$]?[A-Z]+)[$]?(\d+)", s)
    else:
        m = re.search(r"([$]?[A-Z]+)[$]?(\d+)", s)
    if not m:
        return None, None
    c_idx = _col_letter_to_idx(m.group(1).replace("$", ""))
    r_idx = int(m.group(2))
    if r_idx < 1 or r_idx > mat_v.max_row or c_idx < 1 or c_idx > mat_v.max_column:
        return None, None
    val = _to_float(mat_v.cell(r_idx, c_idx).value)
    fml = mat_f.cell(r_idx, c_idx).value
    return val, str(fml) if fml is not None else None


def _collect_sheet_skus_dims(ws: Any) -> dict[str, tuple[float, float, float]]:
    """Read (w_in, h_in, d_in) per SKU from an internal sheet like Sheet2 / 柜体报价 / 柜体."""
    dims: dict[str, tuple[float, float, float]] = {}
    if ws is None:
        return dims
    for r in range(3, min(ws.max_row + 1, 2000)):
        a = str(ws.cell(r, 1).value or "").strip()
        if not a or a.endswith("汇总"):
            continue
        # Subsheets like 柜体 / 门抽 / 纸箱 have numeric W/H/D in cols (3,4,5) or (2,3,4)
        for c_start in (3, 2, 7):
            if c_start + 2 <= ws.max_column:
                w = sku_parser.parse_fraction(str(ws.cell(r, c_start).value or "").replace('"', ""))
                h = sku_parser.parse_fraction(str(ws.cell(r, c_start + 1).value or "").replace('"', ""))
                d = sku_parser.parse_fraction(str(ws.cell(r, c_start + 2).value or "").replace('"', ""))
                if w and h and d and 0.1 <= w <= 150 and 0.1 <= h <= 150 and 0.1 <= d <= 100:
                    dims.setdefault(a, (w, h, d))
                    break
    return dims


def _extract_fx_and_currency(
    sum_f: Any,
    sum_v: Any,
    mat_f: Any,
) -> tuple[str, str, float, float]:
    """Detect factory_mode, base_currency, fx_to_usd, and rmb_to_vnd."""
    rmb_to_vnd = 3850.0
    for row in mat_f.iter_rows(max_row=min(mat_f.max_row, 40), max_col=min(mat_f.max_column, 12)):
        for cell in row:
            v = str(cell.value or "")
            if v.startswith("="):
                m_div = re.search(r"/\s*(3[0-9]{3}(?:\.\d+)?|4[0-9]{3}(?:\.\d+)?)", v)
                if m_div:
                    cand = float(m_div.group(1))
                    if 3000.0 <= cand <= 4500.0:
                        rmb_to_vnd = cand
                        break

    # Find USD output column in 汇总
    usd_col = None
    for c in range(1, sum_v.max_column + 1):
        h = str(sum_v.cell(1, c).value or "").strip()
        if any(tok in h for tok in ("美元", "美金", "USD", "$")):
            usd_col = c
            break
    if usd_col is None:
        usd_col = max(sum_v.max_column - 1, 1)

    fx_cands: list[float] = []
    for r in range(3, min(sum_f.max_row + 1, 60)):
        f = str(sum_f.cell(r, usd_col).value or "")
        if not f.startswith("="):
            continue
        m = re.search(r"/\s*(\d+(?:\.\d+)?)\s*(?:,|\)|$)", f)
        if m:
            fx = float(m.group(1))
            if 1.5 <= fx <= 50000:
                fx_cands.append(fx)
    if not fx_cands:
        # Check neighboring column in case 体积 was before USD or vice versa
        for c in range(sum_f.max_column, 1, -1):
            for r in range(3, min(sum_f.max_row + 1, 20)):
                f = str(sum_f.cell(r, c).value or "")
                m = re.search(r"/\s*(\d+(?:\.\d+)?)\s*(?:,|\)|$)", f)
                if m:
                    fx = float(m.group(1))
                    if 1.5 <= fx <= 50000:
                        fx_cands.append(fx)
            if fx_cands:
                break

    fx_val = Counter(fx_cands).most_common(1)[0][0] if fx_cands else 26100.0
    if fx_val >= 1000.0:
        return "VN_VND_USD", "VND", fx_val, rmb_to_vnd
    return "CN_RMB_USD", "RMB", fx_val, rmb_to_vnd


def _parse_summary_sheet(
    sum_f: Any,
    sum_v: Any,
    is_framed: bool,
) -> dict[str, Any]:
    """Extract labor rates, fixed HW bag, markup_scope, and drawer profit split from 汇总."""
    by_letter, by_idx = _col_headers(sum_v)
    r2_rates: dict[str, float] = {}
    for c in range(1, sum_v.max_column + 1):
        v = _to_float(sum_v.cell(2, c).value)
        if v is not None:
            r2_rates[openpyxl.utils.get_column_letter(c)] = v

    # Map semantic roles for columns (match *_labor / *_bag BEFORE cost column names!)
    role_of_col: dict[str, str] = {}
    for ltr, h in by_letter.items():
        if "柜体人工" in h:
            role_of_col[ltr] = "carcass_labor"
        elif "门抽人工" in h:
            role_of_col[ltr] = "door_labor"
        elif "五金人工" in h:
            role_of_col[ltr] = "hw_labor"
        elif "纸箱人工" in h:
            role_of_col[ltr] = "pkg_labor"
        elif "人工" in h:
            role_of_col[ltr] = "carcass_labor"
        elif "五金包" in h:
            role_of_col[ltr] = "hw_bag"
        elif any(k in h for k in ("前框", "门框")):
            role_of_col[ltr] = "frame"
        elif "门抽" in h:
            role_of_col[ltr] = "door"
        elif "柜体" in h:
            role_of_col[ltr] = "carcass"
        elif "抽盒" in h:
            role_of_col[ltr] = "drawer"
        elif "滑轨五金" in h or "其他五金" in h or "五金" == h:
            role_of_col[ltr] = "hw"
        elif "纸箱" in h:
            role_of_col[ltr] = "pkg"
        elif "汇总" in h or "小计" in h:
            role_of_col[ltr] = "subtotal"

    def _resolve_token(tok: str) -> float | None:
        tok = tok.strip()
        m_cell = re.fullmatch(r"\$?([A-Z]+)\$?2", tok)
        if m_cell:
            return r2_rates.get(m_cell.group(1))
        return _to_float(tok)

    # Extract fixed HW bag median value
    hw_bag_vals: list[float] = []
    hw_bag_col = next((_col_letter_to_idx(l) for l, r in role_of_col.items() if r == "hw_bag"), None)
    if hw_bag_col:
        for r in range(3, min(sum_v.max_row + 1, 40)):
            bv = _to_float(sum_v.cell(r, hw_bag_col).value)
            if bv is not None and bv > 0:
                hw_bag_vals.append(bv)
    fixed_hw_bag = round(statistics.median(hw_bag_vals), 2) if hw_bag_vals else 0.0

    # Find a representative standard base row formula for labor & subtotal inspection
    carcass_labor = None
    frame_labor = None
    door_labor = None
    hw_labor = None
    pkg_labor = None
    cols_in_labor: set[str] = set()

    for c_ltr, role in role_of_col.items():
        if not role.endswith("_labor"):
            continue
        c_idx = _col_letter_to_idx(c_ltr)
        fml = ""
        for r in range(3, min(sum_f.max_row + 1, 15)):
            cand = str(sum_f.cell(r, c_idx).value or "")
            if cand.startswith("="):
                fml = cand[1:].strip()
                break
        if not fml:
            continue
        # Split additive terms like `(D3+E3)*J$2 + C3*0.35` or `D3*K$2`
        # Respect parentheses by matching `(expr)*factor` or `col*factor`
        terms = re.findall(r"(\([^)]+\)|\$?[A-Z]+\$?\d+)\s*\*\s*(\$?[A-Z]+\$?2|\d+(?:\.\d+)?)", fml)
        if not terms and c_ltr in r2_rates:
            terms = [(c_ltr, f"{c_ltr}$2")]
        for expr, rate_tok in terms:
            rate_val = _resolve_token(rate_tok)
            if rate_val is None:
                continue
            ref_letters = re.findall(r"\$?([A-Z]+)\$?\d+", expr)
            ref_roles = {role_of_col.get(rl, "") for rl in ref_letters}
            cols_in_labor.update(ref_roles)
            if "frame" in ref_roles:
                frame_labor = rate_val
            if "door" in ref_roles:
                door_labor = rate_val
            if "carcass" in ref_roles or "drawer" in ref_roles:
                carcass_labor = rate_val
            if "hw" in ref_roles or "hw_bag" in ref_roles or role == "hw_labor":
                hw_labor = rate_val
            if "pkg" in ref_roles and "hw" not in ref_roles and "carcass" not in ref_roles:
                pkg_labor = rate_val

    if is_framed and "frame" not in cols_in_labor and carcass_labor is not None:
        frame_labor = 0.0
    if frame_labor is None:
        frame_labor = carcass_labor or 0.0
    if door_labor is None:
        door_labor = carcass_labor or 0.23
    if carcass_labor is None:
        carcass_labor = 0.23
    if hw_labor is None:
        hw_labor = 0.0
    if pkg_labor is None:
        # Check if pkg column was included inside hw_labor (like SS: `=(G3+H3+I3)*K$2`)
        if "pkg" in cols_in_labor and hw_labor > 0:
            pkg_labor = hw_labor
        else:
            pkg_labor = 0.0

    # Inspect markup_scope via subtotal formula
    sub_col = next((_col_letter_to_idx(l) for l, r in role_of_col.items() if r == "subtotal"), None)
    markup_scope = "wood_only"
    if sub_col:
        for r in range(3, min(sum_f.max_row + 1, 10)):
            sf = str(sum_f.cell(r, sub_col).value or "")
            if sf.startswith("="):
                refs = set(re.findall(r"([A-Z]+)\d+", sf))
                ref_roles = {role_of_col.get(rl, "") for rl in refs}
                if "hw" in ref_roles or "pkg" in ref_roles or "carcass_labor" in ref_roles:
                    markup_scope = "full_cost"
                else:
                    markup_scope = "wood_only"
                break

    # Extract per-SKU profit rates across all rows
    profit_cols = [c for c in range(1, sum_v.max_column + 1) if "利润" in str(sum_v.cell(1, c).value or "")]
    wall_rates: list[float] = []
    drawer_base_rates: list[float] = []
    nofd_base_rates: list[float] = []  # SB / B09 / BFH

    for r in range(3, sum_f.max_row + 1):
        sku = str(sum_v.cell(r, 1).value or "").strip().upper()
        if not sku:
            continue
        parsed_r = None
        for pc in profit_cols:
            pf = str(sum_f.cell(r, pc).value or "")
            if not pf.startswith("="):
                continue
            m_rate = re.search(r"\*\(\s*1\s*\+\s*([^)]+)\)", pf)
            if m_rate:
                parsed_r = _resolve_token(m_rate.group(1))
                if parsed_r is not None:
                    break
        if parsed_r is None:
            continue
        if sku.startswith("W") and not sku.startswith(("WF", "WDC")):
            wall_rates.append(round(parsed_r, 4))
        elif re.match(r"^(?:B(?:1[2-9]|[2-4]\d)|3?DB|2?DB|4DB|V?DB|V3DB|V4DB)", sku) and not sku.startswith(("BFH", "B09")):
            drawer_base_rates.append(round(parsed_r, 4))
        elif re.match(r"^(?:SB|BFH|SBFH|FS\d|VSB)", sku):
            nofd_base_rates.append(round(parsed_r, 4))

    def _mode(lst: list[float], fb: float) -> float:
        return Counter(lst).most_common(1)[0][0] if lst else fb

    wall_profit = _mode(wall_rates, 0.18)
    base_profit = _mode(drawer_base_rates, wall_profit)
    nofd_profit = _mode(nofd_base_rates, base_profit)
    profit_split_by_drawer = (base_profit != wall_profit) and (abs(nofd_profit - wall_profit) < 1e-4)

    return {
        "fixed_hw_bag_cost": fixed_hw_bag,
        "carcass_labor_rate": round(carcass_labor, 4),
        "frame_labor_rate": round(frame_labor, 4),
        "door_labor_rate": round(door_labor, 4),
        "hw_labor_rate": round(hw_labor, 4),
        "carcass_pkg_labor_rate": round(pkg_labor, 4),
        "pkg_labor_rate": round(pkg_labor, 4),
        "markup_scope": markup_scope,
        "base_profit_rate": base_profit,
        "wall_profit_rate": wall_profit,
        "tall_profit_rate": wall_profit,
        "accessory_profit_rate": wall_profit,
        "profit_split_by_drawer": profit_split_by_drawer,
        "unified_cat_profit": True,
    }


def _collect_reference_prices(sum_f: Any, sum_v: Any) -> dict[str, tuple[float, float | None]]:
    """Collect {SKU: (ref_usd, ref_cbm)} from 汇总."""
    usd_col = None
    vol_col = None
    for c in range(1, sum_v.max_column + 1):
        h = str(sum_v.cell(1, c).value or "")
        if any(k in h for k in ("美元", "美金", "USD", "$")) and usd_col is None:
            usd_col = c
        elif ("体积" in h or "CBM" in h.upper()) and vol_col is None:
            vol_col = c
    if usd_col is None:
        usd_col = max(sum_v.max_column - (1 if vol_col else 0), 1)
    refs: dict[str, tuple[float, float | None]] = {}
    for r in range(3, sum_v.max_row + 1):
        sku = str(sum_v.cell(r, 1).value or "").strip()
        if not sku or sku.endswith("汇总"):
            continue
        uv = _to_float(sum_v.cell(r, usd_col).value)
        if uv is None or uv <= 0:
            continue
        vv = _to_float(sum_v.cell(r, vol_col).value) if vol_col else None
        refs[sku] = (round(uv, 2), round(vv, 3) if vv is not None else None)
    return refs


def extract_template_from_excel(
    raw_bytes: bytes,
    filename: str,
    template_name: str | None = None,
) -> dict[str, Any]:
    """Parse an internal Excel costing workbook with live formulas into a reusable template + validation report."""
    bio = BytesIO(raw_bytes)
    wb_f = openpyxl.load_workbook(bio, data_only=False)
    bio.seek(0)
    wb_v = openpyxl.load_workbook(bio, data_only=True)

    mat_f = _find_sheet(wb_f, ["报价材料"], contains=["报价材料"])
    mat_v = wb_v[mat_f.title] if mat_f else None
    sum_f = _find_sheet(wb_f, ["汇总", "柜体汇总"], suffix=["汇总"], exclude_contains=["白色", "白橡", "红橡", "桦木", "胡桃", "辅料"])
    sum_v = wb_v[sum_f.title] if sum_f else None

    frame_f = _find_sheet(wb_f, ["前框"], suffix=["前框"])
    frame_v = wb_v[frame_f.title] if frame_f else None
    door_f = _find_sheet(wb_f, ["门抽"], suffix=["门抽"])
    door_v = wb_v[door_f.title] if door_f else None
    carc_f = _find_sheet(wb_f, ["柜体"], contains=["柜体"])
    carc_v = wb_v[carc_f.title] if carc_f else None
    drawer_f = _find_sheet(wb_f, ["抽盒"])
    drawer_v = wb_v[drawer_f.title] if drawer_f else None
    hw_f = _find_sheet(wb_f, ["五金"])
    hw_v = wb_v[hw_f.title] if hw_f else None
    pkg_f = _find_sheet(wb_f, ["纸箱", "柜体纸箱"])
    pkg_v = wb_v[pkg_f.title] if pkg_f else None
    acc_f = _find_sheet(wb_f, ["辅料"]) or (wb_f["Sheet1"] if "Sheet1" in wb_f.sheetnames and _count_live_formulas(wb_f["Sheet1"]) > 20 else None)
    acc_v = wb_v[acc_f.title] if acc_f else None

    formula_total = sum(_count_live_formulas(s) for s in (sum_f, carc_f, door_f, pkg_f))
    if mat_f is None or sum_f is None or formula_total < 10:
        raise ValueError(
            "未检测到完整核价公式页签（需包含含公式的《报价材料》《汇总》《柜体》等工作表），无法自动提取模板。"
            "纯对外报价单请改用「导入型号/数量」。"
        )

    is_framed = frame_f is not None
    has_door = door_f is not None
    has_carcass = carc_f is not None
    has_drawer = drawer_f is not None
    has_hardware = hw_f is not None
    has_packaging = pkg_f is not None
    clean_stem = Path(filename or "导入模板").stem
    tpl_name = (template_name or "").strip() or f"{clean_stem} 模板"

    factory_mode, base_currency, fx_to_usd, rmb_to_vnd = _extract_fx_and_currency(sum_f, sum_v, mat_f)
    summary_rules = _parse_summary_sheet(sum_f, sum_v, is_framed)

    # Read yields from each worksheet
    frame_yield = _parse_yield_from_sheet(frame_v, 0.85)
    door_yield = _parse_yield_from_sheet(door_v, 0.85)
    carc_yield = _parse_yield_from_sheet(carc_v, 0.85)
    drawer_yield = _parse_yield_from_sheet(drawer_v, 0.85)
    acc_yield = _parse_yield_from_sheet(acc_v, carc_yield)

    # Scan 报价材料 left & right blocks
    raw_mats: list[dict[str, Any]] = []
    last_role = ""
    for r in range(2, mat_v.max_row + 1):
        role = str(mat_v.cell(r, 1).value or "").strip()
        name = str(mat_v.cell(r, 2).value or "").strip()
        price = _to_float(mat_v.cell(r, 3).value)
        unit_cn = str(mat_v.cell(r, 4).value or "").strip()
        fml = str(mat_f.cell(r, 3).value or "")
        if role:
            last_role = role
        elif not name and price is None:
            last_role = ""
            continue
        eff_role = role or last_role
        r_price_col6 = _to_float(mat_v.cell(r, 6).value) if mat_v.max_column >= 6 else None
        note_e = str(mat_v.cell(r, 5).value or "").strip() if mat_v.max_column >= 5 else ""
        yield_hint: float | None = None
        if r_price_col6 is None and note_e:
            m_yh = re.search(r"(\d+(?:\.\d+)?)\s*%", note_e)
            if m_yh:
                yv = float(m_yh.group(1)) / 100.0
                if 0.10 <= yv <= 1.0:
                    yield_hint = round(yv, 4)
        if price is not None and (eff_role or name):
            unit, unit_exp = _detect_mat_unit(unit_cn, eff_role, name or eff_role, price, fml, base_currency)
            raw_mats.append({
                "row": r, "col": 3, "role": eff_role, "name": name or eff_role,
                "price": price, "unit": unit, "unit_explicit": unit_exp, "fml": fml,
                "yield_hint": yield_hint,
            })

        # Right-side block (Cols E, F & optional unit col G)
        if mat_v.max_column >= 6:
            r_name = str(mat_v.cell(r, 5).value or "").strip()
            r_price = r_price_col6
            r_unit_cn = str(mat_v.cell(r, 7).value or "").strip() if mat_v.max_column >= 7 else ""
            r_fml = str(mat_f.cell(r, 6).value or "")
            if r_name and r_price is not None:
                r_unit, r_unit_exp = _detect_mat_unit(r_unit_cn, r_name, r_name, r_price, r_fml, base_currency)
                raw_mats.append({
                    "row": r, "col": 6, "role": r_name, "name": r_name,
                    "price": r_price, "unit": r_unit, "unit_explicit": r_unit_exp, "fml": r_fml,
                    "yield_hint": None,
                })

    def _find_mat_entry(*keywords: str, board_only: bool = False, exclude: tuple[str, ...] = ()) -> dict[str, Any] | None:
        for kw in keywords:
            for m in raw_mats:
                rn = m["role"] + m["name"]
                if board_only:
                    if m["unit"] not in ("m2", "m3"):
                        continue
                    is_paint = ("免漆" not in rn) and ("油漆" in rn or m["role"].endswith("漆") or m["name"].endswith("漆"))
                    if is_paint or any(bad in rn for bad in ("纸箱", "包材", "珍珠棉", "护角", "封边")):
                        continue
                if exclude and any(ex in rn for ex in exclude):
                    continue
                if kw in m["role"] or kw in m["name"]:
                    return m
        return None

    # Inspect 柜体 & 门抽 & 抽盒 & 五金 & 纸箱 for direct formula signals
    carc_hdr_by_l, _ = _col_headers(carc_v) if carc_v else ({}, {})
    carc_k_hdr = carc_hdr_by_l.get("K", "") + carc_hdr_by_l.get("O", "")
    carc_is_edge = ("封边" in carc_k_hdr) and ("油漆" not in carc_k_hdr)
    carc_edge_mode = "front_only"
    carc_edge_allow = 120.0
    carc_paint_sides = 2
    side_t_mm, back_t_mm, shelf_t_mm, toekick_t_mm, toekick_h_mm = (12.0 if is_framed else 18.0), 5.0, 18.0, (12.0 if is_framed else 18.0), 114.0
    has_stretcher = False
    back_h_str_no_deduct = False
    deduct_back_t_on_tb_shelf = False
    tall_has_mid_partition = False
    v_str_base24_seen = False
    v_str_other24_seen = False
    wall_stretcher_qtys: list[int] = []
    base_stretcher_qtys: list[int] = []
    wall_36_shelf_qtys: list[int] = []
    shelf_setback_mm = 25.0 if is_framed else 95.0

    round_inch_to_mm = False
    q_model_f = _find_sheet(wb_f, ["报价型号", "报价表"], contains=["报价型号"])
    for chk_ws in (q_model_f, carc_f, frame_f):
        if not chk_ws:
            continue
        for rr in range(2, min(chk_ws.max_row + 1, 25)):
            for cc in range(3, min(chk_ws.max_column + 1, 9)):
                cf = str(chk_ws.cell(rr, cc).value or "").upper()
                if "ROUND(" in cf and "25.4" in cf:
                    round_inch_to_mm = True
                    break
            if round_inch_to_mm:
                break
        if round_inch_to_mm:
            break

    if carc_f and carc_v:
        for r in range(3, min(carc_f.max_row + 1, 250)):
            sku_c = str(carc_v.cell(r, 1).value or "").strip().upper()
            part_c = str(carc_v.cell(r, 2).value or "").strip()
            if not part_c or sku_c.endswith("汇总"):
                continue
            c_win = _to_float(carc_v.cell(r, 3).value)
            t_val = _to_float(carc_v.cell(r, 9).value)
            w_val = _to_float(carc_v.cell(r, 8).value)
            q_val = _to_float(carc_v.cell(r, 10).value)
            h_fml = re.sub(r"\s+", "", str(carc_f.cell(r, 8).value or "")).upper()
            k_fml = str(carc_f.cell(r, 11).value or "")
            o_fml = str(carc_f.cell(r, 15).value or "")

            if part_c in ("顶底板", "底板"):
                if is_framed and re.search(r"-19-.*(?:-5|-I\d+)\+10", h_fml):
                    deduct_back_t_on_tb_shelf = True
                if part_c == "顶底板" and re.match(r"^(?:P\d|TU|TP|PC)", sku_c) and q_val is not None and q_val >= 3:
                    tall_has_mid_partition = True
            if "侧板" in part_c and t_val:
                side_t_mm = t_val
                if carc_is_edge:
                    m_all4 = re.search(r"\+\s*(\d+)?\s*\)\s*\*\s*2", k_fml)
                    if ("+" in k_fml and "*2" in k_fml):
                        carc_edge_mode = "all_four"
                        m_al = re.search(r"\+\s*(\d+)\s*\)\s*\*\s*2", k_fml)
                        if m_al:
                            carc_edge_allow = float(m_al.group(1))
                else:
                    pf_expr = o_fml if "((K" in o_fml else k_fml
                    if pf_expr.startswith("=") and "*2*" not in pf_expr:
                        carc_paint_sides = 1
            elif part_c == "背板" or (part_c.startswith("背板") and "拉条" not in part_c):
                if t_val:
                    back_t_mm = t_val
            elif "层板" in part_c and "拉条" not in part_c:
                if t_val:
                    shelf_t_mm = t_val
                if re.match(r"^W\d{2}36$", sku_c) and q_val is not None:
                    wall_36_shelf_qtys.append(int(round(q_val)))
                if sku_c.startswith("W") and w_val and not is_framed:
                    # 12" deep = 304.8mm
                    d_v = _to_float(carc_v.cell(r, 5).value) or 12.0
                    setb = round(d_v * INCH_TO_MM - w_val, 1)
                    if 10.0 <= setb <= 120.0:
                        shelf_setback_mm = setb
            elif "踢脚板" in part_c:
                if t_val:
                    toekick_t_mm = t_val
                if w_val and 80.0 <= w_val <= 180.0:
                    toekick_h_mm = w_val
            elif "拉条" in part_c:
                has_stretcher = True
                if "背竖" in part_c and q_val is not None:
                    if re.match(r"^(?:B|BFH)\d+", sku_c) and (c_win or 0) >= 24:
                        if round(q_val) == 3:
                            v_str_base24_seen = True
                    elif (sku_c.startswith(("W", "SB")) or re.match(r"^P\d", sku_c)) and (c_win or 0) >= 24:
                        if round(q_val) == 2:
                            v_str_other24_seen = True
                if "横" in part_c or "拉条" == part_c:
                    g_fml = str(carc_f.cell(r, 7).value or "")
                    if "-10" not in g_fml:
                        back_h_str_no_deduct = True
                if part_c == "拉条" and q_val is not None and q_val > 0:
                    if re.match(r"^W\d{2}(?:24|27|30|36|42)$", sku_c):
                        wall_stretcher_qtys.append(int(round(q_val)))
                    elif re.match(r"^B\d{2}$", sku_c):
                        base_stretcher_qtys.append(int(round(q_val)))

    # Door / Drawer Front inspection (`门抽`)
    door_is_five_piece = False
    door_border_ws: list[float] = []
    door_border_ts: list[float] = []
    door_rail_ws: list[float] = []
    dr_t1_rail_ws: list[float] = []
    door_panel_t_mm, dr_panel_t_mm = 7.8, 12.0
    door_tenon_vals: list[float] = []
    door_groove_vals: list[float] = []
    door_exp_gap_vals: list[float] = []
    door_gap_h_vals: list[float] = []
    door_gap_v_vals: list[float] = []
    door_border_uses_frame_yield = False
    door_edge_allow = 0.0
    door_uses_edge = False
    door_outer_margin_mm: float | None = None
    drawer_t1_h_vals: list[float] = []
    split_base_widths: list[int] = []
    unsplit_wide_base_widths: list[int] = []
    door_paint_ref_price: float | None = None

    if door_f and door_v:
        dhdr, _ = _col_headers(door_v)
        dk_hdr = dhdr.get("K", "") + dhdr.get("O", "")
        door_uses_edge = ("封边" in dk_hdr) and ("油漆" not in dk_hdr)
        n_price_col = 18 if ("油漆" in dhdr.get("R", "") or ("R" in dhdr and "价格" in dhdr.get("R", "") and "材料" not in dhdr.get("R", ""))) else 14
        for r in range(3, min(door_f.max_row + 1, 450)):
            sku_d = str(door_v.cell(r, 1).value or "").strip().upper()
            part_d = str(door_v.cell(r, 2).value or "").strip()
            if not part_d or sku_d.endswith("汇总"):
                continue
            w_val = _to_float(door_v.cell(r, 8).value)
            g_val = _to_float(door_v.cell(r, 7).value)
            t_val = _to_float(door_v.cell(r, 9).value)
            q_val = _to_float(door_v.cell(r, 10).value)
            gf_clean = re.sub(r"\s+", "", str(door_f.cell(r, 7).value or "")).upper()
            hf_clean = re.sub(r"\s+", "", str(door_f.cell(r, 8).value or "")).upper()
            if any(k in part_d for k in ("芯板", "横", "边", "柱")):
                door_is_five_piece = True
            if part_d in ("门边", "门柱", "门框", "门板柱", "上门板柱", "下门板柱"):
                if w_val:
                    door_border_ws.append(w_val)
                if t_val and 10.0 <= t_val <= 35.0:
                    door_border_ts.append(t_val)
                m_fml = str(door_f.cell(r, 13).value or "") + str(door_f.cell(r, 17).value or "")
                if "前框!" in m_fml:
                    door_border_uses_frame_yield = True
                if door_outer_margin_mm is None:
                    m_mg = re.search(r"D\d+(?:\*25\.4)?-(?:\d+(?:\.\d+)?-)?(\d+(?:\.\d+)?)\*2", gf_clean)
                    if m_mg:
                        mv = float(m_mg.group(1))
                        if 0.5 <= mv <= 10.0:
                            door_outer_margin_mm = mv
                if sku_d.startswith("B") and part_d in ("门柱", "门板柱"):
                    m_gh = re.search(r"D\d+(?:\*25\.4)?-\d+(?:\.\d+)?\*2-(\d+(?:\.\d+)?)(?:-114)?-G\d+$", gf_clean)
                    if m_gh:
                        gv_h = float(m_gh.group(1))
                        if 1.0 <= gv_h <= 15.0:
                            door_gap_h_vals.append(gv_h)
            elif part_d in ("门横", "门上下横", "门板上下横", "上门板上下横", "下门板上下横"):
                if w_val:
                    door_rail_ws.append(w_val)
                m_ten = re.search(r"\+(\d+(?:\.\d+)?)\*2$", gf_clean)
                if m_ten:
                    tv = float(m_ten.group(1))
                    if 3.0 <= tv <= 25.0:
                        door_tenon_vals.append(tv)
                m_gv = re.search(r"\(C\d+(?:\*25\.4)?-\d+(?:\.\d+)?\*2-(\d+(?:\.\d+)?)\)/2", gf_clean)
                if m_gv:
                    vv = float(m_gv.group(1))
                    if 1.0 <= vv <= 10.0:
                        door_gap_v_vals.append(vv)
                if door_outer_margin_mm is None:
                    m_mg = re.search(r"C\d+(?:\*25\.4)?-(\d+(?:\.\d+)?)\*2", gf_clean)
                    if m_mg:
                        mv = float(m_mg.group(1))
                        if 0.5 <= mv <= 10.0:
                            door_outer_margin_mm = mv
            elif part_d in ("门芯板", "上门芯板", "下门芯板"):
                if part_d == "门芯板" and t_val:
                    door_panel_t_mm = t_val
                m_grv = re.search(r"\+(\d+(?:\.\d+)?)\*2$", gf_clean)
                if m_grv:
                    gv = float(m_grv.group(1))
                    if 3.0 <= gv <= 25.0:
                        door_groove_vals.append(gv)
                m_exp = re.search(r"^=G\d+-(\d+(?:\.\d+)?)$", hf_clean)
                if m_exp:
                    ev = float(m_exp.group(1))
                    if 0.0 <= ev <= 10.0:
                        door_exp_gap_vals.append(ev)
            elif part_d in ("上抽横", "上抽上下横", "上抽面上下横") and w_val:
                dr_t1_rail_ws.append(w_val)
            elif part_d in ("上抽柱", "上抽边", "上抽面柱"):
                if g_val and 110.0 <= g_val <= 220.0:
                    drawer_t1_h_vals.append(g_val)
            elif part_d in ("抽芯板", "上抽芯板", "下抽芯板") and t_val:
                dr_panel_t_mm = t_val

            if door_outer_margin_mm is None and part_d == "门板":
                m_mg = re.search(r"-(\d+(?:\.\d+)?)\*2", gf_clean)
                if m_mg:
                    mv = float(m_mg.group(1))
                    if 0.5 <= mv <= 10.0:
                        door_outer_margin_mm = mv
                m_gv = re.search(r"\(C\d+\*25\.4-\d+(?:\.\d+)?\*2-(\d+(?:\.\d+)?)\)/2", gf_clean)
                if m_gv:
                    vv = float(m_gv.group(1))
                    if 1.0 <= vv <= 10.0:
                        door_gap_v_vals.append(vv)
            if door_uses_edge:
                kf = str(door_f.cell(r, 11).value or "")
                m_ea = re.search(r"\+\s*(\d+)\s*\)\s*\*\s*2", kf)
                if m_ea:
                    door_edge_allow = float(m_ea.group(1))
            if door_paint_ref_price is None and not door_uses_edge:
                nf = str(door_f.cell(r, n_price_col).value or "")
                rv, _ = _resolve_mat_cell(mat_f, mat_v, nf)
                if rv is not None:
                    door_paint_ref_price = rv
            m_b = re.fullmatch(r"B(\d{2})", sku_d)
            if m_b:
                bw_in = int(m_b.group(1))
                if part_d in ("上抽芯板", "上抽面") and q_val is not None:
                    if q_val >= 2:
                        split_base_widths.append(bw_in)
                    elif q_val == 1 and bw_in >= 30:
                        unsplit_wide_base_widths.append(bw_in)
                if part_d == "上抽面" and w_val and 110.0 <= w_val <= 220.0:
                    drawer_t1_h_vals.append(w_val)

    door_border_w_mm = Counter(door_border_ws).most_common(1)[0][0] if door_border_ws else 70.0
    door_rail_w_mm = Counter(door_rail_ws).most_common(1)[0][0] if door_rail_ws else door_border_w_mm
    dr_t1_rail_w_mm = Counter(dr_t1_rail_ws).most_common(1)[0][0] if dr_t1_rail_ws else 50.0
    door_border_t_mm = Counter(door_border_ts).most_common(1)[0][0] if door_border_ts else None
    door_tenon_mm = Counter(door_tenon_vals).most_common(1)[0][0] if door_tenon_vals else None
    door_groove_mm = Counter(door_groove_vals).most_common(1)[0][0] if door_groove_vals else None
    door_exp_gap_mm = Counter(door_exp_gap_vals).most_common(1)[0][0] if door_exp_gap_vals else None
    door_gap_h_mm = Counter(door_gap_h_vals).most_common(1)[0][0] if door_gap_h_vals else None
    door_gap_v_mm = Counter(door_gap_v_vals).most_common(1)[0][0] if door_gap_v_vals else None

    # Decide structural preset base cleanly from detected physical rules (zero client names!)
    is_ss_style = bool(
        is_framed
        and carc_paint_sides == 1
        and back_t_mm >= 10.0
        and (door_paint_ref_price == 0.0 or (_find_mat_entry("三件套油漆", "覆盖漆") or {}).get("price") == 0.0)
    )
    base_preset_key = "framed_ss_unfinished_vn" if is_ss_style else ("framed_white_shaker_vn" if is_framed else "frameless_project_vn")
    tpl = presets.build_new_project_template(base_preset_key, tpl_name, "TPL")
    cfg = tpl["config"]
    mats = tpl["materials"]
    cfg["quote_mode"] = "project_whole"
    cfg["factory_mode"] = factory_mode
    cfg["exchange_rates"]["rmb_to_vnd"] = round(rmb_to_vnd, 2)
    if factory_mode == "VN_VND_USD":
        cfg["exchange_rates"]["usd_to_vnd"] = round(fx_to_usd, 2)
    else:
        cfg["exchange_rates"]["usd_to_rmb"] = round(fx_to_usd, 4)

    # Bind extracted materials to `tpl_*` IDs (and also align built-in IDs if ss_style)
    prof = cfg["finish_profiles"][0]
    carc_cfg = cfg["carcass"]
    hw_cfg = cfg["hardware"]
    pkg_cfg = cfg["packaging"]
    t1 = cfg["tier1"]
    fin_cfg = cfg["finance"]

    def _put_tpl_mat(
        tid: str,
        category: str,
        entry: dict[str, Any] | None,
        *,
        fallback_id: str,
        yld: float = 1.0,
        unit_ov: str | None = None,
        formula_unit: str | None = None,
    ) -> str:
        if entry is None:
            return fallback_id
        u = unit_ov or entry["unit"]
        if unit_ov is None and formula_unit in ("m2", "m3"):
            fml_s = str(entry.get("fml") or "")
            is_sheet_div = ("2.44" in fml_s and "1.22" in fml_s)
            m3_thr = 2000.0 if base_currency == "RMB" else 2000000.0
            if formula_unit == "m3" and (not is_sheet_div) and float(entry.get("price") or 0) >= m3_thr:
                u = "m3"
            elif formula_unit == "m2" and (not entry.get("unit_explicit", False) or is_sheet_div or float(entry.get("price") or 0) < m3_thr):
                u = "m2"
        eff_cat = ("wood" if u == "m3" else "board") if category in ("board", "wood") else category
        mats[tid] = _make_material(tid, eff_cat, f"[模板] {entry['name']}", u, entry["price"], base_currency, rmb_to_vnd, yield_rate=yld, note=f"从 {Path(filename).name} 提取")
        return tid

    fu_frame = _detect_sheet_formula_unit(frame_f, frame_v)
    fu_door_b = _detect_sheet_formula_unit(door_f, door_v, ("门边", "门柱", "门框", "门板柱", "门横", "门上下横", "门板上下横", "门板"))
    fu_door_p = _detect_sheet_formula_unit(door_f, door_v, ("门芯",))
    fu_dr_p = _detect_sheet_formula_unit(door_f, door_v, ("抽芯",)) or fu_door_p
    fu_carc_side = _detect_sheet_formula_unit(carc_f, carc_v, ("侧板", "底板", "踢脚"))
    fu_carc_back = _detect_sheet_formula_unit(carc_f, carc_v, ("背板",))
    fu_carc_shelf = _detect_sheet_formula_unit(carc_f, carc_v, ("层板",)) or fu_carc_side
    fu_dr_side = _detect_sheet_formula_unit(drawer_f, drawer_v, ("侧", "堵", "前后"))
    fu_dr_bot = _detect_sheet_formula_unit(drawer_f, drawer_v, ("底板",))

    carc_mat_e = _find_mat_entry("侧板", "柜体", board_only=True) if has_carcass else None
    back_mat_e = _find_mat_entry("背板", board_only=True) if has_carcass else None
    shelf_mat_e = (_find_mat_entry("层板", board_only=True) or carc_mat_e) if has_carcass else None
    dr_side_e = _find_mat_entry("抽盒", board_only=True) if has_drawer else None
    dr_bot_e = _find_mat_entry("抽底板", "抽底", board_only=True) if has_drawer else None
    frame_mat_e = _find_mat_entry("前框", board_only=True) if is_framed else None
    door_b_e = _find_mat_entry("门抽边码", "门抽横柱", "门框", "门板", "门抽", board_only=True, exclude=("芯板",))
    door_p_e = _find_mat_entry("门芯板", "门抽芯板", "芯板", board_only=True)
    dr_p_e = _find_mat_entry("抽芯板", "门抽芯板", board_only=True) or door_p_e

    t1["include_frame"] = is_framed
    t1["include_door"] = has_door
    t1["include_carcass"] = has_carcass
    t1["include_drawer"] = has_drawer
    t1["include_hardware"] = has_hardware
    t1["include_packaging"] = has_packaging

    carc_cfg["side_mat_id"] = _put_tpl_mat("tpl_carc_side", "board", carc_mat_e, fallback_id=carc_cfg["side_mat_id"], yld=carc_yield, formula_unit=fu_carc_side)
    carc_cfg["top_bottom_mat_id"] = carc_cfg["side_mat_id"]
    carc_cfg["toekick_mat_id"] = carc_cfg["side_mat_id"]
    carc_cfg["back_mat_id"] = _put_tpl_mat("tpl_carc_back", "board", back_mat_e, fallback_id=carc_cfg["back_mat_id"], yld=carc_yield, formula_unit=fu_carc_back)
    carc_cfg["shelf_mat_id"] = _put_tpl_mat("tpl_carc_shelf", "board", shelf_mat_e, fallback_id=carc_cfg["side_mat_id"], yld=carc_yield, formula_unit=fu_carc_shelf)

    carc_cfg["side_t_mm"] = side_t_mm
    carc_cfg["top_bottom_t_mm"] = side_t_mm
    carc_cfg["back_t_mm"] = back_t_mm
    carc_cfg["shelf_t_mm"] = shelf_t_mm
    carc_cfg["toekick_t_mm"] = toekick_t_mm
    carc_cfg["toekick_strip_h_mm"] = toekick_h_mm
    t1["toe_kick_h_mm"] = toekick_h_mm
    t1["round_inch_to_mm"] = round_inch_to_mm
    carc_cfg["shelf_setback_mm"] = shelf_setback_mm
    carc_cfg["paint_sides"] = carc_paint_sides
    carc_cfg["deduct_back_t_on_tb_shelf"] = deduct_back_t_on_tb_shelf
    carc_cfg["tall_has_mid_partition"] = tall_has_mid_partition
    carc_cfg["back_v_str_base_only"] = bool(v_str_base24_seen and v_str_other24_seen)

    # Finishes & Edges
    paint_carc_e = _find_mat_entry("柜体油漆")
    paint_door_e = _find_mat_entry("三件套覆盖油漆", "三件套油漆", "门抽油漆", "覆盖漆", "柜体油漆") if not door_uses_edge else None
    edge_e = _find_mat_entry("封边条")

    if carc_is_edge:
        carc_cfg["finish_id"] = "finish_none"
        carc_cfg["edge_id"] = _put_tpl_mat("tpl_edge", "edge", edge_e, fallback_id=carc_cfg.get("edge_id", "edge_pvc_fl"), yld=1.0, unit_ov="m")
        carc_cfg["edge_band_mode"] = carc_edge_mode
        carc_cfg["edge_allow_mm"] = carc_edge_allow
    else:
        carc_cfg["edge_id"] = "edge_none"
        carc_cfg["edge_band_mode"] = "front_only"
        if paint_carc_e and paint_carc_e["price"] > 0:
            carc_cfg["finish_id"] = _put_tpl_mat("tpl_paint_carcass", "finish", paint_carc_e, fallback_id=carc_cfg["finish_id"], yld=1.0, unit_ov="m2")
        else:
            carc_cfg["finish_id"] = "finish_none"

    if is_framed:
        carc_cfg["use_back_stretchers"] = has_stretcher
        carc_cfg["back_h_str_no_deduct"] = back_h_str_no_deduct
    else:
        carc_cfg["use_back_stretchers"] = False
        carc_cfg["frameless_back_stretchers"] = has_stretcher
        if wall_stretcher_qtys:
            carc_cfg["frameless_wall_stretcher_qty"] = Counter(wall_stretcher_qtys).most_common(1)[0][0]
        if base_stretcher_qtys:
            carc_cfg["frameless_base_stretcher_qty"] = Counter(base_stretcher_qtys).most_common(1)[0][0]

    if wall_36_shelf_qtys:
        most_w36_sh = Counter(wall_36_shelf_qtys).most_common(1)[0][0]
        if most_w36_sh == 3:
            t1["wall_36_shelves"] = 3

    # Configure Frame & Door zones
    door_fin_id = "finish_none"
    if door_paint_ref_price is not None and door_paint_ref_price == 0.0:
        door_fin_id = "finish_none"
    elif (not door_uses_edge) and door_paint_ref_price is not None and door_paint_ref_price > 0:
        mats["tpl_paint_door"] = _make_material("tpl_paint_door", "finish", "[模板] 门抽油漆", "m2", door_paint_ref_price, base_currency, rmb_to_vnd)
        door_fin_id = "tpl_paint_door"
    elif (not door_uses_edge) and paint_door_e and paint_door_e["price"] > 0:
        door_fin_id = _put_tpl_mat("tpl_paint_door", "finish", paint_door_e, fallback_id="paint_cover", yld=1.0, unit_ov="m2")
    elif not door_uses_edge and _find_mat_entry("油漆"):
        p_any = _find_mat_entry("油漆")
        if p_any and p_any["price"] > 0:
            door_fin_id = _put_tpl_mat("tpl_paint_door", "finish", p_any, fallback_id="paint_cover", yld=1.0, unit_ov="m2")

    if door_outer_margin_mm is not None and 0.5 <= door_outer_margin_mm <= 10.0:
        t1["outer_margin_w_mm"] = door_outer_margin_mm
        t1["outer_margin_h_mm"] = door_outer_margin_mm
    if door_gap_h_mm is not None:
        t1["gap_h_mm"] = door_gap_h_mm
    if door_gap_v_mm is not None:
        t1["gap_v_mm"] = door_gap_v_mm

    door_edge_id = _put_tpl_mat("tpl_edge", "edge", edge_e, fallback_id=prof["door"].get("edge_id", "edge_pvc"), yld=1.0, unit_ov="m") if door_uses_edge else "edge_none"

    eff_frame_yield = frame_yield if (frame_yield != 0.85 or not (frame_mat_e and frame_mat_e.get("yield_hint"))) else float(frame_mat_e["yield_hint"])
    eff_door_b_yield = eff_frame_yield if (is_framed and door_border_uses_frame_yield) else (
        float(door_b_e["yield_hint"]) if (door_yield == 0.85 and door_b_e and door_b_e.get("yield_hint")) else door_yield
    )

    if is_framed and frame_mat_e:
        fr_cat = "wood" if frame_mat_e["unit"] == "m3" else "board"
        prof["frame"]["mat_id"] = _put_tpl_mat("tpl_frame", fr_cat, frame_mat_e, fallback_id=prof["frame"]["mat_id"], yld=eff_frame_yield, formula_unit=fu_frame)
        prof["frame"]["finish_id"] = door_fin_id
        # Read frame stile/rail widths, tenon addition, middle rails, and net height (zero toe-kick) check
        if frame_f and frame_v:
            fr_stile_ws: list[float] = []
            fr_stile_ts: list[float] = []
            fr_rail_ws: list[float] = []
            fr_rail_ts: list[float] = []
            fr_tenon_adds: list[float] = []
            fr_mid_stile_ws: list[float] = []
            fr_mid_stile_ls: list[float] = []
            fr_tk_deducts: list[float] = []
            db_mid_rail_ws: list[float] = []
            db_rail_qty4_seen = False
            tall_mid_rail_ws: list[float] = []
            tall_rail_qty3_seen = False
            base_fr_d_vals: list[float] = []
            base_fr_has_tk_sub = False
            for r in range(3, min(frame_v.max_row + 1, 300)):
                sku_f = str(frame_v.cell(r, 1).value or "").strip().upper()
                pn = str(frame_v.cell(r, 2).value or "").strip()
                if not pn or sku_f.endswith("汇总"):
                    continue
                d_fr = _to_float(frame_v.cell(r, 4).value)
                pg = _to_float(frame_v.cell(r, 7).value)
                pw = _to_float(frame_v.cell(r, 8).value)
                pt = _to_float(frame_v.cell(r, 9).value)
                pq = _to_float(frame_v.cell(r, 10).value)
                pk = _to_float(frame_v.cell(r, 11).value)
                gf_f = re.sub(r"\s+", "", str(frame_f.cell(r, 7).value or "")).upper()
                kf_f = re.sub(r"\s+", "", str(frame_f.cell(r, 11).value or "")).upper()
                if ("竖" in pn or "柱" in pn) and "中" not in pn and pw:
                    fr_stile_ws.append(pw)
                    if pt:
                        fr_stile_ts.append(pt)
                    if re.match(r"^(?:B\d|BFH|3DB|2DB|4DB|SB)", sku_f):
                        if d_fr:
                            base_fr_d_vals.append(d_fr)
                        m_tk_d = re.search(r"-(\d+(?:\.\d+)?)$", gf_f)
                        if m_tk_d and 50.0 <= float(m_tk_d.group(1)) <= 160.0:
                            fr_tk_deducts.append(float(m_tk_d.group(1)))
                        if "-114" in gf_f or "-4.5" in gf_f:
                            base_fr_has_tk_sub = True
                elif ("竖" in pn or "柱" in pn) and "中" in pn and pw and 35.0 <= pw <= 120.0:
                    fr_mid_stile_ws.append(pw)
                    cut_ms_l = pk if (pk and 100.0 <= pk <= 300.0) else pg
                    if cut_ms_l and 100.0 <= cut_ms_l <= 300.0:
                        fr_mid_stile_ls.append(cut_ms_l)
                elif "横" in pn and "中" not in pn and pw:
                    fr_rail_ws.append(pw)
                    if pt:
                        fr_rail_ts.append(pt)
                    m_ta = re.search(r"G\d+\+(\d+(?:\.\d+)?)(?:\*(\d+(?:\.\d+)?))?", kf_f)
                    if m_ta and sku_f.startswith(("B", "W", "3DB", "2DB", "DB")):
                        t_base = float(m_ta.group(1))
                        t_mult = float(m_ta.group(2)) if m_ta.group(2) else 1.0
                        fr_tenon_adds.append(t_base * t_mult)
                    if re.match(r"^(?:2DB|3DB|4DB|DB)\d+", sku_f) and pq is not None and pq >= 4:
                        db_rail_qty4_seen = True
                    if re.match(r"^(?:TU|TP|PC|P\d{2})\d*", sku_f) and pq is not None and pq >= 3:
                        tall_rail_qty3_seen = True
                elif "中横" in pn and pw and 25.0 <= pw <= 100.0:
                    if re.match(r"^(?:2DB|3DB|4DB|DB)\d+", sku_f):
                        db_mid_rail_ws.append(pw)
                    elif re.match(r"^(?:TU|TP|PC|P\d{2}|WMW|WM)", sku_f):
                        tall_mid_rail_ws.append(pw)

            if fr_tk_deducts and (not is_ss_style):
                t1["toe_kick_h_mm"] = Counter(fr_tk_deducts).most_common(1)[0][0]
            if fr_stile_ws:
                prof["frame"]["stile_w_mm"] = Counter(fr_stile_ws).most_common(1)[0][0]
            if fr_stile_ts:
                prof["frame"]["stile_t_mm"] = Counter(fr_stile_ts).most_common(1)[0][0]
            if fr_rail_ws:
                prof["frame"]["rail_w_mm"] = Counter(fr_rail_ws).most_common(1)[0][0]
            if fr_rail_ts:
                prof["frame"]["rail_t_mm"] = Counter(fr_rail_ts).most_common(1)[0][0]
            if fr_tenon_adds:
                prof["frame"]["tenon_add_mm"] = Counter(fr_tenon_adds).most_common(1)[0][0]
            if fr_mid_stile_ws and (not is_ss_style):
                prof["frame"]["mid_stile_w_mm"] = Counter(fr_mid_stile_ws).most_common(1)[0][0]
            if fr_mid_stile_ls and (not is_ss_style):
                prof["frame"]["mid_stile_l_mm"] = Counter(fr_mid_stile_ls).most_common(1)[0][0]
            if db_mid_rail_ws:
                prof["frame"]["mid_rail_w_mm"] = Counter(db_mid_rail_ws).most_common(1)[0][0]
            elif db_rail_qty4_seen:
                prof["frame"]["mid_rail_w_mm"] = prof["frame"]["rail_w_mm"]
            if tall_mid_rail_ws:
                prof["frame"]["tall_mid_rail_w_mm"] = Counter(tall_mid_rail_ws).most_common(1)[0][0]
            elif tall_rail_qty3_seen:
                prof["frame"]["tall_mid_rail_w_mm"] = prof["frame"]["rail_w_mm"]
            if (not has_carcass) and base_fr_d_vals and (not base_fr_has_tk_sub) and max(base_fr_d_vals) <= 30.5:
                toekick_h_mm = 0.0
                carc_cfg["toekick_strip_h_mm"] = 0.0
                t1["toe_kick_h_mm"] = 0.0

    db_cat = "wood" if (door_b_e and door_b_e["unit"] == "m3") else "board"
    tpl_door_b_id = _put_tpl_mat("tpl_door_border", db_cat, door_b_e, fallback_id=prof["door"]["mat_border"], yld=eff_door_b_yield, formula_unit=fu_door_b)
    tpl_door_p_id = _put_tpl_mat("tpl_door_panel", "board", door_p_e, fallback_id=prof["door"]["mat_panel"], yld=door_yield, formula_unit=fu_door_p)
    tpl_dr_p_id = _put_tpl_mat("tpl_drawer_panel", "board", dr_p_e, fallback_id=tpl_door_p_id, yld=door_yield, formula_unit=fu_dr_p)

    prof["door"]["mode"] = "five_piece" if door_is_five_piece else "one_piece"
    prof["door"]["mat_border"] = tpl_door_b_id
    prof["door"]["mat_panel"] = tpl_door_p_id if door_is_five_piece else tpl_door_b_id
    prof["door"]["border_w_mm"] = door_border_w_mm
    prof["door"]["rail_w_mm"] = door_rail_w_mm
    if door_border_t_mm is not None:
        prof["door"]["border_t_mm"] = door_border_t_mm
    if door_tenon_mm is not None:
        prof["door"]["tenon_depth_mm"] = door_tenon_mm
    if door_groove_mm is not None:
        prof["door"]["groove_depth_mm"] = door_groove_mm
    if door_exp_gap_mm is not None:
        prof["door"]["expansion_gap_mm"] = door_exp_gap_mm
    prof["door"]["panel_t_mm"] = door_panel_t_mm
    prof["door"]["finish_id"] = door_fin_id
    prof["door"]["edge_id"] = door_edge_id
    if door_uses_edge and door_edge_allow > 0:
        prof["door"]["edge_allow_mm"] = door_edge_allow

    for zk in ("drawer_t1", "drawer_t2", "drawer_t3"):
        prof[zk]["mode"] = prof["door"]["mode"]
        prof[zk]["mat_border"] = tpl_door_b_id
        prof[zk]["mat_panel"] = tpl_dr_p_id if door_is_five_piece else tpl_door_b_id
        prof[zk]["border_w_mm"] = door_border_w_mm
        prof[zk]["rail_w_mm"] = dr_t1_rail_w_mm if zk == "drawer_t1" else door_rail_w_mm
        if door_border_t_mm is not None:
            prof[zk]["border_t_mm"] = door_border_t_mm
        if door_tenon_mm is not None:
            prof[zk]["tenon_depth_mm"] = door_tenon_mm
        if door_groove_mm is not None:
            prof[zk]["groove_depth_mm"] = door_groove_mm
        if door_exp_gap_mm is not None:
            prof[zk]["expansion_gap_mm"] = door_exp_gap_mm
        prof[zk]["panel_t_mm"] = dr_panel_t_mm
        prof[zk]["finish_id"] = door_fin_id
        prof[zk]["edge_id"] = door_edge_id
        if door_uses_edge and door_edge_allow > 0:
            prof[zk]["edge_allow_mm"] = door_edge_allow

    if split_base_widths:
        t1["base_split_drawer_w_in"] = float(min(split_base_widths))
    elif unsplit_wide_base_widths:
        t1["base_split_drawer_w_in"] = None
    if drawer_t1_h_vals:
        t1["drawer_t1_h_mm"] = round(statistics.median(drawer_t1_h_vals), 1)

    # Drawer Box inspection (`抽盒`)
    if dr_side_e:
        ds_cat = "wood" if dr_side_e["unit"] == "m3" else "board"
        carc_cfg["drawer_side_mat_id"] = _put_tpl_mat("tpl_drawer_side", ds_cat, dr_side_e, fallback_id=carc_cfg["drawer_side_mat_id"], yld=drawer_yield, formula_unit=fu_dr_side)
    if dr_bot_e:
        carc_cfg["drawer_bottom_mat_id"] = _put_tpl_mat("tpl_drawer_bot", "board", dr_bot_e, fallback_id=carc_cfg["drawer_bottom_mat_id"], yld=drawer_yield, formula_unit=fu_dr_bot)

    if drawer_f and drawer_v:
        dr_hdr, _ = _col_headers(drawer_v)
        dr_k_hdr = dr_hdr.get("K", "") + dr_hdr.get("N", "")
        dr_is_edge = ("封边" in dr_k_hdr) and ("油漆" not in dr_k_hdr)
        if dr_is_edge:
            carc_cfg["drawer_finish_id"] = "finish_none"
            carc_cfg["drawer_edge_id"] = door_edge_id if door_edge_id != "edge_none" else carc_cfg.get("edge_id", "edge_pvc_gong")
            carc_cfg["drawer_edge_band_mode"] = carc_edge_mode
        else:
            carc_cfg["drawer_edge_id"] = "edge_none"
            carc_cfg["drawer_finish_id"] = carc_cfg["finish_id"]

        clr_samples: list[float] = []
        dr_mid_stile_ws: list[float] = []
        base_dr_d: list[float] = []
        van_dr_d: list[float] = []
        t1_h_b: list[float] = []
        t2_h_b: list[float] = []
        for r in range(3, min(drawer_v.max_row + 1, 500)):
            sku_dr = str(drawer_v.cell(r, 1).value or "").strip().upper()
            part_dr = str(drawer_v.cell(r, 2).value or "").strip()
            if not part_dr or sku_dr.endswith("汇总"):
                continue
            w_in_dr = _to_float(drawer_v.cell(r, 3).value)
            g_mm = _to_float(drawer_v.cell(r, 7).value)
            h_mm = _to_float(drawer_v.cell(r, 8).value)
            t_mm = _to_float(drawer_v.cell(r, 9).value)
            gf_dr = re.sub(r"\s+", "", str(drawer_f.cell(r, 7).value or "")).upper()
            if "前后挡板" in part_dr:
                m_dms = re.search(r"-(?:38\*2|76)-(\d+(?:\.\d+)?)\)/2", gf_dr)
                if m_dms:
                    dr_mid_stile_ws.append(float(m_dms.group(1)))
                if t_mm:
                    carc_cfg["drawer_front_t_mm"] = t_mm
                if "上" in part_dr and h_mm and 60 <= h_mm <= 160:
                    t1_h_b.append(h_mm)
                elif "下" in part_dr and h_mm and 120 <= h_mm <= 260:
                    t2_h_b.append(h_mm)
                m_clr = re.search(r"-\s*(\d+(?:\.\d+)?)\*2$", gf_dr)
                if m_clr:
                    clr_f = float(m_clr.group(1)) * 2.0
                    if 6.0 <= clr_f <= 28.0:
                        clr_samples.append(clr_f)
                if w_in_dr and g_mm and sku_dr.startswith(("B", "3DB", "2DB", "DB")):
                    is_mm_col = w_in_dr > 60.0
                    w_mm_dr = w_in_dr if is_mm_col else (float(math.floor(w_in_dr * INCH_TO_MM + 0.5)) if round_inch_to_mm else w_in_dr * INCH_TO_MM)
                    if not (is_mm_col and "/" in gf_dr):
                        open_w = w_mm_dr - (76.0 if is_framed else side_t_mm * 2.0)
                        clr = round(open_w - g_mm, 1)
                        if 6.0 <= clr <= 28.0:
                            clr_samples.append(clr)
            elif "抽侧板" in part_dr:
                if t_mm:
                    carc_cfg["drawer_side_t_mm"] = t_mm
                if g_mm and 300 <= g_mm <= 600:
                    if sku_dr.startswith("V"):
                        van_dr_d.append(g_mm)
                    elif sku_dr.startswith(("B", "3DB", "2DB", "DB")):
                        base_dr_d.append(g_mm)
            elif "抽底板" in part_dr and t_mm:
                carc_cfg["drawer_bottom_t_mm"] = t_mm
        if dr_mid_stile_ws:
            carc_cfg["drawer_mid_stile_w_mm"] = Counter(dr_mid_stile_ws).most_common(1)[0][0]
        elif is_framed and prof["frame"].get("mid_stile_w_mm"):
            carc_cfg["drawer_mid_stile_w_mm"] = prof["frame"]["mid_stile_w_mm"]
        if clr_samples:
            carc_cfg["drawer_slide_clearance_mm"] = statistics.median(clr_samples)
        if base_dr_d:
            t1["drawer_depth_base_mm"] = Counter(base_dr_d).most_common(1)[0][0]
        if van_dr_d:
            t1["drawer_depth_vanity_mm"] = Counter(van_dr_d).most_common(1)[0][0]
        if t1_h_b:
            t1["drawer_box_t1_h_mm"] = Counter(t1_h_b).most_common(1)[0][0]
        if t2_h_b:
            t1["drawer_box_t2_h_mm"] = Counter(t2_h_b).most_common(1)[0][0]

    # Hardware (`五金`) formula extraction
    if hw_f and hw_v:
        hw_hdr, _ = _col_headers(hw_v)
        # Group pairs (qty_col -> mat_ref in next col)
        qty_col_roles: dict[str, int] = {}
        for c in range(2, hw_v.max_column, 2):
            hdr_name = str(hw_v.cell(1, c).value or "").strip()
            p_fml = ""
            for rr in range(3, min(hw_f.max_row + 1, 15)):
                cand = str(hw_f.cell(rr, c + 1).value or "")
                if "报价材料" in cand:
                    p_fml = cand
                    break
            u_val, _ = _resolve_mat_cell(mat_f, mat_v, p_fml) if p_fml else (None, None)
            if u_val is None:
                found = _find_mat_entry(hdr_name)
                if found:
                    u_val = found["price"]

            def _bind_hw(role_key: str, mid_dest: str, target_hw_key: str | None = None) -> None:
                qty_col_roles[role_key] = c
                if u_val is not None:
                    mats[mid_dest] = _make_material(mid_dest, "hardware", f"[模板] {hdr_name or role_key}", "pair" if "轨" in (hdr_name + role_key) else "pcs", u_val, base_currency, rmb_to_vnd)
                    if target_hw_key:
                        hw_cfg[target_hw_key] = mid_dest

            if "165" in hdr_name:
                _bind_hw("hinge165", "tpl_hw_hinge_165", "hinge_165_id")
                mats["hw_hinge_165"] = copy.deepcopy(mats.get("tpl_hw_hinge_165", mats["hw_hinge_165"]))
            elif "135" in hdr_name:
                _bind_hw("hinge135", "tpl_hw_hinge_135", "hinge_135_id")
                mats["hw_hinge_135"] = copy.deepcopy(mats.get("tpl_hw_hinge_135", mats["hw_hinge_135"]))
            elif "十字" in hdr_name:
                _bind_hw("cross_hinge", "tpl_hw_cross_hinge", "cross_hinge_id")
            elif "铰链" in hdr_name or "门铰" in hdr_name:
                _bind_hw("hinge", "tpl_hw_hinge", "hinge_id")
            elif "21" in hdr_name or "500" in hdr_name:
                _bind_hw("slide21", "tpl_hw_slide_21", "slide_21_id")
            elif "18" in hdr_name or "450" in hdr_name:
                _bind_hw("slide18", "tpl_hw_slide_18", "slide_18_id")
            elif "滚珠" in hdr_name or "550" in hdr_name:
                if u_val is not None:
                    mats["hw_slide_bb550"] = _make_material("hw_slide_bb550", "hardware", f"[模板] {hdr_name}", "pair", u_val, base_currency, rmb_to_vnd)
            elif any(k in hdr_name for k in ("乐扣", "角码", "公母榫", "连接")):
                _bind_hw("conn", "tpl_hw_conn", "connector_id")
            elif "板托" in hdr_name:
                _bind_hw("pin", "tpl_hw_pin", "shelf_pin_id")
                mats["hw_shelf_pin"] = copy.deepcopy(mats.get("tpl_hw_pin", mats["hw_shelf_pin"]))
            elif "三角" in hdr_name:
                _bind_hw("block", "tpl_hw_block", "corner_block_id")
                mats["hw_corner_block"] = copy.deepcopy(mats.get("tpl_hw_block", mats["hw_corner_block"]))
            elif "垃圾" in hdr_name and u_val is not None:
                mats["hw_trash_20l"] = _make_material("hw_trash_20l", "hardware", f"[模板] {hdr_name}", "pcs", u_val, base_currency, rmb_to_vnd)
            elif ("上翻" in hdr_name or "支撑" in hdr_name) and u_val is not None:
                _bind_hw("lift", "tpl_hw_lift", "lift_support_id")
            elif "铁转盘" in hdr_name:
                _bind_hw("iron_susan", "tpl_hw_iron_susan", "iron_susan_id")
                mats["hw_lazy_iron"] = copy.deepcopy(mats.get("tpl_hw_iron_susan", mats["hw_lazy_iron"]))

        # Inspect connector & hinge rules across wall/base SKUs
        w_conns_std: list[int] = []
        w_conns_tall: list[int] = []
        b_conns_sm: list[int] = []
        b_conns_lg: list[int] = []
        w36_h_per_door: list[float] = []
        w42_h_per_door: list[float] = []
        block_nonzero = 0
        for r in range(3, min(hw_v.max_row + 1, 250)):
            skuh = str(hw_v.cell(r, 1).value or "").strip().upper()
            if not skuh:
                continue
            if "block" in qty_col_roles:
                bv = _to_float(hw_v.cell(r, qty_col_roles["block"]).value) or 0.0
                if bv > 0:
                    block_nonzero += 1
            if "conn" in qty_col_roles:
                cv = _to_float(hw_v.cell(r, qty_col_roles["conn"]).value)
                if cv is not None and cv > 0:
                    if re.match(r"^W\d{2}(?:12|15|18|24|30)$", skuh):
                        w_conns_std.append(int(round(cv)))
                    elif re.match(r"^W\d{2}(?:36|42)$", skuh):
                        w_conns_tall.append(int(round(cv)))
                    elif re.match(r"^B(?:12|15|18|21)$", skuh):
                        b_conns_sm.append(int(round(cv)))
                    elif re.match(r"^B(?:24|27|30|33|36)$", skuh):
                        b_conns_lg.append(int(round(cv)))
            if "hinge" in qty_col_roles:
                hv = _to_float(hw_v.cell(r, qty_col_roles["hinge"]).value)
                mw = re.fullmatch(r"W(\d{2})(36|42)", skuh)
                if mw and hv:
                    w_w = int(mw.group(1))
                    doors_guess = 1 if w_w < 23 else 2
                    if mw.group(2) == "36":
                        w36_h_per_door.append(hv / doors_guess)
                    else:
                        w42_h_per_door.append(hv / doors_guess)

        hw_cfg["include_corner_blocks"] = block_nonzero > 0
        if w_conns_std:
            w_std = Counter(w_conns_std).most_common(1)[0][0]
            hw_cfg["wall_conn_qty"] = w_std
            w_tall = Counter(w_conns_tall).most_common(1)[0][0] if w_conns_tall else w_std
            hw_cfg["conn_h_extra"] = max(w_tall - w_std, 0)
            hw_cfg["wall_conn_fixed"] = (w_tall == w_std)
        if b_conns_sm:
            b_sm = Counter(b_conns_sm).most_common(1)[0][0]
            hw_cfg["base_conn_qty"] = b_sm
            b_lg = Counter(b_conns_lg).most_common(1)[0][0] if b_conns_lg else b_sm
            hw_cfg["conn_w_extra"] = max(b_lg - b_sm, 0)
        if w36_h_per_door:
            m36 = statistics.median(w36_h_per_door)
            if m36 >= 2.8:
                hw_cfg["hinges_tall_threshold_in"] = 35.5
            elif w42_h_per_door and statistics.median(w42_h_per_door) >= 2.8:
                hw_cfg["hinges_tall_threshold_in"] = 38.0
            else:
                hw_cfg["hinges_tall_threshold_in"] = 36.0

    hw_cfg["fixed_hw_bag_cost"] = summary_rules["fixed_hw_bag_cost"]
    hw_cfg["include_bumpers"] = False
    hw_cfg["include_handles"] = False

    # Packaging (`纸箱`) formula extraction
    pkg_ref_cbm: dict[str, float] = {}
    if pkg_f and pkg_v:
        box_m = 15.0
        wall_bh: list[float] = []
        base_bh: list[float] = []
        draw_bh: list[float] = []
        front_jh: list[float] = []
        corners: list[int] = []
        vol_pad: list[float] | None = None
        for r in range(3, min(pkg_f.max_row + 1, 200)):
            skup_raw = str(pkg_v.cell(r, 1).value or "").strip()
            skup = skup_raw.upper()
            if not skup:
                continue
            hf = str(pkg_f.cell(r, 8).value or "")
            m_bm = re.search(r"\+\s*(\d+(?:\.\d+)?)", hf)
            if m_bm:
                box_m = float(m_bm.group(1))
            # Carton material price ref & style from K
            kf = str(pkg_f.cell(r, 11).value or "")
            if r == 3:
                det_style, det_w_allow = _detect_carton_style_from_formula(kf)
                if det_style:
                    pkg_cfg["carton_style"] = det_style
                    if det_w_allow is not None:
                        pkg_cfg["carton_w_allow_mm"] = det_w_allow
                    else:
                        pkg_cfg.pop("carton_w_allow_mm", None)
            if r == 3 and "报价材料" in kf:
                cv, _ = _resolve_mat_cell(mat_f, mat_v, kf.split("*")[-1])
                if cv:
                    mats["tpl_carton"] = _make_material("tpl_carton", "packing", "[模板] 纸箱", "m2", cv, base_currency, rmb_to_vnd)
                    pkg_cfg["carton_mat_id"] = "tpl_carton"
            of = str(pkg_f.cell(r, 15).value or "")
            if r == 3:
                if "0.015" in of or "*8" in str(pkg_f.cell(r, 13).value or ""):
                    pkg_cfg["epe_formula"] = "eg_volume"
                elif "*9" in of or "40" in str(pkg_f.cell(r, 12).value or ""):
                    pkg_cfg["epe_formula"] = "mindmap_9layer"
            if r == 3 and "报价材料" in of:
                ev, _ = _resolve_mat_cell(mat_f, mat_v, of.split("*")[-1])
                if ev:
                    mats["pkg_epe"] = _make_material("pkg_epe", "packing", "[模板] 珍珠棉", "m3", ev, base_currency, rmb_to_vnd)
            qf = str(pkg_f.cell(r, 17).value or "")
            if r == 3 and "报价材料" in qf:
                qv, _ = _resolve_mat_cell(mat_f, mat_v, qf.split("*")[-1])
                if qv is not None:
                    mats["pkg_corner"] = _make_material("pkg_corner", "packing", "[模板] 纸护角", "pcs", qv, base_currency, rmb_to_vnd)
            g_h = _to_float(pkg_v.cell(r, 7).value)
            j_h = _to_float(pkg_v.cell(r, 10).value)
            eff_bh = j_h if (j_h and 40 <= j_h <= 260) else g_h
            if eff_bh and 40 <= eff_bh <= 260:
                if skup.startswith("W"):
                    wall_bh.append(eff_bh)
                elif re.match(r"^(?:2DB|3DB|4DB|V3DB|V4DB)", skup):
                    draw_bh.append(eff_bh)
                elif re.match(r"^B\d{2}$", skup):
                    base_bh.append(eff_bh)
            if j_h and 20 <= j_h <= 150:
                front_jh.append(j_h)
            pq = _to_float(pkg_v.cell(r, 16).value)
            if pq is not None:
                corners.append(int(round(pq)))
            if vol_pad is None and pkg_f.max_column >= 21:
                sf = str(pkg_f.cell(r, 19).value or "")
                tf = str(pkg_f.cell(r, 20).value or "")
                uf = str(pkg_f.cell(r, 21).value or "")
                ms = re.search(r"\+\s*(\d+)", sf)
                mt = re.search(r"\+\s*(\d+)", tf)
                mu = re.search(r"\+\s*(\d+)", uf)
                if ms and mt and mu:
                    vol_pad = [float(ms.group(1)), float(mt.group(1)), float(mu.group(1))]
            if pkg_f.max_column >= 22:
                cbm_f = str(pkg_f.cell(r, 22).value or "")
                cbm_v = _to_float(pkg_v.cell(r, 22).value)
                if cbm_v is not None and cbm_v > 0 and ("10^9" in cbm_f or "ROUND" in cbm_f.upper()):
                    pkg_ref_cbm[skup_raw] = round(cbm_v, 3)

        pkg_cfg["box_margin_mm"] = box_m
        if wall_bh:
            pkg_cfg["wall_box_h_mm"] = Counter(wall_bh).most_common(1)[0][0]
        if base_bh:
            pkg_cfg["base_box_h_mm"] = Counter(base_bh).most_common(1)[0][0]
        if draw_bh:
            pkg_cfg["drawer_box_h_mm"] = Counter(draw_bh).most_common(1)[0][0]
            if any(
                (sk := str(pkg_v.cell(rr, 1).value or "").strip().upper()).startswith("2DB")
                and ((_to_float(pkg_v.cell(rr, 10).value) or _to_float(pkg_v.cell(rr, 7).value) or 0) > pkg_cfg["base_box_h_mm"])
                for rr in range(3, min(pkg_v.max_row + 1, 200))
            ):
                pkg_cfg["drawer_box_min_drawers"] = 2
        if (not has_carcass) and (not has_drawer) and front_jh:
            pkg_cfg["front_box_h_mm"] = Counter(front_jh).most_common(1)[0][0]
        if corners:
            pkg_cfg["corner_qty"] = Counter(corners).most_common(1)[0][0]
            pkg_cfg["include_corner_protectors"] = pkg_cfg["corner_qty"] > 0
        if vol_pad:
            pkg_cfg["outer_vol_pad_mm"] = vol_pad

    # Accessories (`辅料` / `Sheet1`) misc factor
    fin_cfg["accessory_yield"] = acc_yield
    acc_misc_factor = None
    if acc_f:
        for r in range(3, min(acc_f.max_row + 1, 20)):
            xf = str(acc_f.cell(r, min(acc_f.max_column, 24)).value or "")
            m_misc = re.search(r"\*\s*(1\.\d+)", xf)
            if m_misc:
                acc_misc_factor = float(m_misc.group(1))
                break
    if acc_misc_factor:
        fin_cfg["accessory_misc_factor"] = acc_misc_factor
    else:
        fin_cfg.pop("accessory_misc_factor", None)

    # Apply 汇总 financial rules
    fin_cfg.update({
        "carcass_labor_rate": summary_rules["carcass_labor_rate"],
        "frame_labor_rate": summary_rules["frame_labor_rate"],
        "door_labor_rate": summary_rules["door_labor_rate"],
        "hw_labor_rate": summary_rules["hw_labor_rate"],
        "carcass_pkg_labor_rate": summary_rules["carcass_pkg_labor_rate"],
        "pkg_labor_rate": summary_rules["pkg_labor_rate"],
        "base_profit_rate": summary_rules["base_profit_rate"],
        "wall_profit_rate": summary_rules["wall_profit_rate"],
        "tall_profit_rate": summary_rules["tall_profit_rate"],
        "accessory_profit_rate": summary_rules["accessory_profit_rate"],
        "markup_scope": summary_rules["markup_scope"],
        "profit_split_by_drawer": summary_rules["profit_split_by_drawer"],
        "unified_cat_profit": summary_rules["unified_cat_profit"],
        "pricing_basis": "eg_rough",
    })
    prof["profit_rate"] = summary_rules["base_profit_rate"]

    # Instant Self-Validation against 汇总 reference USD prices
    refs = _collect_reference_prices(sum_f, sum_v)
    if pkg_ref_cbm:
        for sku_k, (rp, rv) in list(refs.items()):
            if rv is None and sku_k in pkg_ref_cbm:
                refs[sku_k] = (rp, pkg_ref_cbm[sku_k])
    fallback_dims = _collect_sheet_skus_dims(carc_v or pkg_v)
    try:
        excel_rows = excel_io.parse_uploaded_excel(raw_bytes, filename, default_depths=t1["default_depths"])
        excel_by_sku = {str(r.get("sku", "")).strip(): r for r in excel_rows if r.get("sku")}
    except Exception:
        excel_by_sku = {}
    test_rows: list[dict[str, Any]] = []
    unparsed_skus: list[str] = []
    for sku in refs:
        if sku in excel_by_sku:
            parsed = dict(excel_by_sku[sku])
        else:
            parsed = sku_parser.parse_sku(sku, default_depths=t1["default_depths"])
        if parsed.get("archetype") == "unknown":
            unparsed_skus.append(sku)
            # Still use sheet dimension fallback so UI shows count clearly while flagging unknown_sku
            parsed["unknown_sku"] = True
            if sku in fallback_dims and parsed.get("w_in") is None:
                parsed["w_in"], parsed["h_in"], parsed["d_in"] = fallback_dims[sku]
        else:
            parsed["unknown_sku"] = False
        parsed["qty"] = None
        test_rows.append(parsed)

    calc_res = calc_engine.calculate_project({
        "id": "tpl_verify",
        "name": tpl_name,
        "customer_code": "VERIFY",
        "config": cfg,
        "materials": mats,
        "rows": test_rows,
    })

    abs_errs: list[float] = []
    diffs: list[dict[str, Any]] = []
    for r in calc_res["rows"]:
        sku = r["sku"]
        if sku not in refs or not r.get("parsed_ok"):
            continue
        ref_p, ref_v = refs[sku]
        got_p = float(r.get("unit_price") or 0.0)
        pct = round((got_p - ref_p) / ref_p * 100.0, 2) if ref_p else 0.0
        abs_errs.append(abs(pct))
        diffs.append({
            "sku": sku,
            "category": r.get("category", ""),
            "is_irregular": bool(r.get("is_irregular")),
            "irregular_tag": r.get("irregular_tag", ""),
            "irregular_reason": r.get("irregular_reason", ""),
            "ref_price": ref_p,
            "calc_price": got_p,
            "diff_pct": pct,
            "ref_cbm": ref_v,
            "calc_cbm": r.get("volume_cbm"),
        })

    # Pick representative sample rows + worst outliers for concise UI inspection
    std_reps = [d for d in diffs if d["sku"] in ("W1230", "W3030", "W2436", "B12", "B18", "B24", "B30", "3DB24", "4DB18", "SB30", "VDB15", "V3021DL")]
    top_outliers = sorted([d for d in diffs if d not in std_reps], key=lambda x: -abs(x["diff_pct"]))[:8]
    sample_rows = (std_reps + top_outliers)[:16]
    std_abs_errs = [abs(d["diff_pct"]) for d in diffs if not d["is_irregular"]]
    irreg_diffs = [d for d in diffs if d["is_irregular"]]

    fx_disp = f"1 USD = {fx_to_usd:g} {'VND' if base_currency == 'VND' else 'RMB'}"
    extracted_summary = {
        "报价材料": [
            f"结算口径: {base_currency}→USD ({fx_disp}, 1 RMB = {rmb_to_vnd:g} VND)",
            f"提取材料/五金/包材共 {len([k for k in mats if k.startswith('tpl_')])} 项自定义单价",
        ],
        "前框": [
            f"结构类型: {'美式有框 (Framed)' if is_framed else '美式无框 (Frameless，自动跳过前框)'}" + (f" · 脚线扣减 {toekick_h_mm:g}mm" if is_framed else ""),
            *([f"前框尺寸: 竖{prof['frame']['stile_w_mm']:g}×{prof['frame']['stile_t_mm']:g}mm · 横{prof['frame']['rail_w_mm']:g}mm · 出材率 {eff_frame_yield:g}"] if is_framed else []),
        ],
        "门抽": [
            f"门抽工艺: {'五片式 Shaker' if door_is_five_piece else '一片式平板门'} · 框/芯出材率 {eff_door_b_yield:g}/{door_yield:g}",
            f"上抽面高 {t1['drawer_t1_h_mm']:g}mm · 边宽×厚 {door_border_w_mm:g}×{prof['door'].get('border_t_mm', 19.0):g}mm · 表面: {door_edge_id if door_uses_edge else door_fin_id}",
            f"宽地柜双顶抽门槛: {('≥' + str(t1['base_split_drawer_w_in']) + ' in') if t1.get('base_split_drawer_w_in') else '不拆分（全宽单抽）'}",
        ],
        "柜体": (
            [
                f"板厚: 侧/顶底 {side_t_mm:g}mm · 背板 {back_t_mm:g}mm · 层板 {shelf_t_mm:g}mm · 出材率 {carc_yield:g}",
                f"封边/涂装: {'四边全封' if carc_edge_mode=='all_four' else ('单边封边' if carc_is_edge else f'油漆({carc_paint_sides}面)')} · {'含拉条背框' if has_stretcher else '无拉条'}",
            ]
            if has_carcass
            else ["不含柜体（工作簿无《柜体》页签，已自动关闭核算）"]
        ),
        "抽盒": (
            [
                f"抽侧 {carc_cfg['drawer_side_t_mm']:g}mm / 抽底 {carc_cfg['drawer_bottom_t_mm']:g}mm · 出材率 {drawer_yield:g}",
                f"滑轨扣隙: {carc_cfg['drawer_slide_clearance_mm']:g}mm · 深度: 地{t1['drawer_depth_base_mm']:g} / 浴{t1['drawer_depth_vanity_mm']:g}mm",
            ]
            if has_drawer
            else ["不含抽盒（工作簿无《抽盒》页签，已自动关闭核算）"]
        ),
        "五金": (
            [
                f"地柜角码/乐扣 {hw_cfg['base_conn_qty']}颗 · 吊柜 {hw_cfg['wall_conn_qty']}颗 · 3铰链门槛 >{hw_cfg['hinges_tall_threshold_in']:g}\"",
                f"每柜固定五金包: {hw_cfg['fixed_hw_bag_cost']:g} {base_currency} · 三角块: {'含' if hw_cfg['include_corner_blocks'] else '不含'}",
            ]
            if has_hardware
            else ["不含五金（工作簿无《五金》页签，已自动关闭核算）"]
        ),
        "纸箱": (
            [
                f"箱型: {pkg_cfg['carton_style']} · 留边 +{pkg_cfg['box_margin_mm']:g}mm · "
                + (
                    f"三件套薄箱高 {pkg_cfg['front_box_h_mm']:g}mm"
                    if (not has_carcass and not has_drawer)
                    else f"地{pkg_cfg['base_box_h_mm']:g}/吊{pkg_cfg['wall_box_h_mm']:g}/抽{pkg_cfg['drawer_box_h_mm']:g}mm"
                ),
                f"护角: {pkg_cfg['corner_qty']}个 · 外箱CBM余量: {pkg_cfg.get('outer_vol_pad_mm') or '无'}",
            ]
            if has_packaging
            else ["不含纸箱包装（工作簿无《纸箱》页签，已自动关闭核算）"]
        ),
        "辅料": [
            f"辅料出材率: {acc_yield:g} · 杂项系数: {fin_cfg.get('accessory_misc_factor', 1.0):g}",
        ],
        "汇总": [
            f"人工率: 框{fin_cfg['frame_labor_rate']*100:g}% / 门{fin_cfg['door_labor_rate']*100:g}% / 柜{fin_cfg['carcass_labor_rate']*100:g}% / 五金{fin_cfg['hw_labor_rate']*100:g}% / 箱{fin_cfg['pkg_labor_rate']*100:g}%",
            f"利润口径: {'仅木作' if fin_cfg['markup_scope']=='wood_only' else '全成本'} · 地/抽{fin_cfg['base_profit_rate']*100:g}% vs 吊/无抽{fin_cfg['wall_profit_rate']*100:g}%",
        ],
    }

    validation = {
        "total_ref_skus": len(refs),
        "parsed_count": len(diffs),
        "unparsed_count": len(unparsed_skus),
        "unparsed_skus": unparsed_skus[:20],
        "compared_count": len(abs_errs),
        "within_3pct": sum(1 for e in abs_errs if e <= 3.0),
        "within_5pct": sum(1 for e in abs_errs if e <= 5.0),
        "median_abs_pct": round(statistics.median(abs_errs), 2) if abs_errs else 0.0,
        "max_abs_pct": round(max(abs_errs), 2) if abs_errs else 0.0,
        "irregular_count": len(irreg_diffs),
        "irregular_skus": [d["sku"] for d in irreg_diffs][:20],
        "standard_compared_count": len(std_abs_errs),
        "standard_within_3pct": sum(1 for e in std_abs_errs if e <= 3.0),
        "samples": sample_rows,
    }

    return {
        "name": tpl_name,
        "source_filename": Path(filename or "uploaded.xlsx").name,
        "config": cfg,
        "materials": mats,
        "extracted_summary": extracted_summary,
        "validation": validation,
    }
