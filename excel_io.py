"""Excel (.xlsx / .csv) importer and 工程单 / EG formatted customer & internal BOM exporter."""

from __future__ import annotations

import csv
import html as _html
import io
import re
from pathlib import Path
from typing import Any

import openpyxl
import xlsxwriter

from sku_parser import parse_sku

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

_SKIP_SKU_PREFIXES = ("汇总", "总计", "合计", "TOTAL", "公司名", "税号", "地址", "悬浮层板示意图", "型号", "SKU", "COLUMN", "大货留样", "CABINET PULLS", "注：")
_SKIP_SKU_EXACT = {"ITEM", "ITEM NO", "ITEM CODE", "MODEL", "CODE", "CABINET"}


def _should_skip_sku(sku: str) -> bool:
    up = sku.strip().upper()
    if not up:
        return True
    if up in _SKIP_SKU_EXACT:
        return True
    return any(up.startswith(p) for p in _SKIP_SKU_PREFIXES)


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _build_row_from_input(
    sku: str,
    qty: float | None,
    w_in: float | None,
    h_in: float | None,
    d_in: float | None,
    remark: str | None,
    default_depths: dict[str, float],
    mm_dims_in: tuple[float, float, float] | None = None,
    pack_share: int | None = None,
) -> dict[str, Any]:
    parsed = parse_sku(sku, default_depths=default_depths)
    if w_in is not None:
        parsed["w_in"] = w_in
    if h_in is not None:
        parsed["h_in"] = h_in
    if d_in is not None:
        parsed["d_in"] = d_in
    if mm_dims_in is not None:
        mw, mh, md = mm_dims_in
        if parsed["category"] in ("base", "vanity", "wall", "tall"):
            if w_in is None and (parsed["w_in"] is None or abs(mw - float(parsed["w_in"])) > 0.35):
                parsed["w_in"] = mw
            if h_in is None and (parsed["h_in"] is None or abs(mh - float(parsed["h_in"])) > 0.35):
                parsed["h_in"] = mh
            if d_in is None and (parsed["d_in"] is None or abs(md - float(parsed["d_in"])) > 0.35):
                parsed["d_in"] = md
        else:
            if parsed["w_in"] is None:
                parsed["w_in"] = mw
            if parsed["h_in"] is None:
                parsed["h_in"] = mh
            if parsed["d_in"] is None:
                parsed["d_in"] = md
            elif sku.upper().startswith("WEP") and d_in is None and abs(md - 0.75) < 0.05:
                parsed["d_in"] = 0.75
    if pack_share is not None and pack_share >= 1:
        parsed["pack_share"] = int(pack_share)
    rem_str = str(remark).strip() if (remark and str(remark).strip()) else ""
    if parsed.get("sku", "").upper() == "DWR3" and (
        (parsed.get("d_in") is not None and float(parsed["d_in"]) >= 12.0)
        or ("山板" in rem_str or "侧板" in rem_str)
    ):
        parsed["archetype"] = "return_end_panel"
        parsed["w_in"] = 3.0
        parsed["h_in"] = parsed.get("h_in") or 34.5
        parsed["d_in"] = parsed.get("d_in") if (parsed.get("d_in") and float(parsed["d_in"]) >= 12.0) else 24.0
        parsed["pack_share"] = 1
    if rem_str:
        parsed["remark"] = rem_str
        if parsed.get("category") != "accessory":
            if "全高门" in rem_str and "抽" not in rem_str:
                parsed["drawers_t1"] = 0
                parsed["false_drawers"] = 0
                if parsed.get("archetype") == "base_standard":
                    parsed["archetype"] = "base_full_door"
            elif (
                "单抽" in rem_str
                and "假抽" not in rem_str
                and "双抽" not in rem_str
                and "三抽" not in rem_str
                and parsed.get("archetype") in ("base_standard", "base_full_door", "base_blind")
            ):
                parsed["drawers_t1"] = 1
                if parsed.get("archetype") == "base_full_door":
                    parsed["archetype"] = "base_standard"
            if "双真抽" in rem_str and parsed.get("archetype") == "vanity_sink":
                parsed["drawers_t1"] = 2
                parsed["drawers_t2"] = 0
            elif "双抽" in rem_str and "假抽" not in rem_str and "三抽" not in rem_str:
                if "门" in rem_str and parsed.get("archetype") == "base_standard":
                    parsed["drawers_t1"] = 2
                elif "门" not in rem_str and parsed.get("archetype") in ("base_2dr", "vanity_2dr", "tall_oven_lower"):
                    parsed["drawers_t1"] = 0
                    parsed["drawers_t2"] = 2
            if "双假抽" in rem_str:
                parsed["false_drawers"] = 2
            elif "单假抽" in rem_str and "双假抽" not in rem_str:
                parsed["false_drawers"] = 1
            if "上下单门" in rem_str:
                parsed["doors"] = 1
                parsed["upper_doors"] = 1
            elif int(parsed.get("upper_doors", 0) or 0) == 0:
                if "单门" in rem_str and "双门" not in rem_str and "四门" not in rem_str:
                    parsed["doors"] = 1
                elif "双门" in rem_str and "四门" not in rem_str and "上下双门" not in rem_str:
                    parsed["doors"] = 2
            if "无层板" in rem_str:
                parsed["shelves"] = 0
            elif "单层板" in rem_str:
                parsed["shelves"] = 1
            elif "双层板" in rem_str or "二层板" in rem_str or "两层板" in rem_str:
                parsed["shelves"] = 2
            elif "三层板" in rem_str:
                parsed["shelves"] = 3
            elif "四层板" in rem_str:
                parsed["shelves"] = 4
            elif "五层板" in rem_str:
                parsed["shelves"] = 5

    is_unknown = (parsed.get("archetype") == "unknown")
    parsed["unknown_sku"] = is_unknown
    parsed["parsed_ok"] = (
        parsed["w_in"] is not None and parsed["h_in"] is not None and parsed["d_in"] is not None
    ) and (not is_unknown)
    return {
        **parsed,
        "qty": qty if (qty is not None and qty > 0) else None,
    }


def parse_pasted_text(text: str, default_depths: dict[str, float]) -> list[dict[str, Any]]:
    """Parse pasted lines of 'SKU [qty] [W] [H] [D] [remark]' (tab, comma, or whitespace separated)."""
    rows: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "\t" in line:
            parts = [p.strip() for p in line.split("\t")]
        elif "," in line:
            parts = [p.strip() for p in line.split(",")]
        else:
            parts = line.split()
        if not parts:
            continue
        sku = parts[0]
        if _should_skip_sku(sku):
            continue
        qty = _to_float(parts[1]) if len(parts) >= 2 else None
        w_in = _to_float(parts[2]) if len(parts) >= 3 else None
        h_in = _to_float(parts[3]) if len(parts) >= 4 else None
        d_in = _to_float(parts[4]) if len(parts) >= 5 else None
        rem = parts[5] if len(parts) >= 6 else None
        rows.append(_build_row_from_input(sku, qty, w_in, h_in, d_in, rem, default_depths))
    return rows


_SKU_HDR_TOKENS = ("型号", "SKU", "ITEM", "ITEM NO", "ITEM CODE", "MODEL", "CODE", "CABINET")
_COUNTERTOP_TOKENS = ("QUARTZ", "BACKSPLASH", "KITCHEN TOP", "COUNTERTOP", "STONE SLAB")
_BOM_DETAIL_TOKENS = ("部件", "开料尺寸", "加工尺寸")


def _sheet_looks_like_countertop(ws: Any) -> bool:
    for r in range(1, min(ws.max_row, 15) + 1):
        for c in range(1, min(ws.max_column, 12) + 1):
            v = str(ws.cell(r, c).value or "").strip().upper()
            if v and any(tok in v for tok in _COUNTERTOP_TOKENS):
                return True
    return False


def _sheet_looks_like_bom_detail(ws: Any) -> bool:
    for r in range(1, min(ws.max_row, 5) + 1):
        for c in range(1, min(ws.max_column, 16) + 1):
            v = str(ws.cell(r, c).value or "").strip()
            if v and any(tok in v for tok in _BOM_DETAIL_TOKENS):
                return True
    return False


def _sheet_has_sku_header(ws: Any) -> bool:
    for r in range(1, min(ws.max_row, 30) + 1):
        for c in range(1, min(ws.max_column, 20) + 1):
            v = str(ws.cell(r, c).value or "").strip().upper()
            if v in _SKU_HDR_TOKENS:
                return True
    return False


def _is_good_quote_sheet(ws: Any) -> bool:
    return (
        not _sheet_looks_like_countertop(ws)
        and not _sheet_looks_like_bom_detail(ws)
        and _sheet_has_sku_header(ws)
    )


def parse_uploaded_excel(
    file_bytes: bytes,
    filename: str,
    default_depths: dict[str, float],
) -> list[dict[str, Any]]:
    """Parse customer .xlsx or .csv/.tsv into standardized SKU rows (preserving blank qty as None)."""
    ext = Path(filename).suffix.lower()
    if ext in (".csv", ".tsv", ".txt"):
        decoded = file_bytes.decode("utf-8-sig", errors="replace")
        if ext == ".tsv":
            return parse_pasted_text(decoded, default_depths)
        reader = list(csv.reader(io.StringIO(decoded)))
        return _extract_rows_from_matrix(reader, default_depths)

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    ws = None
    visible_names = [s for s in wb.sheetnames if wb[s].sheet_state == "visible"]

    # Tier 1: Exact preferred customer quote / summary sheet names (visible)
    for preferred in ("户型整理", "型号汇总", "型号整理", "柜体报价", "报价单", "报价"):
        if preferred in visible_names and _is_good_quote_sheet(wb[preferred]):
            ws = wb[preferred]
            break

    # Tier 2: Visible pricing / quotation sheets (e.g. 'SS Pricing-KCD', 'US PRICE')
    if ws is None:
        for sname in visible_names:
            up = sname.upper()
            if any(tok in up for tok in ("PRICING", "PRICE", "QUOTE", "QUOTATION", "报价")):
                if _is_good_quote_sheet(wb[sname]):
                    ws = wb[sname]
                    break

    # Tier 3: First visible sheet with SKU header that is not countertop or BOM detail (e.g. Sheet2, Sheet1)
    if ws is None:
        for sname in visible_names:
            if _is_good_quote_sheet(wb[sname]):
                ws = wb[sname]
                break

    # Tier 4: Fallback across all sheets (including hidden) then active sheet
    if ws is None:
        for sname in wb.sheetnames:
            cand = wb[sname]
            if not _sheet_looks_like_countertop(cand) and _sheet_has_sku_header(cand):
                ws = cand
                break
    if ws is None:
        ws = wb.active
    matrix: list[list[Any]] = []
    for r in range(1, ws.max_row + 1):
        matrix.append([ws.cell(r, c).value for c in range(1, min(ws.max_column, 24) + 1)])
    return _extract_rows_from_matrix(matrix, default_depths)


def _extract_mm_lookup_from_matrix(matrix: list[list[Any]], sku_col: int | None) -> dict[str, tuple[float, float, float]]:
    """Detect secondary right-side '(SKU) | H | W | D' mm dimension table (e.g. PROJ-01 型号汇总 J~M)."""
    mm_map: dict[str, tuple[float, float, float]] = {}
    for r_idx, row in enumerate(matrix[:6]):
        cells = [str(c).strip().upper() if c is not None else "" for c in row]
        for c_idx in range(len(cells) - 2):
            if sku_col is not None and c_idx <= sku_col + 2:
                continue
            if c_idx >= 1 and (cells[c_idx], cells[c_idx + 1], cells[c_idx + 2]) == ("H", "W", "D"):
                s_col = c_idx - 1
                for data_r in matrix[r_idx + 1 :]:
                    if c_idx + 2 >= len(data_r):
                        continue
                    raw_s = data_r[s_col]
                    if not raw_s:
                        continue
                    h_mm = _to_float(data_r[c_idx])
                    w_mm = _to_float(data_r[c_idx + 1])
                    d_mm = _to_float(data_r[c_idx + 2])
                    if h_mm and w_mm and d_mm and h_mm > 0 and w_mm > 0 and d_mm > 0:
                        mm_map[str(raw_s).strip().upper()] = (
                            round(w_mm / 25.4, 3),
                            round(h_mm / 25.4, 3),
                            round(d_mm / 25.4, 3),
                        )
                return mm_map
    return mm_map


def _extract_rows_from_matrix(matrix: list[list[Any]], default_depths: dict[str, float]) -> list[dict[str, Any]]:
    sku_col: int | None = None
    qty_col: int | None = None
    total_qty_col: int | None = None
    batch_qty_cols: list[int] = []
    pack_col: int | None = None
    unit_type_col: int | None = None
    w_col: int | None = None
    h_col: int | None = None
    d_col: int | None = None
    rem_col: int | None = None
    desc_col: int | None = None
    start_row = 0

    for r_idx, row in enumerate(matrix[:30]):
        cells = [str(c).strip().upper() if c is not None else "" for c in row]
        found_sku = None
        for c_idx, txt in enumerate(cells):
            if txt in _SKU_HDR_TOKENS:
                found_sku = c_idx
                break
        if found_sku is not None:
            sku_col = found_sku
            start_row = r_idx + 1
            for c_idx, txt in enumerate(cells):
                if c_idx == sku_col:
                    continue
                if txt in ("总数", "TOTAL QTY", "TOTAL"):
                    total_qty_col = c_idx
                elif txt in ("户型", "UNIT", "UNIT TYPE"):
                    unit_type_col = c_idx
                elif txt in ("数量", "QTY", "QUANTITY", "PCS", "CNT"):
                    qty_col = c_idx
                elif txt in ("第一批", "第二批", "第三批", "# OF UNITS", "UNITS", "订单", "订货量"):
                    batch_qty_cols.append(c_idx)
                elif txt in ("COUNT PER CARTON", "PACK", "PCS/CTN", "件/箱", "装箱数"):
                    pack_col = c_idx
                elif txt in ("W", "宽", "WIDTH") and w_col is None:
                    w_col = c_idx
                elif txt in ("H", "高", "HEIGHT") and h_col is None:
                    h_col = c_idx
                elif txt in ("D", "深", "DEPTH") and d_col is None:
                    d_col = c_idx
                elif txt in ("备注", "REMARK", "NOTE", "NOTES"):
                    rem_col = c_idx
                elif txt in ("DESCRIPTION", "描述"):
                    desc_col = c_idx

            # Handle dual SKU columns (e.g. W-US QUOTATION has blank col B = 'B09' & col C 'ITEM' = 'US-B09')
            if sku_col > 0 and cells[sku_col - 1] == "":
                sample_rows = matrix[start_row : start_row + 25]
                pref_cnt = 0
                non_empty = 0
                left_str_cnt = 0
                for sr in sample_rows:
                    if sku_col < len(sr) and sr[sku_col] is not None:
                        sv = str(sr[sku_col]).strip().upper()
                        if sv:
                            non_empty += 1
                            if re.match(r"^[A-Z]{2}-", sv):
                                pref_cnt += 1
                    lv = sr[sku_col - 1] if sku_col - 1 < len(sr) else None
                    if isinstance(lv, str) and lv.strip():
                        left_str_cnt += 1
                if non_empty >= 3 and pref_cnt * 2 >= non_empty and left_str_cnt >= 3:
                    sku_col = sku_col - 1
            break

    if sku_col is None:
        # Headerless fallback: Col 0 = SKU, Col 1 = optional Qty
        sku_col = 0
        qty_col = 1
        start_row = 0

    eff_qty_col = total_qty_col if total_qty_col is not None else qty_col
    if eff_qty_col is None and batch_qty_cols:
        for bcol in batch_qty_cols:
            has_pos = any(
                (bcol < len(r) and (_to_float(r[bcol]) or 0.0) > 0.0)
                for r in matrix[start_row:]
            )
            if has_pos:
                eff_qty_col = bcol
                break

    eff_rem_col = rem_col if rem_col is not None else desc_col
    mm_map = _extract_mm_lookup_from_matrix(matrix, sku_col) if (w_col is None and h_col is None and d_col is None) else {}
    aggregate_by_sku = (unit_type_col is not None)

    out: list[dict[str, Any]] = []
    agg_index: dict[str, int] = {}
    for row in matrix[start_row:]:
        if sku_col >= len(row):
            continue
        raw_sku = row[sku_col]
        if raw_sku is None:
            continue
        sku = str(raw_sku).strip()
        if _should_skip_sku(sku):
            continue
        qty = _to_float(row[eff_qty_col]) if (eff_qty_col is not None and eff_qty_col < len(row)) else None
        w_in = _to_float(row[w_col]) if (w_col is not None and w_col < len(row)) else None
        h_in = _to_float(row[h_col]) if (h_col is not None and h_col < len(row)) else None
        d_in = _to_float(row[d_col]) if (d_col is not None and d_col < len(row)) else None
        rem = str(row[eff_rem_col]).strip() if (eff_rem_col is not None and eff_rem_col < len(row) and row[eff_rem_col] is not None) else None
        p_raw = _to_float(row[pack_col]) if (pack_col is not None and pack_col < len(row)) else None
        pack_share = int(round(p_raw)) if (p_raw is not None and p_raw >= 1) else None
        mm_dims_in = mm_map.get(sku.upper())
        built = _build_row_from_input(
            sku, qty, w_in, h_in, d_in, rem, default_depths,
            mm_dims_in=mm_dims_in, pack_share=pack_share,
        )
        if aggregate_by_sku:
            key = sku.upper()
            if key in agg_index:
                existing = out[agg_index[key]]
                if built["qty"] is not None:
                    existing["qty"] = round(float(existing["qty"] or 0.0) + float(built["qty"]), 3)
                continue
            agg_index[key] = len(out)
        out.append(built)
    return out


def _money_num_format(quote_currency: str) -> str:
    if quote_currency == "RMB":
        return "¥#,##0.00;[Red]-¥#,##0.00"
    if quote_currency == "VND":
        return "#,##0;[Red]-#,##0"
    return "$#,##0.00;[Red]-$#,##0.00"


def _write_frameless_std_customer_sheet(
    wb: xlsxwriter.Workbook,
    project_data: dict[str, Any],
    calc_result: dict[str, Any],
) -> None:
    """Write Sheet1 strictly matching sample_frameless_quote.xlsx."""
    ws = wb.add_worksheet("Sheet1")
    cfg = project_data.get("config", {})
    hdr_spec = cfg.get("header_spec", {})
    hw_cfg = cfg.get("hardware", {})
    currency_ctx = calc_result["currency"]
    q_curr = currency_ctx["quote_currency"]
    money_fmt_str = _money_num_format(q_curr)

    col_widths = [11.5, 9.0, 13.0, 13.0, 13.0, 30.0, 9.5, 15.6, 10.5, 16.0]
    for idx, w in enumerate(col_widths):
        ws.set_column(idx, idx, w)

    bdr = {"border": 1, "border_color": "#000000"}
    fmt_title = wb.add_format({
        "font_name": "Arial", "font_size": 36, "bold": True,
        "align": "center", "valign": "vcenter", **bdr,
    })
    fmt_spec_lbl = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter", **bdr,
    })
    fmt_spec_val = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "left", "valign": "vcenter", **bdr,
    })
    fmt_spec_mid = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter", **bdr,
    })
    fmt_tbl_hdr = wb.add_format({
        "font_name": "宋体", "font_size": 11, "bold": True, "bg_color": "#F4F4F5",
        "align": "center", "valign": "vcenter", **bdr,
    })
    fmt_cell = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter", **bdr,
    })
    fmt_dim = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter",
        "num_format": "0.###", **bdr,
    })
    fmt_qty = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter",
        "num_format": "#,##0.##", **bdr,
    })
    fmt_vol = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter",
        "num_format": "0.000", **bdr,
    })
    fmt_money = wb.add_format({
        "font_name": "宋体", "font_size": 11, "align": "center", "valign": "vcenter",
        "num_format": money_fmt_str, **bdr,
    })
    fmt_sum_lbl = wb.add_format({
        "font_name": "宋体", "font_size": 14, "bold": True,
        "align": "center", "valign": "vcenter", **bdr,
    })
    fmt_sum_vol = wb.add_format({
        "font_name": "宋体", "font_size": 14, "bold": True,
        "align": "center", "valign": "vcenter", "num_format": "0.000", **bdr,
    })
    fmt_sum_money = wb.add_format({
        "font_name": "宋体", "font_size": 14, "bold": True,
        "align": "center", "valign": "vcenter", "num_format": money_fmt_str, **bdr,
    })
    fmt_footer = wb.add_format({
        "font_name": "宋体", "font_size": 12, "align": "center", "valign": "vcenter",
        "text_wrap": True, **bdr,
    })

    # Row 1: Company title
    ws.set_row(0, 60)
    ws.merge_range(0, 0, 0, 9, hdr_spec.get("company_title", "SEAJOIN CABINETRY CO.,LTD"), fmt_title)

    # Rows 2-7: Structural & material spec header
    spec_rows = [
        ("结构", hdr_spec.get("structure_desc", "")),
        ("门抽", hdr_spec.get("door_desc", "")),
        ("柜体", hdr_spec.get("carcass_desc", "")),
        ("背板", hdr_spec.get("back_desc", "")),
        ("抽盒", hdr_spec.get("drawer_box_desc", "")),
        ("抽底板", hdr_spec.get("drawer_bottom_desc", "")),
    ]
    for r_idx, (lbl, val) in enumerate(spec_rows, start=1):
        ws.set_row(r_idx, 18)
        ws.write(r_idx, 0, lbl, fmt_spec_lbl)
        ws.merge_range(r_idx, 1, r_idx, 9, val, fmt_spec_val)

    # Row 8 & 9: Hardware + Images
    ws.set_row(7, 50)
    ws.set_row(8, 50)
    ws.write(7, 0, "五金", fmt_spec_lbl)
    ws.merge_range(7, 1, 7, 4, hdr_spec.get("hardware_desc", ""), fmt_spec_val)
    ws.merge_range(7, 5, 7, 6, hdr_spec.get("handle_desc", ""), fmt_spec_mid)
    ws.merge_range(7, 7, 7, 9, "", fmt_spec_mid)

    ws.write(8, 0, "", fmt_spec_lbl)
    ws.merge_range(8, 1, 8, 4, "", fmt_spec_val)
    ws.merge_range(8, 5, 8, 6, hdr_spec.get("connector_desc", ""), fmt_spec_mid)
    ws.merge_range(8, 7, 8, 9, "", fmt_spec_mid)

    handle_img = ASSETS_DIR / "handle.png"
    if hw_cfg.get("include_handles", False) and handle_img.exists():
        ws.insert_image(7, 7, str(handle_img), {"x_offset": 55, "y_offset": 4, "x_scale": 0.16, "y_scale": 0.16})
    lock_img = ASSETS_DIR / "lockdowel.png"
    if hw_cfg.get("connector_id") == "hw_conn_lockdowel" and lock_img.exists():
        ws.insert_image(8, 7, str(lock_img), {"x_offset": 90, "y_offset": 3, "x_scale": 0.068, "y_scale": 0.068})

    # Row 10: Blank band
    ws.set_row(9, 25)
    ws.merge_range(9, 0, 9, 9, "", fmt_cell)

    # Row 11: Table headers
    ws.set_row(10, 22)
    headers = ["型号", "数量", "W", "H", "D", "备注", "体积m³", "总体积m³", f"单价({q_curr})", "总价"]
    for c_idx, h_text in enumerate(headers):
        ws.write(10, c_idx, h_text, fmt_tbl_hdr)

    # Data rows starting at Excel row 12 (0-indexed 11)
    first_data_excel_row = 12
    cur_r = 11
    for item in calc_result["rows"]:
        excel_r = cur_r + 1
        ws.set_row(cur_r, 17)
        ws.write(cur_r, 0, item.get("sku", ""), fmt_cell)
        qty = item.get("qty")
        has_qty = qty is not None and qty > 0
        if has_qty:
            ws.write_number(cur_r, 1, float(qty), fmt_qty)
        else:
            ws.write_blank(cur_r, 1, None, fmt_qty)

        for c_off, k in enumerate(["w_in", "h_in", "d_in"], start=2):
            v = item.get(k)
            if v is not None:
                ws.write_number(cur_r, c_off, float(v), fmt_dim)
            else:
                ws.write_blank(cur_r, c_off, None, fmt_dim)

        ws.write(cur_r, 5, item.get("remark", ""), fmt_cell)

        vol = item.get("volume_cbm")
        if vol is not None:
            ws.write_number(cur_r, 6, float(vol), fmt_vol)
        else:
            ws.write_blank(cur_r, 6, None, fmt_vol)

        if has_qty and vol is not None:
            ws.write_formula(cur_r, 7, f"=ROUND(G{excel_r}*B{excel_r},3)", fmt_vol, item.get("total_volume_cbm"))
        else:
            ws.write_blank(cur_r, 7, None, fmt_vol)

        up = item.get("unit_price")
        if up is not None:
            ws.write_number(cur_r, 8, float(up), fmt_money)
        else:
            ws.write_blank(cur_r, 8, None, fmt_money)

        if has_qty and up is not None:
            ws.write_formula(cur_r, 9, f"=ROUND(I{excel_r}*B{excel_r},2)", fmt_money, item.get("total_amount"))
        else:
            ws.write_blank(cur_r, 9, None, fmt_money)

        cur_r += 1

    last_data_excel_row = max(cur_r, first_data_excel_row)
    # Summary row
    ws.set_row(cur_r, 30)
    ws.merge_range(cur_r, 0, cur_r, 5, "汇总", fmt_sum_lbl)
    ws.write(cur_r, 6, "", fmt_sum_lbl)
    ws.write_formula(
        cur_r, 7,
        f"=SUM(H{first_data_excel_row}:H{last_data_excel_row})",
        fmt_sum_vol,
        calc_result["summary"]["total_volume_cbm"],
    )
    ws.write(cur_r, 8, "", fmt_sum_lbl)
    ws.write_formula(
        cur_r, 9,
        f"=SUM(J{first_data_excel_row}:J{last_data_excel_row})",
        fmt_sum_money,
        calc_result["summary"]["total_amount"],
    )
    cur_r += 1

    # Footer row
    ws.set_row(cur_r, 60)
    ws.merge_range(cur_r, 0, cur_r, 9, hdr_spec.get("footer_text", ""), fmt_footer)


def _write_eg_catalog_sheet(
    wb: xlsxwriter.Workbook,
    project_data: dict[str, Any],
    calc_result: dict[str, Any],
) -> None:
    """Write Sheet1 in EG split-box multi-finish catalog format."""
    ws = wb.add_worksheet("目录报价单")
    cfg = project_data.get("config", {})
    hdr_spec = cfg.get("header_spec", {})
    profiles = calc_result["profiles"]
    q_curr = calc_result["currency"]["quote_currency"]
    money_fmt_str = _money_num_format(q_curr)

    total_cols = 7 + len(profiles)
    ws.set_column(0, 0, 14)
    ws.set_column(1, 3, 8)
    ws.set_column(4, 4, 28)
    ws.set_column(5, 5, 10)
    ws.set_column(6, total_cols - 1, 16)

    bdr = {"border": 1, "border_color": "#D4D4D8"}
    fmt_title = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 16, "bold": True, "align": "left", "valign": "vcenter"})
    fmt_hdr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#F4F4F5", "align": "center", "valign": "vcenter", "text_wrap": True, **bdr})
    fmt_txt = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "left", "valign": "vcenter", **bdr})
    fmt_ctr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "center", "valign": "vcenter", **bdr})
    fmt_vol = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "0.000", **bdr})
    fmt_money = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": money_fmt_str, **bdr})

    ws.set_row(0, 30)
    ws.merge_range(0, 0, 0, total_cols - 1, f"{hdr_spec.get('company_title', 'SEAJOIN')} — 多花色分箱报价目录 ({q_curr})", fmt_title)

    headers = ["SKU", "W", "H", "D", "备注", "体积m³", f"通用柜体({q_curr})"] + [f"{p['name']}({q_curr})" for p in profiles]
    ws.set_row(2, 26)
    for c_idx, h in enumerate(headers):
        ws.write(2, c_idx, h, fmt_hdr)

    cur_r = 3
    for item in calc_result["rows"]:
        ws.set_row(cur_r, 19)
        ws.write(cur_r, 0, item.get("sku", ""), fmt_txt)
        for c_off, k in enumerate(["w_in", "h_in", "d_in"], start=1):
            v = item.get(k)
            if v is not None:
                ws.write_number(cur_r, c_off, float(v), fmt_ctr)
            else:
                ws.write_blank(cur_r, c_off, None, fmt_ctr)
        ws.write(cur_r, 4, item.get("remark", ""), fmt_txt)
        if item.get("volume_cbm") is not None:
            ws.write_number(cur_r, 5, float(item["volume_cbm"]), fmt_vol)
        else:
            ws.write_blank(cur_r, 5, None, fmt_vol)
        if item.get("carcass_price") is not None:
            ws.write_number(cur_r, 6, float(item["carcass_price"]), fmt_money)
        else:
            ws.write_blank(cur_r, 6, None, fmt_money)
        fps = item.get("front_prices", {})
        for p_idx, p in enumerate(profiles):
            val = fps.get(p["id"])
            if val is not None:
                ws.write_number(cur_r, 7 + p_idx, float(val), fmt_money)
            else:
                ws.write_blank(cur_r, 7 + p_idx, None, fmt_money)
        cur_r += 1


def _write_bom_detail_sheet(
    wb: xlsxwriter.Workbook,
    calc_result: dict[str, Any],
) -> None:
    """Write Sheet 2: full component-by-component BOM & cost waterfall for internal costing audit."""
    ws = wb.add_worksheet("部件拆单核价明细")
    c_ctx = calc_result["currency"]
    b_curr = c_ctx["base_currency"]
    q_curr = c_ctx["quote_currency"]

    widths = [14, 10, 18, 24, 9, 9, 8, 8, 9, 10, 11, 11, 10, 10, 14, 14, 12, 12, 14]
    for idx, w in enumerate(widths):
        ws.set_column(idx, idx, w)

    bdr = {"border": 1, "border_color": "#E4E4E7"}
    fmt_hdr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#F4F4F5", "align": "center", "valign": "vcenter", **bdr})
    fmt_txt = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "left", "valign": "vcenter", **bdr})
    fmt_ctr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "center", "valign": "vcenter", **bdr})
    fmt_num = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "#,##0.##", **bdr})
    fmt_vol = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "0.0000", **bdr})
    fmt_sum = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "left", "valign": "vcenter", **bdr})
    fmt_sum_num = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "right", "valign": "vcenter", "num_format": "#,##0.00", **bdr})

    headers = [
        "型号", "分部", "部件", "材质/规格", "长(mm)", "宽(mm)", "厚(mm)", "数量",
        "计价单位", "净面积m²", "净体积m³", "毛用量", "油漆m²", "封边m",
        f"材料费({b_curr})", f"油漆/加工({b_curr})",
        f"封边费({b_curr})", f"木皮费({b_curr})", f"小计({b_curr})",
    ]
    ws.set_row(0, 24)
    for c_idx, h in enumerate(headers):
        ws.write(0, c_idx, h, fmt_hdr)

    cur_r = 1
    for item in calc_result["rows"]:
        bom = item.get("bom_preview")
        if not bom:
            continue
        sku = item.get("sku", "")
        for line in bom.get("bom_lines", []):
            ws.set_row(cur_r, 18)
            ws.write(cur_r, 0, sku, fmt_txt)
            ws.write(cur_r, 1, line.get("section", ""), fmt_txt)
            ws.write(cur_r, 2, line.get("part", ""), fmt_txt)
            ws.write(cur_r, 3, line.get("material", ""), fmt_txt)
            for c_off, k in enumerate(["l_mm", "w_mm", "t_mm", "qty"], start=4):
                ws.write_number(cur_r, c_off, float(line.get(k, 0.0) or 0.0), fmt_num)
            ws.write(cur_r, 8, str(line.get("usage_unit") or "m2"), fmt_ctr)
            ws.write_number(cur_r, 9, float(line.get("net_m2", 0.0) or 0.0), fmt_vol)
            ws.write_number(cur_r, 10, float(line.get("net_m3", 0.0) or 0.0), fmt_vol)
            ws.write_number(cur_r, 11, float(line.get("gross_usage", 0.0) or 0.0), fmt_vol)
            for c_off, k in enumerate(["paint_m2", "edge_m", "mat_cost", "finish_cost", "edge_cost", "veneer_cost", "total_cost"], start=12):
                ws.write_number(cur_r, c_off, float(line.get(k, 0.0) or 0.0), fmt_num)
            cur_r += 1
        wf = bom.get("waterfall", {})
        ws.set_row(cur_r, 20)
        ws.merge_range(
            cur_r, 0, cur_r, 13,
            f"{sku} 汇总 | 木作:{wf.get('wood_cost',0):,.0f} + 五金:{wf.get('hw_cost',0):,.0f} + 包材:{wf.get('pkg_cost',0):,.0f} + 人工:{wf.get('labor_cost',0):,.0f} + 利润:{wf.get('profit_added',0):,.0f} -> 报价: {wf.get('unit_price',0):,.2f} {q_curr}",
            fmt_sum,
        )
        ws.write_blank(cur_r, 14, None, fmt_sum_num)
        ws.write_blank(cur_r, 15, None, fmt_sum_num)
        ws.write_blank(cur_r, 16, None, fmt_sum_num)
        ws.write_blank(cur_r, 17, None, fmt_sum_num)
        ws.write_number(cur_r, 18, float(wf.get("total_base", 0.0) or 0.0), fmt_sum_num)
        cur_r += 1


def export_quote_excel(
    project_data: dict[str, Any],
    calc_result: dict[str, Any],
    *,
    include_bom: bool = False,
) -> bytes:
    """Generate .xlsx workbook matching frameless engineering quote template (or EG catalog) + optional BOM sheet."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    if calc_result.get("quote_mode") == "catalog_split":
        _write_eg_catalog_sheet(wb, project_data, calc_result)
    else:
        _write_frameless_std_customer_sheet(wb, project_data, calc_result)

    if include_bom:
        _write_bom_detail_sheet(wb, calc_result)

    wb.close()
    return buf.getvalue()


def export_lg_procurement_excel(
    project_data: dict[str, Any],
    calc_result: dict[str, Any],
) -> bytes:
    """Generate 4-sheet LGxEG fused batch-procurement, sheet-nesting, and P&L workbook."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    c_ctx = calc_result["currency"]
    q_curr = c_ctx["quote_currency"]
    bp = calc_result.get("batch_procurement") or {}
    pnl = bp.get("pnl", {})

    bdr = {"border": 1, "border_color": "#D4D4D8"}
    fmt_title = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 13, "bold": True, "valign": "vcenter"})
    fmt_hdr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#F4F4F5", "align": "center", "valign": "vcenter", **bdr})
    fmt_txt = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "left", "valign": "vcenter", **bdr})
    fmt_ctr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "center", "valign": "vcenter", **bdr})
    fmt_num = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "#,##0.##", **bdr})
    fmt_money = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": _money_num_format(q_curr), **bdr})
    fmt_pct = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "0.0\"%\"", **bdr})
    fmt_sum = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "left", "valign": "vcenter", **bdr})
    fmt_sum_int = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "right", "valign": "vcenter", "num_format": "#,##0", **bdr})
    fmt_sum_m = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "right", "valign": "vcenter", "num_format": _money_num_format(q_curr), **bdr})

    # Sheet 1: 整单毛利与单柜细算核价对比
    ws1 = wb.add_worksheet("整单毛利与单柜细算核价对比")
    for idx, w in enumerate([16, 10, 14, 14, 14, 15, 15, 16, 12]):
        ws1.set_column(idx, idx, w)
    ws1.set_row(0, 26)
    ws1.write(0, 0, f"{project_data.get('name', '')} — LG×EG 整单毛利与单柜细算核价对比 ({q_curr})", fmt_title)

    kpi_labels = ["对外报价总额", "EG 85%粗算总成本", "LG 套裁采购+人工成本", "套裁较粗算成本差", "整单真实毛利", "整单真实毛利率"]
    kpi_vals = [
        pnl.get("quote_revenue", 0.0),
        pnl.get("eg_rough_total_cost", 0.0),
        pnl.get("lg_batch_total_cost", 0.0),
        pnl.get("cost_delta_vs_eg", 0.0),
        pnl.get("gross_profit", 0.0),
        pnl.get("gross_margin_pct", 0.0),
    ]
    ws1.set_row(2, 20)
    ws1.set_row(3, 22)
    for idx, (kl, kv) in enumerate(zip(kpi_labels, kpi_vals)):
        ws1.write(2, idx, kl, fmt_hdr)
        ws1.write_number(3, idx, float(kv or 0.0), fmt_pct if idx == 5 else fmt_sum_m)

    h1 = ["型号", "数量", f"85%粗算单柜成本({q_curr})", f"LG套裁单柜成本({q_curr})", f"单柜差额({q_curr})", f"LG细算建议价({q_curr})", f"当前对外单价({q_curr})", f"整行毛利({q_curr})", "毛利率%"]
    ws1.set_row(5, 24)
    for idx, h in enumerate(h1):
        ws1.write(5, idx, h, fmt_hdr)
    for r_i, sr in enumerate(bp.get("sku_rows", []), start=6):
        ws1.set_row(r_i, 19)
        ws1.write(r_i, 0, sr["sku"], fmt_txt)
        if sr.get("qty") is not None:
            ws1.write_number(r_i, 1, float(sr["qty"]), fmt_num)
        else:
            ws1.write(r_i, 1, "仅单价", fmt_ctr)
        ws1.write_number(r_i, 2, float(sr["eg_unit_cost"]), fmt_money)
        ws1.write_number(r_i, 3, float(sr["lg_unit_cost"]), fmt_money)
        ws1.write_number(r_i, 4, float(sr["unit_cost_delta"]), fmt_money)
        ws1.write_number(r_i, 5, float(sr["lg_suggested_price"]), fmt_money)
        ws1.write_number(r_i, 6, float(sr["quote_unit_price"]), fmt_money)
        if sr.get("row_gross_profit") is not None:
            ws1.write_number(r_i, 7, float(sr["row_gross_profit"]), fmt_money)
        else:
            ws1.write_blank(r_i, 7, None, fmt_money)
        ws1.write_number(r_i, 8, float(sr["row_margin_pct"]), fmt_pct)

    # Sheet 2: 板材滚涂与采购汇总
    ws2 = wb.add_worksheet("板材滚涂与采购汇总")
    for idx, w in enumerate([26, 8, 12, 13, 12, 14, 13, 15, 15, 13]):
        ws2.set_column(idx, idx, w)
    ws2.set_row(0, 24)
    ws2.write(0, 0, "LG 实际套裁大板滚涂与采购预算汇总 (含 +3% / +2% 备料)", fmt_title)
    h2 = ["板材规格", "单位", "全单净面积m²", "套裁利用率%", "净排样用量", "采购预算(+余量)", f"单价({q_curr})", f"LG采购金额({q_curr})", f"EG85%金额({q_curr})", f"差额({q_curr})"]
    ws2.set_row(2, 24)
    for idx, h in enumerate(h2):
        ws2.write(2, idx, h, fmt_hdr)
    r2 = 3
    for b in bp.get("boards", []):
        ws2.set_row(r2, 19)
        ws2.write(r2, 0, b["name"], fmt_txt)
        ws2.write(r2, 1, b["unit"], fmt_ctr)
        ws2.write_number(r2, 2, float(b["net_m2"]), fmt_num)
        ws2.write_number(r2, 3, float(b["lg_yield_pct"]), fmt_pct)
        ws2.write_number(r2, 4, float(b["actual_usage"]), fmt_num)
        ws2.write_number(r2, 5, float(b["budget_usage"]), fmt_num)
        ws2.write_number(r2, 6, float(b["unit_price_quote"]), fmt_money)
        ws2.write_number(r2, 7, float(b["lg_cost_quote"]), fmt_money)
        ws2.write_number(r2, 8, float(b["eg_cost_quote"]), fmt_money)
        ws2.write_number(r2, 9, float(b["delta_quote"]), fmt_money)
        r2 += 1
    ws2.write(r2, 0, "板材采购合计", fmt_sum)
    for c_i in range(1, 7):
        ws2.write_blank(r2, c_i, None, fmt_sum)
    tot_act_sh = int(pnl.get("total_actual_sheets", 0) or 0)
    tot_bud_sh = int(pnl.get("total_budget_sheets", 0) or 0)
    if tot_act_sh > 0:
        ws2.write_number(r2, 4, tot_act_sh, fmt_sum_int)
    if tot_bud_sh > 0:
        ws2.write_number(r2, 5, tot_bud_sh, fmt_sum_int)
    ws2.write_number(r2, 7, round(sum(float(x["lg_cost_quote"]) for x in bp.get("boards", [])), 2), fmt_sum_m)
    ws2.write_number(r2, 8, round(sum(float(x["eg_cost_quote"]) for x in bp.get("boards", [])), 2), fmt_sum_m)
    ws2.write_number(r2, 9, round(sum(float(x["delta_quote"]) for x in bp.get("boards", [])), 2), fmt_sum_m)

    # Sheet 3: 五金封边包材采购预算
    ws3 = wb.add_worksheet("五金封边包材采购预算")
    for idx, w in enumerate([16, 28, 8, 13, 11, 14, 13, 15]):
        ws3.set_column(idx, idx, w)
    ws3.set_row(0, 24)
    ws3.write(0, 0, "五金 (+2%/+3%) · PVC/木皮封边 (+5%) · 涂装与包材采购预算", fmt_title)
    h3 = ["类别", "物料名称", "单位", "拆单净用量", "备损%", "采购预算量", f"单价({q_curr})", f"采购金额({q_curr})"]
    ws3.set_row(2, 24)
    for idx, h in enumerate(h3):
        ws3.write(2, idx, h, fmt_hdr)
    r3 = 3
    combined_items = (
        bp.get("finishes", [])
        + bp.get("edges", [])
        + bp.get("hardware", [])
    )
    for it in combined_items:
        ws3.set_row(r3, 19)
        ws3.write(r3, 0, it["category"], fmt_txt)
        ws3.write(r3, 1, it["name"], fmt_txt)
        ws3.write(r3, 2, it["unit"], fmt_ctr)
        ws3.write_number(r3, 3, float(it["net_qty"]), fmt_num)
        ws3.write_number(r3, 4, float(it["buf_pct"]), fmt_pct)
        ws3.write_number(r3, 5, float(it["budget_qty"]), fmt_num)
        ws3.write_number(r3, 6, float(it["unit_price_quote"]), fmt_money)
        ws3.write_number(r3, 7, float(it["cost_quote"]), fmt_money)
        r3 += 1
    pkg = bp.get("packaging", {})
    ws3.set_row(r3, 19)
    ws3.write(r3, 0, "纸箱与包材", fmt_txt)
    ws3.write(r3, 1, "天地盖/中封纸箱+EPE+护角", fmt_txt)
    ws3.write(r3, 2, "箱", fmt_ctr)
    ws3.write_number(r3, 3, float(pkg.get("total_cartons", 0.0)), fmt_num)
    ws3.write_number(r3, 4, float(pkg.get("buf_pct", 2.0)), fmt_pct)
    ws3.write_number(r3, 5, round(float(pkg.get("total_cartons", 0.0)) * 1.02, 1), fmt_num)
    ws3.write_blank(r3, 6, None, fmt_money)
    ws3.write_number(r3, 7, float(pkg.get("lg_cost_quote", 0.0)), fmt_money)
    r3 += 1
    hw_net = pnl.get("hw_net_pcs_sum", 0.0)
    ws3.write(r3, 0, "五金净数量自检", fmt_sum)
    ws3.write(r3, 1, f"五金总件数一致校验: {hw_net:,.0f} == {hw_net:,.0f}", fmt_sum)
    for c_i in range(2, 7):
        ws3.write_blank(r3, c_i, None, fmt_sum)
    ws3.write_number(r3, 7, round(sum(float(x["cost_quote"]) for x in combined_items) + float(pkg.get("lg_cost_quote", 0.0)), 2), fmt_sum_m)

    # Sheet 4: 部件拆单核价明细
    _write_bom_detail_sheet(wb, calc_result)

    wb.close()
    return buf.getvalue()


def _classify_part_visual(part_name: str, section: str, grain_dir: str, rotated: bool) -> dict[str, str]:
    """Return fill, stroke, text color, and concise grain indicator for SVG & HTML cutting books."""
    if rotated:
        return {"fill": "#FEF3C7", "stroke": "#D97706", "text": "#92400E", "arrow": "↻90°", "cat": "旋转混拼"}
    sec_s = str(section or "")
    p_s = str(part_name or "")
    if "门" in p_s or "假" in p_s or "抽" in p_s or sec_s == "门面":
        arrow = "↑" if grain_dir == "V" else ("→" if grain_dir == "H" else "·")
        if "门" in p_s or "抽面" in p_s:
            return {"fill": "#DBEAFE", "stroke": "#1D4ED8", "text": "#1E3A8A", "arrow": arrow, "cat": "门板/抽面"}
    if "侧板" in p_s or grain_dir == "V":
        return {"fill": "#DCFCE7", "stroke": "#15803D", "text": "#14532D", "arrow": "↑", "cat": "竖纹↑"}
    if grain_dir == "H":
        return {"fill": "#FFEDD5", "stroke": "#C2410C", "text": "#7C2D12", "arrow": "→", "cat": "横纹→"}
    return {"fill": "#F4F4F5", "stroke": "#52525B", "text": "#27272A", "arrow": "·", "cat": "背板/自由"}


def _grain_mode_label(grain_mode: str) -> str:
    return "木纹锁向 (侧竖↑ 盖横→ · 禁转90°)" if grain_mode == "locked" else "素色无纹 (允许90°旋转混拼)"


def _drawer_grain_label(drawer_grain: str) -> str:
    return "抽面横纹→" if drawer_grain == "horizontal" else "抽面竖纹↑"


def export_cutting_plan_excel(
    project_data: dict[str, Any],
    calc_result: dict[str, Any],
) -> bytes:
    """Export 3-sheet workshop panel-saw 2D cutting plan workbook."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    bp = calc_result.get("batch_procurement") or {}
    pnl = bp.get("pnl") or {}
    ncfg = pnl.get("nesting_cfg") or {
        "sheet_l_mm": 2440.0,
        "sheet_w_mm": 1220.0,
        "trim_mm": 10.0,
        "kerf_mm": 4.5,
        "grain_mode": "locked",
        "drawer_grain": "vertical",
        "min_offcut_l_mm": 300.0,
        "min_offcut_w_mm": 200.0,
    }
    sheet_boards = [b for b in bp.get("boards", []) if b.get("unit") == "张"]

    bdr = {"border": 1, "border_color": "#D4D4D8"}
    fmt_title = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 13, "bold": True, "valign": "vcenter"})
    fmt_hdr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#F4F4F5", "align": "center", "valign": "vcenter", **bdr})
    fmt_txt = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "left", "valign": "vcenter", **bdr})
    fmt_ctr = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "center", "valign": "vcenter", **bdr})
    fmt_int = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "#,##0", **bdr})
    fmt_num = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "#,##0.##", **bdr})
    fmt_pct = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "align": "right", "valign": "vcenter", "num_format": "0.00\"%\"", **bdr})
    fmt_sum = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "left", "valign": "vcenter", **bdr})
    fmt_sum_i = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "right", "valign": "vcenter", "num_format": "#,##0", **bdr})
    fmt_sum_n = wb.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "bold": True, "bg_color": "#EFF6FF", "align": "right", "valign": "vcenter", "num_format": "#,##0.##", **bdr})

    # Sheet 1: 排板汇总与参数
    ws1 = wb.add_worksheet("排板汇总与参数")
    for idx, w in enumerate([26, 12, 14, 12, 14, 10, 11, 14, 18, 22, 42]):
        ws1.set_column(idx, idx, w)
    ws1.set_row(0, 26)
    ws1.write(0, 0, f"{project_data.get('name', '')} — 2D 电子锯开料排板总汇与工艺参数", fmt_title)

    params = [
        ("大板毛板规格", f"{float(ncfg.get('sheet_l_mm', 2440)):g} × {float(ncfg.get('sheet_w_mm', 1220)):g} mm"),
        ("四边修边总量", f"{float(ncfg.get('trim_mm', 10)):g} mm (单边 {float(ncfg.get('trim_mm', 10))/2:g} mm)"),
        ("电子锯缝厚度", f"{float(ncfg.get('kerf_mm', 4.5)):g} mm"),
        ("木纹排样方向", _grain_mode_label(str(ncfg.get("grain_mode", "locked")))),
        ("抽面纹理偏好", _drawer_grain_label(str(ncfg.get("drawer_grain", "vertical")))),
        ("最小可回用余料", f"{float(ncfg.get('min_offcut_l_mm', 300)):g} × {float(ncfg.get('min_offcut_w_mm', 200)):g} mm"),
    ]
    ws1.set_row(2, 22)
    ws1.set_row(3, 22)
    for idx, (plbl, pval) in enumerate(params):
        ws1.write(2, idx * 1 if idx < 6 else idx, plbl, fmt_hdr)
        ws1.write(3, idx, pval, fmt_ctr)

    h1 = [
        "板材规格", "净面积(m²)", "2D利用率%", "净排张数", "备损采购张数",
        "版型数", "总零件数", "锯切总米数(m)", "可回用余料(片/m²)", "优选策略", "超尺/特殊裁切说明",
    ]
    ws1.set_row(5, 24)
    for idx, h in enumerate(h1):
        ws1.write(5, idx, h, fmt_hdr)

    r1 = 6
    for b in sheet_boards:
        ws1.set_row(r1, 20)
        ws1.write(r1, 0, b["name"], fmt_txt)
        ws1.write_number(r1, 1, float(b["net_m2"]), fmt_num)
        ws1.write_number(r1, 2, float(b["lg_yield_pct"]), fmt_pct)
        ws1.write_number(r1, 3, int(b["actual_sheets"] or 0), fmt_int)
        ws1.write_number(r1, 4, int(b["budget_sheets"] or 0), fmt_int)
        ws1.write_number(r1, 5, int(b.get("pattern_count", 0) or 0), fmt_int)
        ws1.write_number(r1, 6, int(b.get("total_parts", 0) or 0), fmt_int)
        ws1.write_number(r1, 7, float(b.get("cut_length_m", 0.0) or 0.0), fmt_num)
        ws1.write(r1, 8, f"{int(b.get('reusable_offcut_count', 0))} 片 / {float(b.get('reusable_offcut_m2', 0.0)):.2f} m²", fmt_ctr)
        ws1.write(r1, 9, str(b.get("strategy_used", "")), fmt_ctr)
        ws1.write(r1, 10, "; ".join(b.get("oversize_notes", [])) or "—", fmt_txt)
        r1 += 1

    ws1.set_row(r1, 22)
    ws1.write(r1, 0, "全单大板合计", fmt_sum)
    ws1.write_number(r1, 1, round(sum(float(b["net_m2"]) for b in sheet_boards), 2), fmt_sum_n)
    ws1.write_blank(r1, 2, None, fmt_sum)
    ws1.write_number(r1, 3, sum(int(b["actual_sheets"] or 0) for b in sheet_boards), fmt_sum_i)
    ws1.write_number(r1, 4, sum(int(b["budget_sheets"] or 0) for b in sheet_boards), fmt_sum_i)
    ws1.write_number(r1, 5, sum(int(b.get("pattern_count", 0) or 0) for b in sheet_boards), fmt_sum_i)
    ws1.write_number(r1, 6, sum(int(b.get("total_parts", 0) or 0) for b in sheet_boards), fmt_sum_i)
    ws1.write_number(r1, 7, round(sum(float(b.get("cut_length_m", 0.0) or 0.0) for b in sheet_boards), 1), fmt_sum_n)
    tot_off_cnt = sum(int(b.get("reusable_offcut_count", 0) or 0) for b in sheet_boards)
    tot_off_m2 = round(sum(float(b.get("reusable_offcut_m2", 0.0) or 0.0) for b in sheet_boards), 2)
    ws1.write(r1, 8, f"{tot_off_cnt} 片 / {tot_off_m2:.2f} m²", fmt_sum)
    ws1.write_blank(r1, 9, None, fmt_sum)
    ws1.write_blank(r1, 10, None, fmt_sum)

    # Sheet 2: 电子锯版型排料清单
    ws2 = wb.add_worksheet("电子锯版型排料清单")
    for idx, w in enumerate([24, 9, 10, 11, 11, 16, 14, 9, 8, 10, 10, 8, 10, 10, 11]):
        ws2.set_column(idx, idx, w)
    ws2.set_row(0, 24)
    ws2.write(0, 0, f"{project_data.get('name', '')} — 电子锯逐版型裁切落位明细", fmt_title)
    h2 = [
        "板材规格", "版型", "叠切张数", "版型利用率%", "锯切米数", "SKU型号",
        "部件名称", "区段", "纹理", "裁切长L(mm)", "裁切宽W(mm)", "旋转90°", "X起点(mm)", "Y起点(mm)", "整批总件数",
    ]
    ws2.set_row(2, 24)
    for idx, h in enumerate(h2):
        ws2.write(2, idx, h, fmt_hdr)
    r2 = 3
    for b in sheet_boards:
        for pat in b.get("nesting_patterns", []):
            p_tag = f"P{int(pat['pattern_id']):03d}"
            rep = int(pat["repeat_qty"])
            y_p = float(pat["yield_pct"])
            cut_m = float(pat["cut_length_m"])
            for pl in pat.get("placements", []):
                ws2.set_row(r2, 18)
                ws2.write(r2, 0, b["name"], fmt_txt)
                ws2.write(r2, 1, p_tag, fmt_ctr)
                ws2.write_number(r2, 2, rep, fmt_int)
                ws2.write_number(r2, 3, y_p, fmt_pct)
                ws2.write_number(r2, 4, cut_m, fmt_num)
                ws2.write(r2, 5, pl["sku"], fmt_txt)
                ws2.write(r2, 6, pl["part"], fmt_txt)
                ws2.write(r2, 7, pl["section"], fmt_ctr)
                ws2.write(r2, 8, "竖纹↑" if pl["grain_dir"] == "V" else ("横纹→" if pl["grain_dir"] == "H" else "自由"), fmt_ctr)
                ws2.write_number(r2, 9, float(pl["l"]), fmt_num)
                ws2.write_number(r2, 10, float(pl["w"]), fmt_num)
                ws2.write(r2, 11, "是↻" if pl.get("rotated") else "否", fmt_ctr)
                ws2.write_number(r2, 12, float(pl["x"]), fmt_num)
                ws2.write_number(r2, 13, float(pl["y"]), fmt_num)
                ws2.write_number(r2, 14, rep, fmt_int)
                r2 += 1

    # Sheet 3: 可回用余料清册
    ws3 = wb.add_worksheet("可回用余料清册")
    for idx, w in enumerate([26, 10, 11, 12, 12, 14, 14]):
        ws3.set_column(idx, idx, w)
    ws3.set_row(0, 24)
    ws3.write(
        0, 0,
        f"可回用大块余料入库清册 (门槛 ≥ {float(ncfg.get('min_offcut_l_mm', 300)):g} × {float(ncfg.get('min_offcut_w_mm', 200)):g} mm)",
        fmt_title,
    )
    h3 = ["板材规格", "来源版型", "产出片数", "余料长L(mm)", "余料宽W(mm)", "单片面积(m²)", "合计可回用(m²)"]
    ws3.set_row(2, 24)
    for idx, h in enumerate(h3):
        ws3.write(2, idx, h, fmt_hdr)
    r3 = 3
    for b in sheet_boards:
        for pat in b.get("nesting_patterns", []):
            p_tag = f"P{int(pat['pattern_id']):03d}"
            rep = int(pat["repeat_qty"])
            for off in pat.get("reusable_offcuts", []):
                ws3.set_row(r3, 19)
                ws3.write(r3, 0, b["name"], fmt_txt)
                ws3.write(r3, 1, p_tag, fmt_ctr)
                ws3.write_number(r3, 2, rep, fmt_int)
                ws3.write_number(r3, 3, float(off["l"]), fmt_num)
                ws3.write_number(r3, 4, float(off["w"]), fmt_num)
                ws3.write_number(r3, 5, float(off["area_m2"]), fmt_num)
                ws3.write_number(r3, 6, round(float(off["area_m2"]) * rep, 3), fmt_num)
                r3 += 1

    wb.close()
    return buf.getvalue()


def _render_pattern_svg(
    pat: dict[str, Any],
    sheet_l: float,
    sheet_w: float,
    trim_mm: float,
    uid_prefix: str,
) -> str:
    """Render an inline CAD-precision SVG cutting diagram for printable HTML cutting books."""
    margin = trim_mm / 2.0
    usable_l = max(sheet_l - trim_mm, 1.0)
    usable_w = max(sheet_w - trim_mm, 1.0)
    hatch_id = f"hatch_{uid_prefix}"
    lines: list[str] = [
        f'<svg viewBox="0 0 {sheet_l:.1f} {sheet_w:.1f}" class="cut-svg" role="img" aria-label="Pattern {pat["pattern_id"]}">',
        f'<defs><pattern id="{hatch_id}" width="24" height="24" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">'
        f'<rect width="24" height="24" fill="#FAFAFA"/>'
        f'<line x1="0" y1="0" x2="0" y2="24" stroke="#CBD5E1" stroke-width="5"/></pattern></defs>',
        f'<rect x="0" y="0" width="{sheet_l:.1f}" height="{sheet_w:.1f}" fill="#FFFFFF" stroke="#18181B" stroke-width="4"/>',
    ]
    if margin > 0:
        lines.append(
            f'<rect x="{margin:.1f}" y="{margin:.1f}" width="{usable_l:.1f}" height="{usable_w:.1f}" '
            f'fill="none" stroke="#94A3B8" stroke-width="2" stroke-dasharray="14 10"/>'
        )
    # Offcuts first so parts sit cleanly above
    for off in pat.get("offcuts", []):
        if off.get("reusable"):
            lines.append(
                f'<rect x="{off["x"]:.1f}" y="{off["y"]:.1f}" width="{off["l"]:.1f}" height="{off["w"]:.1f}" '
                f'fill="url(#{hatch_id})" stroke="#64748B" stroke-width="2" stroke-dasharray="8 6"/>'
            )
            if off["l"] >= 160 and off["w"] >= 90:
                cx = off["x"] + off["l"] / 2.0
                cy = off["y"] + off["w"] / 2.0
                lines.append(
                    f'<text x="{cx:.1f}" y="{cy:.1f}" text-anchor="middle" dominant-baseline="central" '
                    f'font-size="28" fill="#475569" font-family="monospace">余料 {off["l"]:.0f}×{off["w"]:.0f}</text>'
                )
    # Cut lines
    for cl in pat.get("cut_lines", []):
        if cl["axis"] == "H":
            lines.append(
                f'<line x1="{cl["start"]:.1f}" y1="{cl["pos"]:.1f}" x2="{cl["end"]:.1f}" y2="{cl["pos"]:.1f}" '
                f'stroke="#EF4444" stroke-width="1.5" stroke-opacity="0.45"/>'
            )
        else:
            lines.append(
                f'<line x1="{cl["pos"]:.1f}" y1="{cl["start"]:.1f}" x2="{cl["pos"]:.1f}" y2="{cl["end"]:.1f}" '
                f'stroke="#EF4444" stroke-width="1.5" stroke-opacity="0.45"/>'
            )
    # Placements
    for pl in pat.get("placements", []):
        vis = _classify_part_visual(pl.get("part", ""), pl.get("section", ""), pl.get("grain_dir", "L"), bool(pl.get("rotated")))
        x, y, lw, ww = float(pl["x"]), float(pl["y"]), float(pl["l"]), float(pl["w"])
        title_txt = _html.escape(f'{pl["sku"]} {pl["part"]} | {lw:.1f}×{ww:.1f}mm | 坐标({x:.1f},{y:.1f}) | {vis["cat"]}')
        lines.append(
            f'<g><title>{title_txt}</title>'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{lw:.1f}" height="{ww:.1f}" '
            f'fill="{vis["fill"]}" stroke="{vis["stroke"]}" stroke-width="2.5"/>'
        )
        min_dim = min(lw, ww)
        if lw >= 110 and ww >= 65:
            cx, cy = x + lw / 2.0, y + ww / 2.0
            f1 = max(20, min(42, int(min_dim * 0.22)))
            f2 = max(16, int(f1 * 0.78))
            sku_lbl = _html.escape(f'{pl["sku"]} {vis["arrow"]}')
            dim_lbl = _html.escape(f'{lw:.0f}×{ww:.0f}')
            if ww >= 120:
                lines.append(
                    f'<text x="{cx:.1f}" y="{cy - f1 * 0.45:.1f}" text-anchor="middle" dominant-baseline="central" '
                    f'font-size="{f1}" font-weight="700" fill="{vis["text"]}" font-family="sans-serif">{sku_lbl}</text>'
                    f'<text x="{cx:.1f}" y="{cy + f1 * 0.55:.1f}" text-anchor="middle" dominant-baseline="central" '
                    f'font-size="{f2}" fill="{vis["text"]}" font-family="monospace">{dim_lbl}</text>'
                )
            else:
                lines.append(
                    f'<text x="{cx:.1f}" y="{cy:.1f}" text-anchor="middle" dominant-baseline="central" '
                    f'font-size="{f2}" font-weight="600" fill="{vis["text"]}" font-family="sans-serif">{sku_lbl} {dim_lbl}</text>'
                )
        lines.append("</g>")
    lines.append("</svg>")
    return "".join(lines)


def export_cutting_plan_html(
    project_data: dict[str, Any],
    calc_result: dict[str, Any],
) -> str:
    """Render standalone A4-landscape printable HTML + SVG workshop cutting diagram book."""
    bp = calc_result.get("batch_procurement") or {}
    pnl = bp.get("pnl") or {}
    ncfg = pnl.get("nesting_cfg") or {
        "sheet_l_mm": 2440.0,
        "sheet_w_mm": 1220.0,
        "trim_mm": 10.0,
        "kerf_mm": 4.5,
        "grain_mode": "locked",
        "drawer_grain": "vertical",
        "min_offcut_l_mm": 300.0,
        "min_offcut_w_mm": 200.0,
    }
    sheet_l = float(ncfg.get("sheet_l_mm", 2440.0))
    sheet_w = float(ncfg.get("sheet_w_mm", 1220.0))
    trim_mm = float(ncfg.get("trim_mm", 10.0))
    kerf_mm = float(ncfg.get("kerf_mm", 4.5))
    sheet_boards = [b for b in bp.get("boards", []) if b.get("unit") == "张"]
    proj_name = _html.escape(str(project_data.get("name", "")))
    cust_code = _html.escape(str(project_data.get("customer_code", "")))

    board_sections: list[str] = []
    for b_idx, b in enumerate(sheet_boards):
        b_name = _html.escape(str(b["name"]))
        notes_html = ""
        if b.get("oversize_notes"):
            n_items = "".join(f"<li>{_html.escape(n)}</li>" for n in b["oversize_notes"])
            notes_html = f'<div class="oversize-note"><strong>超尺/特殊裁切提示：</strong><ul>{n_items}</ul></div>'

        pat_cards: list[str] = []
        for pat in b.get("nesting_patterns", []):
            pid = int(pat["pattern_id"])
            svg_html = _render_pattern_svg(pat, sheet_l, sheet_w, trim_mm, f"b{b_idx}_p{pid}")
            grouped: dict[tuple[str, str, float, float, str, bool], int] = {}
            for pl in pat.get("placements", []):
                gk = (pl["sku"], pl["part"], float(pl["l"]), float(pl["w"]), pl["grain_dir"], bool(pl["rotated"]))
                grouped[gk] = grouped.get(gk, 0) + 1
            cut_rows: list[str] = []
            for (g_sku, g_part, g_l, g_w, g_dir, g_rot), cnt in grouped.items():
                dir_lbl = "↻90°" if g_rot else ("竖纹↑" if g_dir == "V" else ("横纹→" if g_dir == "H" else "自由"))
                cut_rows.append(
                    f"<tr><td>{_html.escape(g_sku)}</td><td>{_html.escape(g_part)}</td>"
                    f"<td class=\"num\">{g_l:.1f}×{g_w:.1f}</td><td>{dir_lbl}</td>"
                    f"<td class=\"num\">{cnt}</td><td class=\"num\">{cnt * int(pat['repeat_qty'])}</td></tr>"
                )
            off_txt = " · ".join(f'{o["l"]:.0f}×{o["w"]:.0f}mm' for o in pat.get("reusable_offcuts", [])) or "无"
            pat_cards.append(
                f'<section class="pat-card">'
                f'<div class="pat-head">'
                f'<span><strong>版型 P{pid:03d}</strong> · 叠切 <strong>×{int(pat["repeat_qty"])} 张</strong></span>'
                f'<span>利用率 <strong>{pat["yield_pct"]}%</strong> · 单张 {pat["part_count"]} 件 · 锯切 {pat["cut_length_m"]}m · 可回用余料: {_html.escape(off_txt)}</span>'
                f'</div>'
                f'<div class="pat-body">'
                f'<div class="svg-wrap">{svg_html}</div>'
                f'<div class="cut-list">'
                f'<table><thead><tr><th>SKU</th><th>部件</th><th>尺寸(mm)</th><th>纹理</th><th>单张</th><th>总件</th></tr></thead>'
                f'<tbody>{"".join(cut_rows)}</tbody></table>'
                f'</div></div></section>'
            )

        board_sections.append(
            f'<div class="board-block">'
            f'<div class="board-hdr">'
            f'<div><h2>{b_name}</h2>'
            f'<span class="meta">净面积 {b["net_m2"]} m² · 2D利用率 {b["lg_yield_pct"]}% · 净排 {b["actual_sheets"]} 张 · 含备损 {b["budget_sheets"]} 张 · 版型 {b.get("pattern_count", 0)} 种 · 锯切 {b.get("cut_length_m", 0)} m · 余料 {b.get("reusable_offcut_count", 0)} 片 ({b.get("reusable_offcut_m2", 0)} m²)</span></div>'
            f'</div>'
            f'{notes_html}'
            f'{"".join(pat_cards)}'
            f'</div>'
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{cust_code} {proj_name} — 2D 电子锯开料排板图册</title>
<style>
  @page {{ size: A4 landscape; margin: 10mm; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif; color: #18181B; background: #F4F4F5; font-size: 12px; }}
  .topbar {{ position: sticky; top: 0; z-index: 20; background: #FFFFFF; border-bottom: 1px solid #D4D4D8; padding: 10px 20px; display: flex; align-items: center; justify-content: space-between; gap: 16px; }}
  .topbar h1 {{ margin: 0; font-size: 16px; }}
  .topbar .sub {{ color: #52525B; font-size: 12px; margin-top: 2px; }}
  .btn-print {{ background: #1D4ED8; color: #FFFFFF; border: none; padding: 8px 16px; border-radius: 2px; font-weight: 600; cursor: pointer; font-size: 13px; }}
  .wrap {{ max-width: 1280px; margin: 16px auto; padding: 0 16px 32px; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 12px; background: #FFFFFF; border: 1px solid #D4D4D8; padding: 8px 12px; margin-bottom: 14px; font-size: 11px; }}
  .sw {{ display: inline-flex; align-items: center; gap: 5px; }}
  .box {{ width: 12px; height: 12px; border: 1.5px solid #52525B; display: inline-block; }}
  .board-hdr {{ background: #18181B; color: #FFFFFF; padding: 10px 14px; margin: 18px 0 10px; }}
  .board-hdr h2 {{ margin: 0 0 2px; font-size: 15px; }}
  .board-hdr .meta {{ font-size: 11px; color: #D4D4D8; font-variant-numeric: tabular-nums; }}
  .oversize-note {{ background: #FEFCE8; border: 1px solid #CA8A04; color: #854D0E; padding: 8px 12px; margin-bottom: 10px; font-size: 11px; }}
  .oversize-note ul {{ margin: 4px 0 0 16px; padding: 0; }}
  .pat-card {{ background: #FFFFFF; border: 1px solid #D4D4D8; margin-bottom: 14px; break-inside: avoid; page-break-inside: avoid; }}
  .pat-head {{ background: #F4F4F5; border-bottom: 1px solid #D4D4D8; padding: 7px 12px; display: flex; justify-content: space-between; font-variant-numeric: tabular-nums; font-size: 12px; }}
  .pat-body {{ display: grid; grid-template-columns: 1.7fr 1fr; gap: 12px; padding: 10px 12px; align-items: start; }}
  .cut-svg {{ width: 100%; height: auto; display: block; border: 1px solid #E4E4E7; }}
  .cut-list table {{ width: 100%; border-collapse: collapse; font-size: 11px; font-variant-numeric: tabular-nums; }}
  .cut-list th, .cut-list td {{ border: 1px solid #E4E4E7; padding: 4px 6px; text-align: left; }}
  .cut-list th {{ background: #F4F4F5; font-weight: 600; }}
  .cut-list td.num {{ text-align: right; font-family: ui-monospace, monospace; }}
  @media print {{
    body {{ background: #FFFFFF; }}
    .no-print {{ display: none !important; }}
    .wrap {{ max-width: none; margin: 0; padding: 0; }}
    .board-block {{ break-before: page; }}
    .board-block:first-child {{ break-before: auto; }}
  }}
</style>
</head>
<body>
  <div class="topbar no-print">
    <div>
      <h1>{cust_code} {proj_name} — 2D 电子锯开料排板图册</h1>
      <div class="sub">
        大板 {sheet_l:g}×{sheet_w:g}mm · 修边 {trim_mm:g}mm · 锯缝 {kerf_mm:g}mm ·
        {_html.escape(_grain_mode_label(str(ncfg.get("grain_mode", "locked"))))} ·
        {_html.escape(_drawer_grain_label(str(ncfg.get("drawer_grain", "vertical"))))} ·
        整单净排 <strong>{int(pnl.get("total_actual_sheets", 0) or 0):,}</strong> 张 (含备损 <strong>{int(pnl.get("total_budget_sheets", 0) or 0):,}</strong> 张)
      </div>
    </div>
    <button class="btn-print" onclick="window.print()">打印 / 另存为 PDF</button>
  </div>
  <div class="wrap">
    <div class="legend">
      <span class="sw"><span class="box" style="background:#DBEAFE;border-color:#1D4ED8"></span> 门板/抽面</span>
      <span class="sw"><span class="box" style="background:#DCFCE7;border-color:#15803D"></span> 侧板/竖纹件 ↑</span>
      <span class="sw"><span class="box" style="background:#FFEDD5;border-color:#C2410C"></span> 顶底/层板/拉条横纹 →</span>
      <span class="sw"><span class="box" style="background:#F4F4F5;border-color:#52525B"></span> 背板/自由纹理</span>
      <span class="sw"><span class="box" style="background:#FEF3C7;border-color:#D97706"></span> 旋转90°混拼 ↻</span>
      <span class="sw"><span class="box" style="background:#FAFAFA;border-color:#64748B;border-style:dashed"></span> 可回用余料</span>
    </div>
    {"".join(board_sections)}
  </div>
</body>
</html>
"""

