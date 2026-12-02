"""Flat-pack cabinetry 3D Extreme-Point carton packing & right-sizing optimizer.

Inspired by MIT-licensed 3D bin-packing heuristics (`jerry800416/3D-bin-packing`),
adapted with cabinetry flat-pack manufacturing constraints:
- Strictly locks flat XY orientation (0/90 deg in-plane rotation; never tips boards upright).
- Supports EPE foam interlayer / perimeter clearances and optional box height allowance.
- Enforces gravity drop with bottom support-area stability checks (`>= 45%` when z > 0).
- Estimates piece & gross carton weight with configurable single-carton weight limit alerts.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import calc_engine


def _estimate_density_kg_m3(mat: dict[str, Any], mat_id: str) -> float:
    """Estimate material density (kg/m3) from material name, category, and ID."""
    text = f"{mat_id} {mat.get('name', '')}".lower()
    if any(k in text for k in ("glass", "玻璃")):
        return 2500.0
    if any(k in text for k in ("mdf", "hdf", "密度", "纤")):
        return 750.0
    if any(k in text for k in ("pb", "mel", "刨花", "三胺", "osb", "欧松")):
        return 660.0
    if any(k in text for k in ("ply", "birch", "夹板", "桦", "多层")):
        return 620.0
    if any(k in text for k in ("rubber", "橡", "walnut", "胡桃", "solid", "指接", "直拼", "实木")) or mat.get("category") == "wood":
        return 650.0
    return 650.0


def extract_packable_items(
    row_calc: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    options: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Extract physical flat-pack items `(raw_l, raw_w, raw_t, weight_kg, section, loadbear)` from a calculated SKU."""
    opts = options or {}
    assembled_front = bool(opts.get("assembled_front", True))
    include_hw = bool(opts.get("include_hw", True))
    custom_replace = str(row_calc.get("custom_bom_mode") or "") == "replace"

    bom = row_calc.get("bom_preview") or {}
    geom = bom.get("geom") or {}
    lines = bom.get("bom_lines") or []

    items: list[dict[str, Any]] = []

    def _add_piece(
        *,
        section: str,
        part: str,
        l_mm: float,
        w_mm: float,
        t_mm: float,
        weight_kg: float,
        loadbear: int,
        is_hollow: bool = False,
    ) -> None:
        raw_l = max(float(l_mm or 0.0), float(w_mm or 0.0))
        raw_w = min(float(l_mm or 0.0), float(w_mm or 0.0))
        raw_t = max(float(t_mm or 0.0), 1.0)
        if raw_l <= 0.0 or raw_w <= 0.0:
            return
        items.append({
            "section": section,
            "part": part,
            "raw_l": round(raw_l, 2),
            "raw_w": round(raw_w, 2),
            "raw_t": round(raw_t, 2),
            "weight_kg": round(max(weight_kg, 0.05), 3),
            "loadbear": loadbear,
            "is_hollow": is_hollow,
        })

    # 1. Front Frame + Doors / Drawer Fronts
    if assembled_front and not custom_replace:
        fr_lines = [l for l in lines if l.get("section") == "前框" and not l.get("is_custom")]
        dr_lines = [l for l in lines if l.get("section") == "门抽" and not l.get("is_custom")]

        if geom.get("is_framed") and fr_lines and geom.get("body_h_mm", 0) > 0 and geom.get("w_mm", 0) > 0:
            fr_vol_m3 = sum(
                float(l.get("l_mm") or 0) * float(l.get("w_mm") or 0) * float(l.get("t_mm") or 0) * float(l.get("qty") or 0) / 1e9
                for l in fr_lines
            )
            fr_t = max((float(l.get("t_mm") or 19.0) for l in fr_lines), default=19.0)
            fr_mat = calc_engine._mat_lookup(materials, fr_lines[0].get("mat_id", ""))
            fr_wt = fr_vol_m3 * _estimate_density_kg_m3(fr_mat, fr_lines[0].get("mat_id", ""))
            _add_piece(
                section="前框",
                part="前框(整框)",
                l_mm=float(geom["body_h_mm"]),
                w_mm=float(geom["w_mm"]),
                t_mm=fr_t,
                weight_kg=fr_wt,
                loadbear=2,
                is_hollow=True,
            )

        if dr_lines and geom.get("zones"):
            border_t = max((float(l.get("t_mm") or 19.0) for l in dr_lines), default=19.0)
            sample_mat_id = str(dr_lines[0].get("mat_id") or "")
            dr_mat = calc_engine._mat_lookup(materials, sample_mat_id)
            dr_dens = _estimate_density_kg_m3(dr_mat, sample_mat_id)
            for z in geom["zones"]:
                zh = float(z.get("h_mm") or 0.0)
                zw = float(z.get("w_mm") or 0.0)
                zq = max(int(round(float(z.get("qty") or 0))), 0)
                if zh <= 0 or zw <= 0 or zq <= 0:
                    continue
                # Realistic assembled door weight (~78% full slab equivalent for 5-piece)
                wt_each = (zh * zw * (border_t * 0.78) / 1e9) * dr_dens
                door_lb = 2 if min(zh, zw) >= 200.0 else 1
                for idx in range(zq):
                    _add_piece(
                        section="门抽",
                        part=f"{z.get('label', '门抽')}{f'#{idx+1}' if zq > 1 else ''}(成品)",
                        l_mm=zh,
                        w_mm=zw,
                        t_mm=border_t,
                        weight_kg=wt_each,
                        loadbear=door_lb,
                    )

        # Include any extra custom parts in 前框/门抽 added via append mode
        front_lines_to_expand = [l for l in lines if l.get("section") in ("前框", "门抽") and l.get("is_custom")]
    else:
        front_lines_to_expand = [l for l in lines if l.get("section") in ("前框", "门抽")]

    # 2. Expand Carcass, Drawer Box, and individual Front lines
    structural_lines = front_lines_to_expand + [l for l in lines if l.get("section") in ("柜体", "抽盒")]
    for l in structural_lines:
        sec = str(l.get("section") or "柜体")
        pl = float(l.get("l_mm") or 0.0)
        pw = float(l.get("w_mm") or 0.0)
        pt = float(l.get("t_mm") or 0.0)
        qty = max(int(round(float(l.get("qty") or 0.0))), 0)
        if pl <= 0 or pw <= 0 or pt <= 0 or qty <= 0:
            continue
        mid = str(l.get("mat_id") or "")
        mat = calc_engine._mat_lookup(materials, mid)
        dens = _estimate_density_kg_m3(mat, mid)
        wt_each = (pl * pw * pt / 1e9) * dens
        # Tier by real support area: wide carcass boards anchor base (3), medium panels (2), narrow strips (1)
        min_dim = min(pl, pw)
        if sec == "柜体" and min_dim >= 220.0 and (pl * pw) >= 100000.0:
            lb = 3
        elif min_dim >= 180.0:
            lb = 2
        else:
            lb = 1
        pname = str(l.get("part") or "板件")
        for idx in range(qty):
            _add_piece(
                section=sec,
                part=f"{pname}{f'#{idx+1}' if qty > 1 else ''}",
                l_mm=pl,
                w_mm=pw,
                t_mm=pt,
                weight_kg=wt_each,
                loadbear=lb,
            )

    # 3. Hardware allowance (Slides & Hardware Accessory Bag)
    if include_hw:
        hw_lines = [l for l in lines if l.get("section") == "五金"]
        if hw_lines:
            slide_pairs = 0
            slide_is_18 = False
            hinge_cnt = 0.0
            other_pcs = 0.0
            for hl in hw_lines:
                hp = f"{hl.get('part', '')} {hl.get('material', '')}"
                hq = float(hl.get("qty") or 0.0)
                if "滑轨" in hp or hl.get("hw_group") == "slide":
                    slide_pairs += max(int(round(hq)), 0)
                    if "18" in hp or "450" in hp:
                        slide_is_18 = True
                elif "铰链" in hp or hl.get("hw_group") == "hinge":
                    hinge_cnt += hq
                else:
                    other_pcs += hq

            slide_l = 460.0 if slide_is_18 else 540.0
            for idx in range(slide_pairs):
                _add_piece(
                    section="五金",
                    part=f"{'18寸' if slide_is_18 else '21寸'}滑轨(副){f'#{idx+1}' if slide_pairs > 1 else ''}",
                    l_mm=slide_l,
                    w_mm=75.0,
                    t_mm=40.0,
                    weight_kg=1.35,
                    loadbear=0,
                )

            if hinge_cnt > 0 or other_pcs > 0:
                bag_wt = 0.35 + hinge_cnt * 0.11 + other_pcs * 0.04
                bag_h = 35.0 if hinge_cnt <= 4 else 45.0
                _add_piece(
                    section="五金",
                    part="铰链/角码/螺丝五金包",
                    l_mm=220.0,
                    w_mm=150.0,
                    t_mm=bag_h,
                    weight_kg=bag_wt,
                    loadbear=0,
                )

    return items


def _rect_intersection_area(ax: float, ay: float, al: float, aw: float, bx: float, by: float, bl: float, bw: float) -> float:
    ix = min(ax + al, bx + bl) - max(ax, bx)
    iy = min(ay + aw, by + bw) - max(ay, by)
    if ix <= 0.0 or iy <= 0.0:
        return 0.0
    return ix * iy


def _has_3d_overlap(
    ex: float,
    ey: float,
    ez: float,
    rl: float,
    rw: float,
    rt: float,
    placed: list[dict[str, Any]],
) -> bool:
    for p in placed:
        if (
            min(ex + rl, p["x"] + p["eff_l"]) > max(ex, p["x"]) + 1e-3
            and min(ey + rw, p["y"] + p["eff_w"]) > max(ey, p["y"]) + 1e-3
            and min(ez + rt, p["z"] + p["eff_t"]) > max(ez, p["z"]) + 1e-3
        ):
            return True
    return False


def _support_passes(
    ex: float,
    ey: float,
    rl: float,
    rw: float,
    settle_z: float,
    item_area_eff: float,
    placed: list[dict[str, Any]],
) -> bool:
    if settle_z <= 0.5:
        return True
    support_area = 0.0
    left_sup = 0.0
    right_sup = 0.0
    split_x = rl >= rw
    mid = (ex + rl * 0.5) if split_x else (ey + rw * 0.5)
    for p in placed:
        if abs((p["z"] + p["eff_t"]) - settle_z) > 2.0:
            continue
        ia = _rect_intersection_area(ex, ey, rl, rw, p["x"], p["y"], p["eff_l"], p["eff_w"])
        if ia <= 1e-3:
            continue
        support_area += ia
        if split_x:
            left_sup += _rect_intersection_area(ex, ey, rl * 0.5, rw, p["x"], p["y"], p["eff_l"], p["eff_w"])
            right_sup += _rect_intersection_area(mid, ey, rl * 0.5, rw, p["x"], p["y"], p["eff_l"], p["eff_w"])
        else:
            left_sup += _rect_intersection_area(ex, ey, rl, rw * 0.5, p["x"], p["y"], p["eff_l"], p["eff_w"])
            right_sup += _rect_intersection_area(ex, mid, rl, rw * 0.5, p["x"], p["y"], p["eff_l"], p["eff_w"])
    threshold = 0.35 if (left_sup > 1e-3 and right_sup > 1e-3) else 0.45
    return (support_area / max(item_area_eff, 1.0)) >= threshold


def _pack_3d_ep(
    items: list[dict[str, Any]],
    base_l: float,
    base_w: float,
    *,
    epe_mm: float = 1.5,
    part_gap_mm: float = 2.0,
    sort_items: bool = True,
) -> dict[str, Any]:
    """Pack flat-locked items inside a `(base_l x base_w)` footprint via multi-Z 3D Extreme Points."""
    if not items:
        return {
            "placements": [],
            "net_l_mm": round(base_l, 1),
            "net_w_mm": round(base_w, 1),
            "net_h_mm": 0.0,
            "fill_ratio_pct": 0.0,
            "z_layers": 0,
        }

    ordered_items = (
        sorted(items, key=lambda x: (-int(x.get("loadbear", 1)), -(x["raw_l"] * x["raw_w"]), -x["raw_t"]))
        if sort_items
        else list(items)
    )

    placed: list[dict[str, Any]] = []
    eps: list[tuple[float, float, float]] = [(0.0, 0.0, 0.0)]
    ep_seen: set[tuple[float, float, float]] = {(0.0, 0.0, 0.0)}
    cur_max_h = 0.0

    for idx, it in enumerate(ordered_items):
        gap_xy = float(part_gap_mm)
        pad_z = float(epe_mm) if it["section"] != "五金" else 0.0
        eff_t = round(it["raw_t"] + pad_z, 2)
        item_area_eff = (it["raw_l"] + gap_xy) * (it["raw_w"] + gap_xy)
        orientations = (
            ((False, (it["raw_l"], it["raw_w"])),)
            if abs(it["raw_l"] - it["raw_w"]) <= 1e-3
            else ((False, (it["raw_l"], it["raw_w"])), (True, (it["raw_w"], it["raw_l"])))
        )

        best: tuple[float, float, float, float, float, float, float, float, bool] | None = None
        for ex, ey, ez in eps:
            for rotated, (rl_raw, rw_raw) in orientations:
                rl = rl_raw + gap_xy
                rw = rw_raw + gap_xy
                if ex + rl > base_l + 1e-4 or ey + rw > base_w + 1e-4:
                    continue

                # Gravity drop downward from candidate Z onto highest overlapping support <= ez
                settle_z = 0.0
                for p in placed:
                    top_z = p["z"] + p["eff_t"]
                    if top_z <= ez + 1e-3:
                        if _rect_intersection_area(ex, ey, rl, rw, p["x"], p["y"], p["eff_l"], p["eff_w"]) > 1e-3:
                            if top_z > settle_z:
                                settle_z = top_z

                if _has_3d_overlap(ex, ey, settle_z, rl, rw, eff_t, placed):
                    continue
                if not _support_passes(ex, ey, rl, rw, settle_z, item_area_eff, placed):
                    continue

                top_after = settle_z + eff_t
                # Prioritize keeping ceiling flat (no unnecessary height increase), then lowest top & base Z
                score = (
                    round(max(cur_max_h, top_after), 2),
                    round(top_after, 2),
                    round(settle_z, 2),
                    round(ex + ey, 2),
                    ex,
                )
                if best is None or score < best[:5]:
                    best = (*score, ex, ey, settle_z, rotated)

        if best is None:
            # Fallback 1: scan existing Z levels at (0, 0) with full 3D collision & support checks
            z_levels_cand = sorted({0.0, *(round(p["z"] + p["eff_t"], 2) for p in placed)})
            found_fb = False
            for zl in z_levels_cand:
                for rotated, (rl_raw, rw_raw) in orientations:
                    rl = rl_raw + gap_xy
                    rw = rw_raw + gap_xy
                    if rl > base_l + 1e-4 or rw > base_w + 1e-4:
                        continue
                    if not _has_3d_overlap(0.0, 0.0, zl, rl, rw, eff_t, placed) and _support_passes(
                        0.0, 0.0, rl, rw, zl, item_area_eff, placed
                    ):
                        ex, ey, settle_z = 0.0, 0.0, zl
                        found_fb = True
                        break
                if found_fb:
                    break
            if not found_fb:
                # Fallback 2: rest directly above the highest supporting piece at cur_max_h
                top_piece = max(placed, key=lambda p: p["z"] + p["eff_t"]) if placed else None
                rotated = False
                for rot_cand, (rl_raw, rw_raw) in orientations:
                    if rl_raw + gap_xy <= base_l + 1e-4 and rw_raw + gap_xy <= base_w + 1e-4:
                        rotated = rot_cand
                        break
                rl_pick = (it["raw_w"] if rotated else it["raw_l"]) + gap_xy
                rw_pick = (it["raw_l"] if rotated else it["raw_w"]) + gap_xy
                if top_piece is not None:
                    ex = round(min(top_piece["x"], max(base_l - rl_pick, 0.0)), 2)
                    ey = round(min(top_piece["y"], max(base_w - rw_pick, 0.0)), 2)
                    settle_z = round(top_piece["z"] + top_piece["eff_t"], 2)
                else:
                    ex, ey, settle_z = 0.0, 0.0, cur_max_h
        else:
            _, _, _, _, _, ex, ey, settle_z, rotated = best

        pl_raw = it["raw_w"] if rotated else it["raw_l"]
        pw_raw = it["raw_l"] if rotated else it["raw_w"]
        pl_eff = round(pl_raw + gap_xy, 2)
        pw_eff = round(pw_raw + gap_xy, 2)
        cur_max_h = max(cur_max_h, round(settle_z + eff_t, 2))

        placed.append({
            "id": idx + 1,
            "section": it["section"],
            "part": it["part"],
            "x": round(ex, 2),
            "y": round(ey, 2),
            "z": round(settle_z, 2),
            "l": round(pl_raw, 2),
            "w": round(pw_raw, 2),
            "t": round(it["raw_t"], 2),
            "eff_l": pl_eff,
            "eff_w": pw_eff,
            "eff_t": eff_t,
            "weight_kg": it["weight_kg"],
            "rotated": rotated,
        })

        # Add 3D Extreme Points around placed box & deduplicate to 0.1mm
        max_ep_x = max(base_l - 5.0, 0.0)
        max_ep_y = max(base_w - 5.0, 0.0)
        raw_eps = (
            (ex + pl_eff, ey, settle_z),
            (ex, ey + pw_eff, settle_z),
            (ex, ey, settle_z + eff_t),
            (0.0, ey + pw_eff, settle_z),
            (ex + pl_eff, 0.0, settle_z),
            (0.0, 0.0, settle_z + eff_t),
        )
        for nx, ny, nz in raw_eps:
            if nx > max_ep_x + 1e-4 or ny > max_ep_y + 1e-4:
                continue
            pt = (round(nx, 1), round(ny, 1), round(nz, 1))
            if pt not in ep_seen:
                ep_seen.add(pt)
                eps.append(pt)
        eps.sort(key=lambda pt: (pt[2], pt[1], pt[0]))
        if len(eps) > 320:
            eps = eps[:320]
            ep_seen = set(eps)

    net_l = max((p["x"] + p["l"] for p in placed), default=base_l)
    net_w = max((p["y"] + p["w"] for p in placed), default=base_w)
    net_h = max((p["z"] + p["eff_t"] for p in placed), default=0.0)
    raw_solid_vol = sum(p["l"] * p["w"] * p["t"] for p in placed)
    box_vol = max(base_l * base_w * net_h, 1.0)
    z_levels = sorted({round(p["z"], 1) for p in placed})

    return {
        "placements": placed,
        "net_l_mm": round(net_l, 1),
        "net_w_mm": round(net_w, 1),
        "net_h_mm": round(net_h, 1),
        "fill_ratio_pct": round(min(raw_solid_vol / box_vol * 100.0, 99.9), 1),
        "z_layers": len(z_levels),
    }


def _pack_best_flat(
    items: list[dict[str, Any]],
    base_l: float,
    base_w: float,
    *,
    epe_mm: float = 1.5,
    part_gap_mm: float = 2.0,
) -> dict[str, Any]:
    """Evaluate a 5-strategy flat-pack portfolio on a footprint and return the tightest height."""
    strategies = (
        (
            "tier_area",
            lambda x: (-int(x.get("loadbear", 1)), -(x["raw_l"] * x["raw_w"]), -x["raw_t"]),
        ),
        (
            "pure_area",
            lambda x: (-(x["raw_l"] * x["raw_w"]), -x["raw_t"]),
        ),
        (
            "hw_pocket_first",
            lambda x: (
                0 if int(x.get("loadbear", 1)) >= 2 else (1 if x["section"] == "五金" else 2),
                -(x["raw_l"] * x["raw_w"]),
                -x["raw_t"],
            ),
        ),
        (
            "carcass_front_longstrip",
            lambda x: (
                0 if int(x.get("loadbear", 1)) == 3 else (1 if int(x.get("loadbear", 1)) == 2 else (2 if int(x.get("loadbear", 1)) == 1 else 3)),
                -max(x["raw_l"], x["raw_w"]),
                -(x["raw_l"] * x["raw_w"]),
            ),
        ),
        (
            "thickness_strata",
            lambda x: (
                0 if int(x.get("loadbear", 1)) >= 2 else (2 if int(x.get("loadbear", 1)) == 0 else 1),
                -round(x["raw_t"] / 6.0),
                -(x["raw_l"] * x["raw_w"]),
            ),
        ),
    )

    best_res: dict[str, Any] | None = None
    best_key: tuple[float, float, int] | None = None
    for strat_name, key_fn in strategies:
        ordered = sorted(items, key=key_fn)
        res = _pack_3d_ep(ordered, base_l, base_w, epe_mm=epe_mm, part_gap_mm=part_gap_mm, sort_items=False)
        res["strategy"] = strat_name
        score = (res["net_h_mm"], -res["fill_ratio_pct"], res["z_layers"])
        if best_key is None or score < best_key:
            best_key = score
            best_res = res

    assert best_res is not None
    return best_res


def _compute_pkg_metrics(
    *,
    box_l_mm: float,
    box_w_mm: float,
    box_h_mm: float,
    pkg_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
    divisor: float,
) -> dict[str, Any]:
    pkg = calc_engine._calc_packaging(
        box_l_mm=box_l_mm,
        box_w_mm=box_w_mm,
        box_h_mm=box_h_mm,
        pkg_cfg=pkg_cfg,
        materials=materials,
        base_currency=base_currency,
    )
    vol_pad = pkg_cfg.get("outer_vol_pad_mm")
    if isinstance(vol_pad, (list, tuple)) and len(vol_pad) >= 3:
        outer_cbm = round(
            (box_l_mm + float(vol_pad[0])) * (box_w_mm + float(vol_pad[1])) * (box_h_mm + float(vol_pad[2])) / 1e9,
            3,
        )
    else:
        outer_cbm = round(box_l_mm * box_w_mm * box_h_mm / 1e9, 3)

    div = max(float(divisor or 1.0), 1e-6)
    return {
        "box_l_mm": round(box_l_mm, 1),
        "box_w_mm": round(box_w_mm, 1),
        "box_h_mm": round(box_h_mm, 1),
        "outer_cbm": outer_cbm,
        "carton_m2": float(pkg.get("carton_m2", 0.0)),
        "pkg_cost_base": round(float(pkg.get("total_cost", 0.0)), 2),
        "pkg_cost_quote": round(float(pkg.get("total_cost", 0.0)) / div, 2),
    }


def optimize_carton_for_sku(
    row_calc: dict[str, Any],
    pkg_cfg: dict[str, Any],
    materials: dict[str, dict[str, Any]],
    base_currency: str,
    divisor: float,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Optimize flat-pack carton dimensions & 3D layout for one calculated SKU."""
    opts = dict(options or {})
    opt_goal = str(opts.get("opt_goal") or "lock_footprint")
    if opt_goal not in ("lock_footprint", "min_volume"):
        opt_goal = "lock_footprint"
    assembled_front = bool(opts.get("assembled_front", True))
    include_hw = bool(opts.get("include_hw", True))
    epe_mm = max(float(opts.get("epe_mm", 1.5) if opts.get("epe_mm") is not None else 1.5), 0.0)
    part_gap_mm = max(float(opts.get("part_gap_mm", 2.0) if opts.get("part_gap_mm") is not None else 2.0), 0.0)
    wall_margin_mm = max(float(opts.get("wall_margin_mm", pkg_cfg.get("box_margin_mm", 20.0)) or 0.0), 0.0)
    box_h_pad_mm = max(float(opts.get("box_h_pad_mm", 15.0) if opts.get("box_h_pad_mm") is not None else 15.0), 0.0)
    max_weight_kg = max(float(opts.get("max_weight_kg", 28.0) or 28.0), 1.0)

    items = extract_packable_items(
        row_calc,
        materials,
        {"assembled_front": assembled_front, "include_hw": include_hw},
    )
    if not items:
        raise ValueError("当前型号缺少有效三维部件尺寸，无法进行 3D 排箱。")

    min_req_l = max(it["raw_l"] + part_gap_mm for it in items)
    min_req_w = max(it["raw_w"] + part_gap_mm for it in items)

    cur_pkg = ((row_calc.get("bom_preview") or {}).get("carcass_pkg") or {})
    cur_l = float(cur_pkg.get("box_l_mm") or 0.0)
    cur_w = float(cur_pkg.get("box_w_mm") or 0.0)
    cur_h = float(cur_pkg.get("box_h_mm") or 0.0)
    cur_metrics = _compute_pkg_metrics(
        box_l_mm=cur_l,
        box_w_mm=cur_w,
        box_h_mm=cur_h,
        pkg_cfg=pkg_cfg,
        materials=materials,
        base_currency=base_currency,
        divisor=divisor,
    ) if (cur_l > 0 and cur_w > 0 and cur_h > 0) else {
        "box_l_mm": 0.0, "box_w_mm": 0.0, "box_h_mm": 0.0,
        "outer_cbm": float(row_calc.get("volume_cbm") or 0.0),
        "carton_m2": 0.0, "pkg_cost_base": 0.0, "pkg_cost_quote": 0.0,
    }

    # Build candidate interior footprints (base_l, base_w)
    candidates_fp: list[tuple[str, float, float]] = [
        ("最大板紧贴底面", round(min_req_l, 1), round(min_req_w, 1)),
    ]
    if cur_l > wall_margin_mm and cur_w > wall_margin_mm:
        cand_cur_l = max(cur_l - wall_margin_mm, min_req_l)
        cand_cur_w = max(cur_w - wall_margin_mm, min_req_w)
        candidates_fp.append(("按当前箱底面", round(cand_cur_l, 1), round(cand_cur_w, 1)))

    if opt_goal == "min_volume":
        # Explore side-by-side footprint widths (up to max(min_req_l, 960mm)) to flatten tall stacks
        w_cap = min(max(min_req_l, 950.0), 1050.0)
        pair_widths = sorted({
            round(min(it_a["raw_w"] + it_b["raw_w"] + part_gap_mm * 2.0, w_cap), 1)
            for idx_a, it_a in enumerate(items[:10])
            for it_b in items[idx_a:min(idx_a + 6, len(items))]
            if it_a["raw_w"] + it_b["raw_w"] > min_req_w
        })
        for pw in pair_widths[:5]:
            if pw >= min_req_w + 20.0:
                candidates_fp.append((f"加宽拼排 W={int(round(pw))}", round(max(min_req_l, pw), 1), round(min(min_req_l, pw), 1)))
        for delta_w in (60.0, 120.0, 200.0):
            nw = min_req_w + delta_w
            if nw <= w_cap:
                candidates_fp.append((f"扩宽 +{int(delta_w)}mm", round(max(min_req_l, nw), 1), round(min(min_req_l, nw), 1)))

    seen_fp: set[tuple[float, float]] = set()
    evaluated: list[dict[str, Any]] = []
    for label, bl_raw, bw_raw in candidates_fp:
        bl = max(float(bl_raw), float(bw_raw), min_req_l)
        bw = max(min(float(bl_raw), float(bw_raw)), min_req_w)
        key = (round(bl, 1), round(bw, 1))
        if key in seen_fp:
            continue
        seen_fp.add(key)

        pack_res = _pack_best_flat(items, bl, bw, epe_mm=epe_mm, part_gap_mm=part_gap_mm)
        box_l = math.ceil(bl + wall_margin_mm)
        box_w = math.ceil(bw + wall_margin_mm)
        box_h = math.ceil(pack_res["net_h_mm"] + box_h_pad_mm)
        metrics = _compute_pkg_metrics(
            box_l_mm=float(box_l),
            box_w_mm=float(box_w),
            box_h_mm=float(box_h),
            pkg_cfg=pkg_cfg,
            materials=materials,
            base_currency=base_currency,
            divisor=divisor,
        )
        evaluated.append({
            "label": label,
            "interior_l_mm": round(bl, 1),
            "interior_w_mm": round(bw, 1),
            "interior_h_mm": pack_res["net_h_mm"],
            "metrics": metrics,
            "pack_res": pack_res,
        })

    if opt_goal == "min_volume":
        best_eval = min(
            evaluated,
            key=lambda e: (e["metrics"]["outer_cbm"], e["metrics"]["carton_m2"], e["metrics"]["box_h_mm"]),
        )
    else:
        # lock_footprint prioritizes minimum carton height & tightest footprint
        best_eval = min(
            evaluated,
            key=lambda e: (e["metrics"]["box_h_mm"], e["metrics"]["outer_cbm"], e["metrics"]["carton_m2"]),
        )

    best_pack = best_eval["pack_res"]
    opt_box = best_eval["metrics"]

    wood_wt = sum(p["weight_kg"] for p in best_pack["placements"] if p["section"] != "五金")
    hw_wt = sum(p["weight_kg"] for p in best_pack["placements"] if p["section"] == "五金")
    tare_wt = opt_box["carton_m2"] * 0.90  # Double-wall E/B/C flute corrugated ~0.9 kg/m2
    gross_wt = wood_wt + hw_wt + tare_wt
    overweight = gross_wt > max_weight_kg
    suggested_cartons = max(int(math.ceil(gross_wt / max_weight_kg)), 1)

    return {
        "sku": row_calc.get("sku", ""),
        "opt_goal": opt_goal,
        "interior": {
            "l_mm": best_eval["interior_l_mm"],
            "w_mm": best_eval["interior_w_mm"],
            "h_mm": best_eval["interior_h_mm"],
        },
        "optimal_box": opt_box,
        "current_box": cur_metrics,
        "comparison": {
            "delta_h_mm": round(opt_box["box_h_mm"] - cur_metrics["box_h_mm"], 1),
            "delta_cbm": round(opt_box["outer_cbm"] - cur_metrics["outer_cbm"], 3),
            "delta_pkg_base": round(opt_box["pkg_cost_base"] - cur_metrics["pkg_cost_base"], 2),
            "delta_pkg_quote": round(opt_box["pkg_cost_quote"] - cur_metrics["pkg_cost_quote"], 2),
        },
        "weights": {
            "wood_kg": round(wood_wt, 2),
            "hw_kg": round(hw_wt, 2),
            "carton_tare_kg": round(tare_wt, 2),
            "gross_kg": round(gross_wt, 2),
            "max_weight_kg": round(max_weight_kg, 1),
            "overweight": overweight,
            "suggested_cartons": suggested_cartons,
            "split_hint": (
                f"估算毛重 {gross_wt:.1f}kg 超过单箱限重 {max_weight_kg:.0f}kg，建议拆分为 {suggested_cartons} 箱（如前框/门抽单独装 1 箱）"
                if overweight
                else f"毛重 {gross_wt:.1f}kg ≤ {max_weight_kg:.0f}kg 限重，可单箱打包"
            ),
        },
        "stats": {
            "item_count": len(best_pack["placements"]),
            "z_layers": best_pack["z_layers"],
            "fill_ratio_pct": best_pack["fill_ratio_pct"],
            "net_stack_l_mm": best_pack["net_l_mm"],
            "net_stack_w_mm": best_pack["net_w_mm"],
            "net_stack_h_mm": best_pack["net_h_mm"],
            "strategy": best_pack.get("strategy", "tier_area"),
        },
        "placements": best_pack["placements"],
        "candidates": [
            {
                "label": ev["label"],
                "box_l_mm": ev["metrics"]["box_l_mm"],
                "box_w_mm": ev["metrics"]["box_w_mm"],
                "box_h_mm": ev["metrics"]["box_h_mm"],
                "outer_cbm": ev["metrics"]["outer_cbm"],
                "fill_ratio_pct": ev["pack_res"]["fill_ratio_pct"],
            }
            for ev in evaluated
        ],
        "options_used": {
            "opt_goal": opt_goal,
            "assembled_front": assembled_front,
            "include_hw": include_hw,
            "epe_mm": epe_mm,
            "part_gap_mm": part_gap_mm,
            "wall_margin_mm": wall_margin_mm,
            "box_h_pad_mm": box_h_pad_mm,
            "max_weight_kg": max_weight_kg,
        },
    }
