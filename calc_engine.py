"""Two-tier parameterized cabinetry BOM, CBM, hardware, packaging, and multi-currency pricing engine."""

from __future__ import annotations

import copy
import math
import re
from typing import Any

import nesting_engine


INCH_TO_MM = 25.4


def _dim_in_to_mm(val_in: float, tier1: dict[str, Any] | None = None) -> float:
    """Convert inches to mm; optionally round half-up to nearest integer mm."""
    raw = float(val_in) * INCH_TO_MM
    if (tier1 or {}).get("round_inch_to_mm", False):
        return float(math.floor(raw + 0.5))
    return raw


def resolve_currency_context(config: dict[str, Any]) -> dict[str, Any]:
    """Return active base currency, quote output currency, symbol, and divisor."""
    fmode = config.get("factory_mode", "VN_VND_USD")
    rates = config.get("exchange_rates", {})
    usd_to_vnd = max(float(rates.get("usd_to_vnd", 26100.0) or 26100.0), 1.0)
    rmb_to_vnd = max(float(rates.get("rmb_to_vnd", 3850.0) or 3850.0), 1.0)
    usd_to_rmb = max(float(rates.get("usd_to_rmb", 7.10) or 7.10), 0.01)

    if fmode == "CN_RMB_RMB":
        return {
            "factory_mode": fmode,
            "base_currency": "RMB",
            "quote_currency": "RMB",
            "symbol": "¥",
            "divisor": 1.0,
            "usd_to_vnd": usd_to_vnd,
            "rmb_to_vnd": rmb_to_vnd,
            "usd_to_rmb": usd_to_rmb,
        }
    if fmode == "CN_RMB_USD":
        return {
            "factory_mode": fmode,
            "base_currency": "RMB",
            "quote_currency": "USD",
            "symbol": "$",
            "divisor": usd_to_rmb,
            "usd_to_vnd": usd_to_vnd,
            "rmb_to_vnd": rmb_to_vnd,
            "usd_to_rmb": usd_to_rmb,
        }
    # Default: VN_VND_USD
    return {
        "factory_mode": "VN_VND_USD",
        "base_currency": "VND",
        "quote_currency": "USD",
        "symbol": "$",
        "divisor": usd_to_vnd,
        "usd_to_vnd": usd_to_vnd,
        "rmb_to_vnd": rmb_to_vnd,
        "usd_to_rmb": usd_to_rmb,
    }


def _mat_lookup(materials: dict[str, dict[str, Any]], mat_id: str) -> dict[str, Any]:
    return materials.get(mat_id, {
        "id": mat_id,
        "name": mat_id or "未选材料",
        "unit": "m2",
        "price_vnd": 0.0,
        "price_rmb": 0.0,
        "yield_rate": 1.0,
    })


def _mat_price(materials: dict[str, dict[str, Any]], mat_id: str, base_currency: str) -> float:
    m = _mat_lookup(materials, mat_id)
    if base_currency == "RMB":
        return float(m.get("price_rmb", 0.0) or 0.0)
    return float(m.get("price_vnd", 0.0) or 0.0)


def _calc_part_cost(
    *,
    section: str,
    part_name: str,
    l_mm: float,
    w_mm: float,
    t_mm: float,
    qty: float,
    mat_id: str,
    finish_id: str,
    edge_id: str,
    veneer_id: str,
    edge_len_m: float,
    materials: dict[str, dict[str, Any]],
    base_currency: str,
    veneer_sides: int = 1,
    veneer_l_mm: float | None = None,
    grain_dir: str = "L",
    grain_l_mm: float | None = None,
    grain_w_mm: float | None = None,
    yield_override: float | None = None,
    paint_sides: int = 2,
) -> dict[str, Any]:
    """Compute material, finish/paint, edge-banding, veneer, and grain-axis specs for one BOM line."""
    l_mm = max(float(l_mm), 0.0)
    w_mm = max(float(w_mm), 0.0)
    t_mm = max(float(t_mm), 0.0)
    qty = max(float(qty), 0.0)
    g_l = max(float(grain_l_mm), 0.0) if grain_l_mm is not None else l_mm
    g_w = max(float(grain_w_mm), 0.0) if grain_w_mm is not None else w_mm

    mat = _mat_lookup(materials, mat_id)
    unit = mat.get("unit", "m2")
    raw_yield = yield_override if yield_override is not None else mat.get("yield_rate", 1.0)
    y_rate = max(float(raw_yield or 1.0), 0.05)
    u_price = _mat_price(materials, mat_id, base_currency)

    net_m2 = (l_mm * w_mm * qty) / 1e6
    net_m3 = (l_mm * w_mm * t_mm * qty) / 1e9
    if unit == "m3":
        gross_qty = net_m3 / y_rate
    else:
        gross_qty = net_m2 / y_rate
    mat_cost = gross_qty * u_price

    # Paint/finish surface area (m2): 2 = all 6 faces (default), 1 = single/inner face (SS)
    if paint_sides == 2:
        paint_m2 = ((l_mm * w_mm * 2.0 + l_mm * t_mm * 2.0 + w_mm * t_mm * 2.0) * qty) / 1e6
    else:
        paint_m2 = ((l_mm * w_mm + l_mm * t_mm + w_mm * t_mm) * float(paint_sides) * qty) / 1e6
    finish_price = _mat_price(materials, finish_id, base_currency) if finish_id else 0.0
    finish_cost = paint_m2 * finish_price

    # Edge banding cost
    edge_price = _mat_price(materials, edge_id, base_currency) if edge_id else 0.0
    edge_cost = max(edge_len_m, 0.0) * edge_price

    # Veneer overlay cost (optional; tenon allowances excluded when veneer_l_mm is given)
    veneer_cost = 0.0
    veneer_m2 = 0.0
    if veneer_id and veneer_id != "veneer_none":
        v_mat = _mat_lookup(materials, veneer_id)
        vy = max(float(v_mat.get("yield_rate", 0.8) or 0.8), 0.05)
        vl_mm = max(float(veneer_l_mm), 0.0) if veneer_l_mm is not None else l_mm
        veneer_net_m2 = (vl_mm * w_mm * qty) / 1e6
        veneer_m2 = veneer_net_m2 / vy
        veneer_cost = veneer_m2 * _mat_price(materials, veneer_id, base_currency)

    total = mat_cost + finish_cost + edge_cost + veneer_cost
    return {
        "section": section,
        "part": part_name,
        "material": mat.get("name", mat_id),
        "mat_id": mat_id,
        "finish_id": finish_id or "finish_none",
        "edge_id": edge_id or "edge_none",
        "veneer_id": veneer_id or "veneer_none",
        "l_mm": round(l_mm, 2),
        "w_mm": round(w_mm, 2),
        "t_mm": round(t_mm, 2),
        "grain_dir": grain_dir,
        "grain_l_mm": round(g_l, 2),
        "grain_w_mm": round(g_w, 2),
        "qty": round(qty, 3),
        "net_m2": round(net_m2, 4),
        "net_m3": round(net_m3, 6),
        "gross_usage": round(gross_qty, 5),
        "usage_unit": unit,
        "mat_unit_price": round(u_price, 4),
        "yield_rate": round(y_rate, 4),
        "paint_m2": round(paint_m2, 4),
        "veneer_m2": round(veneer_m2, 4),
        "edge_m": round(edge_len_m, 3),
        "mat_cost": round(mat_cost, 2),
        "finish_cost": round(finish_cost, 2),
        "edge_cost": round(edge_cost, 2),
        "veneer_cost": round(veneer_cost, 2),
        "total_cost": round(total, 2),
    }


def _calc_packaging(
    *,
    box_l_mm: float,
    box_w_mm: float,
    box_h_mm: float,
    pkg_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
    share_div: int = 1,
    include_corners: bool = True,
) -> dict[str, Any]:
    """Compute carton, EPE foam, corner protectors, bubble wrap, and tape costs."""
    div = max(int(share_div or 1), 1)
    # 通用纸箱规则：最长边作 L，次长边作 W
    raw_l = max(float(box_l_mm), 0.0)
    raw_w = max(float(box_w_mm), 0.0)
    l_mm, w_mm = (raw_l, raw_w) if raw_l >= raw_w else (raw_w, raw_l)
    h_mm = max(float(box_h_mm), 0.0)

    carton_style = pkg_cfg.get("carton_style", "center_seal")
    carton_id = pkg_cfg.get("carton_mat_id", "pkg_carton_yellow")
    carton_price = _mat_price(materials, carton_id, base_currency)

    if carton_style == "lid_tray":
        # 天地盖: (L+2H+50)*(W+2H+50)*2 / 10^6
        carton_m2 = ((l_mm + 2.0 * h_mm + 50.0) * (w_mm + 2.0 * h_mm + 50.0) * 2.0) / 1e6
    elif carton_style == "center_seal":
        # 中封箱: (L+2H+50)*(2W+2H+50) / 10^6
        carton_m2 = ((l_mm + 2.0 * h_mm + 50.0) * (2.0 * w_mm + 2.0 * h_mm + 50.0)) / 1e6
    elif carton_style == "a1_carton":
        # A1卡通箱: ((L+W+80)*2)*(W+H+50) / 10^6
        carton_m2 = (((l_mm + w_mm + 80.0) * 2.0) * (w_mm + h_mm + 50.0)) / 1e6
    else:
        # 侧封箱 (side_flap): (L+2H+50)*(2W+3H+50) / 10^6（兼容历史表 +60 余量）
        w_allow = float(pkg_cfg.get("carton_w_allow_mm", 50.0) or 50.0)
        carton_m2 = ((l_mm + 2.0 * h_mm + 50.0) * (2.0 * w_mm + 3.0 * h_mm + w_allow)) / 1e6

    carton_cost = (carton_m2 * carton_price) / div

    epe_formula = pkg_cfg.get("epe_formula", "eg_volume")
    epe_price = _mat_price(materials, "pkg_epe", base_currency)
    if epe_formula == "mindmap_9layer":
        epe_m3 = ((l_mm + 40.0) * (w_mm + 40.0) * 9.0 * 0.002) / 1e6
    else:
        # EG formula: (L+100)*(W*8)*0.015 / 10^6
        epe_m3 = ((l_mm + 100.0) * (w_mm * 8.0) * 0.015) / 1e6
    epe_cost = (epe_m3 * epe_price) / div

    corner_cost = 0.0
    if include_corners and pkg_cfg.get("include_corner_protectors", True):
        c_qty = float(pkg_cfg.get("corner_qty", 4) or 4)
        corner_cost = (c_qty * _mat_price(materials, "pkg_corner", base_currency)) / div

    bubble_cost = 0.0
    if pkg_cfg.get("include_bubble_wrap", False):
        bubble_m2 = (l_mm * w_mm) / 1e6
        bubble_cost = (bubble_m2 * _mat_price(materials, "pkg_bubble", base_currency)) / div

    tape_cost = 0.0
    if pkg_cfg.get("include_tape", False):
        tape_cost = _mat_price(materials, "pkg_tape", base_currency) / div

    total = carton_cost + epe_cost + corner_cost + bubble_cost + tape_cost
    return {
        "box_l_mm": round(l_mm, 1),
        "box_w_mm": round(w_mm, 1),
        "box_h_mm": round(h_mm, 1),
        "carton_m2": round(carton_m2, 4),
        "carton_cost": round(carton_cost, 2),
        "epe_cost": round(epe_cost, 2),
        "corner_cost": round(corner_cost, 2),
        "extra_pkg_cost": round(bubble_cost + tape_cost, 2),
        "total_cost": round(total, 2),
    }


def _compute_front_zones_geometry(row: dict[str, Any], tier1: dict[str, Any]) -> dict[str, Any]:
    """Derive semi-finished Face Frame & Door/Drawer front dimensions (mm) from Tier-1 parameters."""
    w_in = float(row["w_in"])
    h_in = float(row["h_in"])
    d_in = float(row["d_in"])
    cat = row.get("category", "base")
    arch = row.get("archetype", "")

    w_mm = _dim_in_to_mm(w_in, tier1)
    h_mm = _dim_in_to_mm(h_in, tier1)
    d_mm = _dim_in_to_mm(d_in, tier1)

    is_framed = tier1.get("structure", "framed") == "framed"
    mx = float(tier1.get("outer_margin_w_mm", 6.0))
    my = float(tier1.get("outer_margin_h_mm", 6.0))
    gh = float(tier1.get("gap_h_mm", 2.0))
    gv = float(tier1.get("gap_v_mm", 2.0))
    kick_mm = float(tier1.get("toe_kick_h_mm", 114.0)) if cat in ("base", "vanity", "tall") and arch not in ("oven_drawer", "desk_drawer", "rollout_tray") else 0.0
    body_h_mm = max(h_mm - kick_mm, 40.0)

    doors = int(row.get("doors", 0) or 0)
    upper_doors = int(row.get("upper_doors", 0) or 0)
    t1 = int(row.get("drawers_t1", 0) or 0)
    t2 = int(row.get("drawers_t2", 0) or 0)
    t3 = int(row.get("drawers_t3", 0) or 0)
    t4 = int(row.get("drawers_t4", 0) or 0)
    fd = int(row.get("false_drawers", 0) or 0)

    t1_h_cfg = float(tier1.get("drawer_t1_h_mm", 160.0) or 160.0)
    t2_h_cfg = float(tier1.get("drawer_t2_h_mm", 0.0) or 0.0)
    t3_h_cfg = float(tier1.get("drawer_t3_h_mm", 0.0) or 0.0)
    t4_h_cfg = float(tier1.get("drawer_t4_h_mm", 0.0) or 0.0)

    zones: list[dict[str, Any]] = []

    def _pack() -> dict[str, Any]:
        eff_sh = int(row.get("shelves", 0) or 0)
        if cat == "wall" and abs(h_in - 36.0) < 0.01 and eff_sh == 2 and tier1.get("wall_36_shelves") not in (None, "", 0):
            eff_sh = int(tier1["wall_36_shelves"])
        return {
            "w_mm": w_mm,
            "h_mm": h_mm,
            "d_mm": d_mm,
            "body_h_mm": body_h_mm,
            "kick_mm": kick_mm,
            "is_framed": is_framed,
            "effective_shelves": eff_sh,
            "zones": zones,
        }

    if arch == "tall_pantry" and upper_doors > 0 and doors > 0:
        # Pantry PC / TP: Lower door fixed ~1252mm (approx 49.3"), upper door gets remainder
        lower_h = min(1252.0, body_h_mm * 0.62)
        upper_h = max(body_h_mm - 2 * my - gh - lower_h, 200.0)
        leaf_w = (w_mm - 2 * mx - (gv if upper_doors > 1 else 0.0)) / max(upper_doors, 1)
        zones.append({"kind": "door", "label": "上门板", "h_mm": upper_h, "w_mm": leaf_w, "qty": upper_doors})
        zones.append({"kind": "door", "label": "下门板", "h_mm": lower_h, "w_mm": leaf_w, "qty": doors})
        return _pack()

    if arch == "tall_oven" and upper_doors > 0 and t2 > 0:
        # OC oven cabinet: upper doors + bottom drawer
        dr_h = t2_h_cfg if t2_h_cfg > 0 else 254.0
        upper_h = max(body_h_mm - 2 * my - gh - dr_h - 600.0, 300.0)
        leaf_w = (w_mm - 2 * mx - (gv if upper_doors > 1 else 0.0)) / max(upper_doors, 1)
        zones.append({"kind": "door", "label": "上门板", "h_mm": upper_h, "w_mm": leaf_w, "qty": upper_doors})
        zones.append({"kind": "drawer_t2", "label": "下抽面", "h_mm": dr_h, "w_mm": w_mm - 2 * mx, "qty": t2})
        return _pack()

    if arch in ("vanity_combo", "vanity_2d4dr1fd") and fd > 0 and t2 > 0:
        # Vanity combo (e.g. V3021DL, V4821D): top full-width false drawer + lower door(s) & side drawer stacks
        top_h = t1_h_cfg
        zones.append({"kind": "drawer_t1", "label": "假抽面", "h_mm": top_h, "w_mm": w_mm - 2 * mx, "qty": fd, "is_false": True})
        lower_total_h = max(body_h_mm - 2 * my - gh - top_h, 200.0)
        # Side drawer columns: 1 column if t2 == 2, 2 columns if t2 == 4
        dr_cols = 2 if t2 >= 4 else 1
        dr_rows = max(t2 // dr_cols, 1)
        dr_h = (lower_total_h - gh * max(dr_rows - 1, 0)) / dr_rows
        dr_w = 293.0
        zones.append({"kind": "drawer_t2", "label": "下抽面", "h_mm": dr_h, "w_mm": dr_w, "qty": t2})
        door_avail_w = max(w_mm - 2 * mx - gv * (dr_cols + max(doors - 1, 0)) - dr_w * dr_cols, 200.0)
        door_w = door_avail_w / max(doors, 1)
        zones.append({"kind": "door", "label": "门板", "h_mm": lower_total_h, "w_mm": door_w, "qty": doors})
        return _pack()

    if arch in ("oven_drawer", "desk_drawer"):
        zones.append({"kind": "drawer_t2" if t2 else "drawer_t1", "label": "抽面", "h_mm": max(h_mm - 2 * my, 50.0), "w_mm": w_mm - 2 * mx, "qty": max(t1 + t2, 1)})
        return _pack()

    if arch == "tall_oven_lower":
        dr_h = 260.0
        if upper_doors > 0:
            upper_h = min(480.0, max(body_h_mm * 0.25, 240.0))
            leaf_w = (w_mm - 2 * mx - (gv if upper_doors > 1 else 0.0)) / max(upper_doors, 1)
            zones.append({"kind": "door", "label": "上门板", "h_mm": upper_h, "w_mm": leaf_w, "qty": upper_doors})
        zones.append({"kind": "drawer_t2", "label": "下抽面", "h_mm": dr_h, "w_mm": w_mm - 2 * mx, "qty": max(t2, 1)})
        return _pack()

    if arch == "base_lazysusan_notray":
        zones.append({"kind": "door", "label": "门板", "h_mm": max(body_h_mm - 2 * my, 50.0), "w_mm": 300.0, "qty": 2, "is_false": False})
        return _pack()

    if arch == "base_corner_er":
        leaf_w = max((w_mm - 264.4) / 2.0, 220.0)
        zones.append({"kind": "door", "label": "门板", "h_mm": max(body_h_mm - 2 * my, 50.0), "w_mm": leaf_w, "qty": max(doors, 2), "is_false": False})
        return _pack()

    if arch == "base_blind":
        vis_w = max((w_mm - 150.0) / 2.0, 200.0)
        if t1 > 0:
            zones.append({"kind": "drawer_t1", "label": "上抽面", "h_mm": t1_h_cfg, "w_mm": vis_w, "qty": t1, "is_false": False})
            door_h = max(body_h_mm - 2 * my - t1_h_cfg - gh, 50.0)
        else:
            door_h = max(body_h_mm - 2 * my, 50.0)
        zones.append({"kind": "door", "label": "门板", "h_mm": door_h, "w_mm": vis_w, "qty": max(doors, 1), "is_false": False})
        return _pack()

    if arch == "wall_blind":
        vis_w = max((w_mm - 148.4) / 2.0, 180.0)
        zones.append({"kind": "door", "label": "门板", "h_mm": max(body_h_mm - 2 * my, 50.0), "w_mm": vis_w, "qty": max(doors, 1), "is_false": False})
        return _pack()

    if arch == "wall_diag":
        if is_framed:
            diag_w = max((w_mm - 304.8) * 1.414 + 36.0, 280.0)
            zones.append({"kind": "door", "label": "门板", "h_mm": max(h_mm - 2 * my, 50.0), "w_mm": diag_w, "qty": max(doors, 1), "is_false": False})
            return _pack()
        if mx <= 2.5:
            zones.append({"kind": "door", "label": "门板", "h_mm": max(h_mm - 2 * my, 50.0), "w_mm": 400.0, "qty": 1, "is_false": False})
            return _pack()

    if arch == "wall_mw" and h_in > 20.0 and doors > 0:
        # Microwave wall cabinet: upper doors above 18" microwave opening (30"->12", 36"->18", 42"->24")
        mw_door_h = max((h_in - 18.0) * INCH_TO_MM - 2.0 * my, 150.0)
        leaf_w = (w_mm - 2.0 * mx - gv * max(doors - 1, 0)) / max(doors, 1)
        zones.append({"kind": "door", "label": "上门板", "h_mm": mw_door_h, "w_mm": leaf_w, "qty": doors, "is_false": False})
        return _pack()

    if arch == "vanity_sink" and fd > 0 and t1 > 0:
        cols_top = fd + t1
        fd_w = round((w_mm - 2 * mx) * 0.45, 1)
        side_w = max((w_mm - 2 * mx - gv * max(cols_top - 1, 0) - fd_w * fd) / max(t1, 1), 160.0)
        zones.append({"kind": "drawer_t1", "label": "假抽面", "h_mm": t1_h_cfg, "w_mm": fd_w, "qty": fd, "is_false": True})
        zones.append({"kind": "drawer_t1", "label": "上抽面", "h_mm": t1_h_cfg, "w_mm": side_w, "qty": t1, "is_false": False})
        rem_h = max(body_h_mm - 2 * my - gh - t1_h_cfg, 50.0)
        leaf_w = (w_mm - 2 * mx - gv * max(doors - 1, 0)) / max(doors, 1)
        zones.append({"kind": "door", "label": "门板", "h_mm": rem_h, "w_mm": leaf_w, "qty": max(doors, 1), "is_false": False})
        return _pack()

    if arch in ("vanity_2d6dr1fd", "vanity_4d3dr2fd", "vanity_4d6dr1fd") or (arch == "vanity_combo" and fd > 0 and t1 > 0):
        n_banks = 2 if (t1 >= 2 or arch in ("vanity_2d6dr1fd", "vanity_4d6dr1fd")) else 1
        bank_w = 281.0 if (arch == "vanity_4d3dr2fd" and w_mm >= 1400.0) else min(357.0, max((w_mm - 2 * mx) * 0.24, 240.0))
        sink_total_w = max(w_mm - 2 * mx - n_banks * bank_w - n_banks * gv, 300.0)
        fd_cnt = max(fd, 1)
        fd_w = (sink_total_w - gv * max(fd_cnt - 1, 0)) / fd_cnt
        zones.append({"kind": "drawer_t1", "label": "假抽面", "h_mm": t1_h_cfg, "w_mm": fd_w, "qty": fd_cnt, "is_false": True})
        zones.append({"kind": "drawer_t1", "label": "上抽面", "h_mm": t1_h_cfg, "w_mm": bank_w, "qty": n_banks, "is_false": False})
        lower_total_h = max(body_h_mm - 2 * my - gh - t1_h_cfg, 200.0)
        dr_rows = max(round(max(t2, n_banks) / n_banks), 1)
        dr_h = (lower_total_h - gh * max(dr_rows - 1, 0)) / dr_rows
        zones.append({"kind": "drawer_t2", "label": "下抽面", "h_mm": dr_h, "w_mm": bank_w, "qty": max(t2, n_banks * dr_rows), "is_false": False})
        door_cnt = max(doors, 1)
        door_w = (sink_total_w - gv * max(door_cnt - 1, 0)) / door_cnt
        zones.append({"kind": "door", "label": "门板", "h_mm": lower_total_h, "w_mm": door_w, "qty": door_cnt, "is_false": False})
        return _pack()

    if arch == "vanity_linen":
        door_h = round(body_h_mm * 0.55, 1)
        leaf_w = (w_mm - 2 * mx - gv * max(doors - 1, 0)) / max(doors, 1)
        zones.append({"kind": "door", "label": "上门板", "h_mm": door_h, "w_mm": leaf_w, "qty": max(doors, 1), "is_false": False})
        rem_h = max(body_h_mm - 2 * my - door_h - gh * max(t2, 1), 100.0)
        dr_h = rem_h / max(t2, 1)
        zones.append({"kind": "drawer_t2", "label": "下抽面", "h_mm": dr_h, "w_mm": w_mm - 2 * mx, "qty": max(t2, 1), "is_false": False})
        return _pack()

    if arch == "base_cooktop_4dr":
        top_cnt = max(t1, 3)
        top_w = (w_mm - 2 * mx - gv * max(top_cnt - 1, 0)) / top_cnt
        zones.append({"kind": "drawer_t1", "label": "上抽面", "h_mm": t1_h_cfg, "w_mm": top_w, "qty": top_cnt, "is_false": False})
        rem_h = max(body_h_mm - 2 * my - t1_h_cfg - gh, 120.0)
        zones.append({"kind": "drawer_t2", "label": "下抽面", "h_mm": rem_h, "w_mm": w_mm - 2 * mx, "qty": max(t2, 1), "is_false": False})
        return _pack()

    if arch == "sink_farm":
        leaf_w = (w_mm - 2 * mx - gv * max(doors - 1, 0)) / max(doors, 1)
        zones.append({"kind": "door", "label": "门板", "h_mm": min(500.0, max(body_h_mm - 2 * my, 200.0)), "w_mm": leaf_w, "qty": max(doors, 1), "is_false": False})
        return _pack()

    # General vertical stack builder: [t1 or fd] + [doors or t2/t3/t4]
    stacks: list[dict[str, Any]] = []
    if fd > 0:
        stacks.append({"kind": "drawer_t1", "label": "假抽面", "fixed_h": t1_h_cfg, "w_cols": fd if fd >= 2 else 1, "qty": fd, "is_false": True})
    eff_t1 = _effective_drawers_t1(row, tier1)
    if eff_t1 > 0:
        # Side-by-side top drawers if w_in >= split threshold or t1 >= 2
        w_cols = 2 if eff_t1 >= 2 else 1
        stacks.append({"kind": "drawer_t1", "label": "上抽面", "fixed_h": t1_h_cfg, "w_cols": w_cols, "qty": eff_t1, "is_false": False})
    if doors > 0:
        stacks.append({"kind": "door", "label": "门板", "fixed_h": 0.0, "w_cols": doors, "qty": doors, "is_false": False})
    if t2 > 0:
        # In DB / 3DB / DBT, t2 drawers stack vertically (1 col, t2 rows)
        for _ in range(t2):
            stacks.append({"kind": "drawer_t2", "label": "中下抽面", "fixed_h": t2_h_cfg, "w_cols": 1, "qty": 1, "is_false": False})
    if t3 > 0:
        for _ in range(t3):
            stacks.append({"kind": "drawer_t3", "label": "第三高抽面", "fixed_h": t3_h_cfg, "w_cols": 1, "qty": 1, "is_false": False})
    if t4 > 0:
        for _ in range(t4):
            stacks.append({"kind": "drawer_t4", "label": "第四抽面", "fixed_h": t4_h_cfg, "w_cols": 1, "qty": 1, "is_false": False})

    if stacks:
        n_rows = len(stacks)
        total_fixed = sum(s["fixed_h"] for s in stacks if s["fixed_h"] > 0)
        auto_cnt = sum(1 for s in stacks if s["fixed_h"] <= 0)
        wall_top_my = tier1.get("wall_top_margin_h_mm")
        vert_margin_total = (float(wall_top_my) + my) if (cat == "wall" and wall_top_my is not None) else (2.0 * my)
        rem_h = max(body_h_mm - vert_margin_total - gh * max(n_rows - 1, 0) - total_fixed, 50.0)
        auto_h = rem_h / auto_cnt if auto_cnt else 0.0

        # Group identical vertical drawer rows back together for cleaner BOM
        merged: dict[tuple[str, str, float, float, bool], int] = {}
        for s in stacks:
            zh = s["fixed_h"] if s["fixed_h"] > 0 else auto_h
            cols = s["w_cols"]
            zw = (w_mm - 2 * mx - gv * max(cols - 1, 0)) / max(cols, 1)
            key = (s["kind"], s["label"], round(zh, 3), round(zw, 3), s["is_false"])
            merged[key] = merged.get(key, 0) + s["qty"]
        for (kind, label, zh, zw, is_false), qty in merged.items():
            zones.append({"kind": kind, "label": label, "h_mm": zh, "w_mm": zw, "qty": qty, "is_false": is_false})

    return _pack()


MODULE_INCLUDE_KEYS: tuple[str, ...] = (
    "include_frame",
    "include_door",
    "include_drawer",
    "include_carcass",
    "include_hardware",
    "include_packaging",
)


def _parse_bool_flag(val: Any, default: bool = True) -> bool:
    if val is None or str(val).strip() == "":
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes")
    return bool(val)


def _row_include_flags(tier1: dict[str, Any] | None) -> dict[str, bool]:
    t1 = tier1 or {}
    return {k: _parse_bool_flag(t1.get(k), True) for k in MODULE_INCLUDE_KEYS}


def _scope_tag_from_flags(inc: dict[str, bool], is_framed: bool) -> str:
    if all(inc.values()):
        return ""
    has_fr = inc["include_frame"] if is_framed else False
    if (
        inc["include_door"]
        and (not is_framed or inc["include_frame"])
        and not inc["include_drawer"]
        and not inc["include_carcass"]
        and not inc["include_hardware"]
    ):
        return "仅三件套" if is_framed else "仅门抽"
    if (
        inc["include_carcass"]
        and not has_fr
        and not inc["include_door"]
    ):
        return "仅柜体"
    labels = [
        ("include_frame", "前框"),
        ("include_door", "门抽"),
        ("include_drawer", "抽盒"),
        ("include_carcass", "柜体"),
        ("include_hardware", "五金"),
        ("include_packaging", "包装"),
    ]
    excluded = [lbl for k, lbl in labels if not inc[k] and (k != "include_frame" or is_framed)]
    if not excluded:
        return ""
    return "不含" + "·".join(excluded[:2]) + ("等" if len(excluded) > 2 else "")


def _zero_pkg() -> dict[str, float]:
    return {
        "box_l_mm": 0.0,
        "box_w_mm": 0.0,
        "box_h_mm": 0.0,
        "carton_m2": 0.0,
        "carton_cost": 0.0,
        "epe_cost": 0.0,
        "corner_cost": 0.0,
        "bubble_cost": 0.0,
        "tape_cost": 0.0,
        "total_cost": 0.0,
    }


def _calc_front_kit_for_profile(
    row: dict[str, Any],
    geom: dict[str, Any],
    profile: dict[str, Any],
    tier1: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
    nesting_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate Face Frame + Door/Drawer Front BOM lines for a specific finish profile."""
    lines: list[dict[str, Any]] = []
    frame_lines: list[dict[str, Any]] = []
    door_lines: list[dict[str, Any]] = []
    drawer_grain = (nesting_cfg or {}).get("drawer_grain", "vertical")
    inc = _row_include_flags(tier1)

    w_mm = geom["w_mm"]
    body_h_mm = geom["body_h_mm"]
    cat = row.get("category", "base")
    arch = row.get("archetype", "")
    is_framed = geom["is_framed"]

    # 1. Face Frame (仅在有框模式下启用)
    if inc["include_frame"] and is_framed and cat in ("base", "wall", "vanity", "tall") and arch not in ("oven_drawer", "rollout_tray"):
        f_cfg = profile.get("frame", {})
        mat_id = f_cfg.get("mat_id", "rubberwood_board")
        stile_w = float(f_cfg.get("stile_w_mm", 38.0))
        stile_t = float(f_cfg.get("stile_t_mm", 19.0))
        rail_w = float(f_cfg.get("rail_w_mm", 38.0))
        rail_t = float(f_cfg.get("rail_t_mm", 19.0))
        mid_rail_w = float(f_cfg.get("mid_rail_w_mm", 51.0))
        mid_stile_w = float(f_cfg.get("mid_stile_w_mm", 76.0))
        tenon_add = float(f_cfg.get("tenon_add_mm", 32.0))
        fin_id = f_cfg.get("finish_id", "paint_cover")
        edg_id = f_cfg.get("edge_id", "edge_none")
        ven_id = f_cfg.get("veneer_id", "veneer_none")
        fr_ps = int(f_cfg.get("paint_sides", 2) or 2) if f_cfg.get("paint_sides") is not None else 2

        # Stiles x2 (vertical)
        stiles_l = body_h_mm
        edge_len_s = ((stiles_l + stile_w + 120.0) * 2.0 * 2.0 / 1000.0) if edg_id != "edge_none" else 0.0
        frame_lines.append(_calc_part_cost(
            section="前框", part_name="前框柱",
            l_mm=stiles_l, w_mm=stile_w, t_mm=stile_t, qty=2,
            mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
            edge_len_m=edge_len_s, materials=materials, base_currency=base_currency,
            grain_dir="V", grain_l_mm=stiles_l, grain_w_mm=stile_w, paint_sides=fr_ps,
        ))

        # Horizontal rails
        net_rail_l = max(w_mm - stile_w * 2.0, 40.0)
        cut_rail_l = net_rail_l + tenon_add
        # Top + bottom + separator rail if top drawer / false drawer
        has_top_dr = (int(row.get("drawers_t1", 0) or 0) + int(row.get("false_drawers", 0) or 0)) > 0
        has_mid_dr = int(row.get("drawers_t2", 0) or 0) > 0
        top_dr_mid = bool(f_cfg.get("top_dr_uses_mid_rail", False))
        rail_qty = (2 if top_dr_mid else 3) if has_top_dr else 2
        edge_len_r = ((cut_rail_l + rail_w + 120.0) * 2.0 * rail_qty / 1000.0) if edg_id != "edge_none" else 0.0
        frame_lines.append(_calc_part_cost(
            section="前框", part_name="前框上下横",
            l_mm=cut_rail_l, w_mm=rail_w, t_mm=rail_t, qty=rail_qty,
            mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
            edge_len_m=edge_len_r, materials=materials, base_currency=base_currency,
            veneer_l_mm=net_rail_l,
            grain_dir="H", grain_l_mm=cut_rail_l, grain_w_mm=rail_w, paint_sides=fr_ps,
        ))

        eff_t1_f = _effective_drawers_t1(row, tier1)
        is_ss_fr = bool(profile.get("id", "").startswith("ss_"))
        split_in_f = tier1.get("base_split_drawer_w_in")
        fd_f = int(row.get("false_drawers", 0) or 0)
        # Extra middle horizontal rails (for DB / DBT / OC / PC / B30MW, or LG top drawer mid-rail)
        mid_rail_qty = (
            max(int(row.get("drawers_t2", 0) or 0) - 1, 0)
            + (1 if arch in ("tall_pantry", "tall_oven", "base_1dr_mw", "wall_mw") else 0)
            + (1 if (top_dr_mid and has_top_dr) else 0)
        )
        if mid_rail_qty > 0:
            tall_mr_w = float(f_cfg.get("tall_mid_rail_w_mm", 76.0) or 76.0)
            mr_w = tall_mr_w if arch in ("tall_pantry", "tall_oven", "base_1dr_mw", "wall_mw") else mid_rail_w
            edge_len_mr = ((cut_rail_l + mr_w + 120.0) * 2.0 * mid_rail_qty / 1000.0) if edg_id != "edge_none" else 0.0
            frame_lines.append(_calc_part_cost(
                section="前框", part_name="前框中横",
                l_mm=cut_rail_l, w_mm=mr_w, t_mm=rail_t, qty=mid_rail_qty,
                mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=edge_len_mr, materials=materials, base_currency=base_currency,
                veneer_l_mm=net_rail_l,
                grain_dir="H", grain_l_mm=cut_rail_l, grain_w_mm=mr_w, paint_sides=fr_ps,
            ))

        def _add_fr_part(pname: str, pl: float, pw: float, pt: float, pq: int, gdir: str = "H") -> None:
            el = ((pl + pw + 120.0) * 2.0 * pq / 1000.0) if edg_id != "edge_none" else 0.0
            frame_lines.append(_calc_part_cost(
                section="前框", part_name=pname,
                l_mm=pl, w_mm=pw, t_mm=pt, qty=pq,
                mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=el, materials=materials, base_currency=base_currency,
                grain_dir=gdir, grain_l_mm=pl, grain_w_mm=pw, paint_sides=fr_ps,
            ))

        mid_h_cut = max(body_h_mm - stile_w * 2.0 + tenon_add, 100.0)
        if arch == "base_blind":
            _add_fr_part("盲角宽中柱", mid_h_cut, 254.0, stile_t, 1, "V")
            if eff_t1_f > 0:
                blind_rail_l = max((w_mm - stile_w * 2.0 - 254.0) / 2.0 + tenon_add, 120.0)
                _add_fr_part("盲角门框中横", blind_rail_l, rail_w, rail_t, 2, "H")
        elif arch == "wall_blind":
            _add_fr_part("盲角宽中柱", mid_h_cut, 203.0, stile_t, 1, "V")
        elif arch == "wall_diag":
            _add_fr_part("斜角前框加宽柱", body_h_mm, stile_w, stile_t, 2, "V")
        elif arch == "vanity_combo" and fd_f > 0 and int(row.get("drawers_t1", 0) or 0) > 0:
            _add_fr_part("组合盆中横1", 215.0 + tenon_add, rail_w, rail_t, 2, "H")
            _add_fr_part("组合盆中横2", max(w_mm - stile_w * 2.0 - 90.0 - 215.0, 200.0) + tenon_add, rail_w, rail_t, 1, "H")
        elif arch == "vanity_4d3dr2fd":
            _add_fr_part("双盆前框中柱", mid_h_cut, 76.0, stile_t, 2, "V")
            _add_fr_part("双盆中横1", 229.0 + tenon_add, mid_rail_w if mid_rail_w >= 50 else 55.0, rail_t, 2, "H")
            _add_fr_part("双盆中横2", max((w_mm - stile_w * 2.0 - 152.0 - 229.0) / 2.0, 200.0) + tenon_add, mid_rail_w if mid_rail_w >= 50 else 55.0, rail_t, 2, "H")
        elif arch == "vanity_4d6dr1fd":
            _add_fr_part("双侧抽前框中柱", mid_h_cut, 76.0, stile_t, 2, "V")
            _add_fr_part("双侧抽中横1", 381.0 + tenon_add, mid_rail_w if mid_rail_w >= 50 else 55.0, rail_t, 4, "H")
            _add_fr_part("双侧抽中横2", max(w_mm - stile_w * 2.0 - 152.0 - 762.0, 300.0) + tenon_add, mid_rail_w if mid_rail_w >= 50 else 55.0, rail_t, 1, "H")
        elif arch == "vanity_2d6dr1fd":
            _add_fr_part("双侧抽前框中柱", mid_h_cut, 76.0, stile_t, 2, "V")
            _add_fr_part("双侧抽中横1", 260.0 + tenon_add, rail_w, rail_t, 4, "H")
            _add_fr_part("双侧抽中横2", max(w_mm - stile_w * 2.0 - 152.0 - 520.0, 250.0) + tenon_add, rail_w, rail_t, 1, "H")

        # Middle vertical stile (for B39/B42/B30 split top drawer or VSB36/SB36)
        if (eff_t1_f >= 2 or (split_in_f and fd_f >= 2)) and arch not in ("vanity_4d6dr1fd", "vanity_2d6dr1fd", "vanity_4d3dr2fd"):
            ms_l = float(f_cfg.get("mid_stile_l_mm", 127.0))
            if arch == "vanity_sink" and eff_t1_f >= 2 and fd_f > 0:
                edge_len_ms2 = ((ms_l + mid_stile_w + 120.0) * 2.0 / 1000.0) if edg_id != "edge_none" else 0.0
                frame_lines.append(_calc_part_cost(
                    section="前框", part_name="前框中柱(加)",
                    l_mm=ms_l, w_mm=mid_stile_w, t_mm=stile_t, qty=1,
                    mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                    edge_len_m=edge_len_ms2, materials=materials, base_currency=base_currency,
                    grain_dir="V", grain_l_mm=ms_l, grain_w_mm=mid_stile_w,
                ))
            edge_len_ms = ((ms_l + mid_stile_w + 120.0) * 2.0 / 1000.0) if edg_id != "edge_none" else 0.0
            frame_lines.append(_calc_part_cost(
                section="前框", part_name="前框中柱",
                l_mm=ms_l, w_mm=mid_stile_w, t_mm=stile_t, qty=1,
                mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=edge_len_ms, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=ms_l, grain_w_mm=mid_stile_w,
            ))
        elif arch in ("vanity_combo", "vanity_2d4dr1fd"):
            ms_qty = 2 if arch == "vanity_2d4dr1fd" else 1
            ms_l = 521.0
            edge_len_ms = ((ms_l + mid_stile_w + 120.0) * 2.0 * ms_qty / 1000.0) if edg_id != "edge_none" else 0.0
            frame_lines.append(_calc_part_cost(
                section="前框", part_name="前框中柱",
                l_mm=ms_l, w_mm=mid_stile_w, t_mm=stile_t, qty=ms_qty,
                mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=edge_len_ms, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=ms_l, grain_w_mm=mid_stile_w,
            ))

    # 2. Doors & Drawer Fronts (一门/五片式)
    for z in (geom["zones"] if inc["include_door"] else []):
        kind = z["kind"]
        z_cfg = profile.get(kind) or profile.get("drawer_t2") or profile.get("door", {})
        mode = z_cfg.get("mode", "five_piece")
        mat_border = z_cfg.get("mat_border", "hdf_20")
        mat_panel = z_cfg.get("mat_panel", "mdf_7_8")
        fin_id = z_cfg.get("finish_id", "paint_cover")
        edg_id = z_cfg.get("edge_id", "edge_none")
        ven_id = z_cfg.get("veneer_id", "veneer_none")
        zh = z["h_mm"]
        zw = z["w_mm"]
        zqty = z["qty"]
        label = z["label"]
        is_dr_front = (kind != "door")
        dr_horz = is_dr_front and (drawer_grain == "horizontal")
        z_ps = int(z_cfg.get("paint_sides", 2) or 2) if z_cfg.get("paint_sides") is not None else 2

        if mode == "one_piece":
            slab_t = float(z_cfg.get("slab_t_mm", 18.0))
            eff_mat = str(z_cfg["wall_mat_border"]) if (cat == "wall" and kind == "door" and z_cfg.get("wall_mat_border")) else mat_border
            edge_allow = float(z_cfg.get("edge_allow_mm", 0.0) or 0.0)
            edge_m = ((zh + zw + edge_allow) * 2.0 * zqty / 1000.0) if edg_id != "edge_none" else 0.0
            door_lines.append(_calc_part_cost(
                section="门抽", part_name=f"{label}(一片式)",
                l_mm=zh, w_mm=zw, t_mm=slab_t, qty=zqty,
                mat_id=eff_mat, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=edge_m, materials=materials, base_currency=base_currency,
                grain_dir="H" if dr_horz else "V",
                grain_l_mm=zw if dr_horz else zh,
                grain_w_mm=zh if dr_horz else zw,
                paint_sides=z_ps,
            ))
        else:
            bw = float(z_cfg.get("border_w_mm", 70.0))
            bt = float(z_cfg.get("border_t_mm", 19.0))
            rw = float(z_cfg.get("rail_w_mm", bw))
            joint_mode = z_cfg.get("joint_mode", "cope_tenon")
            tenon = float(z_cfg.get("tenon_depth_mm", 15.0))
            groove = float(z_cfg.get("groove_depth_mm", 14.0))
            exp_gap = float(z_cfg.get("expansion_gap_mm", 2.0))
            pt = float(z_cfg.get("panel_t_mm", 7.8))

            # Stiles (柱) x2 per leaf
            edge_s = ((zh + bw + 120.0) * 2.0 * (2 * zqty) / 1000.0) if edg_id != "edge_none" else 0.0
            door_lines.append(_calc_part_cost(
                section="门抽", part_name=f"{label}柱",
                l_mm=zh, w_mm=bw, t_mm=bt, qty=2 * zqty,
                mat_id=mat_border, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=edge_s, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=zh, grain_w_mm=bw, paint_sides=z_ps,
            ))

            # Rails (上下横) x2 per leaf
            if joint_mode == "cope_tenon":
                rail_l = max(zw - bw * 2.0 + tenon * 2.0, 20.0)
                panel_l = max(zh - rw * 2.0 + groove * 2.0, 20.0)
                panel_w = max(rail_l - exp_gap, 20.0)
            else:
                rail_l = zw
                panel_l = zh
                panel_w = zw

            edge_r = ((rail_l + rw + 120.0) * 2.0 * (2 * zqty) / 1000.0) if edg_id != "edge_none" else 0.0
            door_lines.append(_calc_part_cost(
                section="门抽", part_name=f"{label}上下横",
                l_mm=rail_l, w_mm=rw, t_mm=bt, qty=2 * zqty,
                mat_id=mat_border, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
                edge_len_m=edge_r, materials=materials, base_currency=base_currency,
                grain_dir="H", grain_l_mm=rail_l, grain_w_mm=rw, paint_sides=z_ps,
            ))

            # Center Panel (芯板) x1 per leaf (already veneered MDF -> no extra veneer/edge)
            c_mat = mat_panel
            c_fin = fin_id
            if arch == "wall_glass" and kind == "door":
                c_mat = "ss_glass" if (profile.get("id", "").startswith("ss_") and "ss_glass" in materials) else "glass_tempered"
                c_fin = "finish_none"
            door_lines.append(_calc_part_cost(
                section="门抽", part_name=f"{label}芯板",
                l_mm=panel_l, w_mm=panel_w, t_mm=pt, qty=zqty,
                mat_id=c_mat, finish_id=c_fin, edge_id="edge_none", veneer_id="veneer_none",
                edge_len_m=0.0, materials=materials, base_currency=base_currency,
                grain_dir="H" if dr_horz else "V",
                grain_l_mm=panel_w if dr_horz else panel_l,
                grain_w_mm=panel_l if dr_horz else panel_w,
                paint_sides=z_ps,
            ))

    frame_cost = sum(x["total_cost"] for x in frame_lines)
    door_cost = sum(x["total_cost"] for x in door_lines)
    lines.extend(frame_lines)
    lines.extend(door_lines)
    return {
        "frame_cost": round(frame_cost, 2),
        "door_cost": round(door_cost, 2),
        "wood_cost": round(frame_cost + door_cost, 2),
        "lines": lines,
    }


def _calc_carcass_and_drawers(
    row: dict[str, Any],
    geom: dict[str, Any],
    carcass_cfg: dict[str, Any],
    tier1: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
) -> dict[str, Any]:
    """Compute Carcass Panels & Drawer Box BOM lines."""
    cat = row.get("category", "base")
    arch = row.get("archetype", "")
    w_in = float(row["w_in"])
    h_in = float(row["h_in"])
    d_in = float(row["d_in"])
    w_mm = _dim_in_to_mm(w_in, tier1)
    h_mm = _dim_in_to_mm(h_in, tier1)
    d_mm = _dim_in_to_mm(d_in, tier1)

    is_framed = geom["is_framed"]
    side_mat = carcass_cfg.get("side_mat_id", "ply_birch_12")
    side_t = float(carcass_cfg.get("side_t_mm", 12.0))
    tb_mat = carcass_cfg.get("top_bottom_mat_id", side_mat)
    tb_t = float(carcass_cfg.get("top_bottom_t_mm", side_t))
    back_mat = carcass_cfg.get("back_mat_id", "ply_birch_5")
    back_t = float(carcass_cfg.get("back_t_mm", 5.0))
    shelf_mat = carcass_cfg.get("shelf_mat_id", "ply_birch_18")
    shelf_t = float(carcass_cfg.get("shelf_t_mm", 18.0))
    tk_mat = carcass_cfg.get("toekick_mat_id", side_mat)
    tk_t = float(carcass_cfg.get("toekick_t_mm", side_t))
    tk_h = float(carcass_cfg.get("toekick_strip_h_mm", 140.0))
    fin_id = carcass_cfg.get("finish_id", "paint_carcass")
    edg_id = carcass_cfg.get("edge_id", "edge_none")

    carcass_lines: list[dict[str, Any]] = []
    drawer_lines: list[dict[str, Any]] = []
    inc = _row_include_flags(tier1)

    c_style = carcass_cfg.get("carcass_style", "standard")
    if inc["include_carcass"] and cat in ("base", "vanity", "wall", "tall") and arch not in ("oven_drawer", "rollout_tray"):
        if c_style == "lg" and is_framed:
            # LG framed 12mm-birch carcass construction (no PVC edge on sides/bottom; roller-painted)
            side_l = (h_mm - 1.0) if cat == "wall" else h_mm
            side_w = d_mm - 19.0 + 4.0
            carcass_lines.append(_calc_part_cost(
                section="柜体", part_name="侧板",
                l_mm=side_l, w_mm=side_w, t_mm=side_t, qty=2,
                mat_id=side_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                edge_len_m=0.0, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=side_l, grain_w_mm=side_w,
            ))

            inner_w = max(w_mm - 12.0 - side_t * 2.0 + 9.0, 40.0)
            tb_w = d_mm - 19.0 - side_t + 8.0
            if cat in ("base", "vanity"):
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="底板",
                    l_mm=inner_w, w_mm=tb_w, t_mm=tb_t, qty=1,
                    mat_id=tb_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                    edge_len_m=0.0, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=inner_w, grain_w_mm=tb_w,
                ))
            else:
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="顶底板",
                    l_mm=inner_w, w_mm=tb_w, t_mm=tb_t, qty=2,
                    mat_id=tb_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                    edge_len_m=0.0, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=inner_w, grain_w_mm=tb_w,
                ))

            if cat in ("base", "vanity", "tall"):
                tk_l = max(w_mm - 1.0, 40.0)
                tk_edge = (tk_h * 2.0 / 1000.0) if edg_id != "edge_none" else 0.0
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="踢脚板",
                    l_mm=tk_l, w_mm=tk_h, t_mm=tk_t, qty=1,
                    mat_id=tk_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                    edge_len_m=tk_edge, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=tk_l, grain_w_mm=tk_h,
                ))

            back_h = max(h_mm - 76.0, 80.0) if cat in ("base", "vanity") else side_l
            carcass_lines.append(_calc_part_cost(
                section="柜体", part_name="背板",
                l_mm=back_h, w_mm=inner_w, t_mm=back_t, qty=1,
                mat_id=back_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                edge_len_m=0.0, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=back_h, grain_w_mm=inner_w,
            ))

            shelves = int(row.get("shelves", 0) or 0)
            if shelves > 0:
                sh_l = max(w_mm - 12.0 - side_t * 2.0 - 6.0, 40.0)
                sh_w = max(d_mm - 19.0 - side_t - (19.0 if cat == "wall" else 21.0), 80.0)
                sh_edge = ((sh_l + 60.0) * shelves / 1000.0) if edg_id != "edge_none" else 0.0
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="层板",
                    l_mm=sh_l, w_mm=sh_w, t_mm=shelf_t, qty=shelves,
                    mat_id=shelf_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                    edge_len_m=sh_edge, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=sh_l, grain_w_mm=sh_w,
                ))
        elif c_style == "assembled_frameless":
            # ASSEMBLED / SZ assembled frameless 18mm plywood carcass construction
            edge_allow = float(carcass_cfg.get("edge_allow_mm", 120.0) or 120.0)

            def _he(l: float, w: float, q: float) -> float:
                return ((l + w + edge_allow) * 2.0 * q / 1000.0) if edg_id != "edge_none" else 0.0

            def _add_p(part_name: str, l: float, w: float, t: float, q: float, *, mat: str = side_mat, gdir: str = "H", edge: bool = True) -> None:
                if q <= 0 or l <= 0 or w <= 0:
                    return
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name=part_name,
                    l_mm=l, w_mm=w, t_mm=t, qty=q,
                    mat_id=mat, finish_id=fin_id, edge_id=edg_id if edge else "edge_none",
                    veneer_id="veneer_none", edge_len_m=_he(l, w, q) if edge else 0.0,
                    materials=materials, base_currency=base_currency,
                    grain_dir=gdir,
                    grain_l_mm=w if gdir == "V" and w > l else l,
                    grain_w_mm=l if gdir == "V" and w > l else w,
                ))

            inner_w = max(w_mm - side_t * 2.0, 40.0)
            is_sink = arch in ("sink_false_drawer", "base_sink", "vanity_sink", "sink_full")

            if arch == "base_lazysusan_notray":
                _add_p("前侧板", h_mm, 610.0, side_t, 2, gdir="V")
                _add_p("后侧板", h_mm, 610.0, side_t, 2, gdir="V")
                _add_p("底板", inner_w, inner_w, tb_t, 1, mat=tb_mat)
                _add_p("层板", max(inner_w - 2.0, 40.0), max(inner_w - 2.0, 40.0), shelf_t, 1, mat=shelf_mat)
                _add_p("踢脚板", 380.0, tk_h, tk_t, 2, mat=tk_mat)
                _add_p("拉条", inner_w, 250.0, tb_t, 1, mat=tb_mat)
                _add_p("小拉条", 300.0, 80.0, tb_t, 1, mat=tb_mat)
                _add_p("背板", 450.0, max(h_mm - tk_h - side_t + 5.0, 80.0), back_t, 1, mat=back_mat, gdir="V", edge=False)
            elif arch in ("wall_diag", "wall_corner"):
                _add_p("前侧板", h_mm, 305.0, side_t, 2, gdir="V")
                _add_p("后侧板", h_mm, 450.0, side_t, 2, gdir="V")
                _add_p("顶底板", inner_w, inner_w, tb_t, 2, mat=tb_mat)
                sh_q = max(int(row.get("shelves", 0) or 0), 1)
                _add_p("层板", max(inner_w - 2.0, 40.0), max(inner_w - 2.0, 40.0), shelf_t, sh_q, mat=shelf_mat)
                _add_p("拉条", 220.0, 80.0, tb_t, 2, mat=tb_mat)
                _add_p("背板", 220.0, max(h_mm - side_t * 2.0 + 10.0, 80.0), back_t, 1, mat=back_mat, gdir="V", edge=False)
            elif arch == "kinsert_sink":
                _add_p("侧板", h_mm, d_mm, side_t, 2, gdir="V")
                _add_p("层板", max(inner_w - 2.0, 40.0), 430.0, shelf_t, 1, mat=shelf_mat)
                _add_p("拉条", inner_w, 80.0, tb_t, 4, mat=tb_mat)
                _add_p("前拉条", inner_w, 210.0, tb_t, 1, mat=tb_mat)
            else:
                _add_p("侧板", h_mm, d_mm, side_t, 2, gdir="V")
                if cat in ("base", "vanity"):
                    _add_p("底板", inner_w, d_mm, tb_t, 1, mat=tb_mat)
                else:
                    _add_p("顶底板", inner_w, d_mm, tb_t, 2, mat=tb_mat)

                sh_q = int(row.get("shelves", 0) or 0)
                if cat in ("base", "vanity") and row.get("ada_removable") and sh_q == 0:
                    sh_q = 1
                if sh_q > 0:
                    sh_w = max(d_mm - side_t - back_t - 8.0, 80.0)
                    _add_p("层板", max(inner_w - 2.0, 40.0), sh_w, shelf_t, sh_q, mat=shelf_mat)

                if cat in ("base", "vanity", "tall"):
                    tk_qty = 2 if row.get("ada_removable") else 1
                    _add_p("踢脚板", inner_w, tk_h, tk_t, tk_qty, mat=tk_mat)
                    if row.get("ada_removable"):
                        _add_p("踢脚板拉条", max(d_mm - 76.0, 200.0), tk_h, tk_t, 2, mat=tb_mat)
                        _add_p("前拆拉条A", inner_w, 229.0, tb_t, 2, mat=tb_mat)
                        _add_p("前拆拉条B", inner_w, 203.0, tb_t, 2, mat=tb_mat)

                if cat == "wall":
                    _add_p("拉条", inner_w, 80.0, tb_t, 3 if h_in >= 36 else 2, mat=tb_mat)
                elif is_sink:
                    _add_p("拉条", inner_w, 80.0, tb_t, 3, mat=tb_mat)
                    _add_p("前拉条", inner_w, 210.0, tb_t, 1, mat=tb_mat)
                elif int(row.get("drawers_t1", 0) or 0) >= 2:
                    _add_p("拉条", inner_w, 80.0, tb_t, 6, mat=tb_mat)
                    _add_p("竖拉条", max(h_mm - 250.0, 200.0), 80.0, tb_t, 1, mat=tb_mat, gdir="V")
                    _add_p("中隔板", max(d_mm - 23.0, 200.0), 200.0, tb_t, 2, mat=tb_mat)
                elif int(row.get("drawers_t1", 0) or 0) == 1:
                    _add_p("拉条", inner_w, 80.0, tb_t, 5, mat=tb_mat)
                else:
                    _add_p("拉条", inner_w, 80.0, tb_t, 4, mat=tb_mat)

                bk_w = inner_w + 10.0
                bk_h = max(h_mm - tk_h - side_t + 5.0, 80.0) if cat in ("base", "vanity", "tall") else max(h_mm - side_t * 2.0 + 10.0, 80.0)
                _add_p("背板", bk_w, bk_h, back_t, 1, mat=back_mat, gdir="V", edge=False)
        elif c_style == "ss_framed":
            def _ss_p(pname: str, pl: float, pw: float, pt: float, pq: float, *, mat: str = side_mat, gdir: str = "H", ps: int = 1) -> None:
                if pq <= 0 or pl <= 0 or pw <= 0:
                    return
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name=pname,
                    l_mm=pl, w_mm=pw, t_mm=pt, qty=pq,
                    mat_id=mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                    edge_len_m=0.0, materials=materials, base_currency=base_currency,
                    grain_dir=gdir, grain_l_mm=max(pl, pw) if gdir == "H" else pl, grain_w_mm=min(pl, pw) if gdir == "H" else pw,
                    paint_sides=ps,
                ))

            shelves_ss = int(row.get("shelves", 0) or 0)
            if arch == "base_corner_er":
                _ss_p("前侧板", h_mm, 600.0, side_t, 2, gdir="V", ps=1)
                _ss_p("后侧板", h_mm, max(w_mm - 394.4, 300.0), side_t, 2, gdir="V", ps=1)
                _ss_p("底板", max(w_mm - 26.0, 40.0), max(w_mm - 26.0, 40.0), tb_t, 1, mat=tb_mat, gdir="H", ps=2)
                _ss_p("上拉条", 650.0, 114.0, side_t, 1, gdir="H", ps=1)
                _ss_p("踢脚板1", 375.0, tk_h, tk_t, 1, mat=tk_mat, gdir="H", ps=1)
                _ss_p("踢脚板2", 362.0, tk_h, tk_t, 1, mat=tk_mat, gdir="H", ps=1)
                _ss_p("背板", h_mm, 472.0, back_t, 1, mat=back_mat, gdir="V", ps=1)
                if shelves_ss > 0:
                    _ss_p("层板", max(w_mm - 40.0, 200.0), max(w_mm - 40.0, 200.0), shelf_t, shelves_ss, mat=shelf_mat, gdir="H", ps=2)
            elif arch in ("wall_diag", "wall_corner"):
                _ss_p("前侧板", h_mm, 500.0 if w_in <= 24 else 576.0, side_t, 2, gdir="V", ps=1)
                _ss_p("后侧板", h_mm, 300.0, side_t, 2, gdir="V", ps=1)
                _ss_p("顶底板", max(w_mm - 21.0, 40.0), max(w_mm - 21.0, 40.0), tb_t, 2, mat=tb_mat, gdir="H", ps=1)
                _ss_p("背板", h_mm, 245.0, back_t, 1, mat=back_mat, gdir="V", ps=1)
                if shelves_ss > 0:
                    _ss_p("层板", max(w_mm - 35.0, 200.0), max(w_mm - 35.0, 200.0), shelf_t, shelves_ss, mat=shelf_mat, gdir="H", ps=2)
            else:
                _ss_p("侧板", h_mm, max(d_mm - 14.0, 60.0), side_t, 2, gdir="V", ps=1)
                tb_q = 2 if cat == "wall" else (3 if cat == "tall" else 1)
                tb_ps = 1 if cat in ("wall", "tall") else 2
                _ss_p("底板" if tb_q == 1 else "顶底板", max(w_mm - 26.0, 40.0), max(d_mm - 21.0, 40.0), tb_t, tb_q, mat=tb_mat, gdir="H", ps=tb_ps)
                if cat in ("base", "vanity", "tall"):
                    _ss_p("踢脚板", w_mm, tk_h, tk_t, 1, mat=tk_mat, gdir="H", ps=1)
                _ss_p("背板", max(w_mm - 26.0, 40.0), h_mm, back_t, 1, mat=back_mat, gdir="V", ps=1)
                if shelves_ss > 0:
                    _ss_p("层板", max(w_mm - 40.0, 40.0), max(d_mm - 51.0, 40.0), shelf_t, shelves_ss, mat=shelf_mat, gdir="H", ps=2)
        else:
            eb_mode = str(carcass_cfg.get("edge_band_mode", "front_only") or "front_only")
            eb_allow = float(carcass_cfg.get("edge_allow_mm", 120.0) or 120.0)
            c_ps = int(carcass_cfg.get("paint_sides", 2) or 2) if carcass_cfg.get("paint_sides") is not None else 2

            def _c_edge(pl: float, pw: float, pq: float, front_m: float) -> float:
                if edg_id == "edge_none":
                    return 0.0
                if eb_mode == "all_four":
                    return ((pl + pw + eb_allow) * 2.0 * pq) / 1000.0
                return front_m

            # Side panels (x2, vertical grain along H)
            side_w = (d_mm - 19.0 + 5.0) if is_framed else d_mm
            side_edge = _c_edge(h_mm, side_w, 2, h_mm * 2.0 / 1000.0)
            carcass_lines.append(_calc_part_cost(
                section="柜体", part_name="侧板",
                l_mm=h_mm, w_mm=side_w, t_mm=side_t, qty=2,
                mat_id=side_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                edge_len_m=side_edge, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=h_mm, grain_w_mm=side_w, paint_sides=c_ps,
            ))

            # Top & Bottom panels (horizontal grain along W -> clockwise surround with vertical sides)
            frame_overhang_w = 12.0 if is_framed else 0.0
            inner_w = max(w_mm - frame_overhang_w - side_t * 2.0 + (10.0 if is_framed else 0.0), 40.0)
            back_t_deduct = back_t if carcass_cfg.get("deduct_back_t_on_tb_shelf", False) else 0.0
            tb_w = (d_mm - 19.0 - side_t - back_t_deduct + 10.0) if is_framed else (d_mm if carcass_cfg.get("frameless_back_stretchers") else (d_mm - back_t))
            if cat in ("base", "vanity"):
                # Bottom panel x1
                tb_edge = _c_edge(inner_w, tb_w, 1, inner_w / 1000.0)
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="底板",
                    l_mm=inner_w, w_mm=tb_w, t_mm=tb_t, qty=1,
                    mat_id=tb_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                    edge_len_m=tb_edge, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=inner_w, grain_w_mm=tb_w, paint_sides=c_ps,
                ))
                if not is_framed and not carcass_cfg.get("frameless_back_stretchers"):
                    # Frameless top stretchers x2 (100mm wide)
                    st_edge = _c_edge(inner_w, 100.0, 2, inner_w * 2.0 / 1000.0)
                    carcass_lines.append(_calc_part_cost(
                        section="柜体", part_name="顶前/后拉条",
                        l_mm=inner_w, w_mm=100.0, t_mm=tb_t, qty=2,
                        mat_id=tb_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                        edge_len_m=st_edge, materials=materials, base_currency=base_currency,
                        grain_dir="H", grain_l_mm=inner_w, grain_w_mm=100.0, paint_sides=c_ps,
                    ))
            else:
                # Wall & Tall have both top and bottom panels (x2)
                tb_edge = _c_edge(inner_w, tb_w, 2, inner_w * 2.0 / 1000.0)
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="顶底板",
                    l_mm=inner_w, w_mm=tb_w, t_mm=tb_t, qty=2,
                    mat_id=tb_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                    edge_len_m=tb_edge, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=inner_w, grain_w_mm=tb_w, paint_sides=c_ps,
                ))
                # Tall pantry/oven fixed middle partition separating upper & lower compartments
                if (not is_framed or carcass_cfg.get("tall_has_mid_partition", False)) and cat == "tall" and int(row.get("upper_doors", 0) or 0) > 0:
                    mid_edge = _c_edge(inner_w, tb_w, 1, inner_w / 1000.0)
                    carcass_lines.append(_calc_part_cost(
                        section="柜体", part_name="中固定隔板",
                        l_mm=inner_w, w_mm=tb_w, t_mm=tb_t, qty=1,
                        mat_id=tb_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                        edge_len_m=mid_edge, materials=materials, base_currency=base_currency,
                        grain_dir="H", grain_l_mm=inner_w, grain_w_mm=tb_w, paint_sides=c_ps,
                    ))

            # Frameless composite back stretchers (80mm strips, e.g., Lockdowel / Gongzong engineering PB)
            if not is_framed and carcass_cfg.get("frameless_back_stretchers", False):
                if cat in ("base", "vanity"):
                    if arch in ("sink_farm", "sink_false_drawer", "sink_full", "base_sink", "vanity_sink"):
                        bs_qty = 3
                        carcass_lines.append(_calc_part_cost(
                            section="柜体", part_name="前假抽拉条",
                            l_mm=inner_w, w_mm=200.0, t_mm=tb_t, qty=1,
                            mat_id=tb_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                            edge_len_m=_c_edge(inner_w, 200.0, 1, inner_w / 1000.0),
                            materials=materials, base_currency=base_currency,
                            grain_dir="H", grain_l_mm=inner_w, grain_w_mm=200.0, paint_sides=c_ps,
                        ))
                    else:
                        bs_qty = int(carcass_cfg.get("frameless_base_stretcher_qty", 6) or 6)
                elif cat == "wall":
                    bs_qty = 2 if (arch == "wall_flip_up" or h_in <= 18.0) else int(carcass_cfg.get("frameless_wall_stretcher_qty", 3) or 3)
                else:
                    bs_qty = 6
                if bs_qty > 0:
                    carcass_lines.append(_calc_part_cost(
                        section="柜体", part_name="拉条",
                        l_mm=inner_w, w_mm=80.0, t_mm=tb_t, qty=bs_qty,
                        mat_id=tb_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                        edge_len_m=_c_edge(inner_w, 80.0, bs_qty, inner_w * bs_qty / 1000.0),
                        materials=materials, base_currency=base_currency,
                        grain_dir="H", grain_l_mm=inner_w, grain_w_mm=80.0, paint_sides=c_ps,
                    ))

            # Frameless ADA removable pull-out floor carriage (-AR)
            if row.get("ada_removable") and cat in ("base", "vanity"):
                ar_l = max(w_mm - side_t * 2.0, 80.0)
                ar_w = max(d_mm - 20.0, 80.0)
                ar_edge = _c_edge(ar_l, ar_w, 1, ar_l / 1000.0)
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="底抽拉活动板",
                    l_mm=ar_l, w_mm=ar_w, t_mm=side_t, qty=1,
                    mat_id=side_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                    edge_len_m=ar_edge, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=ar_l, grain_w_mm=ar_w, paint_sides=c_ps,
                ))

            # Toe kick (地柜/浴室柜/高柜)
            if cat in ("base", "vanity", "tall"):
                tk_l = w_mm if is_framed else (w_mm if eb_mode == "all_four" else max(w_mm - side_t * 2.0, 40.0))
                tk_edg_id = edg_id if (eb_mode == "all_four" and edg_id != "edge_none") else "edge_none"
                tk_edg_m = ((tk_l + tk_h + eb_allow) * 2.0 / 1000.0) if tk_edg_id != "edge_none" else 0.0
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="踢脚板",
                    l_mm=tk_l, w_mm=tk_h, t_mm=tk_t, qty=1,
                    mat_id=tk_mat, finish_id=fin_id, edge_id=tk_edg_id, veneer_id="veneer_none",
                    edge_len_m=tk_edg_m, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=tk_l, grain_w_mm=tk_h, paint_sides=c_ps,
                ))

            # Back panel (vertical grain along back_h)
            back_w = inner_w + (10.0 if (not is_framed and carcass_cfg.get("frameless_back_stretchers")) else 0.0)
            back_h = h_mm if is_framed else max(h_mm - (114.0 if cat in ("base", "vanity", "tall") else 0.0), 80.0)
            carcass_lines.append(_calc_part_cost(
                section="柜体", part_name="背板",
                l_mm=back_w, w_mm=back_h, t_mm=back_t, qty=1,
                mat_id=back_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                edge_len_m=0.0, materials=materials, base_currency=base_currency,
                grain_dir="V", grain_l_mm=back_h, grain_w_mm=back_w, paint_sides=c_ps,
            ))

            # Back stretchers (EG framed birch style)
            if carcass_cfg.get("use_back_stretchers", is_framed):
                is_sink_row = ("sink" in arch) or (int(row.get("false_drawers", 0) or 0) > 0)
                if carcass_cfg.get("back_v_str_base_only", False):
                    v_qty = 3 if (cat in ("base", "vanity") and not is_sink_row and w_in >= 24) else 2
                    h_str_qty = 3 if (cat == "tall" or is_sink_row or (cat == "wall" and w_in >= 24)) else 2
                else:
                    v_qty = 3 if w_in >= 24 else 2
                    h_str_qty = 2
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="背竖拉条",
                    l_mm=h_mm, w_mm=70.0, t_mm=side_t, qty=v_qty,
                    mat_id=side_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                    edge_len_m=0.0, materials=materials, base_currency=base_currency,
                    grain_dir="V", grain_l_mm=h_mm, grain_w_mm=70.0, paint_sides=c_ps,
                ))
                back_no_deduct = bool(carcass_cfg.get("back_h_str_no_deduct", False))
                h_str_l = max(back_w - 70.0 * 2.0 - (0.0 if back_no_deduct else (10.0 if is_framed else 0.0)), 40.0)
                h_str_w = 70.0 if cat == "wall" else 150.0
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="背横拉条",
                    l_mm=h_str_l, w_mm=h_str_w, t_mm=side_t, qty=h_str_qty,
                    mat_id=side_mat, finish_id=fin_id, edge_id="edge_none", veneer_id="veneer_none",
                    edge_len_m=0.0, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=h_str_l, grain_w_mm=h_str_w, paint_sides=c_ps,
                ))

            # Shelves (horizontal grain along width sh_l)
            shelves = int(geom.get("effective_shelves", row.get("shelves", 0)) or 0)
            if shelves > 0:
                sh_l = max(w_mm - frame_overhang_w - side_t * 2.0 - 2.0, 40.0)
                setback = float(carcass_cfg.get("shelf_setback_mm", 25.0))
                sh_w = max((d_mm - 19.0 - side_t - back_t_deduct - 20.0) if is_framed else (d_mm - back_t - setback), 80.0)
                sh_edge = _c_edge(sh_l, sh_w, shelves, sh_l * shelves / 1000.0)
                carcass_lines.append(_calc_part_cost(
                    section="柜体", part_name="层板",
                    l_mm=sh_l, w_mm=sh_w, t_mm=shelf_t, qty=shelves,
                    mat_id=shelf_mat, finish_id=fin_id, edge_id=edg_id, veneer_id="veneer_none",
                    edge_len_m=sh_edge, materials=materials, base_currency=base_currency,
                    grain_dir="H", grain_l_mm=sh_l, grain_w_mm=sh_w, paint_sides=c_ps,
                ))

    # Drawer Boxes (4-Tier support: t1, t2, t3, t4; NEVER generated for false_drawers)
    dr_side_mat = carcass_cfg.get("drawer_side_mat_id", "fj_birch_16")
    dr_side_t = float(carcass_cfg.get("drawer_side_t_mm", 16.0))
    dr_front_t = float(carcass_cfg.get("drawer_front_t_mm", 16.0))
    dr_bot_mat = carcass_cfg.get("drawer_bottom_mat_id", "ply_birch_9_single")
    dr_bot_t = float(carcass_cfg.get("drawer_bottom_t_mm", 9.0))
    dr_fin = carcass_cfg.get("drawer_finish_id", "paint_carcass")
    dr_edg = carcass_cfg.get("drawer_edge_id", "edge_none")
    dr_eb_mode = str(carcass_cfg.get("drawer_edge_band_mode") or carcass_cfg.get("edge_band_mode", "front_only"))
    dr_eb_allow = float(carcass_cfg.get("edge_allow_mm", 120.0) or 120.0)
    slide_clr = float(carcass_cfg.get("drawer_slide_clearance_mm", 16.0))
    dr_joint = carcass_cfg.get("drawer_joint", "butt")

    box_d = float(tier1.get("drawer_depth_vanity_mm", 457.0)) if (cat == "vanity" or d_in <= 21.0) else float(tier1.get("drawer_depth_base_mm", 533.0))

    tier_specs = [
        ("t1", "上抽盒", _effective_drawers_t1(row, tier1), float(tier1.get("drawer_box_t1_h_mm", 100.0))),
        ("t2", "中下抽盒", int(row.get("drawers_t2", 0) or 0), float(tier1.get("drawer_box_t2_h_mm", 200.0))),
        ("t3", "第三抽盒", int(row.get("drawers_t3", 0) or 0), float(tier1.get("drawer_box_t3_h_mm", 200.0))),
        ("t4", "第四抽盒", int(row.get("drawers_t4", 0) or 0), float(tier1.get("drawer_box_t4_h_mm", 100.0))),
    ]

    for tkey, tlabel, dqty, dh_mm in (tier_specs if inc["include_drawer"] else []):
        if dqty <= 0:
            continue
        if arch in ("base_4dr", "vanity_4dr") and tkey == "t2":
            dh_mm = min(dh_mm, float(tier1.get("drawer_box_t1_h_mm", 100.0)))
        if arch == "base_trash" and tkey == "t2":
            dh_mm = 300.0  # TB18 tall trash pullout box

        # Determine box outer width based on opening
        if c_style == "ss_framed" and arch in ("vanity_4d3dr2fd", "vanity_4d6dr1fd", "vanity_2d6dr1fd"):
            opening_w = (211.0 if w_in >= 58 else 215.0) + slide_clr
        elif c_style == "ss_framed" and arch in ("vanity_combo", "vanity_sink"):
            opening_w = 215.0 + slide_clr
        elif c_style == "ss_framed" and arch == "base_blind":
            opening_w = max((w_mm - 330.0) / 2.0 - 40.0 + slide_clr, 120.0)
        elif arch in ("vanity_combo", "vanity_2d4dr1fd") and tkey == "t2":
            opening_w = 229.0
        elif tkey == "t1" and dqty >= 2:
            # Split top drawer (B39/B42 or ASSEMBLED B33 or SS/WS wide base)
            if dr_joint == "dovetail_10":
                mid_st = float(carcass_cfg.get("drawer_mid_stile_w_mm", 67.0))
                opening_w = (w_mm - (38.0 * 2.0 + mid_st if is_framed else side_t * 3.0)) / 2.0
            elif c_style == "assembled_frameless":
                opening_w = (w_mm - side_t * 4.0) / 2.0
            elif c_style == "ss_framed":
                opening_w = (w_mm - 158.0) / 2.0 + slide_clr
            else:
                mid_st = float(carcass_cfg.get("drawer_mid_stile_w_mm", 38.0))
                opening_w = (w_mm - (38.0 * 2.0 + mid_st if is_framed else side_t * 3.0)) / 2.0
        else:
            opening_w = w_mm - (38.0 * 2.0 if is_framed else side_t * 2.0)

        fb_l = max(opening_w - slide_clr, 80.0)
        side_box_l = (box_d - dr_front_t * 2.0 + 20.0) if dr_joint == "dovetail_10" else box_d
        # Front/back boards x2 per drawer
        if dr_edg == "edge_none":
            fb_edge = 0.0
            sd_edge = 0.0
        elif dr_eb_mode == "all_four":
            fb_edge = (fb_l + dh_mm + dr_eb_allow) * 2.0 * (2 * dqty) / 1000.0
            sd_edge = (side_box_l + dh_mm + dr_eb_allow) * 2.0 * (2 * dqty) / 1000.0
        else:
            fb_edge = fb_l * 2.0 * dqty / 1000.0
            sd_edge = side_box_l * 2.0 * dqty / 1000.0
        drawer_lines.append(_calc_part_cost(
            section="抽盒", part_name=f"{tlabel}前后挡板",
            l_mm=fb_l, w_mm=dh_mm, t_mm=dr_front_t, qty=2 * dqty,
            mat_id=dr_side_mat, finish_id=dr_fin, edge_id=dr_edg, veneer_id="veneer_none",
            edge_len_m=fb_edge, materials=materials, base_currency=base_currency,
            grain_dir="H", grain_l_mm=fb_l, grain_w_mm=dh_mm,
        ))
        # Side boards x2 per drawer
        drawer_lines.append(_calc_part_cost(
            section="抽盒", part_name=f"{tlabel}侧板",
            l_mm=side_box_l, w_mm=dh_mm, t_mm=dr_side_t, qty=2 * dqty,
            mat_id=dr_side_mat, finish_id=dr_fin, edge_id=dr_edg, veneer_id="veneer_none",
            edge_len_m=sd_edge, materials=materials, base_currency=base_currency,
            grain_dir="H", grain_l_mm=side_box_l, grain_w_mm=dh_mm,
        ))
        # Bottom panel (TB18 uses double 9mm bottom)
        bot_qty = dqty * (2 if arch == "base_trash" and tkey == "t2" else 1)
        if dr_joint == "dovetail_10":
            bot_l = max(box_d - dr_side_t * 2.0 + 10.0, 100.0)
            bot_w = max(fb_l - dr_front_t * 2.0 + 10.0, 60.0)
        elif c_style == "assembled_frameless":
            bot_l = max(fb_l - 22.0, 60.0)
            bot_w = max(box_d - 22.0, 100.0)
        elif c_style == "ss_framed":
            bot_l = max(fb_l + 10.0, 60.0)
            bot_w = max(box_d - 20.0, 100.0)
        else:
            bot_l = max(fb_l - dr_side_t * 2.0 + 10.0, 60.0)
            bot_w = max(box_d - dr_front_t * 2.0 + 10.0, 100.0)
        drawer_lines.append(_calc_part_cost(
            section="抽盒", part_name=f"{tlabel}底板",
            l_mm=bot_l, w_mm=bot_w, t_mm=dr_bot_t, qty=bot_qty,
            mat_id=dr_bot_mat, finish_id=dr_fin, edge_id="edge_none", veneer_id="veneer_none",
            edge_len_m=0.0, materials=materials, base_currency=base_currency,
            grain_dir="H", grain_l_mm=bot_l, grain_w_mm=bot_w,
        ))

    return {
        "carcass_cost": round(sum(x["total_cost"] for x in carcass_lines), 2),
        "drawer_cost": round(sum(x["total_cost"] for x in drawer_lines), 2),
        "lines": carcass_lines + drawer_lines,
    }


def _calc_hardware(
    row: dict[str, Any],
    geom: dict[str, Any],
    hw_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
    tier1: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rule-based hardware calculation per 报价流程思维导图.rtf."""
    inc = _row_include_flags(tier1)

    def _finalize_hw(raw_items: list[dict[str, Any]]) -> dict[str, Any]:
        if all(inc.values()):
            kept = raw_items
        else:
            kept = []
            for x in raw_items:
                grp = x.get("hw_group", "other")
                mid = str(x.get("mat_id") or "")
                if grp == "slide" or mid == "hw_screw_4_25":
                    ok = inc["include_drawer"]
                elif grp == "hinge" or mid in ("hw_bumper", "hw_handle", "hw_screw_4_16", "hw_screw_4_20") or "lift_support" in mid:
                    ok = inc["include_door"]
                else:
                    ok = inc["include_carcass"]
                if ok:
                    kept.append(x)
        s_cost = sum(x["total_cost"] for x in kept if x.get("hw_group") == "slide")
        b_cost = sum(x["total_cost"] for x in kept if x.get("hw_group") == "bag")
        o_cost = sum(x["total_cost"] for x in kept if x.get("hw_group") not in ("slide", "bag"))
        return {
            "slide_hw_cost": round(s_cost, 2),
            "other_hw_cost": round(o_cost, 2),
            "hw_bag_cost": round(b_cost, 2),
            "total_hw_cost": round(s_cost + o_cost + b_cost, 2),
            "lines": kept,
        }

    if not inc["include_hardware"]:
        return _finalize_hw([])

    cat = row.get("category", "base")
    arch = row.get("archetype", "")
    w_in = float(row["w_in"])
    h_in = float(row["h_in"])
    d_in = float(row["d_in"])

    doors = int(row.get("doors", 0) or 0)
    upper_doors = int(row.get("upper_doors", 0) or 0)
    real_drawers = (
        int(row.get("drawers_t1", 0) or 0)
        + int(row.get("drawers_t2", 0) or 0)
        + int(row.get("drawers_t3", 0) or 0)
        + int(row.get("drawers_t4", 0) or 0)
    )
    zone_real_dr = sum(
        int(z.get("qty", 0) or 0)
        for z in geom.get("zones", [])
        if str(z.get("kind", "")).startswith("drawer_") and not z.get("is_false")
    )
    if arch == "base_standard" and int(row.get("drawers_t1", 0) or 0) == 1 and zone_real_dr > real_drawers:
        real_drawers = zone_real_dr
    false_drawers = int(row.get("false_drawers", 0) or 0)
    shelves = int(geom.get("effective_shelves", row.get("shelves", 0)) or 0)

    items: list[dict[str, Any]] = []

    def add_hw(mat_id: str, qty: float, group: str = "other", custom_name: str | None = None) -> None:
        if qty <= 0:
            return
        m = _mat_lookup(materials, mat_id)
        unit_p = _mat_price(materials, mat_id, base_currency)
        items.append({
            "section": "五金",
            "part": custom_name or m.get("name", mat_id),
            "mat_id": mat_id,
            "material": m.get("unit", "pcs"),
            "l_mm": 0, "w_mm": 0, "t_mm": 0,
            "qty": round(qty, 2),
            "net_m2": 0, "net_m3": 0, "gross_usage": round(qty, 2), "usage_unit": m.get("unit", "pcs"),
            "mat_unit_price": round(unit_p, 4), "yield_rate": 1.0,
            "paint_m2": 0, "edge_m": 0,
            "mat_cost": round(qty * unit_p, 2),
            "finish_cost": 0.0, "edge_cost": 0.0, "veneer_cost": 0.0,
            "total_cost": round(qty * unit_p, 2),
            "hw_group": group,
        })

    if hw_cfg.get("hw_style") == "ss_framed":
        hinge_id = hw_cfg.get("hinge_id", "ss_hw_hinge")
        hinge_165_id = hw_cfg.get("hinge_165_id", "ss_hw_hinge_165")
        cross_hinge_id = hw_cfg.get("cross_hinge_id", "ss_hw_cross_hinge")
        iron_susan_id = hw_cfg.get("iron_susan_id", "ss_hw_iron_susan")
        comlock_id = hw_cfg.get("connector_id", "ss_hw_comlock")
        pin_id = hw_cfg.get("shelf_pin_id", "ss_hw_pin")
        block_id = hw_cfg.get("corner_block_id", "ss_hw_block")
        bag_id = hw_cfg.get("hw_bag_id", "ss_hw_bag")

        # 1. Slides
        sku_up_ss = str(row.get("sku", "") or "").upper().strip()
        if arch == "base_pullout":
            bb_q = next((float(x.get("qty", 1.0)) for x in row.get("special_hw", []) if x.get("code") == "bb_slide_550"), 1.0)
            add_hw("hw_slide_bb550", bb_q, group="slide")
        elif sku_up_ss.startswith("TRB"):
            add_hw(hw_cfg.get("slide_21_id", "ss_hw_slide_21"), 1, group="slide")
        elif arch == "base_trash":
            add_hw(hw_cfg.get("slide_21_id", "ss_hw_slide_21"), max(real_drawers, 2), group="slide")
        elif real_drawers > 0:
            slide_id = hw_cfg.get("slide_18_id", "ss_hw_slide_18") if (cat == "vanity" or d_in <= 21.0) else hw_cfg.get("slide_21_id", "ss_hw_slide_21")
            add_hw(slide_id, real_drawers, group="slide")

        # 2. Hinges & ER corner hardware
        if arch == "base_corner_er":
            add_hw(cross_hinge_id, 2, group="hinge")
            add_hw(hinge_165_id, 2, group="hinge")
            add_hw(iron_susan_id, 2, group="special")
            add_hw(pin_id, 5, group="other")
        elif arch in ("oven_drawer", "rollout_tray", "desk_drawer") or sku_up_ss.startswith("TRB"):
            pass
        elif arch in ("vanity_4d3dr2fd", "vanity_4d6dr1fd"):
            add_hw(hinge_id, 4, group="hinge")
        else:
            h_cnt = 0
            tall_thr = float(hw_cfg.get("hinges_tall_threshold_in", 36.0))
            for z in geom.get("zones", []):
                if z.get("kind") == "door":
                    z_h_in = float(z.get("h_mm", 0.0)) / INCH_TO_MM
                    per_leaf = 3 if (cat == "wall" and z_h_in >= tall_thr + 2.0) else 2
                    h_cnt += per_leaf * int(z.get("qty", 0) or 0)
            if h_cnt == 0 and (doors + upper_doors) > 0:
                h_cnt = (doors + upper_doors) * 2
            add_hw(hinge_id, h_cnt, group="hinge")

        # 3. Comlocks (公母榫连接件)
        if arch in ("base_corner_er", "wall_diag", "wall_corner"):
            c_qty = 14
        elif arch == "vanity_4d6dr1fd":
            c_qty = 18
        elif arch == "vanity_4d3dr2fd":
            c_qty = 16
        elif cat == "tall":
            c_qty = 18
        elif cat == "wall":
            c_qty = 10 if h_in >= 36.0 else 8
        elif arch in ("oven_drawer", "rollout_tray", "desk_drawer"):
            c_qty = 0
        else:
            c_qty = 11 if w_in >= 24.0 else 10
        add_hw(comlock_id, c_qty, group="other")

        # 4. Shelf pins & corner blocks
        if arch != "base_corner_er" and shelves > 0:
            pin_qty = shelves * (8 if arch in ("wall_diag", "wall_corner") else 4)
            add_hw(pin_id, pin_qty, group="other")
        if hw_cfg.get("include_corner_blocks", True) and cat in ("base", "vanity") and arch not in ("base_corner_er", "oven_drawer", "rollout_tray", "desk_drawer"):
            add_hw(block_id, 4, group="other")

        # 5. Fixed hardware accessory bag (¥10 in SS or explicit fixed_hw_bag_cost)
        fixed_bag_ss = hw_cfg.get("fixed_hw_bag_cost")
        if arch not in ("rollout_tray", "sample_door", "sample_door_frame"):
            if fixed_bag_ss not in (None, "") and float(fixed_bag_ss or 0) > 0:
                fb_val = float(fixed_bag_ss)
                items.append({
                    "section": "五金",
                    "part": "五金安装配件包(固定)",
                    "mat_id": "fixed_hw_bag",
                    "material": "五金包(每柜固定)",
                    "hw_group": "bag",
                    "l_mm": 0, "w_mm": 0, "t_mm": 0,
                    "qty": 1.0, "net_m2": 0, "net_m3": 0,
                    "gross_usage": 1.0, "usage_unit": "pcs",
                    "mat_unit_price": round(fb_val, 4), "yield_rate": 1.0,
                    "paint_m2": 0, "edge_m": 0,
                    "unit_price": round(fb_val, 2),
                    "mat_cost": round(fb_val, 2),
                    "finish_cost": 0, "edge_cost": 0, "veneer_cost": 0,
                    "total_cost": round(fb_val, 2),
                })
            elif fixed_bag_ss in (None, "") and bag_id in materials:
                add_hw(bag_id, 1.0, group="bag")

        return _finalize_hw(items)

    if hw_cfg.get("hw_style") == "demo_assembled":
        is_sink = arch in ("sink_false_drawer", "base_sink", "vanity_sink", "sink_full")
        is_corner_w = arch in ("wall_diag", "wall_corner")

        # 1. Slides
        if real_drawers > 0:
            if hw_cfg.get("slide_id"):
                slide_id = str(hw_cfg["slide_id"])
            else:
                slide_id = hw_cfg.get("slide_18_id", "hw_slide_18_cn") if (cat == "vanity" or d_in <= 21.0) else hw_cfg.get("slide_21_id", "hw_slide_21_cn")
            add_hw(slide_id, real_drawers, group="slide")

        # 2. Hinges
        tall_thr_mm = float(hw_cfg.get("hinges_tall_threshold_in", 36.0)) * INCH_TO_MM
        std_h = int(hw_cfg.get("hinges_per_door_std", 2))
        tall_h = int(hw_cfg.get("hinges_per_door_tall", 3))
        if hw_cfg.get("hinge_qty_override") not in (None, ""):
            add_hw(hw_cfg.get("hinge_id", "hw_hinge_fl_cn"), float(hw_cfg["hinge_qty_override"]), group="hinge")
        elif arch == "base_lazysusan_notray":
            add_hw(hw_cfg.get("hinge_165_id", "hw_hinge_165_cn"), 2, group="hinge")
            add_hw(hw_cfg.get("hinge_135_id", "hw_hinge_135_cn"), 2, group="hinge")
        else:
            total_hinges = 0
            for z in geom["zones"]:
                if z["kind"] == "door":
                    per_leaf = tall_h if z["h_mm"] > tall_thr_mm else std_h
                    total_hinges += int(z["qty"]) * per_leaf
            add_hw(hw_cfg.get("hinge_id", "hw_hinge_fl_cn"), total_hinges, group="hinge")

        # 3. Shelf pins
        pin_id = hw_cfg.get("shelf_pin_id", "hw_shelf_pin_cn")
        if arch == "base_lazysusan_notray":
            pin_qty = 8
        elif arch == "kinsert_sink":
            pin_qty = 0
        elif is_corner_w:
            pin_qty = max(shelves, 1) * 8
        elif cat in ("base", "vanity") and row.get("ada_removable"):
            pin_qty = shelves * 4 + 4
        else:
            pin_qty = shelves * 4
        add_hw(pin_id, pin_qty, group="other")

        # 4. Lockdowel connectors
        conn_id = hw_cfg.get("connector_id", "hw_conn_lock_cn")
        if hw_cfg.get("conn_qty_override") not in (None, ""):
            c_qty = float(hw_cfg["conn_qty_override"])
        elif arch == "base_lazysusan_notray" or is_corner_w:
            c_qty = 12
        elif is_sink or arch == "kinsert_sink" or cat == "wall":
            c_qty = 8
        else:
            c_qty = 6
        add_hw(conn_id, c_qty, group="other")

        # 5. Wood dowels
        dowel_id = hw_cfg.get("wood_dowel_id", "hw_wood_dowel_cn")
        if int(row.get("drawers_t1", 0) or 0) >= 2:
            dowel_qty = 48
        elif arch == "base_lazysusan_notray" or is_corner_w:
            dowel_qty = 40
        elif int(row.get("drawers_t1", 0) or 0) == 1:
            dowel_qty = 28
        elif is_sink or arch == "kinsert_sink" or arch == "base_full_door":
            dowel_qty = 24
        else:
            dowel_qty = 20 if (h_in >= 36.0 or d_in > 12.0) else 16
        add_hw(dowel_id, dowel_qty, group="other")

        # 6. Fixed hardware accessory bag (¥5 / cabinet)
        bag_id = hw_cfg.get("hw_bag_id", "hw_bag_cn")
        add_hw(bag_id, 1, group="bag")

        return _finalize_hw(items)

    # 1. Slides = real drawers (except BFP/BPP pullout uses row special_hw qty of 550mm ball bearing slides)
    if arch == "base_pullout":
        bb_q = next((float(x.get("qty", 1.5)) for x in row.get("special_hw", []) if x.get("code") == "bb_slide_550"), 1.5)
        add_hw("hw_slide_bb550", bb_q, group="slide")
    elif real_drawers > 0:
        if hw_cfg.get("slide_id"):
            slide_id = str(hw_cfg["slide_id"])
        else:
            slide_id = hw_cfg.get("slide_18_id", "hw_slide_18") if (cat == "vanity" or d_in <= 21.0) else hw_cfg.get("slide_21_id", "hw_slide_21")
        add_hw(slide_id, real_drawers, group="slide")

    # 2. Hinges = door zones * (3 if zone_h > 36" else 2)
    if arch in ("base_lazysusan", "wall_corner"):
        h_qty = 3 if h_in > float(hw_cfg.get("hinges_tall_threshold_in", 36.0)) else 2
        if hw_cfg.get("hinge_qty_override") not in (None, ""):
            h_qty = float(hw_cfg["hinge_qty_override"]) / 2.0
        add_hw(hw_cfg.get("hinge_165_id", "hw_hinge_165"), h_qty, group="hinge")
        add_hw(hw_cfg.get("hinge_135_id", "hw_hinge_135"), h_qty, group="hinge")
    elif arch != "base_pullout":
        hinge_id = hw_cfg.get("hinge_id", "hw_hinge_framed")
        tall_thr_mm = float(hw_cfg.get("hinges_tall_threshold_in", 36.0)) * INCH_TO_MM
        std_h = int(hw_cfg.get("hinges_per_door_std", 2))
        tall_h = int(hw_cfg.get("hinges_per_door_tall", 3))
        if hw_cfg.get("hinge_qty_override") not in (None, ""):
            total_hinges = float(hw_cfg["hinge_qty_override"])
        else:
            total_hinges = 0
            for z in geom["zones"]:
                if z["kind"] == "door":
                    per_leaf = tall_h if z["h_mm"] > tall_thr_mm else std_h
                    total_hinges += int(z["qty"]) * per_leaf
        add_hw(hinge_id, total_hinges, group="hinge")

    # 3. Shelf pins = shelves * 4
    if shelves > 0 and cat in ("base", "vanity", "wall", "tall"):
        add_hw(hw_cfg.get("shelf_pin_id", "hw_shelf_pin"), shelves * 4, group="other")

    # 4. Connectors (角码 / 乐扣连接件)
    conn_id = hw_cfg.get("connector_id", "hw_conn_corner")
    if cat in ("base", "vanity", "wall", "tall") and arch not in ("oven_drawer", "rollout_tray"):
        if hw_cfg.get("conn_qty_override") not in (None, ""):
            c_qty = float(hw_cfg["conn_qty_override"])
        else:
            w_thr = float(hw_cfg.get("conn_w_threshold_in", 24.0))
            w_ext = int(hw_cfg.get("conn_w_extra", 2))
            h_thr = float(hw_cfg.get("conn_h_threshold_in", 36.0))
            h_ext = int(hw_cfg.get("conn_h_extra", 2))
            if cat == "wall":
                c_qty = int(hw_cfg.get("wall_conn_qty", 8))
            elif cat == "tall":
                c_qty = 26
            else:
                c_qty = int(hw_cfg.get("base_conn_qty", 11))
            if not (cat == "wall" and hw_cfg.get("wall_conn_fixed", False)):
                if w_in >= w_thr and cat != "tall":
                    c_qty += w_ext
                if h_in >= h_thr and cat == "wall":
                    c_qty += h_ext
        add_hw(conn_id, c_qty, group="other")

    # 5. Corner blocks (地柜四角三角块)
    if hw_cfg.get("include_corner_blocks", True) and cat in ("base", "vanity") and arch not in ("oven_drawer", "rollout_tray"):
        add_hw(hw_cfg.get("corner_block_id", "hw_corner_block"), 4, group="other")

    # 6. Bumpers (防撞垫 = 抽面*4 + 门板*2)
    if hw_cfg.get("include_bumpers", False) and cat in ("base", "vanity", "wall", "tall"):
        b_cnt = (real_drawers + false_drawers) * int(hw_cfg.get("bumpers_per_drawer", 4)) + (doors + upper_doors) * int(hw_cfg.get("bumpers_per_door", 2))
        add_hw("hw_bumper", b_cnt, group="other")

    # 7. Handles (拉手)
    if hw_cfg.get("include_handles", False) and cat in ("base", "vanity", "wall", "tall") and arch != "rollout_tray":
        if hw_cfg.get("handle_qty_override") not in (None, ""):
            h_cnt = float(hw_cfg["handle_qty_override"])
        else:
            h_cnt = real_drawers + doors + upper_doors
        add_hw(hw_cfg.get("handle_id", "hw_handle"), h_cnt, group="other")

    # 7b. Frameless ADA removable bottom pull-out carriage hardware (-AR)
    if row.get("ada_removable") and cat in ("base", "vanity"):
        ada_hw_id = hw_cfg.get("ada_pullout_id", "hw_ada_pullout")
        if ada_hw_id in materials:
            add_hw(ada_hw_id, 1, group="special")

    # 8. Optional LG fine-grained L-brackets & screws
    if hw_cfg.get("include_lg_screws", False) and cat in ("base", "vanity", "wall", "tall") and arch not in ("oven_drawer", "rollout_tray"):
        l_brk_qty = 4 if "sink" in arch else 8
        add_hw("hw_l_bracket", l_brk_qty, group="other")
        h_tot = sum(float(x["qty"]) for x in items if x.get("hw_group") == "hinge")
        brk_tot = sum(float(x["qty"]) for x in items if x.get("mat_id") in (conn_id, "hw_l_bracket"))
        if h_tot > 0:
            add_hw("hw_screw_4_16", h_tot * 2.0, group="other")
            add_hw("hw_screw_4_20", h_tot, group="other")
        if brk_tot > 0:
            add_hw("hw_screw_35_12", brk_tot * 4.0, group="other")
        add_hw("hw_screw_4_25", real_drawers * 4 + 2, group="other")

    # 9. Special hardware (垃圾桶、木转盘、悬浮支架、上翻门支撑)
    for shw in row.get("special_hw", []):
        code = shw.get("code")
        sqty = float(shw.get("qty", 0) or 0)
        if code == "trash_bin_20l":
            add_hw("hw_trash_20l", sqty, group="special")
        elif code == "lazy_susan_wood":
            wood_id = "hw_lazy_wood_695" if w_in >= 36 else "hw_lazy_wood_660"
            add_hw(wood_id, sqty, group="special")
        elif code == "lazy_susan_iron":
            add_hw("hw_lazy_iron", sqty, group="other")
        elif code == "floating_bracket":
            add_hw("hw_floating_bracket", sqty, group="special")
        elif code == "lift_support":
            add_hw(hw_cfg.get("lift_support_id", "hw_lift_support"), sqty, group="special")

    # 10. Fixed hardware accessory bag per cabinet (五金包，如 贡总 19,250 VND)
    if cat in ("base", "vanity", "wall", "tall") and arch not in ("rollout_tray", "sample_door", "sample_door_frame"):
        fixed_bag = float(hw_cfg.get("fixed_hw_bag_cost", 0.0) or 0.0)
        if fixed_bag > 0.0:
            items.append({
                "section": "五金",
                "part": "五金小配件包(固定)",
                "mat_id": "fixed_hw_bag",
                "material": "五金包(每柜固定)",
                "hw_group": "bag",
                "l_mm": 0, "w_mm": 0, "t_mm": 0,
                "qty": 1.0, "net_m2": 0, "net_m3": 0,
                "gross_usage": 1.0, "usage_unit": "pcs",
                "mat_unit_price": round(fixed_bag, 4), "yield_rate": 1.0,
                "paint_m2": 0, "edge_m": 0,
                "unit_price": round(fixed_bag, 2),
                "mat_cost": round(fixed_bag, 2),
                "finish_cost": 0, "edge_cost": 0, "veneer_cost": 0,
                "total_cost": round(fixed_bag, 2),
            })
        elif hw_cfg.get("include_hw_bag") and hw_cfg.get("hw_bag_id") in materials:
            add_hw(hw_cfg["hw_bag_id"], 1.0, group="bag")

    return _finalize_hw(items)


def _effective_drawers_t1(row: dict[str, Any], tier1: dict[str, Any]) -> int:
    """Return effective top drawer count, splitting base single top drawer above configurable width."""
    t1_raw = int(row.get("drawers_t1", 0) or 0)
    arch = row.get("archetype", "")
    split_in = tier1.get("base_split_drawer_w_in")
    if arch == "base_standard" and t1_raw == 1 and split_in not in (None, "", 0, 0.0):
        if float(row.get("w_in") or 0.0) >= float(split_in):
            return 2
    return t1_raw


def _calc_assembled_accessory_sku(
    row: dict[str, Any],
    profile: dict[str, Any],
    carcass_cfg: dict[str, Any],
    pkg_cfg: dict[str, Any],
    finance_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    currency_ctx: dict[str, Any],
    tier1: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate ASSEMBLED / SZ assembled engineering accessories per 辅料 & 汇总 rules."""
    inc = _row_include_flags(tier1)
    base_currency = currency_ctx["base_currency"]
    divisor = currency_ctx["divisor"]
    w_mm = float(row["w_in"]) * INCH_TO_MM
    h_mm = float(row["h_in"]) * INCH_TO_MM
    d_mm = float(row["d_in"]) * INCH_TO_MM
    arch = row.get("archetype", "accessory")
    sku_up = str(row.get("sku", "") or "").upper().strip()

    door_cfg = profile.get("door", {})
    door_mat = door_cfg.get("mat_border", "hdf_mel_18")
    wall_door_mat = door_cfg.get("wall_mat_border") or door_mat
    carc_mat = carcass_cfg.get("side_mat_id", "ply_mel_18_cn")
    back_mat = carcass_cfg.get("back_mat_id", "ply_mel_5_cn")
    edg_id = carcass_cfg.get("edge_id", "edge_pvc_cn")
    edge_allow = float(carcass_cfg.get("edge_allow_mm", 120.0) or 120.0)

    fw, fh = min(w_mm, h_mm), max(w_mm, h_mm)
    lines: list[dict[str, Any]] = []

    def _add_acc(part_name: str, l: float, w: float, t: float, q: float, *, mat: str, yld: float, edge: bool = True, gdir: str = "V") -> None:
        el = ((l + w + edge_allow) * 2.0 * q / 1000.0) if (edge and edg_id != "edge_none") else 0.0
        lines.append(_calc_part_cost(
            section="辅料", part_name=part_name,
            l_mm=l, w_mm=w, t_mm=t, qty=q,
            mat_id=mat, finish_id="finish_none",
            edge_id=edg_id if edge else "edge_none", veneer_id="veneer_none",
            edge_len_m=el, materials=materials, base_currency=base_currency,
            grain_dir=gdir,
            grain_l_mm=max(l, w) if gdir == "V" else l,
            grain_w_mm=min(l, w) if gdir == "V" else w,
            yield_override=yld,
        ))

    if arch == "filler":
        use_mat = wall_door_mat if sku_up.startswith("W") else door_mat
        _add_acc("塞板(吊柜门料)", fw, fh, 19.0, 1, mat=use_mat, yld=0.75)
        share, box_l, box_w, box_h, labor_rate = 10, fh + 15.0, fw * 2.0 + 15.0, 19.0 * 5.0 + 15.0, 0.90
    elif arch == "filler_base_3pc":
        _add_acc("塞板(地柜门料)", fw, max(fh - 114.0, 50.0), 19.0, 1, mat=door_mat, yld=0.75)
        _add_acc("塞板返回条", fw, 90.0, 19.0, 1, mat=door_mat, yld=0.75)
        _add_acc("塞板踢脚段", fw, 114.0, 19.0, 1, mat=door_mat, yld=0.75)
        share, box_l, box_w, box_h, labor_rate = 5, fh + 15.0, 19.0 * 5.0 + 90.0 + 15.0, fw + 15.0, 0.90
    elif arch == "toekick":
        _add_acc("5mm踢脚封板", fw, fh, 5.0, 1, mat=back_mat, yld=0.75, edge=False, gdir="H")
        share, box_l, box_w, box_h, labor_rate = 20, fh + 15.0, fw + 15.0, 5.0 * 20.0 + 15.0, 0.90
    elif arch == "bpc_pillar":
        _add_acc("装饰前封板", w_mm, h_mm, 19.0, 1, mat=door_mat, yld=0.75)
        _add_acc("侧板", h_mm, max(d_mm - 18.0, 50.0), 19.0, 2, mat=carc_mat, yld=0.75)
        _add_acc("内连接条", h_mm, max(w_mm - 36.0, 40.0), 19.0, 5, mat=carc_mat, yld=0.75, edge=False)
        share, box_l, box_w, box_h, labor_rate = 1, h_mm + 15.0, d_mm + 15.0, w_mm + 15.0, 0.30
    elif arch == "kinsert_apron":
        _add_acc("底承板", w_mm, d_mm, 19.0, 1, mat=carc_mat, yld=0.75, gdir="H")
        _add_acc("前围条", w_mm, h_mm, 19.0, 1, mat=carc_mat, yld=0.75, gdir="H")
        _add_acc("侧围条", d_mm, h_mm, 19.0, 2, mat=carc_mat, yld=0.75, gdir="H")
        share, box_l, box_w, box_h, labor_rate = 1, w_mm + 15.0, d_mm + 15.0, h_mm + 15.0, 0.30
    elif arch == "rep_panel":
        _add_acc("冰箱侧封板", fh, fw, 18.0, 1, mat=carc_mat, yld=0.85)
        share, box_l, box_w, box_h, labor_rate = 1, fh + 15.0, fw + 15.0, 18.0 + 15.0, 0.35
    elif arch == "qb_island_panel":
        _add_acc("中岛背板主面板", w_mm, h_mm, 18.0, 1, mat=carc_mat, yld=0.85, gdir="H")
        _add_acc("中岛侧回板", d_mm, h_mm, 18.0, 2, mat=carc_mat, yld=0.85)
        share, box_l, box_w, box_h, labor_rate = 1, w_mm + 15.0, h_mm + 15.0, 18.0 * 2.0 + 15.0, 0.275
    else:
        # dwp_panel, WEP*, panel_door_mat, panel_skin
        if sku_up.startswith("WEP"):
            use_mat = wall_door_mat
        elif arch in ("dwp_panel", "panel_door_mat"):
            use_mat = door_mat
        else:
            use_mat = carc_mat
        t_p = 19.0 if (use_mat in (door_mat, wall_door_mat)) else 18.0
        _add_acc("门料装饰封板", fw, fh, t_p, 1, mat=use_mat, yld=0.75)
        share = 5 if (sku_up.startswith("WEP") or arch == "dwp_panel") else max(int(row.get("pack_share", 5) or 5), 1)
        box_l, box_w, box_h, labor_rate = fh + 15.0, fw + 15.0, t_p * share + 15.0, 0.50

    if pkg_cfg.get("box_h_override_mm") not in (None, ""):
        box_h = float(pkg_cfg["box_h_override_mm"])
    if finance_cfg.get("labor_rate_override") not in (None, ""):
        labor_rate = float(finance_cfg["labor_rate_override"])

    wood_cost = sum(x["total_cost"] for x in lines)
    if inc["include_packaging"]:
        pkg = _calc_packaging(
            box_l_mm=box_l, box_w_mm=box_w, box_h_mm=box_h,
            pkg_cfg=pkg_cfg, materials=materials, base_currency=base_currency,
            share_div=share, include_corners=False,
        )
        vol_cbm = round(max(((box_l + 25.0) * (box_w + 20.0) * (box_h + 15.0) / 1e9) / share, 0.002), 3)
    else:
        pkg = _zero_pkg()
        vol_cbm = 0.0
    pkg_cost = pkg["total_cost"]
    labor_cost = (wood_cost + pkg_cost) * labor_rate
    misc_factor = 1.05
    n_base = (wood_cost + pkg_cost + labor_cost) * misc_factor
    profit_rate = float(finance_cfg.get("accessory_profit_rate", 0.23))
    total_base = n_base * (1.0 + profit_rate)

    unit_price = round(total_base / divisor, 2)
    for d in (finance_cfg.get("discount_steps") or []):
        unit_price = round(unit_price * (1.0 - float(d)), 2)

    return {
        "unit_price": unit_price,
        "carcass_price": 0.0,
        "front_prices": {profile.get("id", "two_tone_pet"): unit_price},
        "volume_cbm": vol_cbm,
        "bom_lines": lines,
        "pkg": pkg,
        "waterfall": {
            "wood_cost": round(wood_cost, 2),
            "hw_cost": 0.0,
            "pkg_cost": round(pkg_cost, 2),
            "labor_cost": round(n_base - wood_cost - pkg_cost, 2),
            "profit_added": round(total_base - n_base, 2),
            "total_base": round(total_base, 2),
            "divisor": divisor,
            "unit_price": unit_price,
        },
    }


def _calc_accessory_sku(
    row: dict[str, Any],
    profile: dict[str, Any],
    carcass_cfg: dict[str, Any],
    hw_cfg: dict[str, Any],
    pkg_cfg: dict[str, Any],
    finance_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    currency_ctx: dict[str, Any],
    nesting_cfg: dict[str, Any] | None = None,
    tier1: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate BOM, CBM, and price for fillers, panels, moldings, floating shelves, sample doors."""
    if finance_cfg.get("markup_scope") == "assembled_wood_pkg":
        return _calc_assembled_accessory_sku(row, profile, carcass_cfg, pkg_cfg, finance_cfg, materials, currency_ctx, tier1=tier1)
    inc = _row_include_flags(tier1)
    base_currency = currency_ctx["base_currency"]
    divisor = currency_ctx["divisor"]
    w_in = float(row["w_in"])
    h_in = float(row["h_in"])
    d_in = float(row["d_in"])
    w_mm = _dim_in_to_mm(w_in, tier1)
    h_mm = _dim_in_to_mm(h_in, tier1)
    d_mm = _dim_in_to_mm(d_in, tier1)
    arch = row.get("archetype", "accessory")
    share = max(int(row.get("pack_share", 1) or 1), 1)

    door_cfg = profile.get("door", {})
    frame_cfg = profile.get("frame", {})
    door_mat = door_cfg.get("mat_border", "pb_mel_18")
    door_fin = door_cfg.get("finish_id", "finish_none")
    door_edg = door_cfg.get("edge_id", "edge_pvc")
    door_ven = door_cfg.get("veneer_id", "veneer_none")

    lines: list[dict[str, Any]] = []
    hw_cost = 0.0
    is_mel_acc = (door_fin == "finish_none")
    acc_pkg_cfg = pkg_cfg
    include_corners = (share == 1)
    c_style_acc = carcass_cfg.get("carcass_style", "standard")
    pad_acc = pkg_cfg.get("outer_vol_pad_mm")

    if c_style_acc == "ss_framed":
        fin_acc = carcass_cfg.get("finish_id", "ss_paint_clear")
        ply12 = carcass_cfg.get("side_mat_id", "ss_ply_birch_12")
        ply18 = carcass_cfg.get("shelf_mat_id", "ss_ply_birch_18")
        mdf5 = door_cfg.get("mat_panel", "ss_mdf_birch_5")
        planed = frame_cfg.get("mat_id", "ss_birch_planed")
        spec_mat = door_cfg.get("mat_border", "ss_birch_spec")
        sku_up_acc = str(row.get("sku", "") or "").upper().strip()

        def _ss_acc_part(pname: str, pl: float, pw: float, pt: float, pq: float, *, mat: str, ps: int = 1, gdir: str = "L", fin: str = fin_acc, yld: float | None = 0.85) -> None:
            lines.append(_calc_part_cost(
                section="辅料", part_name=pname,
                l_mm=pl, w_mm=pw, t_mm=pt, qty=pq,
                mat_id=mat, finish_id=fin, edge_id="edge_none", veneer_id="veneer_none",
                edge_len_m=0.0, materials=materials, base_currency=base_currency,
                grain_dir=gdir, grain_l_mm=pl, grain_w_mm=pw, yield_override=yld, paint_sides=ps,
            ))

        share = 1
        include_corners = False
        labor_override_ss: float | None = None
        l_acc, w_acc = max(w_mm, h_mm), min(w_mm, h_mm)
        if arch == "return_end_panel":
            share = 5
            if w_in <= 4.0 and d_in >= 12.0:  # DWR3 (w=3, h=34.5, d=24)
                _ss_acc_part("山板", h_mm, max(d_mm - 14.0, 100.0), 12.0, 1, mat=ply12, ps=1, gdir="V")
                _ss_acc_part("柱子", h_mm, max(w_mm, 38.0), 19.0, 1, mat=planed, ps=0, gdir="V", fin="finish_none")
                box_l, box_w, box_h = h_mm + 15.0, max(d_mm - 14.0, 100.0) + 15.0, 129.0
            else:  # TEP / BCE (w=1.5..30, h=96, d=24)
                side_w = max(d_mm - 14.0, 100.0) if d_in >= 12.0 else max(w_mm, 100.0)
                _ss_acc_part("封板", h_mm, side_w, 12.0, 1, mat=ply12, ps=1, gdir="V")
                _ss_acc_part("柱子", h_mm, max(w_mm if w_in <= 6.0 else 38.1, 38.1), 19.0, 1, mat=planed, ps=0, gdir="V", fin="finish_none")
                box_l, box_w, box_h = h_mm + 15.0, side_w + 15.0, 129.0
        elif arch == "panel_shelf":
            share = 10
            _ss_acc_part("层板", l_acc, w_acc, 18.0, 1, mat=ply18, ps=2)
            box_l, box_w, box_h = l_acc + 15.0, w_acc + 15.0, 195.0
        elif arch == "panel_struct":
            share = 10
            _ss_acc_part("封板", l_acc, w_acc, 12.0, 1, mat=ply12, ps=1)
            box_l, box_w, box_h = l_acc + 15.0, w_acc + 15.0, 135.0
        elif arch in ("panel_skin", "toekick"):
            share = 10
            mdf_acc = "ss_mdf_birch_5_acc" if (arch == "panel_skin" and l_acc >= 2000.0 and w_acc >= 600.0 and "ss_mdf_birch_5_acc" in materials) else mdf5
            _ss_acc_part("饰面/踢脚板", l_acc, w_acc, 6.35, 1, mat=mdf_acc, ps=1)
            box_l, box_w, box_h = l_acc + 15.0, w_acc + 15.0, 78.5
        elif arch in ("filler", "filler_base_3pc", "molding"):
            if arch == "filler" and sku_up_acc.startswith("OP"):
                _ss_acc_part("开放框竖柱", h_mm, 38.1, 19.0, 2, mat=planed, ps=0, gdir="V", fin="finish_none")
                _ss_acc_part("开放框横档", max(w_mm - 76.2 + 32.0, 100.0), 38.1, 19.0, 2, mat=planed, ps=0, gdir="H", fin="finish_none")
                _ss_acc_part("开放框中竖柱", max(h_mm - 76.2 + 32.0, 100.0), 38.1, 19.0, 1, mat=planed, ps=0, gdir="V", fin="finish_none")
                share = 1
                labor_override_ss = 0.23
                box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, 45.0
            elif arch == "molding":
                share = 10
                prof_factor = 0.42 if d_mm > 16.0 else 1.0
                _ss_acc_part("线条", l_acc, max(w_acc, 19.0), max(d_mm * prof_factor, 6.35), 1, mat=planed, ps=0, fin="finish_none")
                labor_override_ss = 0.28
                box_l, box_w, box_h = l_acc + 15.0, max(w_acc, 19.0) + 15.0, 53.1
            else:
                share = 10
                _ss_acc_part("塞板/线条", l_acc, max(w_acc, 19.0), max(d_mm, 6.35), 1, mat=planed, ps=0, fin="finish_none")
                box_l, box_w, box_h = l_acc + 15.0, max(w_acc, 19.0) + 15.0, 53.1
        elif arch == "wood_decor":
            _ss_acc_part("实木装饰件", l_acc, max(w_acc, 38.0), max(d_mm, 38.0), 1, mat=spec_mat, ps=0, fin="finish_none")
            box_l, box_w, box_h = l_acc + 15.0, max(w_acc, 38.0) + 15.0, max(d_mm + 20.0, 80.0)
        elif arch in ("sample_door", "sample_door_frame"):
            geom = _compute_front_zones_geometry(row, {"structure": "framed" if arch == "sample_door_frame" else "frameless", "outer_margin_w_mm": 0.0, "outer_margin_h_mm": 0.0, "gap_h_mm": 0.0, "gap_v_mm": 0.0, "toe_kick_h_mm": 0.0})
            fk = _calc_front_kit_for_profile(row, geom, profile, {}, materials, base_currency, nesting_cfg=nesting_cfg)
            lines.extend(fk["lines"])
            if arch == "sample_door_frame":
                hw_cost += 3.90
            bag_p = _mat_price(materials, hw_cfg.get("hw_bag_id", "ss_hw_bag"), base_currency)
            if arch == "sample_door":
                hw_cost += bag_p
            elif "CSF" in sku_up_acc:
                hw_cost += bag_p * 0.5
            box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, 45.0
        else:
            _ss_acc_part("辅助木件", l_acc, max(w_acc, 38.0), max(d_mm, 19.0), 1, mat=planed, ps=0, fin="finish_none")
            bag_p = _mat_price(materials, hw_cfg.get("hw_bag_id", "ss_hw_bag"), base_currency)
            if arch == "stem_glass_rack":
                hw_cost += bag_p
            box_l, box_w, box_h = l_acc + 15.0, max(w_acc, 38.0) + 15.0, 60.0

        wood_cost = sum(x["total_cost"] for x in lines if x.get("section") != "五金")
        pkg = _calc_packaging(
            box_l_mm=box_l, box_w_mm=box_w, box_h_mm=box_h,
            pkg_cfg=acc_pkg_cfg, materials=materials, base_currency=base_currency,
            share_div=share, include_corners=False,
        )
        pkg_cost = pkg["total_cost"]
        w_lab = wood_cost * float(labor_override_ss if labor_override_ss is not None else finance_cfg.get("carcass_labor_rate", 0.23))
        p_lab = (pkg_cost + hw_cost) * float(finance_cfg.get("hw_labor_rate", 0.15))
        labor_cost = w_lab + p_lab
        profit_rate = float(finance_cfg.get("accessory_profit_rate", 0.12))
        total_base = (wood_cost + hw_cost + pkg_cost + labor_cost) * (1.0 + profit_rate)
        unit_price = round(total_base / divisor, 2)
        vol_cbm = round(max((box_l * box_w * box_h / 1e9) / share, 0.002), 3)
        return {
            "unit_price": unit_price,
            "carcass_price": 0.0,
            "front_prices": {profile["id"]: unit_price},
            "volume_cbm": vol_cbm,
            "bom_lines": lines,
            "pkg": pkg,
            "waterfall": {
                "wood_cost": round(wood_cost, 2), "hw_cost": round(hw_cost, 2),
                "pkg_cost": round(pkg_cost, 2), "labor_cost": round(labor_cost, 2),
                "profit_added": round(total_base - (wood_cost + hw_cost + pkg_cost + labor_cost), 2),
                "total_base": round(total_base, 2), "divisor": divisor, "unit_price": unit_price,
            },
        }

    if finance_cfg.get("accessory_misc_factor") not in (None, "", 0, 0.0) and (not is_mel_acc):
        acc_y = float(finance_cfg.get("accessory_yield", 0.80))
        misc_f = float(finance_cfg["accessory_misc_factor"])
        c_fin = carcass_cfg.get("finish_id", "paint_carcass_75")
        ply12 = carcass_cfg.get("side_mat_id", "ply_birch_12")
        ply5 = carcass_cfg.get("back_mat_id", "ply_birch_5")
        rw_mat = frame_cfg.get("mat_id", "rubberwood_board")
        rw_fin = frame_cfg.get("finish_id", "paint_cover")

        def _ws_acc_part(pname: str, pl: float, pw: float, pt: float, *, mat: str, fin: str, gdir: str = "V", yld: float | None = None) -> None:
            lines.append(_calc_part_cost(
                section="辅料", part_name=pname,
                l_mm=pl, w_mm=pw, t_mm=pt, qty=1,
                mat_id=mat, finish_id=fin, edge_id="edge_none", veneer_id="veneer_none",
                edge_len_m=0.0, materials=materials, base_currency=base_currency,
                grain_dir=gdir, grain_l_mm=pl, grain_w_mm=pw, yield_override=acc_y if yld is None else yld,
            ))

        if arch == "return_end_panel":
            side_w = max(d_mm - 19.0 + 5.0, 100.0) if d_in >= 12.0 else max(w_mm, 100.0)
            _ws_acc_part("山板", side_w, h_mm, 12.0, mat=ply12, fin=c_fin)
            _ws_acc_part("塞板", max(w_mm, 38.0), h_mm, 19.0, mat=rw_mat, fin=rw_fin)
            share, box_l, box_w, box_h, labor_rate = 1, h_mm + 15.0, side_w + w_mm + 15.0, 34.0, 0.40
        elif arch in ("filler", "filler_base_3pc"):
            _ws_acc_part("塞板", w_mm, h_mm, 19.0, mat=rw_mat, fin=rw_fin, gdir="L")
            if w_in <= 3.5:
                share, box_l, box_w, box_h = 10, h_mm + 15.0, 19.0 * 10.0 + 15.0, w_mm + 15.0
            else:
                share, box_l, box_w, box_h = 5, h_mm + 15.0, w_mm + 15.0, 19.0 * 5.0 + 15.0
            labor_rate = 0.40
        elif arch == "toekick":
            l_tk, w_tk = max(w_mm, h_mm), min(w_mm, h_mm)
            _ws_acc_part("踢脚板", l_tk, w_tk, 5.0, mat=ply5, fin=c_fin, gdir="L")
            share, box_l, box_w, box_h, labor_rate = 20, l_tk + 15.0, w_tk + 15.0, 5.0 * 20.0 + 15.0, 0.60
        elif arch == "molding":
            l_m, w_m, t_m = max(w_mm, h_mm), min(w_mm, h_mm), max(d_mm, 5.0)
            _ws_acc_part("线条", l_m, w_m, t_m, mat=rw_mat, fin=rw_fin, gdir="L", yld=acc_y / 0.564)
            share, box_l, box_w, box_h, labor_rate = 25, l_m + 15.0, w_m * 5.0 + 15.0, t_m * 5.0 + 15.0, 0.60
        elif arch == "panel_skin":
            l_p, w_p = max(w_mm, h_mm), min(w_mm, h_mm)
            _ws_acc_part("5mm夹板封板", l_p, w_p, 5.0, mat=ply5, fin=c_fin, gdir="L")
            share, box_l, box_w, box_h, labor_rate = 1, l_p + 15.0, w_p + 15.0, 20.0, 0.10
        else:
            l_p, w_p = max(w_mm, h_mm), min(w_mm, h_mm)
            _ws_acc_part("装饰板", l_p, w_p, 12.0, mat=ply12, fin=c_fin, gdir="L")
            share, box_l, box_w, box_h, labor_rate = 1, l_p + 15.0, w_p + 15.0, 40.0, 0.40

        wood_cost = sum(x["total_cost"] for x in lines)
        pkg = _calc_packaging(
            box_l_mm=box_l, box_w_mm=box_w, box_h_mm=box_h,
            pkg_cfg=acc_pkg_cfg, materials=materials, base_currency=base_currency,
            share_div=share, include_corners=False,
        )
        pkg_cost = pkg["total_cost"]
        labor_cost = (wood_cost + pkg_cost) * labor_rate
        n_base = (wood_cost + pkg_cost + labor_cost) * misc_f
        profit_rate = float(finance_cfg.get("accessory_profit_rate", 0.18))
        total_base = n_base * (1.0 + profit_rate)
        unit_price = round(total_base / divisor, 2)
        raw_ws_cbm = ((box_l + 25.0) * (box_w + 25.0) * (box_h + 20.0) / 1e9) / share
        vol_cbm = round(max(raw_ws_cbm, 0.001), 3)
        return {
            "unit_price": unit_price,
            "carcass_price": 0.0,
            "front_prices": {profile["id"]: unit_price},
            "volume_cbm": vol_cbm,
            "bom_lines": lines,
            "pkg": pkg,
            "waterfall": {
                "wood_cost": round(wood_cost, 2), "hw_cost": 0.0,
                "pkg_cost": round(pkg_cost, 2), "labor_cost": round(n_base - wood_cost - pkg_cost, 2),
                "profit_added": round(total_base - n_base, 2),
                "total_base": round(total_base, 2), "divisor": divisor, "unit_price": unit_price,
            },
        }

    acc_edge_allow = float(carcass_cfg.get("edge_allow_mm", 0.0) or 0.0)

    def _acc_pkg(cfg: dict[str, Any]) -> dict[str, Any]:
        if is_mel_acc and cfg.get("carton_mat_id") == "pkg_carton_white":
            return {**cfg, "carton_mat_id": "pkg_carton_yellow", "epe_formula": "eg_volume"}
        return cfg

    if arch in ("filler", "filler_base_3pc", "molding"):
        mat_id = frame_cfg.get("mat_id", door_mat)
        fin_id = frame_cfg.get("finish_id", door_fin)
        edg_id = frame_cfg.get("edge_id", door_edg)
        ven_id = frame_cfg.get("veneer_id", door_ven)
        l_mm, w_p, t_p = max(w_mm, h_mm), min(w_mm, h_mm), d_mm
        edg_m = ((l_mm + w_p + acc_edge_allow) * 2.0 / 1000.0) if edg_id != "edge_none" else 0.0
        lines.append(_calc_part_cost(
            section="辅料", part_name="塞板/线条",
            l_mm=l_mm, w_mm=w_p, t_mm=t_p, qty=1,
            mat_id=mat_id, finish_id=fin_id, edge_id=edg_id, veneer_id=ven_id,
            edge_len_m=edg_m, materials=materials, base_currency=base_currency,
            grain_dir="L", grain_l_mm=l_mm, grain_w_mm=w_p,
        ))
        if is_mel_acc:
            box_l, box_w, box_h = l_mm + 15.0, 18.0 * share + 15.0, w_p + 15.0
            acc_pkg_cfg = _acc_pkg(pkg_cfg)
            include_corners = False
            labor_rate = 0.80 if acc_edge_allow > 0 else 0.417
            raw_cbm = (box_l * box_w * box_h / 1e9) / share
        else:
            box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, max(d_mm + 20.0, 28.0)
            labor_rate = 0.60
            raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    elif arch == "return_end_panel":
        mat_f = door_mat
        mat_c = carcass_cfg.get("side_mat_id", "pb_mel_18")
        side_w = max(d_mm - 19.0, 100.0) if d_in >= 12.0 else max(w_mm, 100.0)
        fil_w = max(w_mm, 38.0)
        lines.append(_calc_part_cost(
            section="辅料", part_name="塞板",
            l_mm=h_mm, w_mm=fil_w, t_mm=18.0, qty=1,
            mat_id=mat_f, finish_id=door_fin, edge_id=door_edg, veneer_id=door_ven,
            edge_len_m=((h_mm + fil_w + acc_edge_allow) * 2.0 / 1000.0) if door_edg != "edge_none" else 0.0,
            materials=materials, base_currency=base_currency,
            grain_dir="V", grain_l_mm=h_mm, grain_w_mm=fil_w,
        ))
        lines.append(_calc_part_cost(
            section="辅料", part_name="封板",
            l_mm=h_mm, w_mm=side_w, t_mm=18.0, qty=1,
            mat_id=mat_c, finish_id=carcass_cfg.get("finish_id", door_fin), edge_id=carcass_cfg.get("edge_id", door_edg), veneer_id="veneer_none",
            edge_len_m=((h_mm + side_w + acc_edge_allow) * 2.0 / 1000.0) if carcass_cfg.get("edge_id", door_edg) != "edge_none" else 0.0,
            materials=materials, base_currency=base_currency,
            grain_dir="V", grain_l_mm=h_mm, grain_w_mm=side_w,
        ))
        box_l, box_w, box_h = h_mm + 15.0, side_w + fil_w + 15.0, 34.05
        acc_pkg_cfg = _acc_pkg(pkg_cfg)
        include_corners = False
        labor_rate = float(finance_cfg.get("carcass_labor_rate", 0.275))
        raw_cbm = (box_l + 25.0) * (box_w + 20.0) * (box_h + 15.0) / 1e9
    elif arch == "toekick":
        mat_id = "ply_mel_5" if is_mel_acc else carcass_cfg.get("back_mat_id", "ply_birch_5")
        l_tk, w_tk = max(w_mm, h_mm), min(w_mm, h_mm)
        edg_tk = door_edg if (is_mel_acc and door_edg != "edge_none") else "edge_none"
        edg_m_tk = ((l_tk + w_tk + acc_edge_allow) * 2.0 / 1000.0) if edg_tk != "edge_none" else 0.0
        lines.append(_calc_part_cost(
            section="辅料", part_name="踢脚封板",
            l_mm=l_tk, w_mm=w_tk, t_mm=5.0, qty=1,
            mat_id=mat_id, finish_id=door_fin, edge_id=edg_tk, veneer_id="veneer_none",
            edge_len_m=edg_m_tk, materials=materials, base_currency=base_currency,
            grain_dir="L", grain_l_mm=l_tk, grain_w_mm=w_tk,
        ))
        if is_mel_acc:
            box_l, box_w, box_h = l_tk + 15.0, w_tk + 15.0, 5.0 * share + 15.0
            acc_pkg_cfg = _acc_pkg(pkg_cfg)
            include_corners = False
            labor_rate = 0.54
            raw_cbm = (box_l * box_w * box_h / 1e9) / share
        else:
            box_l, box_w, box_h = l_tk + 15.0, w_tk + 15.0, max(d_mm + 20.0, 28.0)
            labor_rate = 0.70
            raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    elif arch == "panel_skin":
        mat_id = carcass_cfg.get("back_mat_id", "ply_birch_5")
        lines.append(_calc_part_cost(
            section="辅料", part_name="5mm单面饰面板",
            l_mm=max(w_mm, h_mm), w_mm=min(w_mm, h_mm), t_mm=5.0, qty=1,
            mat_id=mat_id, finish_id=door_fin, edge_id="edge_none", veneer_id="veneer_none",
            edge_len_m=0.0, materials=materials, base_currency=base_currency,
            grain_dir="V", grain_l_mm=h_mm, grain_w_mm=w_mm,
        ))
        box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, max(d_mm + 20.0, 28.0)
        labor_rate = 0.30 if max(w_in, h_in) < 48 else 0.15
        raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    elif arch == "floating_shelf":
        # Composite 2x18mm if thick (>1.0")
        layers = 2 if d_in > 1.0 else 1
        mat_id = carcass_cfg.get("shelf_mat_id", "pb_mel_18")
        t_layer = float(carcass_cfg.get("shelf_t_mm", 18.0))
        edg_id = door_edg if door_edg != "edge_none" else "edge_pvc"
        edg_m = ((w_mm + h_mm) * 2.0 / 1000.0) * (2.0 if (is_mel_acc and layers == 2) else 1.0)
        lines.append(_calc_part_cost(
            section="辅料", part_name="复合悬浮隔板",
            l_mm=max(w_mm, h_mm), w_mm=min(w_mm, h_mm), t_mm=t_layer, qty=layers,
            mat_id=mat_id, finish_id=door_fin, edge_id=edg_id, veneer_id="veneer_none",
            edge_len_m=edg_m, materials=materials, base_currency=base_currency,
            grain_dir="L", grain_l_mm=max(w_mm, h_mm), grain_w_mm=min(w_mm, h_mm),
        ))
        for shw in row.get("special_hw", []):
            if shw.get("code") == "floating_bracket":
                b_qty = float(shw.get("qty", 1))
                b_price = _mat_price(materials, "hw_floating_bracket", base_currency)
                hw_cost += b_qty * b_price
                lines.append({
                    "section": "五金", "part": "悬浮隔板金属支架", "mat_id": "hw_floating_bracket", "material": "pcs",
                    "l_mm": 0, "w_mm": 0, "t_mm": 0, "qty": b_qty,
                    "net_m2": 0, "net_m3": 0, "gross_usage": b_qty, "usage_unit": "pcs",
                    "paint_m2": 0, "edge_m": 0,
                    "mat_cost": round(hw_cost, 2), "finish_cost": 0, "edge_cost": 0, "veneer_cost": 0,
                    "total_cost": round(hw_cost, 2),
                })
        if is_mel_acc:
            box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, float(pkg_cfg.get("box_h_override_mm") or 69.0)
            include_corners = False
            labor_rate = 0.512 if hw_cost == 0 else 0.30
            raw_cbm = (box_l * box_w * box_h / 1e9) / share
        else:
            box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, max(d_mm + 20.0, 28.0)
            labor_rate = 0.30
            raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    elif arch == "lazy_susan_tray":
        for shw in row.get("special_hw", []):
            b_qty = float(shw.get("qty", 2))
            wood_id = "hw_lazy_wood_695" if w_in >= 27.0 else "hw_lazy_wood_660"
            m = _mat_lookup(materials, wood_id)
            b_price = _mat_price(materials, wood_id, base_currency)
            line_hw = b_qty * b_price
            hw_cost += line_hw
            lines.append({
                "section": "五金", "part": m.get("name", wood_id), "mat_id": wood_id, "material": "pcs",
                "l_mm": 0, "w_mm": 0, "t_mm": 0, "qty": b_qty,
                "net_m2": 0, "net_m3": 0, "gross_usage": b_qty, "usage_unit": "pcs",
                "paint_m2": 0, "edge_m": 0,
                "mat_cost": round(line_hw, 2), "finish_cost": 0, "edge_cost": 0, "veneer_cost": 0,
                "total_cost": round(line_hw, 2),
            })
        box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, max(d_mm + 20.0, 28.0)
        labor_rate = 0.10
        raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    elif arch in ("sample_door", "sample_door_frame"):
        sd_t1 = {
            **(tier1 or {}),
            "structure": "framed" if arch == "sample_door_frame" else "frameless",
            "outer_margin_w_mm": 0.0,
            "outer_margin_h_mm": 0.0,
            "gap_h_mm": 0.0,
            "gap_v_mm": 0.0,
            "toe_kick_h_mm": 0.0,
        }
        geom = _compute_front_zones_geometry(row, sd_t1)
        fk = _calc_front_kit_for_profile(row, geom, profile, sd_t1, materials, base_currency, nesting_cfg=nesting_cfg)
        lines.extend(fk["lines"])
        if arch == "sample_door_frame" and inc["include_hardware"] and inc["include_door"]:
            h_price = _mat_price(materials, hw_cfg.get("hinge_id", "hw_hinge_framed"), base_currency)
            hw_cost += 2.0 * h_price
        box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, max(d_mm + 20.0, 28.0)
        labor_rate = 0.35
        raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    else:
        # Door-material end panels (D25-1/4*35, BEP3/4, D1336, S2496-3/4, BP2596.75, etc.)
        use_carc_mat = arch in ("panel_thick", "panel_struct") and (acc_edge_allow > 0 or arch == "panel_thick")
        mat_id = carcass_cfg.get("side_mat_id", "pb_mel_18") if (arch == "panel_thick" or (use_carc_mat and is_mel_acc and arch != "panel_door_mat")) else (door_mat if arch in ("panel_door_mat", "panel_struct") else carcass_cfg.get("side_mat_id", "pb_mel_18"))
        edg_m = ((w_mm + h_mm + acc_edge_allow) * 2.0 / 1000.0) if door_edg != "edge_none" else 0.0
        lines.append(_calc_part_cost(
            section="辅料", part_name="装饰封板/门板料",
            l_mm=max(w_mm, h_mm), w_mm=min(w_mm, h_mm), t_mm=max(d_mm, 12.0), qty=1,
            mat_id=mat_id, finish_id=door_fin, edge_id=door_edg, veneer_id=door_ven,
            edge_len_m=edg_m, materials=materials, base_currency=base_currency,
            grain_dir="V", grain_l_mm=h_mm, grain_w_mm=w_mm,
        ))
        if is_mel_acc and arch in ("panel_door_mat", "panel_struct", "panel_thick"):
            box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, 35.0
            acc_pkg_cfg = _acc_pkg(pkg_cfg)
            include_corners = False
            labor_rate = 0.275 if (arch == "panel_thick" or acc_edge_allow > 0) else 0.17
            raw_cbm = (box_l * box_w * box_h / 1e9) / share
        else:
            box_l, box_w, box_h = max(w_mm, h_mm) + 15.0, min(w_mm, h_mm) + 15.0, max(d_mm + 20.0, 28.0)
            labor_rate = 0.25
            raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)

    if pkg_cfg.get("box_h_override_mm") not in (None, ""):
        box_h = float(pkg_cfg["box_h_override_mm"])
        raw_cbm = (box_l * box_w * box_h / 1e9) / (share if share >= 5 else 1)
    if finance_cfg.get("labor_rate_override") not in (None, ""):
        labor_rate = float(finance_cfg["labor_rate_override"])

    if not inc["include_hardware"]:
        lines = [x for x in lines if x.get("section") != "五金"]
        hw_cost = 0.0

    wood_cost = sum(x["total_cost"] for x in lines if x.get("section") != "五金")
    if inc["include_packaging"]:
        pkg = _calc_packaging(
            box_l_mm=box_l, box_w_mm=box_w, box_h_mm=box_h,
            pkg_cfg=acc_pkg_cfg, materials=materials, base_currency=base_currency,
            share_div=share, include_corners=include_corners,
        )
        vol_cbm = round(max(raw_cbm, 0.002), 3)
    else:
        pkg = _zero_pkg()
        vol_cbm = 0.0
    pkg_cost = pkg["total_cost"]
    labor_cost = (wood_cost + pkg_cost) * labor_rate
    misc_acc = float(finance_cfg.get("accessory_misc_factor") or 1.0) if finance_cfg.get("accessory_misc_factor") not in (None, "", 0, 0.0) else 1.0
    profit_rate = float(finance_cfg.get("accessory_profit_rate", 0.20))

    if finance_cfg.get("markup_scope", "wood_only") == "full_cost":
        total_base = (wood_cost + hw_cost + pkg_cost + labor_cost) * misc_acc * (1.0 + profit_rate)
    elif misc_acc != 1.0:
        total_base = (wood_cost + hw_cost + pkg_cost + labor_cost) * misc_acc * (1.0 + profit_rate)
    else:
        total_base = wood_cost * (1.0 + profit_rate) + hw_cost + pkg_cost + labor_cost

    unit_price = round(total_base / divisor, 2)

    return {
        "unit_price": unit_price,
        "carcass_price": 0.0,
        "front_prices": {profile["id"]: unit_price},
        "volume_cbm": vol_cbm,
        "bom_lines": lines,
        "pkg": pkg,
        "waterfall": {
            "wood_cost": round(wood_cost, 2),
            "hw_cost": round(hw_cost, 2),
            "pkg_cost": round(pkg_cost, 2),
            "labor_cost": round(labor_cost, 2),
            "profit_added": round(total_base - (wood_cost + hw_cost + pkg_cost + labor_cost), 2),
            "total_base": round(total_base, 2),
            "divisor": divisor,
            "unit_price": unit_price,
        },
    }


LG_NESTING_YIELDS: dict[str, float] = {
    "mdf_5": 0.9600,
    "mdf_mel_5": 0.9450,
    "ply_birch_12": 0.9442,
    "ply_birch_5": 0.9417,
    "ply_mel_5": 0.9417,
    "ply_wo_5": 0.9417,
    "ply_ro_5": 0.9417,
    "ply_wal_5": 0.9417,
    "mdf_12": 0.9393,
    "mdf_7_8": 0.9393,
    "mdf_15": 0.9393,
    "mdf_wo_7_8": 0.9393,
    "mdf_wo_12": 0.9393,
    "mdf_ro_7_8": 0.9393,
    "mdf_ro_12": 0.9393,
    "mdf_birch_15": 0.9393,
    "mdf_wal_15": 0.9393,
    "pb_mel_18": 0.9380,
    "osb_mel_18": 0.9380,
    "hdf_20": 0.8980,
    "rubberwood_fj_20": 0.8864,
    "rubberwood_board": 0.8864,
    "fj_poplar_16": 0.8850,
    "ply_birch_18": 0.8837,
    "ply_wo_18": 0.8837,
    "ply_ro_18": 0.8837,
    "ply_wal_18": 0.8837,
    "ply_birch_9_single": 0.8524,
    "fj_birch_15": 0.8500,
    "fj_birch_16": 0.8500,
    "hdf_pet_18": 0.9000,
    "hdf_mel_18": 0.9000,
    "ply_mel_18_cn": 0.9000,
    "ply_mel_5_cn": 0.9400,
    "ply_birch_9_cn": 0.8500,
}


def calculate_lg_batch_procurement(
    project_data: dict[str, Any],
    calc_rows: list[dict[str, Any]],
    currency_ctx: dict[str, Any],
) -> dict[str, Any]:
    """Aggregate quantified SKUs into real 2D Guillotine sheet nesting, hardware/edge budgets, and P&L."""
    cfg = project_data.get("config", {})
    materials = project_data.get("materials", {})
    finance_cfg = cfg.get("finance", {})
    nesting_cfg = nesting_engine.normalize_nesting_cfg(cfg.get("nesting"))
    profiles = cfg.get("finish_profiles", [])
    active_pid = cfg.get("active_profile_id") or (profiles[0]["id"] if profiles else "")
    active_prof = next((p for p in profiles if p["id"] == active_pid), profiles[0] if profiles else {})
    markup_scope = finance_cfg.get("markup_scope", "wood_only")

    base_curr = currency_ctx["base_currency"]
    divisor = currency_ctx["divisor"]
    sheet_area = (nesting_cfg["sheet_l_mm"] * nesting_cfg["sheet_w_mm"]) / 1e6

    board_acc: dict[str, dict[str, Any]] = {}
    board_parts: dict[str, list[dict[str, Any]]] = {}
    finish_acc: dict[str, dict[str, Any]] = {}
    veneer_acc: dict[str, dict[str, Any]] = {}
    edge_acc: dict[str, dict[str, Any]] = {}
    hw_acc: dict[str, dict[str, Any]] = {}

    total_cartons = 0.0
    eg_pkg_all_base = 0.0
    eg_labor_all_base = 0.0
    eg_rough_cost_all_base = 0.0
    quote_revenue = 0.0

    for row in calc_rows:
        qty = row.get("qty")
        bom = row.get("bom_preview")
        if qty is None or qty <= 0 or not bom:
            continue
        q = float(qty)
        wf = bom.get("waterfall", {})
        share = max(int(row.get("pack_share", 1) or 1), 1)
        total_cartons += q / share
        eg_pkg_all_base += float(wf.get("pkg_cost", 0.0)) * q
        eg_labor_all_base += float(wf.get("labor_cost", 0.0)) * q
        eg_rough_cost_all_base += (
            float(wf.get("wood_cost", 0.0))
            + float(wf.get("hw_cost", 0.0))
            + float(wf.get("pkg_cost", 0.0))
            + float(wf.get("labor_cost", 0.0))
        ) * q
        quote_revenue += float(row.get("total_amount") or 0.0)

        for line in bom.get("bom_lines", []):
            sec = line.get("section", "")
            mid = line.get("mat_id") or ""
            if sec == "五金":
                if not mid:
                    continue
                ent = hw_acc.setdefault(mid, {"mat_id": mid, "name": line.get("part", mid), "unit": line.get("usage_unit", "pcs"), "net_qty": 0.0, "eg_cost_base": 0.0})
                ent["net_qty"] += float(line.get("qty", 0.0)) * q
                ent["eg_cost_base"] += float(line.get("total_cost", 0.0)) * q
                continue

            if mid:
                b_ent = board_acc.setdefault(mid, {"mat_id": mid, "net_m2": 0.0, "net_m3": 0.0, "eg_cost_base": 0.0})
                b_ent["net_m2"] += float(line.get("net_m2", 0.0)) * q
                b_ent["net_m3"] += float(line.get("net_m3", 0.0)) * q
                b_ent["eg_cost_base"] += float(line.get("mat_cost", 0.0)) * q
                gl = float(line.get("grain_l_mm") or line.get("l_mm") or 0.0)
                gw = float(line.get("grain_w_mm") or line.get("w_mm") or 0.0)
                lq = float(line.get("qty", 0.0)) * q
                if gl > 0 and gw > 0 and lq > 0:
                    board_parts.setdefault(mid, []).append({
                        "sku": row.get("sku", ""),
                        "part": line.get("part", ""),
                        "section": sec,
                        "grain_dir": line.get("grain_dir", "L"),
                        "grain_l_mm": gl,
                        "grain_w_mm": gw,
                        "qty": lq,
                    })

            fin_cost = float(line.get("finish_cost", 0.0)) * q
            fid = line.get("finish_id") or ""
            if fin_cost > 0 and fid and fid != "finish_none":
                f_ent = finish_acc.setdefault(fid, {"mat_id": fid, "paint_m2": 0.0, "cost_base": 0.0})
                f_ent["paint_m2"] += float(line.get("paint_m2", 0.0)) * q
                f_ent["cost_base"] += fin_cost

            ven_cost = float(line.get("veneer_cost", 0.0)) * q
            vid = line.get("veneer_id") or ""
            if ven_cost > 0 and vid and vid != "veneer_none":
                v_ent = veneer_acc.setdefault(vid, {"mat_id": vid, "veneer_m2": 0.0, "cost_base": 0.0})
                v_ent["veneer_m2"] += float(line.get("veneer_m2", 0.0)) * q
                v_ent["cost_base"] += ven_cost

            edg_m = float(line.get("edge_m", 0.0)) * q
            eid = line.get("edge_id") or ""
            if edg_m > 0 and eid and eid != "edge_none":
                e_ent = edge_acc.setdefault(eid, {"mat_id": eid, "net_m": 0.0, "eg_cost_base": 0.0})
                e_ent["net_m"] += edg_m
                e_ent["eg_cost_base"] += float(line.get("edge_cost", 0.0)) * q

    boards: list[dict[str, Any]] = []
    eg_boards_all_base = 0.0
    lg_boards_all_base = 0.0
    board_mat_ratios: dict[str, float] = {}
    for mid, b in board_acc.items():
        m = _mat_lookup(materials, mid)
        u_price = _mat_price(materials, mid, base_curr)
        unit = m.get("unit", "m2")
        raw_yield = max(float(m.get("yield_rate", 0.85) or 0.85), 0.05)
        fallback_yield = 0.9350 if (unit == "m2" and raw_yield <= 0.86) else raw_yield
        lg_yield = LG_NESTING_YIELDS.get(mid, fallback_yield)
        eg_base = b["eg_cost_base"]
        eg_boards_all_base += eg_base

        if unit == "m3":
            buf_rate = 0.03
            actual_usage = b["net_m3"] / lg_yield if lg_yield > 0 else b["net_m3"]
            budget_usage = round(actual_usage * (1.0 + buf_rate), 4)
            unit_price_disp = u_price
            lg_base = budget_usage * u_price
            actual_sheets = None
            budget_sheets = None
            n_res = None
        else:
            buf_rate = 0.02 if mid.startswith("fj_") else 0.03
            n_res = nesting_engine.nest_board_parts(board_parts.get(mid, []), nesting_cfg)
            actual_sheets = n_res["actual_sheets"]
            if actual_sheets > 0:
                lg_yield = max(n_res["yield_pct"] / 100.0, 0.05)
                budget_sheets = math.ceil(actual_sheets * (1.0 + buf_rate))
            else:
                budget_sheets = 0
            actual_usage = actual_sheets
            budget_usage = budget_sheets
            unit_price_disp = u_price * sheet_area
            lg_base = budget_sheets * unit_price_disp

        lg_boards_all_base += lg_base
        board_mat_ratios[mid] = (lg_base / eg_base) if eg_base > 0 else ((raw_yield / lg_yield) * (1.0 + buf_rate) if lg_yield > 0 else 1.0)
        boards.append({
            "mat_id": mid,
            "name": m.get("name", mid),
            "unit": "张" if unit == "m2" else "m³",
            "net_m2": round(b["net_m2"], 2),
            "net_m3": round(b["net_m3"], 4),
            "lg_yield_pct": round(lg_yield * 100.0, 2),
            "actual_sheets": actual_sheets,
            "budget_sheets": budget_sheets,
            "actual_usage": round(actual_usage, 4) if unit == "m3" else actual_usage,
            "budget_usage": budget_usage,
            "buf_pct": round(buf_rate * 100.0, 1),
            "unit_price_quote": round(unit_price_disp / divisor, 2),
            "lg_cost_base": round(lg_base, 2),
            "lg_cost_quote": round(lg_base / divisor, 2),
            "eg_cost_quote": round(eg_base / divisor, 2),
            "delta_quote": round((lg_base - eg_base) / divisor, 2),
            "pattern_count": n_res["pattern_count"] if n_res else 0,
            "total_parts": n_res["total_parts"] if n_res else 0,
            "cut_length_m": n_res["total_cut_length_m"] if n_res else 0.0,
            "reusable_offcut_count": n_res["reusable_offcut_count"] if n_res else 0,
            "reusable_offcut_m2": n_res["reusable_offcut_m2"] if n_res else 0.0,
            "oversize_notes": n_res["oversize_notes"] if n_res else [],
            "strategy_used": n_res["strategy_used"] if n_res else "volume",
            "nesting_patterns": n_res["patterns"] if n_res else [],
        })
    boards.sort(key=lambda x: x["lg_cost_quote"], reverse=True)
    total_actual_sheets = int(sum(b["actual_sheets"] or 0 for b in boards))
    total_budget_sheets = int(sum(b["budget_sheets"] or 0 for b in boards))

    finishes: list[dict[str, Any]] = []
    lg_fin_all_base = 0.0
    for fid, f in finish_acc.items():
        m = _mat_lookup(materials, fid)
        lg_fin_all_base += f["cost_base"]
        finishes.append({
            "category": "涂装油漆",
            "mat_id": fid,
            "name": m.get("name", fid),
            "unit": "m²",
            "net_qty": round(f["paint_m2"], 2),
            "buf_pct": 0.0,
            "budget_qty": round(f["paint_m2"], 2),
            "unit_price_quote": round(_mat_price(materials, fid, base_curr) / divisor, 2),
            "cost_base": round(f["cost_base"], 2),
            "cost_quote": round(f["cost_base"] / divisor, 2),
        })
    for vid, v in veneer_acc.items():
        m = _mat_lookup(materials, vid)
        lg_fin_all_base += v["cost_base"]
        finishes.append({
            "category": "实木木皮",
            "mat_id": vid,
            "name": m.get("name", vid),
            "unit": "m²",
            "net_qty": round(v["veneer_m2"], 2),
            "buf_pct": 0.0,
            "budget_qty": round(v["veneer_m2"], 2),
            "unit_price_quote": round(_mat_price(materials, vid, base_curr) / divisor, 2),
            "cost_base": round(v["cost_base"], 2),
            "cost_quote": round(v["cost_base"] / divisor, 2),
        })

    edges: list[dict[str, Any]] = []
    eg_edges_all_base = 0.0
    lg_edges_all_base = 0.0
    edge_mat_ratios: dict[str, float] = {}
    for eid, e in edge_acc.items():
        m = _mat_lookup(materials, eid)
        u_price = _mat_price(materials, eid, base_curr)
        budget_m = math.ceil(e["net_m"] * 1.05)
        lg_base = budget_m * u_price
        eg_edges_all_base += e["eg_cost_base"]
        lg_edges_all_base += lg_base
        edge_mat_ratios[eid] = (lg_base / e["eg_cost_base"]) if e["eg_cost_base"] > 0 else 1.05
        edges.append({
            "category": "PVC/木皮封边",
            "mat_id": eid,
            "name": m.get("name", eid),
            "unit": "m",
            "net_qty": round(e["net_m"], 2),
            "buf_pct": 5.0,
            "budget_qty": budget_m,
            "unit_price_quote": round(u_price / divisor, 4),
            "lg_cost_base": round(lg_base, 2),
            "cost_quote": round(lg_base / divisor, 2),
        })

    hardware: list[dict[str, Any]] = []
    eg_hw_all_base = 0.0
    lg_hw_all_base = 0.0
    hw_net_pcs_sum = 0.0
    hw_mat_ratios: dict[str, float] = {}
    for mid, h in hw_acc.items():
        u_price = _mat_price(materials, mid, base_curr)
        buf_rate = 0.03 if "slide" in mid else 0.02
        net_q = h["net_qty"]
        budget_q = math.ceil(net_q * (1.0 + buf_rate))
        lg_base = budget_q * u_price
        eg_hw_all_base += h["eg_cost_base"]
        lg_hw_all_base += lg_base
        hw_net_pcs_sum += net_q
        hw_mat_ratios[mid] = (lg_base / h["eg_cost_base"]) if h["eg_cost_base"] > 0 else (1.0 + buf_rate)
        hardware.append({
            "category": "五金件",
            "mat_id": mid,
            "name": h["name"],
            "unit": h["unit"],
            "net_qty": round(net_q, 2),
            "buf_pct": round(buf_rate * 100.0, 1),
            "budget_qty": budget_q,
            "unit_price_quote": round(u_price / divisor, 2),
            "lg_cost_base": round(lg_base, 2),
            "cost_quote": round(lg_base / divisor, 2),
        })
    hardware.sort(key=lambda x: x["cost_quote"], reverse=True)

    pkg_ratio = 1.02
    lg_pkg_all_base = eg_pkg_all_base * pkg_ratio
    packaging = {
        "total_cartons": round(total_cartons, 1),
        "eg_cost_quote": round(eg_pkg_all_base / divisor, 2),
        "buf_pct": 2.0,
        "lg_cost_base": round(lg_pkg_all_base, 2),
        "lg_cost_quote": round(lg_pkg_all_base / divisor, 2),
    }

    board_ratio = (lg_boards_all_base / eg_boards_all_base) if eg_boards_all_base > 0 else 1.0
    edge_ratio = (lg_edges_all_base / eg_edges_all_base) if eg_edges_all_base > 0 else 1.0
    hw_ratio = (lg_hw_all_base / eg_hw_all_base) if eg_hw_all_base > 0 else 1.0

    lg_wood_all_base = lg_boards_all_base + lg_fin_all_base + lg_edges_all_base
    lg_batch_cost_all_base = lg_wood_all_base + lg_hw_all_base + lg_pkg_all_base + eg_labor_all_base

    quote_revenue = round(quote_revenue, 2)
    eg_rough_total_cost = round(eg_rough_cost_all_base / divisor, 2)
    lg_batch_total_cost = round(lg_batch_cost_all_base / divisor, 2)
    cost_delta_vs_eg = round(lg_batch_total_cost - eg_rough_total_cost, 2)
    gross_profit = round(quote_revenue - lg_batch_total_cost, 2)
    gross_margin_pct = round((gross_profit / quote_revenue * 100.0) if quote_revenue > 0 else 0.0, 2)

    def _lg_b_ratio(mid: str) -> float:
        if not mid:
            return 1.0
        if mid in board_mat_ratios:
            return board_mat_ratios[mid]
        m = _mat_lookup(materials, mid)
        raw_y = max(float(m.get("yield_rate", 0.85) or 0.85), 0.05)
        u = m.get("unit", "m2")
        fb_y = 0.9350 if (u == "m2" and raw_y <= 0.86) else raw_y
        lg_y = LG_NESTING_YIELDS.get(mid, fb_y)
        buf = 0.03 if (u == "m3" or not mid.startswith("fj_")) else 0.02
        return (raw_y / lg_y) * (1.0 + buf) if lg_y > 0 else 1.0

    def _lg_e_ratio(eid: str) -> float:
        if not eid or eid == "edge_none":
            return 1.0
        return edge_mat_ratios.get(eid, 1.05)

    def _lg_h_ratio(mid: str) -> float:
        if not mid:
            return 1.0
        return hw_mat_ratios.get(mid, 1.03 if "slide" in mid else 1.02)

    tier1_cfg = cfg.get("tier1") or {}
    carc_cfg = cfg.get("carcass") or {}
    sku_rows: list[dict[str, Any]] = []
    lg_suggested_rev = 0.0
    for row in calc_rows:
        bom = row.get("bom_preview")
        if not bom:
            continue
        wf = bom.get("waterfall", {})
        qty_val = row.get("qty")
        q = float(qty_val) if (qty_val is not None and qty_val > 0) else None
        lines = bom.get("bom_lines", [])
        r_mat = sum(float(l.get("mat_cost", 0.0)) * _lg_b_ratio(l.get("mat_id", "")) for l in lines if l.get("section") != "五金")
        r_edg = sum(float(l.get("edge_cost", 0.0)) * _lg_e_ratio(l.get("edge_id", "")) for l in lines if l.get("section") != "五金")
        r_fin = sum(float(l.get("finish_cost", 0.0)) + float(l.get("veneer_cost", 0.0)) for l in lines if l.get("section") != "五金")

        hw_lines_only = [l for l in lines if l.get("section") == "五金"]
        lg_wood_u = r_mat + r_edg + r_fin
        lg_hw_u = (
            sum(float(l.get("total_cost", 0.0)) * _lg_h_ratio(l.get("mat_id", "")) for l in hw_lines_only)
            if hw_lines_only else float(wf.get("hw_cost", 0.0)) * hw_ratio
        )
        lg_pkg_u = float(wf.get("pkg_cost", 0.0)) * pkg_ratio
        lg_lab_u = float(wf.get("labor_cost", 0.0))
        lg_cost_u_base = lg_wood_u + lg_hw_u + lg_pkg_u + lg_lab_u

        eg_cost_u_base = (
            float(wf.get("wood_cost", 0.0))
            + float(wf.get("hw_cost", 0.0))
            + float(wf.get("pkg_cost", 0.0))
            + float(wf.get("labor_cost", 0.0))
        )
        eg_unit_cost = round(eg_cost_u_base / divisor, 2)
        lg_unit_cost = round(lg_cost_u_base / divisor, 2)

        row_ov = {k: v for k, v in (row.get("overrides") or {}).items() if v is not None and str(v).strip() != ""}
        cat = row.get("category", "base")
        arch = row.get("archetype", "")
        row_c_style = str(row_ov.get("carcass_style") or carc_cfg.get("carcass_style") or "")
        row_markup = str(row_ov.get("markup_scope_override") or markup_scope)
        row_profit_split = bool(finance_cfg.get("profit_split_by_drawer", False))
        if "profit_split_by_drawer" in row_ov:
            ps_val = row_ov["profit_split_by_drawer"]
            row_profit_split = (ps_val.strip().lower() in ("1", "true", "yes")) if isinstance(ps_val, str) else bool(ps_val)

        if "profit_rate_override" in row_ov:
            prof_rate = float(row_ov["profit_rate_override"])
        elif cat == "accessory":
            prof_rate = float(finance_cfg.get("accessory_profit_rate", 0.20))
        elif row_markup == "assembled_wood_pkg":
            has_real_dr_h = (
                int(row.get("drawers_t1", 0) or 0)
                + int(row.get("drawers_t2", 0) or 0)
                + int(row.get("drawers_t3", 0) or 0)
                + int(row.get("drawers_t4", 0) or 0)
            ) > 0
            if has_real_dr_h:
                prof_rate = float(finance_cfg.get("base_profit_rate", active_prof.get("profit_rate", 0.20)))
            elif cat == "tall":
                prof_rate = float(finance_cfg.get("tall_profit_rate", finance_cfg.get("wall_profit_rate", active_prof.get("profit_rate", 0.23))))
            else:
                prof_rate = float(finance_cfg.get("wall_profit_rate", active_prof.get("profit_rate", 0.23)))
        elif row_profit_split:
            eff_t1_p = _effective_drawers_t1(row, tier1_cfg)
            has_real_dr_p = (
                eff_t1_p
                + int(row.get("drawers_t2", 0) or 0)
                + int(row.get("drawers_t3", 0) or 0)
                + int(row.get("drawers_t4", 0) or 0)
            ) > 0
            if has_real_dr_p or (row_c_style == "ss_framed" and cat == "base" and arch == "base_full_door"):
                prof_rate = float(finance_cfg.get("base_profit_rate", active_prof.get("profit_rate", 0.12)))
            else:
                prof_rate = float(finance_cfg.get("wall_profit_rate", active_prof.get("profit_rate", 0.13)))
        elif cat == "tall":
            prof_rate = float(finance_cfg.get("tall_profit_rate", finance_cfg.get("wall_profit_rate", active_prof.get("profit_rate", 0.13))))
        elif cat == "wall":
            prof_rate = float(finance_cfg.get("wall_profit_rate", active_prof.get("profit_rate", 0.13)))
        else:
            prof_rate = float(finance_cfg.get("base_profit_rate", active_prof.get("profit_rate", 0.12)))

        if row_markup == "full_cost":
            lg_sug_base = lg_cost_u_base * (1.0 + prof_rate)
        elif row_markup == "assembled_wood_pkg":
            hw_lab_rate = float(row_ov.get("hw_labor_rate") if "hw_labor_rate" in row_ov else finance_cfg.get("hw_labor_rate", 0.0))
            lg_hw_lab_u = min(lg_lab_u, lg_hw_u * hw_lab_rate)
            lg_wood_pkg_lab_u = max(0.0, lg_lab_u - lg_hw_lab_u)
            lg_sug_base = (lg_wood_u + lg_pkg_u + lg_wood_pkg_lab_u) * (1.0 + prof_rate) + lg_hw_u + lg_hw_lab_u
        else:
            lg_sug_base = lg_wood_u * (1.0 + prof_rate) + lg_hw_u + lg_pkg_u + lg_lab_u
        lg_suggested_price = round(lg_sug_base / divisor, 2)
        for disc in (finance_cfg.get("discount_steps") or []):
            lg_suggested_price = round(lg_suggested_price * (1.0 - float(disc)), 2)

        quote_up = float(row.get("unit_price") or 0.0)
        row_gp = round((quote_up - lg_unit_cost) * q, 2) if q is not None else None
        row_gm = round((quote_up - lg_unit_cost) / quote_up * 100.0, 1) if quote_up > 0 else 0.0
        if q is not None:
            lg_suggested_rev += round(lg_suggested_price * q, 2)

        sku_rows.append({
            "row_idx": row["row_idx"],
            "sku": row["sku"],
            "qty": q,
            "eg_unit_cost": eg_unit_cost,
            "lg_unit_cost": lg_unit_cost,
            "unit_cost_delta": round(lg_unit_cost - eg_unit_cost, 2),
            "lg_suggested_price": lg_suggested_price,
            "quote_unit_price": quote_up,
            "row_gross_profit": row_gp,
            "row_margin_pct": row_gm,
            "lg_waterfall": {
                "wood_cost": round(lg_wood_u, 2),
                "hw_cost": round(lg_hw_u, 2),
                "pkg_cost": round(lg_pkg_u, 2),
                "labor_cost": round(lg_lab_u, 2),
                "profit_added": round(lg_sug_base - lg_cost_u_base, 2),
                "total_base": round(lg_sug_base, 2),
                "divisor": divisor,
                "carcass_price": wf.get("carcass_price"),
                "front_price": wf.get("front_price"),
                "unit_price": lg_suggested_price,
            },
        })

    return {
        "pnl": {
            "quote_revenue": quote_revenue,
            "eg_rough_total_cost": eg_rough_total_cost,
            "lg_batch_total_cost": lg_batch_total_cost,
            "cost_delta_vs_eg": cost_delta_vs_eg,
            "gross_profit": gross_profit,
            "gross_margin_pct": gross_margin_pct,
            "lg_suggested_revenue": round(lg_suggested_rev, 2),
            "board_ratio": round(board_ratio, 4),
            "hw_ratio": round(hw_ratio, 4),
            "hw_net_pcs_sum": round(hw_net_pcs_sum, 2),
            "total_actual_sheets": total_actual_sheets,
            "total_budget_sheets": total_budget_sheets,
            "total_reusable_offcuts": sum(int(b.get("reusable_offcut_count", 0)) for b in boards),
            "total_reusable_offcut_m2": round(sum(float(b.get("reusable_offcut_m2", 0.0)) for b in boards), 2),
            "total_cut_length_m": round(sum(float(b.get("cut_length_m", 0.0)) for b in boards), 1),
            "nesting_cfg": nesting_cfg,
        },
        "boards": boards,
        "finishes": finishes,
        "edges": edges,
        "hardware": hardware,
        "packaging": packaging,
        "sku_rows": sku_rows,
    }


def _infer_thickness_mm_from_mat(materials: dict[str, dict[str, Any]] | None, mat_id: str) -> float | None:
    """Infer thickness (mm) from material name prefix such as '12mm双贴红橡木皮MDF'."""
    if not materials or not mat_id:
        return None
    mat = materials.get(mat_id)
    if not mat:
        return None
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*mm", str(mat.get("name", "")), re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    return val if 1.0 <= val <= 80.0 else None


def _resolve_row_configs(
    row: dict[str, Any],
    tier1: dict[str, Any],
    carcass_cfg: dict[str, Any],
    profiles: list[dict[str, Any]],
    active_profile: dict[str, Any],
    hw_cfg: dict[str, Any],
    pkg_cfg: dict[str, Any],
    finance_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Apply optional per-cabinet overrides cleanly on shallow/deep copies without mutating global config."""
    raw_ov = row.get("overrides") or {}
    ov = {k: v for k, v in raw_ov.items() if v is not None and str(v).strip() != ""}
    if not ov:
        return tier1, carcass_cfg, profiles, active_profile, hw_cfg, pkg_cfg, finance_cfg

    r_t1 = dict(tier1)
    if "structure" in ov:
        new_struct = str(ov["structure"])
        old_struct = tier1.get("structure", "framed")
        r_t1["structure"] = new_struct
        if new_struct != old_struct:
            if "outer_margin_w_mm" not in ov:
                r_t1["outer_margin_w_mm"] = 6.0 if new_struct == "framed" else 2.0
            if "outer_margin_h_mm" not in ov:
                r_t1["outer_margin_h_mm"] = 6.0 if new_struct == "framed" else 2.0
    for k in (
        "outer_margin_w_mm", "outer_margin_h_mm", "gap_h_mm", "gap_v_mm",
        "drawer_t1_h_mm", "drawer_t2_h_mm", "drawer_t3_h_mm", "toe_kick_h_mm",
        "drawer_box_t1_h_mm", "drawer_box_t2_h_mm", "drawer_box_t3_h_mm",
    ):
        if k in ov:
            r_t1[k] = float(ov[k])
    if "drawer_depth_mm" in ov:
        r_t1["drawer_depth_base_mm"] = float(ov["drawer_depth_mm"])
        r_t1["drawer_depth_vanity_mm"] = float(ov["drawer_depth_mm"])
    for bk in MODULE_INCLUDE_KEYS:
        if bk in ov:
            r_t1[bk] = _parse_bool_flag(ov[bk], True)

    r_carc = dict(carcass_cfg)
    if "side_mat_id" in ov:
        sm = str(ov["side_mat_id"])
        r_carc["side_mat_id"] = sm
        r_carc["top_bottom_mat_id"] = sm
        r_carc["shelf_mat_id"] = sm
        r_carc["toekick_mat_id"] = sm
        inferred_side_t = _infer_thickness_mm_from_mat(materials, sm)
        if inferred_side_t is not None and "side_t_mm" not in ov:
            r_carc["side_t_mm"] = inferred_side_t
            r_carc["top_bottom_t_mm"] = inferred_side_t
            r_carc["shelf_t_mm"] = inferred_side_t
            r_carc["toekick_t_mm"] = inferred_side_t
    if "back_mat_id" in ov:
        bm = str(ov["back_mat_id"])
        r_carc["back_mat_id"] = bm
        if "back_t_mm" not in ov:
            inferred_back_t = _infer_thickness_mm_from_mat(materials, bm)
            if inferred_back_t is not None:
                r_carc["back_t_mm"] = inferred_back_t
    if "drawer_side_mat_id" in ov:
        dsm = str(ov["drawer_side_mat_id"])
        r_carc["drawer_side_mat_id"] = dsm
        if "drawer_side_t_mm" not in ov:
            inferred_ds_t = _infer_thickness_mm_from_mat(materials, dsm)
            if inferred_ds_t is not None:
                r_carc["drawer_side_t_mm"] = inferred_ds_t
                r_carc["drawer_front_t_mm"] = inferred_ds_t
    if "drawer_bottom_mat_id" in ov:
        dbm = str(ov["drawer_bottom_mat_id"])
        r_carc["drawer_bottom_mat_id"] = dbm
        if "drawer_bottom_t_mm" not in ov:
            inferred_db_t = _infer_thickness_mm_from_mat(materials, dbm)
            if inferred_db_t is not None:
                r_carc["drawer_bottom_t_mm"] = inferred_db_t
    if "side_t_mm" in ov:
        st = float(ov["side_t_mm"])
        r_carc["side_t_mm"] = st
        r_carc["top_bottom_t_mm"] = st
        r_carc["shelf_t_mm"] = st
        r_carc["toekick_t_mm"] = st
    if "back_t_mm" in ov:
        r_carc["back_t_mm"] = float(ov["back_t_mm"])
    if "drawer_side_t_mm" in ov:
        dst = float(ov["drawer_side_t_mm"])
        r_carc["drawer_side_t_mm"] = dst
        r_carc["drawer_front_t_mm"] = dst
    if "drawer_bottom_t_mm" in ov:
        r_carc["drawer_bottom_t_mm"] = float(ov["drawer_bottom_t_mm"])
    if "carcass_finish_id" in ov:
        r_carc["finish_id"] = str(ov["carcass_finish_id"])
    if "carcass_edge_id" in ov:
        r_carc["edge_id"] = str(ov["carcass_edge_id"])
    if "drawer_finish_id" in ov:
        r_carc["drawer_finish_id"] = str(ov["drawer_finish_id"])
    if "drawer_edge_id" in ov:
        r_carc["drawer_edge_id"] = str(ov["drawer_edge_id"])
    if "drawer_slide_clearance_mm" in ov:
        r_carc["drawer_slide_clearance_mm"] = float(ov["drawer_slide_clearance_mm"])
    if "shelf_setback_mm" in ov:
        r_carc["shelf_setback_mm"] = float(ov["shelf_setback_mm"])
    if "use_back_stretchers" in ov:
        val = ov["use_back_stretchers"]
        r_carc["use_back_stretchers"] = (val.strip().lower() in ("1", "true", "yes")) if isinstance(val, str) else bool(val)
    if "frameless_back_stretchers" in ov:
        val = ov["frameless_back_stretchers"]
        r_carc["frameless_back_stretchers"] = (val.strip().lower() in ("1", "true", "yes")) if isinstance(val, str) else bool(val)
    if "edge_band_mode" in ov:
        r_carc["edge_band_mode"] = str(ov["edge_band_mode"])
    if "drawer_joint" in ov:
        r_carc["drawer_joint"] = str(ov["drawer_joint"])
    if "paint_sides" in ov:
        r_carc["paint_sides"] = int(ov["paint_sides"])

    profile_keys = (
        "structure", "frame_mat_id", "frame_stile_w_mm", "frame_stile_t_mm",
        "frame_rail_w_mm", "frame_mid_rail_w_mm", "frame_finish_id", "frame_edge_id",
        "door_mode", "door_mat_id", "door_panel_mat_id", "door_t_mm", "door_panel_t_mm",
        "door_border_w_mm", "door_rail_w_mm", "door_tenon_depth_mm", "door_groove_depth_mm",
        "door_finish_id", "door_edge_id", "profit_rate_override",
    )
    r_profiles = profiles
    r_active = active_profile
    if any(k in ov for k in profile_keys):
        r_profiles = copy.deepcopy(profiles)
        apid = active_profile.get("id")
        r_active = next((p for p in r_profiles if p.get("id") == apid), r_profiles[0] if r_profiles else {})
        if r_active:
            f_cfg = r_active.setdefault("frame", {})
            if r_t1.get("structure") == "framed":
                # Sensible hardwood frame defaults when flipping a frameless melamine preset cabinet to framed
                if "frame_mat_id" not in ov and f_cfg.get("mat_id") in ("pb_mel_18", "", None):
                    f_cfg["mat_id"] = "rubberwood_board"
                    if "frame_finish_id" not in ov and f_cfg.get("finish_id") in ("finish_none", "", None):
                        f_cfg["finish_id"] = "paint_cover"
                    if f_cfg.get("edge_id") == "edge_pvc_fl":
                        f_cfg["edge_id"] = "edge_none"
                elif "frame_finish_id" not in ov and f_cfg.get("finish_id") in ("finish_none", "", None):
                    f_cfg["finish_id"] = "paint_cover"
            if "frame_mat_id" in ov:
                fm = str(ov["frame_mat_id"])
                f_cfg["mat_id"] = fm
                if not f_cfg["mat_id"].startswith("pb_mel") and f_cfg.get("edge_id") == "edge_pvc_fl":
                    f_cfg["edge_id"] = "edge_none"
                if "frame_stile_t_mm" not in ov:
                    inferred_fr_t = _infer_thickness_mm_from_mat(materials, fm)
                    if inferred_fr_t is not None:
                        f_cfg["stile_t_mm"] = inferred_fr_t
                        f_cfg["rail_t_mm"] = inferred_fr_t
            if "frame_stile_w_mm" in ov:
                sw = float(ov["frame_stile_w_mm"])
                f_cfg["stile_w_mm"] = sw
                f_cfg["rail_w_mm"] = sw
            if "frame_stile_t_mm" in ov:
                ft = float(ov["frame_stile_t_mm"])
                f_cfg["stile_t_mm"] = ft
                f_cfg["rail_t_mm"] = ft
            if "frame_rail_w_mm" in ov:
                f_cfg["rail_w_mm"] = float(ov["frame_rail_w_mm"])
            if "frame_mid_rail_w_mm" in ov:
                f_cfg["mid_rail_w_mm"] = float(ov["frame_mid_rail_w_mm"])
            if "frame_finish_id" in ov:
                f_cfg["finish_id"] = str(ov["frame_finish_id"])
            if "frame_edge_id" in ov:
                f_cfg["edge_id"] = str(ov["frame_edge_id"])

            for zk in ("door", "drawer_t1", "drawer_t2", "drawer_t3"):
                if zk in r_active and isinstance(r_active[zk], dict):
                    z = r_active[zk]
                    if "door_mode" in ov:
                        dm_mode = str(ov["door_mode"])
                        z["mode"] = dm_mode
                        if dm_mode == "five_piece":
                            if float(z.get("border_w_mm", 0) or 0) <= 0:
                                z["border_w_mm"] = 70.0
                            z["rail_w_mm"] = float(z.get("rail_w_mm") or z["border_w_mm"])
                            if z.get("joint_mode", "cope_tenon") == "cope_tenon":
                                if float(z.get("tenon_depth_mm", 0) or 0) <= 0:
                                    z["tenon_depth_mm"] = 15.0
                                if float(z.get("groove_depth_mm", 0) or 0) <= 0:
                                    z["groove_depth_mm"] = 14.0
                    if "door_mat_id" in ov:
                        dmat = str(ov["door_mat_id"])
                        z["mat_border"] = dmat
                        if "door_panel_mat_id" not in ov:
                            z["mat_panel"] = dmat
                        inferred_dm_t = _infer_thickness_mm_from_mat(materials, dmat)
                        if inferred_dm_t is not None:
                            if "door_t_mm" not in ov:
                                z["slab_t_mm"] = inferred_dm_t
                                z["border_t_mm"] = inferred_dm_t
                            if "door_panel_mat_id" not in ov and "door_panel_t_mm" not in ov:
                                z["panel_t_mm"] = inferred_dm_t
                    if "door_panel_mat_id" in ov:
                        dpmat = str(ov["door_panel_mat_id"])
                        z["mat_panel"] = dpmat
                        if "door_panel_t_mm" not in ov:
                            inferred_dp_t = _infer_thickness_mm_from_mat(materials, dpmat)
                            if inferred_dp_t is not None:
                                z["panel_t_mm"] = inferred_dp_t
                    if "door_t_mm" in ov:
                        dt = float(ov["door_t_mm"])
                        z["slab_t_mm"] = dt
                        z["border_t_mm"] = dt
                    if "door_panel_t_mm" in ov:
                        z["panel_t_mm"] = float(ov["door_panel_t_mm"])
                    if "door_border_w_mm" in ov:
                        bw = float(ov["door_border_w_mm"])
                        z["border_w_mm"] = bw
                        z["rail_w_mm"] = bw
                    if "door_rail_w_mm" in ov:
                        z["rail_w_mm"] = float(ov["door_rail_w_mm"])
                    if "door_tenon_depth_mm" in ov:
                        z["tenon_depth_mm"] = float(ov["door_tenon_depth_mm"])
                    if "door_groove_depth_mm" in ov:
                        z["groove_depth_mm"] = float(ov["door_groove_depth_mm"])
                    if "door_finish_id" in ov:
                        z["finish_id"] = str(ov["door_finish_id"])
                    if "door_edge_id" in ov:
                        z["edge_id"] = str(ov["door_edge_id"])
            if "profit_rate_override" in ov:
                r_active["profit_rate"] = float(ov["profit_rate_override"])

    r_hw = dict(hw_cfg)
    for k in ("hinge_id", "slide_id", "connector_id"):
        if k in ov:
            r_hw[k] = str(ov[k])
    if "include_corner_blocks" in ov:
        val = ov["include_corner_blocks"]
        r_hw["include_corner_blocks"] = (val.strip().lower() in ("1", "true", "yes")) if isinstance(val, str) else bool(val)
    for k in ("hinge_qty_override", "conn_qty_override", "handle_qty_override"):
        if k in ov:
            r_hw[k] = float(ov[k])

    r_pkg = dict(pkg_cfg)
    for k in ("pack_mode", "carton_style", "carton_mat_id", "epe_formula"):
        if k in ov:
            r_pkg[k] = str(ov[k])
    if "carton_style" in ov and "carton_w_allow_mm" not in ov:
        r_pkg.pop("carton_w_allow_mm", None)
    if "box_h_override_mm" in ov:
        r_pkg["box_h_override_mm"] = float(ov["box_h_override_mm"])

    r_fin = dict(finance_cfg)
    if "labor_rate_override" in ov:
        lr = float(ov["labor_rate_override"])
        r_fin["carcass_labor_rate"] = lr
        r_fin["door_labor_rate"] = lr
        r_fin["labor_rate_override"] = lr
    if "profit_rate_override" in ov:
        pr = float(ov["profit_rate_override"])
        r_fin["base_profit_rate"] = pr
        r_fin["wall_profit_rate"] = pr
        r_fin["tall_profit_rate"] = pr
        r_fin["accessory_profit_rate"] = pr
        r_fin["profit_rate_override"] = pr
    if "markup_scope_override" in ov:
        r_fin["markup_scope"] = str(ov["markup_scope_override"])
    if "fixed_hw_bag_cost" in ov:
        r_hw["fixed_hw_bag_cost"] = float(ov["fixed_hw_bag_cost"])
    if "profit_split_by_drawer" in ov:
        val = ov["profit_split_by_drawer"]
        r_fin["profit_split_by_drawer"] = (val.strip().lower() in ("1", "true", "yes")) if isinstance(val, str) else bool(val)

    return r_t1, r_carc, r_profiles, r_active, r_hw, r_pkg, r_fin


IRREGULAR_ARCHETYPE_WARNINGS: dict[str, tuple[str, str]] = {
    # Corner / blind / diagonal cabinets
    "base_blind": ("异形·盲角地柜", "盲角中柱宽度、可见门宽及内部隔板因客户图纸而异，建议核对单柜BOM尺寸与门宽"),
    "base_lazysusan": ("异形·转角地柜", "L型转角前框短横、折门门宽、转盘五金及包装折算因工艺而异，建议核对图纸"),
    "base_lazysusan_notray": ("异形·转角地柜", "L型转角前框短横、折门门宽及包装折算因工艺而异，建议核对图纸"),
    "base_corner_er": ("异形·转角地柜", "转角地柜拐角门宽、侧板结构及包装尺寸因图纸而异，建议核对单柜BOM"),
    "sink_corner": ("异形·转角水槽", "斜角水槽前框加宽柱、门宽及背板开孔因图纸而异，建议核对单柜BOM"),
    "wall_blind": ("异形·盲角吊柜", "盲角吊柜中柱宽与可见门宽因图纸而异，建议核对前框与门板尺寸"),
    "wall_corner": ("异形·转角吊柜", "L型转角吊柜拐角门宽、层板异形裁切与纸箱尺寸因图纸而异，建议核对"),
    "wall_diag": ("异形·斜角吊柜", "45°斜角吊柜斜边门宽、加宽前框柱及纸箱宽因工厂工艺差异较大，建议核对图纸"),
    # Appliance / cutout / multi-bank cabinets
    "base_1dr_mw": ("异形·微波炉地柜", "微波炉敞口高度与下抽尺寸因电器型号和图纸而异，建议核对门抽分区尺寸"),
    "wall_mw": ("异形·微波炉吊柜", "微波炉敞口高度(默认扣18\")、承重底板与中横规格因图纸而异，建议核对"),
    "base_cooktop_4dr": ("异形·炉灶抽柜", "炉灶专用抽柜分抽高度与避让结构因图纸而异，建议核对抽面与抽盒"),
    "sink_farm": ("异形·农场盆水槽", "农场盆前挡板缺口高度与下方门高因盆体尺寸而异，建议核对图纸"),
    "tall_oven": ("异形·烤箱高柜", "嵌入式电器开孔高度、加强层板及上下门抽配置因图纸而异，建议核对"),
    "tall_oven_lower": ("异形·烤箱高柜", "嵌入式电器开孔高度及下柜门抽配置因图纸而异，建议核对图纸"),
    "vanity_combo": ("异形·组合浴室柜", "门抽多列分栏宽度、水槽假抽与侧抽布局因图纸而异，建议核对门抽尺寸"),
    "vanity_2d4dr1fd": ("异形·多抽浴室柜", "双门四抽一假抽分栏比例因图纸而异，建议核对门抽宽度与抽盒"),
    "vanity_2d6dr1fd": ("异形·多抽浴室柜", "双门六抽一假抽分栏比例因图纸而异，建议核对门抽宽度与抽盒"),
    "vanity_4d3dr2fd": ("异形·双盆浴室柜", "四门三抽双假抽分栏宽度因图纸而异，建议核对门抽尺寸与滑轨数量"),
    "vanity_4d6dr1fd": ("异形·多抽浴室柜", "四门六抽一假抽分栏宽度因图纸而异，建议核对门抽尺寸与滑轨数量"),
    # Specialty racks / decor / structural specials
    "wine_rack": ("异形·酒格/酒架", "格子隔断数量与实木/板材用料因图纸款式而异，当前按通用近似核算，建议核对"),
    "stem_glass_rack": ("异形·酒杯架", "酒杯架开槽结构与用料因图纸款式而异，当前按通用近似核算，建议核对"),
    "bpc_pillar": ("异形·罗马柱/立柱", "装饰立柱线型与实木耗材因图纸款式而异，当前按通用近似核算，建议核对"),
    "kinsert_sink": ("异形·水槽内嵌件", "定制内嵌结构与开孔用料因图纸而异，建议按图纸核对"),
    "kinsert_apron": ("异形·前挡板内嵌", "定制前挡板弧度/造型用料因图纸而异，建议按图纸核对"),
    "floating_shelf": ("异形·悬空层板", "内部骨架/五金暗托件与加厚层板工艺因图纸而异，建议核对板材与五金"),
}


def get_irregular_warning(row: dict[str, Any]) -> tuple[str, str] | None:
    """Return `(short_tag, detail_reason)` if row uses an irregular/special-shape archetype."""
    arch = str(row.get("archetype") or "").strip()
    return IRREGULAR_ARCHETYPE_WARNINGS.get(arch)


def _build_custom_bom_lines(
    row: dict[str, Any],
    active_profile: dict[str, Any],
    carcass_cfg: dict[str, Any],
    hw_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
) -> list[dict[str, Any]]:
    """Build BOM lines from manual irregular/custom parts (`custom_bom_lines`)."""
    raw_items = row.get("custom_bom_lines") or []
    if not isinstance(raw_items, list):
        return []

    fr_cfg = (active_profile or {}).get("frame", {})
    dr_cfg = (active_profile or {}).get("door", {})
    sec_defaults: dict[str, tuple[str, str, str]] = {
        "前框": (
            str(fr_cfg.get("mat_id") or "rubberwood_board"),
            str(fr_cfg.get("finish_id") or "paint_cover"),
            str(fr_cfg.get("edge_id") or "edge_none"),
        ),
        "门抽": (
            str(dr_cfg.get("mat_border") or "rubberwood_board"),
            str(dr_cfg.get("finish_id") or "paint_cover"),
            str(dr_cfg.get("edge_id") or "edge_none"),
        ),
        "柜体": (
            str(carcass_cfg.get("side_mat_id") or "ply_birch_12"),
            str(carcass_cfg.get("finish_id") or "paint_carcass"),
            str(carcass_cfg.get("edge_id") or "edge_std"),
        ),
        "抽盒": (
            str(carcass_cfg.get("drawer_side_mat_id") or "fj_birch_16"),
            str(carcass_cfg.get("drawer_finish_id") or "finish_none"),
            str(carcass_cfg.get("drawer_edge_id") or "edge_std"),
        ),
    }

    out: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        sec = str(item.get("section") or "柜体").strip()
        if sec not in ("前框", "门抽", "柜体", "抽盒", "五金"):
            sec = "柜体"
        part = str(item.get("part") or "自定义部件").strip() or "自定义部件"
        qty = max(float(item.get("qty", 1) or 0.0), 0.0)
        if qty <= 0.0:
            continue

        if sec == "五金":
            mat_id = str(item.get("mat_id") or hw_cfg.get("hinge_id") or "hw_hinge_framed").strip()
            m = _mat_lookup(materials, mat_id)
            unit_p = (
                float(item["unit_price_override"])
                if item.get("unit_price_override") not in (None, "")
                else _mat_price(materials, mat_id, base_currency)
            )
            hw_grp = "slide" if "slide" in mat_id else ("bag" if "bag" in mat_id else "other")
            out.append({
                "section": "五金",
                "part": part,
                "mat_id": mat_id,
                "material": m.get("name", m.get("unit", "pcs")),
                "l_mm": 0, "w_mm": 0, "t_mm": 0,
                "qty": round(qty, 2),
                "net_m2": 0, "net_m3": 0,
                "gross_usage": round(qty, 2),
                "usage_unit": m.get("unit", "pcs"),
                "mat_unit_price": round(unit_p, 4),
                "yield_rate": 1.0,
                "paint_m2": 0, "edge_m": 0,
                "mat_cost": round(qty * unit_p, 2),
                "finish_cost": 0.0, "edge_cost": 0.0, "veneer_cost": 0.0,
                "total_cost": round(qty * unit_p, 2),
                "hw_group": hw_grp,
                "is_custom": True,
                "finish_mode": "none",
            })
            continue

        d_mat, d_fin, d_edg = sec_defaults[sec]
        mat_id = str(item.get("mat_id") or d_mat).strip() or d_mat
        l_mm = float(item.get("l_mm") or 0.0)
        w_mm = float(item.get("w_mm") or 0.0)
        t_mm = float(item.get("t_mm") or 0.0)
        f_mode = str(item.get("finish_mode") or "").strip()
        if f_mode not in ("paint_6", "paint_3", "edge_4", "edge_1", "none"):
            if d_fin and d_fin != "finish_none":
                f_mode = "paint_6"
            elif d_edg and d_edg != "edge_none":
                f_mode = "edge_4"
            else:
                f_mode = "none"

        fin_choice = str(item.get("finish_id") or d_fin or "paint_cover").strip()
        if fin_choice == "finish_none":
            fin_choice = "paint_carcass" if sec in ("柜体", "抽盒") else "paint_cover"
        edg_choice = str(item.get("edge_id") or d_edg or "edge_std").strip()
        if edg_choice == "edge_none":
            edg_choice = "edge_std" if "edge_std" in materials else "edge_pvc"

        if f_mode == "paint_6":
            p_sides, eff_fin, eff_edg, e_len_m = 2, fin_choice, "edge_none", 0.0
        elif f_mode == "paint_3":
            p_sides, eff_fin, eff_edg, e_len_m = 1, fin_choice, "edge_none", 0.0
        elif f_mode == "edge_4":
            p_sides, eff_fin, eff_edg = 0, "finish_none", edg_choice
            e_len_m = ((l_mm + w_mm + 120.0) * 2.0 * qty / 1000.0) if (l_mm > 0 and w_mm > 0) else 0.0
        elif f_mode == "edge_1":
            p_sides, eff_fin, eff_edg = 0, "finish_none", edg_choice
            e_len_m = (l_mm * qty / 1000.0) if l_mm > 0 else 0.0
        else:
            p_sides, eff_fin, eff_edg, e_len_m = 0, "finish_none", "edge_none", 0.0

        y_ovr = float(item["yield_override"]) if item.get("yield_override") not in (None, "") else None
        ln = _calc_part_cost(
            section=sec,
            part_name=part,
            l_mm=l_mm,
            w_mm=w_mm,
            t_mm=t_mm,
            qty=qty,
            mat_id=mat_id,
            finish_id=eff_fin,
            edge_id=eff_edg,
            veneer_id="veneer_none",
            edge_len_m=e_len_m,
            materials=materials,
            base_currency=base_currency,
            yield_override=y_ovr,
            paint_sides=p_sides,
        )
        ln["is_custom"] = True
        ln["finish_mode"] = f_mode
        out.append(ln)
    return out


def calculate_project(
    project_data: dict[str, Any],
    *,
    include_batch_procurement: bool = True,
) -> dict[str, Any]:
    """Recalculate all SKU rows, summary ledger metrics, and LG batch procurement rollup."""
    cfg = project_data.get("config", {})
    materials = project_data.get("materials", {})
    rows = project_data.get("rows", [])

    tier1 = cfg.get("tier1", {})
    carcass_cfg = cfg.get("carcass", {})
    profiles = cfg.get("finish_profiles", [])
    hw_cfg = cfg.get("hardware", {})
    pkg_cfg = cfg.get("packaging", {})
    finance_cfg = cfg.get("finance", {})
    nesting_cfg = nesting_engine.normalize_nesting_cfg(cfg.get("nesting"))
    currency_ctx = resolve_currency_context(cfg)
    base_currency = currency_ctx["base_currency"]
    divisor = currency_ctx["divisor"]

    active_pid = cfg.get("active_profile_id") or (profiles[0]["id"] if profiles else "default")
    active_profile = next((p for p in profiles if p["id"] == active_pid), profiles[0] if profiles else {})

    is_framed = tier1.get("structure", "framed") == "framed"
    quote_mode = cfg.get("quote_mode", "project_whole")
    markup_scope = finance_cfg.get("markup_scope", "wood_only")

    calc_rows: list[dict[str, Any]] = []
    total_qty = 0.0
    total_vol = 0.0
    total_amt = 0.0
    qty_sku_cnt = 0
    price_only_cnt = 0
    unparsed_cnt = 0
    irregular_cnt = 0
    irregular_unverified_cnt = 0

    for idx, row in enumerate(rows):
        w_in = row.get("w_in")
        h_in = row.get("h_in")
        d_in = row.get("d_in")
        qty_raw = row.get("qty")
        qty: float | None = None
        if qty_raw is not None and str(qty_raw).strip() != "":
            try:
                q_val = float(qty_raw)
                if q_val > 0:
                    qty = q_val
            except (TypeError, ValueError):
                qty = None

        custom_mode = str(row.get("custom_bom_mode") or "").strip()
        raw_custom_lines = row.get("custom_bom_lines") or []
        custom_box = row.get("custom_box") if isinstance(row.get("custom_box"), dict) else None
        has_custom_box = bool(
            custom_box
            and float(custom_box.get("l_mm") or 0) > 0
            and float(custom_box.get("w_mm") or 0) > 0
            and float(custom_box.get("h_mm") or 0) > 0
        )
        has_custom_lines = isinstance(raw_custom_lines, list) and len(raw_custom_lines) > 0
        is_custom_replace = (custom_mode == "replace")
        is_custom_append = (custom_mode == "append") and has_custom_lines
        has_valid_dims = (w_in is not None and h_in is not None and d_in is not None)
        can_manual_price = (is_custom_replace and (has_custom_lines or has_custom_box)) or (is_custom_append and has_valid_dims)

        if (not row.get("parsed_ok", True) or not has_valid_dims) and not can_manual_price:
            unparsed_cnt += 1
            if qty is not None:
                qty_sku_cnt += 1
                total_qty += qty
            else:
                price_only_cnt += 1
            calc_rows.append({
                **row,
                "row_idx": idx,
                "qty": qty,
                "is_irregular": False,
                "irregular_tag": "",
                "irregular_reason": "",
                "irregular_verified": False,
                "custom_bom_mode": custom_mode,
                "custom_bom_count": 0,
                "volume_cbm": None,
                "total_volume_cbm": None,
                "carcass_price": None,
                "front_prices": {},
                "unit_price": None,
                "total_amount": None,
                "eff_summary": None,
                "bom_preview": None,
            })
            continue

        cat = row.get("category", "base")
        arch = row.get("archetype", "base_standard")
        irreg = get_irregular_warning(row)
        is_irreg = irreg is not None
        irreg_tag = irreg[0] if irreg else ""
        irreg_reason = irreg[1] if irreg else ""
        irreg_verified = bool(row.get("irregular_verified", False)) if is_irreg else False
        if is_irreg:
            irregular_cnt += 1
            if not irreg_verified:
                irregular_unverified_cnt += 1
        row_t1, row_carc, row_profiles, row_active_prof, row_hw, row_pkg, row_fin = _resolve_row_configs(
            row, tier1, carcass_cfg, profiles, active_profile, hw_cfg, pkg_cfg, finance_cfg,
            materials=materials,
        )
        row_is_framed = row_t1.get("structure", "framed") == "framed"
        row_markup_scope = row_fin.get("markup_scope", markup_scope)

        # Handle accessory SKUs separately (ss_framed also routes sample_door_frame here)
        if cat == "accessory" and not is_custom_replace and has_valid_dims and (arch not in ("sample_door_frame",) or row_carc.get("carcass_style") == "ss_framed"):
            acc_res = _calc_accessory_sku(row, row_active_prof, row_carc, row_hw, row_pkg, row_fin, materials, currency_ctx, nesting_cfg=nesting_cfg, tier1=row_t1)
            # In catalog_split mode, also calculate every profile's accessory price
            all_fp = {}
            for prof in row_profiles:
                p_res = _calc_accessory_sku(row, prof, row_carc, row_hw, row_pkg, row_fin, materials, currency_ctx, nesting_cfg=nesting_cfg, tier1=row_t1)
                all_fp[prof["id"]] = p_res["unit_price"]
            u_price = acc_res["unit_price"]
            vol_cbm = acc_res["volume_cbm"]
            t_vol = round(vol_cbm * qty, 3) if qty is not None else None
            t_amt = round(u_price * qty, 2) if qty is not None else None
            if qty is not None:
                qty_sku_cnt += 1
                total_qty += qty
                total_vol += t_vol or 0.0
                total_amt += t_amt or 0.0
            else:
                price_only_cnt += 1
            acc_door_cfg = row_active_prof.get("door") or {}
            acc_inc = _row_include_flags(row_t1)
            acc_eff = {
                "structure": row_t1.get("structure", "frameless"),
                "door_mode": acc_door_cfg.get("mode", "one_piece"),
                "door_mat": _mat_lookup(materials, acc_door_cfg.get("mat_border", "")).get("name", acc_door_cfg.get("mat_border", "")),
                "carcass_mat": _mat_lookup(materials, row_carc.get("side_mat_id", "")).get("name", row_carc.get("side_mat_id", "")),
                "box_h_mm": round(float(acc_res.get("pkg", {}).get("box_h_mm", 0.0))),
                "scope_tag": _scope_tag_from_flags(acc_inc, row_is_framed),
                "scope_flags": acc_inc,
            }
            calc_rows.append({
                **row,
                "row_idx": idx,
                "qty": qty,
                "is_irregular": is_irreg,
                "irregular_tag": irreg_tag,
                "irregular_reason": irreg_reason,
                "irregular_verified": irreg_verified,
                "volume_cbm": vol_cbm,
                "total_volume_cbm": t_vol,
                "carcass_price": None,
                "front_prices": all_fp,
                "unit_price": u_price,
                "total_amount": t_amt,
                "eff_summary": acc_eff,
                "bom_preview": acc_res,
            })
            continue

        # Standard cabinet calculation (Base / Vanity / Wall / Tall / Rollout / OVD)
        inc = _row_include_flags(row_t1)
        is_front_only_pkg = (not inc["include_carcass"]) and (not inc["include_drawer"]) and (inc["include_frame"] or inc["include_door"])
        if has_valid_dims:
            geom = _compute_front_zones_geometry(row, row_t1)
        else:
            geom = {
                "w_mm": 0.0, "h_mm": 0.0, "d_mm": 0.0,
                "body_h_mm": 0.0, "kick_mm": 0.0,
                "is_framed": row_is_framed, "effective_shelves": 0, "zones": [],
            }
        if is_custom_replace:
            carc = {"carcass_cost": 0.0, "drawer_cost": 0.0, "lines": []}
            hw = {"slide_hw_cost": 0.0, "other_hw_cost": 0.0, "hw_bag_cost": 0.0, "total_hw_cost": 0.0, "lines": []}
        else:
            carc = _calc_carcass_and_drawers(row, geom, row_carc, row_t1, materials, base_currency)
            hw = _calc_hardware(row, geom, row_hw, materials, base_currency, tier1=row_t1)

        custom_lines = (
            _build_custom_bom_lines(row, row_active_prof, row_carc, row_hw, materials, base_currency)
            if (is_custom_replace or is_custom_append)
            else []
        )
        custom_fr_lines = [ln for ln in custom_lines if ln.get("section") == "前框"]
        custom_dr_lines = [ln for ln in custom_lines if ln.get("section") == "门抽"]
        custom_carc_lines = [ln for ln in custom_lines if ln.get("section") == "柜体"]
        custom_box_lines = [ln for ln in custom_lines if ln.get("section") == "抽盒"]
        custom_hw_lines = [ln for ln in custom_lines if ln.get("section") == "五金"]

        if custom_carc_lines or custom_box_lines:
            carc["lines"] = list(carc["lines"]) + custom_carc_lines + custom_box_lines
            carc["carcass_cost"] = round(carc["carcass_cost"] + sum(x["total_cost"] for x in custom_carc_lines), 2)
            carc["drawer_cost"] = round(carc["drawer_cost"] + sum(x["total_cost"] for x in custom_box_lines), 2)
        if custom_hw_lines:
            hw["lines"] = list(hw["lines"]) + custom_hw_lines
            add_s = sum(x["total_cost"] for x in custom_hw_lines if x.get("hw_group") == "slide")
            add_b = sum(x["total_cost"] for x in custom_hw_lines if x.get("hw_group") == "bag")
            add_o = sum(x["total_cost"] for x in custom_hw_lines if x.get("hw_group") not in ("slide", "bag"))
            hw["slide_hw_cost"] = round(hw["slide_hw_cost"] + add_s, 2)
            hw["hw_bag_cost"] = round(hw["hw_bag_cost"] + add_b, 2)
            hw["other_hw_cost"] = round(hw["other_hw_cost"] + add_o, 2)
            hw["total_hw_cost"] = round(hw["total_hw_cost"] + add_s + add_b + add_o, 2)

        w_mm, h_mm, d_mm = geom["w_mm"], geom["h_mm"], geom["d_mm"]

        # Carcass / Combined Carton & Volume
        vol_pad = row_pkg.get("outer_vol_pad_mm")
        assembled_mode = (row_pkg.get("pack_mode") == "assembled") and arch not in ("rollout_tray", "oven_drawer")
        if not inc["include_packaging"]:
            c_box_l, c_box_w, c_box_h = 0.0, 0.0, 0.0
            assembled_vol_cbm = 0.0
            c_pkg = _zero_pkg()
        elif has_custom_box:
            c_box_l = float(custom_box["l_mm"])
            c_box_w = float(custom_box["w_mm"])
            c_box_h = float(custom_box["h_mm"])
            if isinstance(vol_pad, (list, tuple)) and len(vol_pad) >= 3:
                assembled_vol_cbm = round((c_box_l + float(vol_pad[0])) * (c_box_w + float(vol_pad[1])) * (c_box_h + float(vol_pad[2])) / 1e9, 3)
            else:
                assembled_vol_cbm = round(c_box_l * c_box_w * c_box_h / 1e9, 3)
            c_pkg = _calc_packaging(
                box_l_mm=c_box_l, box_w_mm=c_box_w, box_h_mm=c_box_h,
                pkg_cfg=row_pkg, materials=materials, base_currency=base_currency,
            )
        elif not has_valid_dims:
            c_box_l, c_box_w, c_box_h = 0.0, 0.0, 0.0
            assembled_vol_cbm = 0.0
            c_pkg = _zero_pkg()
        elif is_front_only_pkg and arch not in ("rollout_tray", "oven_drawer"):
            bm_f = float(row_pkg.get("box_margin_mm", 15.0))
            c_box_l = max(geom["body_h_mm"], w_mm) + bm_f
            c_box_w = min(geom["body_h_mm"], w_mm) + bm_f
            c_box_h = float(row_pkg["box_h_override_mm"]) if row_pkg.get("box_h_override_mm") not in (None, "") else float(row_pkg.get("front_box_h_mm", 50.0))
            if isinstance(vol_pad, (list, tuple)) and len(vol_pad) >= 3:
                assembled_vol_cbm = round((c_box_l + float(vol_pad[0])) * (c_box_w + float(vol_pad[1])) * (c_box_h + float(vol_pad[2])) / 1e9, 3)
            else:
                assembled_vol_cbm = None
            c_pkg = _calc_packaging(
                box_l_mm=c_box_l, box_w_mm=c_box_w, box_h_mm=c_box_h,
                pkg_cfg=row_pkg, materials=materials, base_currency=base_currency,
            )
        else:
            if arch in ("rollout_tray", "oven_drawer"):
                c_box_l, c_box_w, c_box_h = max(d_mm, w_mm) + 15.0, min(d_mm, w_mm) + 15.0, 80.0
            elif assembled_mode:
                dims_sorted = sorted([w_mm, h_mm, d_mm], reverse=True)
                c_box_l = dims_sorted[0] + 20.0
                c_box_w = dims_sorted[1] + 20.0
                c_box_h = dims_sorted[2] + 20.0
            else:
                dims_sorted = sorted([w_mm, h_mm, d_mm], reverse=True)
                bm = float(row_pkg.get("box_margin_mm", 15.0))
                if row_carc.get("carcass_style") == "ss_framed" and cat == "wall":
                    w_pair = sorted([max(w_mm, h_mm), d_mm], reverse=True)
                    c_box_l = w_pair[0] + bm
                    c_box_w = w_pair[1] + bm
                else:
                    c_box_l = dims_sorted[0] + bm
                    c_box_w = dims_sorted[1] + bm
                dr_stack_cnt = (
                    (1 if int(row.get("drawers_t1", 0) or 0) > 0 else 0)
                    + int(row.get("drawers_t2", 0) or 0)
                    + int(row.get("drawers_t3", 0) or 0)
                    + int(row.get("drawers_t4", 0) or 0)
                )
                min_dr_box = int(row_pkg.get("drawer_box_min_drawers", 3) or 3)
                is_3dr = dr_stack_cnt >= min_dr_box
                if is_3dr:
                    c_box_h = float(row_pkg.get("drawer_box_h_mm", 150.0))
                elif cat == "wall" and float(d_in or 0.0) < 20.0:
                    c_box_h = float(row_pkg.get("wall_box_h_mm", row_pkg.get("base_box_h_mm", 120.0)))
                else:
                    c_box_h = float(row_pkg.get("base_box_h_mm", 120.0))
            if row_pkg.get("box_h_override_mm") not in (None, ""):
                c_box_h = float(row_pkg["box_h_override_mm"])
            if assembled_mode:
                assembled_vol_cbm = round((c_box_l + 25.0) * (c_box_w + 20.0) * (c_box_h + 15.0) / 1e9, 3)
            elif isinstance(vol_pad, (list, tuple)) and len(vol_pad) >= 3:
                assembled_vol_cbm = round((c_box_l + float(vol_pad[0])) * (c_box_w + float(vol_pad[1])) * (c_box_h + float(vol_pad[2])) / 1e9, 3)
            else:
                assembled_vol_cbm = None

            c_pkg = _calc_packaging(
                box_l_mm=c_box_l, box_w_mm=c_box_w, box_h_mm=c_box_h,
                pkg_cfg=row_pkg, materials=materials, base_currency=base_currency,
            )

        # Carcass cost rollup
        c_wood = carc["carcass_cost"] + carc["drawer_cost"]
        c_pkg_labor_rate = float(row_fin.get("carcass_pkg_labor_rate", row_fin.get("pkg_labor_rate", 0.0)))
        c_labor = (
            c_wood * float(row_fin.get("carcass_labor_rate", 0.20))
            + hw["total_hw_cost"] * float(row_fin.get("hw_labor_rate", 0.0))
            + c_pkg["total_cost"] * c_pkg_labor_rate
        )
        if row_fin.get("profit_split_by_drawer", False):
            eff_t1_p = _effective_drawers_t1(row, row_t1)
            has_real_dr_p = (
                eff_t1_p
                + int(row.get("drawers_t2", 0) or 0)
                + int(row.get("drawers_t3", 0) or 0)
                + int(row.get("drawers_t4", 0) or 0)
            ) > 0
            if has_real_dr_p or (row_carc.get("carcass_style") == "ss_framed" and cat == "base" and arch == "base_full_door"):
                c_profit_rate = float(row_fin.get("base_profit_rate", 0.10))
            else:
                c_profit_rate = float(row_fin.get("wall_profit_rate", 0.13))
        elif cat == "wall":
            c_profit_rate = float(row_fin.get("wall_profit_rate", 0.13))
        elif cat == "tall":
            c_profit_rate = float(row_fin.get("tall_profit_rate", row_fin.get("wall_profit_rate", 0.13)))
        else:
            c_profit_rate = float(row_fin.get("base_profit_rate", 0.10))
        if row_markup_scope == "full_cost":
            c_total_base = (c_wood + hw["total_hw_cost"] + c_pkg["total_cost"] + c_labor) * (1.0 + c_profit_rate)
        else:
            c_total_base = c_wood * (1.0 + c_profit_rate) + hw["total_hw_cost"] + c_pkg["total_cost"] + c_labor
        carcass_price = round(c_total_base / divisor, 2)

        # 3-piece Front Kit carton (in split mode)
        if inc["include_packaging"]:
            f_box_l = max(geom["body_h_mm"], w_mm) + 15.0
            f_box_w = min(geom["body_h_mm"], w_mm) + 15.0
            f_box_h = float(row_pkg.get("front_box_h_mm", 50.0))
            f_pkg = _calc_packaging(
                box_l_mm=f_box_l, box_w_mm=f_box_w, box_h_mm=f_box_h,
                pkg_cfg=row_pkg, materials=materials, base_currency=base_currency,
            )
        else:
            f_pkg = _zero_pkg()

        front_prices: dict[str, float] = {}
        active_front_detail: dict[str, Any] = {"frame_cost": 0.0, "door_cost": 0.0, "wood_cost": 0.0, "lines": [], "labor": 0.0, "total_base": 0.0}

        if arch == "rollout_tray" and not is_custom_replace:
            # T15..T36 has no front kit
            pass
        else:
            c_fr_cost = round(sum(x["total_cost"] for x in custom_fr_lines), 2)
            c_dr_cost = round(sum(x["total_cost"] for x in custom_dr_lines), 2)
            for prof in row_profiles:
                if is_custom_replace:
                    fk = {
                        "frame_cost": c_fr_cost,
                        "door_cost": c_dr_cost,
                        "wood_cost": round(c_fr_cost + c_dr_cost, 2),
                        "lines": list(custom_fr_lines) + list(custom_dr_lines),
                    }
                else:
                    fk = _calc_front_kit_for_profile(row, geom, prof, row_t1, materials, base_currency, nesting_cfg=nesting_cfg)
                    if custom_fr_lines or custom_dr_lines:
                        fk = {
                            "frame_cost": round(fk["frame_cost"] + c_fr_cost, 2),
                            "door_cost": round(fk["door_cost"] + c_dr_cost, 2),
                            "wood_cost": round(fk["wood_cost"] + c_fr_cost + c_dr_cost, 2),
                            "lines": list(fk["lines"]) + list(custom_fr_lines) + list(custom_dr_lines),
                        }
                f_labor = (
                    fk["frame_cost"] * float(row_fin.get("frame_labor_rate", 0.05))
                    + fk["door_cost"] * float(row_fin.get("door_labor_rate", 0.35))
                    + (f_pkg["total_cost"] * float(row_fin.get("pkg_labor_rate", 0.13)) if quote_mode == "catalog_split" else 0.0)
                )
                if quote_mode != "catalog_split" and (row_markup_scope == "full_cost" or row_fin.get("unified_cat_profit", False)):
                    f_profit_rate = c_profit_rate
                else:
                    f_profit_rate = float(prof.get("profit_rate", row_fin.get("base_profit_rate", 0.15)))
                f_pkg_add = f_pkg["total_cost"] if quote_mode == "catalog_split" else 0.0

                if row_markup_scope == "full_cost":
                    f_total_base = (fk["wood_cost"] + f_pkg_add + f_labor) * (1.0 + f_profit_rate)
                else:
                    f_total_base = fk["wood_cost"] * (1.0 + f_profit_rate) + f_pkg_add + f_labor

                # Special EG rules: OVD31 adds drawer box carcass price; FS1224 adds 2 hinges
                if arch == "oven_drawer":
                    f_total_base += c_total_base
                elif arch == "sample_door_frame" and inc["include_hardware"] and inc["include_door"]:
                    f_total_base += 2.0 * _mat_price(materials, row_hw.get("hinge_id", "hw_hinge_framed"), base_currency)

                fp_val = round(f_total_base / divisor, 2)
                front_prices[prof["id"]] = fp_val
                if prof["id"] == row_active_prof.get("id"):
                    active_front_detail = {**fk, "labor": f_labor, "total_base": f_total_base, "pkg_add": f_pkg_add}

        # Combined whole-cabinet unit price & packed CBM
        if arch == "rollout_tray":
            whole_price = carcass_price
            vol_cbm = round(c_box_l * c_box_w * c_box_h / 1e9, 3) if inc["include_packaging"] else 0.0
            tot_wood = c_wood + active_front_detail.get("wood_cost", 0.0)
            tot_pkg = c_pkg["total_cost"] + active_front_detail.get("pkg_add", 0.0)
            tot_labor = c_labor + active_front_detail.get("labor", 0.0)
            tot_base_all = c_total_base + active_front_detail.get("total_base", 0.0)
        elif arch == "oven_drawer":
            whole_price = front_prices.get(row_active_prof.get("id", ""), carcass_price)
            vol_cbm = round(c_box_l * c_box_w * c_box_h / 1e9, 3) if inc["include_packaging"] else 0.0
            tot_wood = c_wood + active_front_detail.get("wood_cost", 0.0)
            tot_pkg = c_pkg["total_cost"] + active_front_detail.get("pkg_add", 0.0)
            tot_labor = c_labor + active_front_detail.get("labor", 0.0)
            tot_base_all = c_total_base + active_front_detail.get("total_base", 0.0)
        elif row_markup_scope == "assembled_wood_pkg" and quote_mode != "catalog_split":
            door_c = float(active_front_detail.get("door_cost", 0.0) or 0.0)
            wood_labor = (
                c_wood * float(row_fin.get("carcass_labor_rate", 0.275))
                + door_c * float(row_fin.get("door_labor_rate", 0.375))
            )
            pkg_labor = c_pkg["total_cost"] * float(row_fin.get("pkg_labor_rate", 0.425))
            slide_labor = hw["slide_hw_cost"] * float(row_fin.get("slide_labor_rate", 0.03))
            other_hw_labor = (hw["other_hw_cost"] + hw.get("hw_bag_cost", 0.0)) * float(row_fin.get("hw_labor_rate", 0.17))
            n_base = door_c + c_wood + c_pkg["total_cost"] + wood_labor + pkg_labor
            has_real_dr = (
                int(row.get("drawers_t1", 0) or 0)
                + int(row.get("drawers_t2", 0) or 0)
                + int(row.get("drawers_t3", 0) or 0)
                + int(row.get("drawers_t4", 0) or 0)
            ) > 0
            if row_fin.get("profit_rate_override") not in (None, ""):
                h_profit = float(row_fin["profit_rate_override"])
            elif has_real_dr:
                h_profit = float(row_fin.get("base_profit_rate", 0.20))
            elif cat == "tall":
                h_profit = float(row_fin.get("tall_profit_rate", row_fin.get("wall_profit_rate", 0.23)))
            else:
                h_profit = float(row_fin.get("wall_profit_rate", 0.23))
            tot_base_all = n_base * (1.0 + h_profit) + hw["slide_hw_cost"] + hw["other_hw_cost"] + hw.get("hw_bag_cost", 0.0) + slide_labor + other_hw_labor
            whole_price = round(tot_base_all / divisor, 2)
            for disc in (row_fin.get("discount_steps") or []):
                whole_price = round(whole_price * (1.0 - float(disc)), 2)
            vol_cbm = assembled_vol_cbm if assembled_vol_cbm is not None else round(c_box_l * c_box_w * c_box_h / 1e9, 3)
            tot_wood = c_wood + active_front_detail.get("wood_cost", 0.0)
            tot_pkg = c_pkg["total_cost"]
            tot_labor = wood_labor + pkg_labor + slide_labor + other_hw_labor
        else:
            active_fp = front_prices.get(row_active_prof.get("id", ""), 0.0)
            if quote_mode != "catalog_split" and (row_markup_scope == "full_cost" or row_fin.get("unified_cat_profit", False)):
                whole_price = round((c_total_base + active_front_detail.get("total_base", 0.0)) / divisor, 2)
            else:
                whole_price = round(carcass_price + active_fp, 2)
            vol_cbm = assembled_vol_cbm if assembled_vol_cbm is not None else round(c_box_l * c_box_w * c_box_h / 1e9, 3)
            tot_wood = c_wood + active_front_detail.get("wood_cost", 0.0)
            tot_pkg = c_pkg["total_cost"] + active_front_detail.get("pkg_add", 0.0)
            tot_labor = c_labor + active_front_detail.get("labor", 0.0)
            tot_base_all = c_total_base + active_front_detail.get("total_base", 0.0)

        t_vol = round(vol_cbm * qty, 3) if qty is not None else None
        t_amt = round(whole_price * qty, 2) if qty is not None else None

        if qty is not None:
            qty_sku_cnt += 1
            total_qty += qty
            total_vol += t_vol or 0.0
            total_amt += t_amt or 0.0
        else:
            price_only_cnt += 1

        bom_lines = active_front_detail.get("lines", []) + carc["lines"] + hw["lines"]

        std_door_cfg = row_active_prof.get("door") or {}
        eff_door_id = std_door_cfg.get("wall_mat_border") if (cat == "wall" and std_door_cfg.get("wall_mat_border")) else std_door_cfg.get("mat_border", "")
        std_eff = {
            "structure": "framed" if row_is_framed else "frameless",
            "door_mode": std_door_cfg.get("mode", "five_piece" if row_is_framed else "one_piece"),
            "door_mat": _mat_lookup(materials, eff_door_id).get("name", eff_door_id),
            "carcass_mat": _mat_lookup(materials, row_carc.get("side_mat_id", "")).get("name", row_carc.get("side_mat_id", "")),
            "box_h_mm": round(c_box_h),
            "scope_tag": _scope_tag_from_flags(inc, row_is_framed),
            "scope_flags": inc,
        }

        calc_rows.append({
            **row,
            "row_idx": idx,
            "qty": qty,
            "is_irregular": is_irreg,
            "irregular_tag": irreg_tag,
            "irregular_reason": irreg_reason,
            "irregular_verified": irreg_verified,
            "custom_bom_mode": custom_mode,
            "custom_bom_count": len(custom_lines),
            "volume_cbm": vol_cbm,
            "total_volume_cbm": t_vol,
            "carcass_price": None if arch == "oven_drawer" else carcass_price,
            "front_prices": front_prices,
            "unit_price": whole_price,
            "total_amount": t_amt,
            "eff_summary": std_eff,
            "bom_preview": {
                "geom": geom,
                "bom_lines": bom_lines,
                "carcass_pkg": c_pkg,
                "front_pkg": f_pkg if quote_mode == "catalog_split" else None,
                "waterfall": {
                    "wood_cost": round(tot_wood, 2),
                    "hw_cost": round(hw["total_hw_cost"], 2),
                    "pkg_cost": round(tot_pkg, 2),
                    "labor_cost": round(tot_labor, 2),
                    "profit_added": round(tot_base_all - (tot_wood + hw["total_hw_cost"] + tot_pkg + tot_labor), 2),
                    "total_base": round(tot_base_all, 2),
                    "divisor": divisor,
                    "carcass_price": carcass_price,
                    "front_price": front_prices.get(active_profile.get("id", ""), 0.0),
                    "unit_price": whole_price,
                },
            },
        })

    pricing_basis = str(finance_cfg.get("pricing_basis", "eg_rough")) if quote_mode == "project_whole" else "eg_rough"
    need_batch = include_batch_procurement or pricing_basis == "lg_batch"
    batch_proc = calculate_lg_batch_procurement(project_data, calc_rows, currency_ctx) if need_batch else None

    if pricing_basis == "lg_batch" and batch_proc is not None:
        sr_by_idx = {sr["row_idx"]: sr for sr in batch_proc["sku_rows"]}
        lg_total_amt = 0.0
        for r in calc_rows:
            sr = sr_by_idx.get(r["row_idx"])
            if not sr:
                continue
            r["rough_unit_price"] = r["unit_price"]
            r["unit_price"] = sr["lg_suggested_price"]
            if r.get("qty") is not None:
                r["total_amount"] = round(r["unit_price"] * float(r["qty"]), 2)
                lg_total_amt += r["total_amount"]
            if r.get("bom_preview") and sr.get("lg_waterfall"):
                r["bom_preview"]["waterfall"] = sr["lg_waterfall"]
        total_amt = round(lg_total_amt, 2)
        pnl = batch_proc["pnl"]
        pnl["quote_revenue"] = total_amt
        pnl["gross_profit"] = round(total_amt - pnl["lg_batch_total_cost"], 2)
        pnl["gross_margin_pct"] = round((pnl["gross_profit"] / total_amt * 100.0) if total_amt > 0 else 0.0, 2)
        for sr in batch_proc["sku_rows"]:
            q_up = sr["lg_suggested_price"]
            sr["quote_unit_price"] = q_up
            q_val = sr["qty"]
            sr["row_gross_profit"] = round((q_up - sr["lg_unit_cost"]) * q_val, 2) if q_val is not None else None
            sr["row_margin_pct"] = round((q_up - sr["lg_unit_cost"]) / q_up * 100.0, 1) if q_up > 0 else 0.0

    bp_pnl = batch_proc.get("pnl", {}) if isinstance(batch_proc, dict) else {}
    return {
        "currency": currency_ctx,
        "quote_mode": quote_mode,
        "active_profile_id": active_profile.get("id", ""),
        "profiles": [{"id": p["id"], "name": p["name"], "spec_summary": p.get("spec_summary", "")} for p in profiles],
        "rows": calc_rows,
        "summary": {
            "sku_count": len(calc_rows),
            "qty_sku_count": qty_sku_cnt,
            "price_only_count": price_only_cnt,
            "unparsed_count": unparsed_cnt,
            "irregular_count": irregular_cnt,
            "irregular_unverified_count": irregular_unverified_cnt,
            "total_qty": round(total_qty, 2),
            "total_volume_cbm": round(total_vol, 3),
            "containers_40hq": round(total_vol / 68.0, 2),
            "total_amount": round(total_amt, 2),
            "pricing_basis": pricing_basis,
            "total_actual_sheets": bp_pnl.get("total_actual_sheets", 0),
            "total_budget_sheets": bp_pnl.get("total_budget_sheets", 0),
        },
        "batch_procurement": batch_proc,
    }


def _deep_merge_dict(dst: dict[str, Any], patch: dict[str, Any]) -> None:
    """Recursively merge patch into dst in-place (for dry-run config sandboxes)."""
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge_dict(dst[k], v)
        else:
            dst[k] = copy.deepcopy(v)


def _metric_pair(before: float, after: float, digits: int = 2) -> dict[str, float]:
    b = round(float(before or 0.0), digits)
    a = round(float(after or 0.0), digits)
    return {"before": b, "after": a, "delta": round(a - b, digits)}


def _summarize_bom_row(row: dict[str, Any], divisor: float) -> dict[str, float]:
    """Extract physical quantities & quote-currency cost buckets for a single calculated SKU."""
    bom = row.get("bom_preview") or {}
    lines = bom.get("bom_lines") or []
    wf = bom.get("waterfall") or {}
    div = max(float(divisor or 1.0), 1e-6)

    net_board_m2 = 0.0
    paint_m2 = 0.0
    veneer_m2 = 0.0
    edge_m = 0.0
    mat_base = 0.0
    finish_base = 0.0
    veneer_base = 0.0
    edge_base = 0.0

    for ln in lines:
        sec = str(ln.get("section", ""))
        if sec == "五金":
            continue
        net_board_m2 += float(ln.get("net_m2", 0.0) or 0.0)
        paint_m2 += float(ln.get("paint_m2", 0.0) or 0.0)
        veneer_m2 += float(ln.get("veneer_m2", 0.0) or 0.0)
        edge_m += float(ln.get("edge_m", 0.0) or 0.0)
        mat_base += float(ln.get("mat_cost", 0.0) or 0.0)
        finish_base += float(ln.get("finish_cost", 0.0) or 0.0)
        veneer_base += float(ln.get("veneer_cost", 0.0) or 0.0)
        edge_base += float(ln.get("edge_cost", 0.0) or 0.0)

    hw_cost_q = float(wf.get("hw_cost", 0.0) or 0.0) / div
    pkg_cost_q = float(wf.get("pkg_cost", 0.0) or 0.0) / div
    labor_cost_q = float(wf.get("labor_cost", 0.0) or 0.0) / div
    profit_added_q = float(wf.get("profit_added", 0.0) or 0.0) / div

    return {
        "net_board_m2": net_board_m2,
        "paint_m2": paint_m2,
        "veneer_m2": veneer_m2,
        "edge_m": edge_m,
        "mat_cost_q": mat_base / div,
        "finish_cost_q": finish_base / div,
        "veneer_cost_q": veneer_base / div,
        "edge_cost_q": edge_base / div,
        "hw_cost_q": hw_cost_q,
        "pkg_cost_q": pkg_cost_q,
        "labor_cost_q": labor_cost_q,
        "profit_added_q": profit_added_q,
        "volume_cbm": float(row.get("volume_cbm") or 0.0),
        "unit_price": float(row.get("unit_price") or 0.0),
        "row_total_amount": float(row.get("total_amount") or 0.0),
    }


def _index_bom_lines(lines: list[dict[str, Any]]) -> list[tuple[tuple[str, str, int], dict[str, Any]]]:
    seen: dict[tuple[str, str], int] = {}
    out: list[tuple[tuple[str, str, int], dict[str, Any]]] = []
    for ln in lines:
        sec = str(ln.get("section", ""))
        part = str(ln.get("part", ""))
        occ = seen.get((sec, part), 0)
        seen[(sec, part)] = occ + 1
        out.append(((sec, part, occ), ln))
    return out


def _compact_bom_snapshot(ln: dict[str, Any], div: float) -> dict[str, Any]:
    return {
        "mat_id": ln.get("mat_id", ""),
        "mat_name": ln.get("mat_name", ""),
        "finish_name": ln.get("finish_name", ""),
        "edge_name": ln.get("edge_name", ""),
        "l_mm": round(float(ln.get("l_mm", 0.0) or 0.0), 1),
        "w_mm": round(float(ln.get("w_mm", 0.0) or 0.0), 1),
        "t_mm": round(float(ln.get("t_mm", 0.0) or 0.0), 1),
        "qty": round(float(ln.get("qty", 0.0) or 0.0), 2),
        "net_m2": round(float(ln.get("net_m2", 0.0) or 0.0), 4),
        "paint_m2": round(float(ln.get("paint_m2", 0.0) or 0.0), 4),
        "veneer_m2": round(float(ln.get("veneer_m2", 0.0) or 0.0), 4),
        "edge_m": round(float(ln.get("edge_m", 0.0) or 0.0), 3),
        "mat_cost_q": round(float(ln.get("mat_cost", 0.0) or 0.0) / div, 2),
        "finish_cost_q": round(float(ln.get("finish_cost", 0.0) or 0.0) / div, 2),
        "edge_cost_q": round(float(ln.get("edge_cost", 0.0) or 0.0) / div, 2),
        "total_cost_q": round(float(ln.get("total_cost", 0.0) or 0.0) / div, 2),
    }


def _diff_bom_lines(
    before_lines: list[dict[str, Any]],
    after_lines: list[dict[str, Any]],
    divisor: float,
) -> list[dict[str, Any]]:
    div = max(float(divisor or 1.0), 1e-6)
    b_indexed = _index_bom_lines(before_lines)
    a_indexed = _index_bom_lines(after_lines)
    b_map = {k: ln for k, ln in b_indexed}
    a_map = {k: ln for k, ln in a_indexed}

    ordered_keys: list[tuple[str, str, int]] = [k for k, _ in b_indexed]
    seen_keys = set(ordered_keys)
    for k, _ in a_indexed:
        if k not in seen_keys:
            ordered_keys.append(k)
            seen_keys.add(k)

    diffs: list[dict[str, Any]] = []
    for k in ordered_keys:
        sec, part, _ = k
        bl = b_map.get(k)
        al = a_map.get(k)
        b_snap = _compact_bom_snapshot(bl, div) if bl else None
        a_snap = _compact_bom_snapshot(al, div) if al else None

        reasons: list[str] = []
        if b_snap is None and a_snap is not None:
            status = "added"
            reasons.append("结构/工艺新增部件")
        elif b_snap is not None and a_snap is None:
            status = "removed"
            reasons.append("结构/工艺移除部件")
        else:
            assert b_snap is not None and a_snap is not None
            if (b_snap["l_mm"], b_snap["w_mm"], b_snap["t_mm"]) != (a_snap["l_mm"], a_snap["w_mm"], a_snap["t_mm"]):
                reasons.append("尺寸变动")
            if b_snap["qty"] != a_snap["qty"]:
                reasons.append("数量变动")
            if b_snap["mat_name"] != a_snap["mat_name"]:
                reasons.append("材质变更")
            if b_snap["finish_name"] != a_snap["finish_name"] or abs(a_snap["paint_m2"] - b_snap["paint_m2"]) > 1e-4 or abs(a_snap["finish_cost_q"] - b_snap["finish_cost_q"]) > 0.005:
                reasons.append("涂装/油漆变动")
            if b_snap["edge_name"] != a_snap["edge_name"] or abs(a_snap["edge_m"] - b_snap["edge_m"]) > 1e-3 or abs(a_snap["edge_cost_q"] - b_snap["edge_cost_q"]) > 0.005:
                reasons.append("封边变动")
            if not reasons and abs(a_snap["total_cost_q"] - b_snap["total_cost_q"]) > 0.005:
                reasons.append("单价/金额变动")
            status = "changed" if reasons else "unchanged"

        def _d(field: str, digits: int = 2) -> float:
            av = float(a_snap[field]) if a_snap else 0.0
            bv = float(b_snap[field]) if b_snap else 0.0
            return round(av - bv, digits)

        diffs.append({
            "section": sec,
            "part": part,
            "status": status,
            "reasons": reasons,
            "before": b_snap,
            "after": a_snap,
            "deltas": {
                "net_m2": _d("net_m2", 4),
                "paint_m2": _d("paint_m2", 4),
                "veneer_m2": _d("veneer_m2", 4),
                "edge_m": _d("edge_m", 3),
                "mat_cost_q": _d("mat_cost_q", 2),
                "finish_cost_q": _d("finish_cost_q", 2),
                "edge_cost_q": _d("edge_cost_q", 2),
                "total_cost_q": _d("total_cost_q", 2),
            },
        })
    return diffs


def preview_impact(
    project_data: dict[str, Any],
    *,
    target_row_idxs: list[int] | None = None,
    row_overrides_patch: dict[str, Any] | None = None,
    row_dim_patch: dict[str, Any] | None = None,
    global_config_patch: dict[str, Any] | None = None,
    focus_row_idx: int | None = None,
) -> dict[str, Any]:
    """Run read-only dry-run comparison returning physical, BOM, unit-price, and whole-order deltas."""
    base_calc = calculate_project(project_data)
    mod_proj = copy.deepcopy(project_data)

    if global_config_patch and isinstance(global_config_patch, dict):
        _deep_merge_dict(mod_proj.setdefault("config", {}), global_config_patch)

    row_cnt = len(mod_proj.get("rows", []))
    raw_idxs = list(range(row_cnt)) if target_row_idxs is None else [int(i) for i in target_row_idxs]
    target_idxs = sorted({i for i in raw_idxs if 0 <= i < row_cnt})

    for idx in target_idxs:
        row_obj = mod_proj["rows"][idx]
        if row_overrides_patch and isinstance(row_overrides_patch, dict):
            ov = dict(row_obj.get("overrides") or {})
            for k, v in row_overrides_patch.items():
                if v in ("__INHERIT__", "", None):
                    ov.pop(k, None)
                elif k == "include_corner_blocks" or k in MODULE_INCLUDE_KEYS:
                    ov[k] = _parse_bool_flag(v, True)
                else:
                    ov[k] = v
            row_obj["overrides"] = ov
        if row_dim_patch and isinstance(row_dim_patch, dict):
            for dk in ("w_in", "h_in", "d_in"):
                if row_dim_patch.get(dk) not in (None, ""):
                    row_obj[dk] = float(row_dim_patch[dk])
            if all((row_obj.get(dk) or 0) > 0 for dk in ("w_in", "h_in", "d_in")):
                row_obj["parsed_ok"] = True

    mod_calc = calculate_project(mod_proj)
    curr = base_calc["currency"]
    div = float(curr.get("divisor") or 1.0)

    b_rows = base_calc["rows"]
    m_rows = mod_calc["rows"]
    b_pnl = (base_calc.get("batch_procurement") or {}).get("pnl") or {}
    m_pnl = (mod_calc.get("batch_procurement") or {}).get("pnl") or {}
    b_sum = base_calc["summary"]
    m_sum = mod_calc["summary"]

    project_diff = {
        "quote_revenue": _metric_pair(b_pnl.get("quote_revenue", b_sum["total_amount"]), m_pnl.get("quote_revenue", m_sum["total_amount"]), 2),
        "lg_batch_total_cost": _metric_pair(b_pnl.get("lg_batch_total_cost", 0.0), m_pnl.get("lg_batch_total_cost", 0.0), 2),
        "gross_profit": _metric_pair(b_pnl.get("gross_profit", 0.0), m_pnl.get("gross_profit", 0.0), 2),
        "gross_margin_pct": _metric_pair(b_pnl.get("gross_margin_pct", 0.0), m_pnl.get("gross_margin_pct", 0.0), 2),
        "total_actual_sheets": _metric_pair(b_sum.get("total_actual_sheets", 0), m_sum.get("total_actual_sheets", 0), 0),
        "total_budget_sheets": _metric_pair(b_sum.get("total_budget_sheets", 0), m_sum.get("total_budget_sheets", 0), 0),
        "total_volume_cbm": _metric_pair(b_sum.get("total_volume_cbm", 0.0), m_sum.get("total_volume_cbm", 0.0), 3),
        "affected_sku_count": len(target_idxs),
        "affected_qty_sum": round(sum(float(m_rows[i].get("qty") or 0.0) for i in target_idxs), 2),
    }

    sel_keys = (
        ("net_board_m2", 3), ("paint_m2", 3), ("veneer_m2", 3), ("edge_m", 2),
        ("mat_cost_q", 2), ("finish_cost_q", 2), ("veneer_cost_q", 2), ("edge_cost_q", 2),
        ("hw_cost_q", 2), ("pkg_cost_q", 2), ("labor_cost_q", 2), ("volume_cbm", 3),
    )
    sel_b: dict[str, float] = {k: 0.0 for k, _ in sel_keys}
    sel_a: dict[str, float] = {k: 0.0 for k, _ in sel_keys}
    sel_amt_b = 0.0
    sel_amt_a = 0.0
    for idx in target_idxs:
        br = b_rows[idx]
        mr = m_rows[idx]
        if not (br.get("parsed_ok") or mr.get("parsed_ok")):
            continue
        bq_w = float(br["qty"]) if (br.get("qty") or 0) > 0 else 1.0
        mq_w = float(mr["qty"]) if (mr.get("qty") or 0) > 0 else 1.0
        bs = _summarize_bom_row(br, div) if br.get("parsed_ok") else {}
        ms = _summarize_bom_row(mr, div) if mr.get("parsed_ok") else {}
        for k, _ in sel_keys:
            sel_b[k] += bs.get(k, 0.0) * bq_w
            sel_a[k] += ms.get(k, 0.0) * mq_w
        sel_amt_b += float(br.get("unit_price") or 0.0) * bq_w
        sel_amt_a += float(mr.get("unit_price") or 0.0) * mq_w

    selection_diff = {k: _metric_pair(sel_b[k], sel_a[k], d) for k, d in sel_keys}
    selection_diff["order_subtotal"] = _metric_pair(sel_amt_b, sel_amt_a, 2)

    # Pick focus SKU for X-Ray card
    chosen_idx: int | None = None
    if focus_row_idx is not None and 0 <= int(focus_row_idx) < row_cnt:
        chosen_idx = int(focus_row_idx)
    else:
        for idx in target_idxs:
            if m_rows[idx].get("parsed_ok") or b_rows[idx].get("parsed_ok"):
                chosen_idx = idx
                break
        if chosen_idx is None:
            for idx, r in enumerate(b_rows):
                if r.get("parsed_ok"):
                    chosen_idx = idx
                    break

    focus_sku: dict[str, Any] | None = None
    if chosen_idx is not None:
        br = b_rows[chosen_idx]
        mr = m_rows[chosen_idx]
        bs = _summarize_bom_row(br, div) if br.get("parsed_ok") else {k: 0.0 for k in ("net_board_m2", "paint_m2", "veneer_m2", "edge_m", "mat_cost_q", "finish_cost_q", "veneer_cost_q", "edge_cost_q", "hw_cost_q", "pkg_cost_q", "labor_cost_q", "profit_added_q", "volume_cbm", "unit_price", "row_total_amount")}
        ms = _summarize_bom_row(mr, div) if mr.get("parsed_ok") else {k: 0.0 for k in bs}
        f_metrics = {
            "net_board_m2": _metric_pair(bs["net_board_m2"], ms["net_board_m2"], 4),
            "paint_m2": _metric_pair(bs["paint_m2"], ms["paint_m2"], 4),
            "veneer_m2": _metric_pair(bs["veneer_m2"], ms["veneer_m2"], 4),
            "edge_m": _metric_pair(bs["edge_m"], ms["edge_m"], 3),
            "mat_cost_q": _metric_pair(bs["mat_cost_q"], ms["mat_cost_q"], 2),
            "finish_cost_q": _metric_pair(bs["finish_cost_q"], ms["finish_cost_q"], 2),
            "veneer_cost_q": _metric_pair(bs["veneer_cost_q"], ms["veneer_cost_q"], 2),
            "edge_cost_q": _metric_pair(bs["edge_cost_q"], ms["edge_cost_q"], 2),
            "hw_cost_q": _metric_pair(bs["hw_cost_q"], ms["hw_cost_q"], 2),
            "pkg_cost_q": _metric_pair(bs["pkg_cost_q"], ms["pkg_cost_q"], 2),
            "labor_cost_q": _metric_pair(bs["labor_cost_q"], ms["labor_cost_q"], 2),
            "profit_added_q": _metric_pair(bs["profit_added_q"], ms["profit_added_q"], 2),
            "volume_cbm": _metric_pair(bs["volume_cbm"], ms["volume_cbm"], 3),
            "unit_price": _metric_pair(bs["unit_price"], ms["unit_price"], 2),
            "row_total_amount": _metric_pair(bs["row_total_amount"], ms["row_total_amount"], 2),
        }
        part_diffs = _diff_bom_lines(
            (br.get("bom_preview") or {}).get("bom_lines", []),
            (mr.get("bom_preview") or {}).get("bom_lines", []),
            div,
        )
        geo_changed_parts = sum(
            1 for d in part_diffs
            if d["status"] in ("added", "removed") or any(rs in ("尺寸变动", "数量变动", "材质变更") for rs in d["reasons"])
        )
        geo_flag = geo_changed_parts > 0 or abs(f_metrics["net_board_m2"]["delta"]) > 1e-4 or abs(f_metrics["mat_cost_q"]["delta"]) > 0.005
        surf_flag = (
            abs(f_metrics["paint_m2"]["delta"]) > 1e-4
            or abs(f_metrics["finish_cost_q"]["delta"]) > 0.005
            or abs(f_metrics["edge_m"]["delta"]) > 1e-3
            or abs(f_metrics["edge_cost_q"]["delta"]) > 0.005
            or abs(f_metrics["veneer_m2"]["delta"]) > 1e-4
            or abs(f_metrics["veneer_cost_q"]["delta"]) > 0.005
        )
        hpl_flag = (
            abs(f_metrics["hw_cost_q"]["delta"]) > 0.005
            or abs(f_metrics["volume_cbm"]["delta"]) > 1e-4
            or abs(f_metrics["pkg_cost_q"]["delta"]) > 0.005
            or abs(f_metrics["labor_cost_q"]["delta"]) > 0.005
        )
        price_flag = (
            abs(f_metrics["unit_price"]["delta"]) > 0.005
            or abs(project_diff["quote_revenue"]["delta"]) > 0.005
            or abs(project_diff["total_budget_sheets"]["delta"]) > 0
            or abs(project_diff["gross_profit"]["delta"]) > 0.005
        )
        focus_sku = {
            "row_idx": chosen_idx,
            "sku": mr.get("sku", br.get("sku", "")),
            "category": mr.get("category", br.get("category", "")),
            "qty": mr.get("qty"),
            "dims_before": {"w_in": br.get("w_in"), "h_in": br.get("h_in"), "d_in": br.get("d_in")},
            "dims_after": {"w_in": mr.get("w_in"), "h_in": mr.get("h_in"), "d_in": mr.get("d_in")},
            "eff_before": br.get("eff_summary") or {},
            "eff_after": mr.get("eff_summary") or {},
            "metrics": f_metrics,
            "stages": {
                "geometry_changed": geo_flag,
                "changed_parts": geo_changed_parts,
                "delta_net_m2": f_metrics["net_board_m2"]["delta"],
                "delta_mat_cost_q": f_metrics["mat_cost_q"]["delta"],
                "surface_changed": surf_flag,
                "delta_paint_m2": f_metrics["paint_m2"]["delta"],
                "delta_finish_cost_q": f_metrics["finish_cost_q"]["delta"],
                "delta_edge_m": f_metrics["edge_m"]["delta"],
                "delta_edge_cost_q": f_metrics["edge_cost_q"]["delta"],
                "delta_veneer_m2": f_metrics["veneer_m2"]["delta"],
                "delta_veneer_cost_q": f_metrics["veneer_cost_q"]["delta"],
                "hw_pkg_labor_changed": hpl_flag,
                "delta_hw_cost_q": f_metrics["hw_cost_q"]["delta"],
                "delta_volume_cbm": f_metrics["volume_cbm"]["delta"],
                "delta_pkg_cost_q": f_metrics["pkg_cost_q"]["delta"],
                "delta_labor_cost_q": f_metrics["labor_cost_q"]["delta"],
                "price_order_changed": price_flag,
                "delta_unit_price": f_metrics["unit_price"]["delta"],
                "delta_order_total": project_diff["quote_revenue"]["delta"],
                "delta_budget_sheets": project_diff["total_budget_sheets"]["delta"],
                "delta_gross_profit": project_diff["gross_profit"]["delta"],
            },
            "part_diffs": part_diffs,
        }

    return {
        "currency": curr,
        "target_row_idxs": target_idxs,
        "project_diff": project_diff,
        "selection_diff": selection_diff,
        "focus_sku": focus_sku,
    }

