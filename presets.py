"""Master material catalogs, factory presets, and seeded quoting project templates."""

from __future__ import annotations

import copy
from typing import Any

from nesting_engine import DEFAULT_NESTING_CFG
from sku_parser import parse_sku

DEFAULT_EXCHANGE_RATES: dict[str, float] = {
    "usd_to_vnd": 26100.0,
    "rmb_to_vnd": 3850.0,
    "usd_to_rmb": 7.10,
}


def build_default_materials() -> dict[str, dict[str, Any]]:
    """Return the master material, hardware, finish, and packaging dictionary."""
    rmb_to_vnd = DEFAULT_EXCHANGE_RATES["rmb_to_vnd"]

    def board(
        mid: str,
        name: str,
        sheet_vnd: float | None = None,
        price_vnd: float | None = None,
        yield_rate: float = 0.85,
        extra_vnd: float = 0.0,
        note: str = "",
        price_rmb: float | None = None,
    ) -> dict[str, Any]:
        if price_vnd is None and sheet_vnd is not None:
            price_vnd = sheet_vnd / 1.22 / 2.44 + extra_vnd
        elif price_vnd is None and price_rmb is not None:
            price_vnd = price_rmb * rmb_to_vnd
        assert price_vnd is not None
        p_rmb = price_rmb if price_rmb is not None else (price_vnd / rmb_to_vnd)
        return {
            "id": mid,
            "category": "board",
            "name": name,
            "unit": "m2",
            "price_vnd": round(price_vnd, 4),
            "price_rmb": round(p_rmb, 5),
            "sheet_price_vnd": round(sheet_vnd, 2) if sheet_vnd is not None else round(price_vnd * 1.22 * 2.44, 2),
            "yield_rate": yield_rate,
            "note": note,
        }

    def solid(
        mid: str,
        name: str,
        price_vnd: float | None = None,
        yield_rate: float = 0.85,
        note: str = "",
        price_rmb: float | None = None,
    ) -> dict[str, Any]:
        if price_vnd is None and price_rmb is not None:
            price_vnd = price_rmb * rmb_to_vnd
        assert price_vnd is not None
        p_rmb = price_rmb if price_rmb is not None else (price_vnd / rmb_to_vnd)
        return {
            "id": mid,
            "category": "wood",
            "name": name,
            "unit": "m3",
            "price_vnd": round(price_vnd, 4),
            "price_rmb": round(p_rmb, 5),
            "sheet_price_vnd": None,
            "yield_rate": yield_rate,
            "note": note,
        }

    def item(
        mid: str,
        category: str,
        name: str,
        unit: str,
        price_vnd: float | None = None,
        yield_rate: float = 1.0,
        note: str = "",
        price_rmb: float | None = None,
    ) -> dict[str, Any]:
        if price_vnd is None and price_rmb is not None:
            price_vnd = price_rmb * rmb_to_vnd
        assert price_vnd is not None
        p_rmb = price_rmb if price_rmb is not None else (price_vnd / rmb_to_vnd)
        return {
            "id": mid,
            "category": category,
            "name": name,
            "unit": unit,
            "price_vnd": round(price_vnd, 4),
            "price_rmb": round(p_rmb, 5),
            "sheet_price_vnd": None,
            "yield_rate": yield_rate,
            "note": note,
        }

    entries = [
        # --- Boards (1.22 x 2.44m sheets -> m2) ---
        board("ply_birch_12", "12mm双贴桦木皮夹板", sheet_vnd=467251.0),
        board("ply_birch_5", "5mm双贴桦木皮夹板", sheet_vnd=275767.0),
        board("ply_birch_18", "18mm双贴桦木皮夹板", sheet_vnd=604800.0),
        board("ply_birch_9_single", "9mm单贴桦木皮夹板", sheet_vnd=386100.0),
        board("ply_wo_5", "5mm单贴白橡木皮夹板", sheet_vnd=275767.0, extra_vnd=300000.0),
        board("ply_wo_18", "18mm单贴白橡木皮夹板", sheet_vnd=604800.0, extra_vnd=300000.0),
        board("ply_ro_5", "5mm单贴红橡木皮夹板", sheet_vnd=275767.0, extra_vnd=200000.0),
        board("ply_ro_18", "18mm单贴红橡木皮夹板", sheet_vnd=604800.0, extra_vnd=200000.0),
        board("ply_wal_5", "5mm单贴胡桃木皮夹板", sheet_vnd=275767.0, extra_vnd=380000.0),
        board("ply_wal_18", "18mm单贴胡桃木皮夹板", sheet_vnd=604800.0, extra_vnd=380000.0),
        board("fj_birch_16", "16mm桦木指接板", price_vnd=1140000.0 / 1.22 / 2.44 * 1.08),
        board("fj_birch_15", "15.5mm桦木直拼板(燕尾抽盒)", sheet_vnd=1080000.0),
        board("fj_poplar_16", "16mm杨木直拼板", sheet_vnd=1316250.0),
        board("pb_mel_18", "18mm贴三聚氰胺刨花板", sheet_vnd=400000.0, note="无框工程柜主材(含双面三胺)"),
        board("mdf_mel_5", "5mm贴三聚氰胺MDF", sheet_vnd=225812.5, note="无框工程柜背板"),
        board("ply_mel_5", "5mm三胺夹板(踢脚板)", sheet_vnd=272000.0),
        board("osb_mel_18", "18mm贴三胺欧松板/多层板", sheet_vnd=520000.0, note="国内/防水工程可选"),
        board("rubberwood_board", "橡胶木拼板(19mm)", sheet_vnd=932364.0),
        board("rubberwood_std_vn", "橡胶木(标准母版)", sheet_vnd=970913.52),
        board("rubberwood_fj_20", "20mm橡胶木指接板(A/A)", sheet_vnd=932364.0),
        board("hdf_20", "20mm HDF", sheet_vnd=509889.6),
        board("mdf_5", "5mm MDF(门芯板)", sheet_vnd=105000.0),
        board("mdf_7_8", "7.8mm MDF", sheet_vnd=135080.0),
        board("mdf_12", "12mm MDF", sheet_vnd=197610.0),
        board("mdf_15", "15mm MDF", sheet_vnd=245586.0),
        board("mdf_wo_7_8", "7.8mm双贴白橡木皮MDF", sheet_vnd=1425800.0),
        board("mdf_wo_12", "12mm双贴白橡木皮MDF", sheet_vnd=1488330.0),
        board("mdf_ro_7_8", "7.8mm双贴红橡木皮MDF", sheet_vnd=1176960.0),
        board("mdf_ro_12", "12mm双贴红橡木皮MDF", sheet_vnd=1239490.0),
        board("mdf_birch_15", "15mm双贴桦木皮MDF", sheet_vnd=930250.0),
        board("mdf_wal_15", "15mm双贴胡桃木皮MDF", sheet_vnd=2210274.0),

        # --- Solid Woods (m3) ---
        solid("wood_red_oak", "红橡实木", 15000000.0 / 0.3, yield_rate=1.0, note="已含30%实木出材率"),
        solid("wood_birch", "桦木实木", 30000000.0, yield_rate=0.85),
        solid("wood_birch_narrow", "桦木实木(窄边门料)", 28500000.0, yield_rate=0.85),
        solid("wood_walnut", "胡桃木实木", 43500000.0 / 0.4, yield_rate=1.0, note="已含40%实木出材率"),
        solid("wood_white_oak", "白橡实木", 105000000.0, yield_rate=0.85),

        # --- Veneers (m2) ---
        item("veneer_none", "veneer", "不贴木皮", "m2", 0.0, 1.0),
        item("veneer_wo_1s", "veneer", "前框单面1mm白橡木皮", "m2", 560000.0, 0.8),
        item("veneer_wo_2s", "veneer", "门抽双面1mm白橡木皮", "m2", 1120000.0, 0.8),

        # --- Finishes / Paint / Blister (m2) ---
        item("finish_none", "finish", "免漆(三胺/直出)", "m2", 0.0),
        item("paint_carcass", "finish", "柜体油漆(AC/UV)", "m2", 5.5 * rmb_to_vnd),
        item("paint_cover", "finish", "三件套覆盖漆(AC/UV)", "m2", 27.5 * rmb_to_vnd),
        item("paint_stain", "finish", "三件套修色漆(AC/UV)", "m2", 30.0 * rmb_to_vnd),
        item("finish_blister", "finish", "吸塑压膜加工", "m2", 22.0 * rmb_to_vnd),

        # --- Edge Banding (m) ---
        item("edge_none", "edge", "无封边", "m", 0.0),
        item("edge_pvc", "edge", "同色PVC封边条(含人工胶)", "m", 1.15 * rmb_to_vnd),
        item("edge_pvc_fl", "edge", "无框工程同色PVC封边条(含PUR胶)", "m", 4706.25),
        item("edge_wo", "edge", "白橡木皮封边条", "m", 183708.0 / 150.0),
        item("edge_std", "edge", "常规木皮封边条", "m", 0.7 * rmb_to_vnd),

        # --- Hardware (pcs / pairs / sets) ---
        item("hw_hinge_framed", "hardware", "1-1/4阻尼铰链-DTC", "pcs", 17252.0),
        item("hw_hinge_frameless", "hardware", "直臂阻尼铰链-DTC", "pcs", 23000.0),
        item("hw_hinge_165", "hardware", "165°铰链-DTC", "pcs", 27810.0),
        item("hw_hinge_135", "hardware", "135°铰链-DTC", "pcs", 16300.0),
        item("hw_slide_21", "hardware", "21寸托底阻尼滑轨-DTC", "pair", 178743.0),
        item("hw_slide_18", "hardware", "18寸托底阻尼滑轨-DTC", "pair", 165217.0),
        item("hw_slide_21_fl", "hardware", "21寸工程托底阻尼滑轨-DTC", "pair", 125125.0),
        item("hw_slide_18_fl", "hardware", "18寸工程托底阻尼滑轨-DTC", "pair", 115750.0),
        item("hw_slide_bb550", "hardware", "550mm三节滚珠阻尼滑轨-DTC", "pair", 102751.0),
        item("hw_conn_corner", "hardware", "90°米黄色角码", "pcs", 650.0),
        item("hw_conn_lockdowel", "hardware", "乐扣隐形连接件", "pcs", 2900.0),
        item("hw_shelf_pin", "hardware", "层板托", "pcs", 800.0),
        item("hw_corner_block", "hardware", "地柜三角块", "pcs", 3000.0),
        item("hw_bumper", "hardware", "防撞静音垫", "pcs", 180.0),
        item("hw_handle", "hardware", "空心拉丝拉手", "pcs", 21281.25),
        item("hw_ada_pullout", "hardware", "残疾人柜底部抽拉五金组件", "pcs", 55500.0),
        item("hw_trash_20l", "hardware", "20L垃圾桶", "pcs", 73440.0),
        item("hw_trash_50l", "hardware", "50L垃圾桶+铁支架(TB)", "pcs", 215000.0),
        item("hw_l_bracket", "hardware", "L型角码60*60*18mm(镀镍)", "pcs", 1500.0),
        item("hw_screw_35_12", "hardware", "圆头螺丝Ø3.5*12mm(6.8头彩锌)", "pcs", 85.0),
        item("hw_screw_4_16", "hardware", "平头自攻镀镍螺丝φ8*φ4*16", "pcs", 110.0),
        item("hw_screw_4_20", "hardware", "圆帽镀镍螺丝φ8*φ4*20", "pcs", 120.0),
        item("hw_screw_4_25", "hardware", "镀镍平头细牙螺丝φ8*φ4*25", "pcs", 135.0),
        item("hw_lazy_wood_660", "hardware", "φ660木转盘", "pcs", 226800.0),
        item("hw_lazy_wood_695", "hardware", "φ695木转盘", "pcs", 237600.0),
        item("hw_lazy_iron", "hardware", "黑色铁转盘", "pcs", 26400.0),
        item("hw_floating_bracket", "hardware", "悬浮隔板金属支架", "pcs", 137500.0),

        # --- Packaging ---
        item("pkg_carton_yellow", "packing", "黄牛卡纸箱(对口/中封)", "m2", 6.5 * rmb_to_vnd),
        item("pkg_carton_white", "packing", "白卡纸箱(天地盖/彩印)", "m2", 48000.0),
        item("pkg_epe", "packing", "珍珠棉(EPE)", "m3", 16.0 * rmb_to_vnd),
        item("pkg_corner", "packing", "纸护角", "pcs", 0.16 * rmb_to_vnd),
        item("pkg_bubble", "packing", "气泡垫(按箱摊)", "m2", 1.2 * rmb_to_vnd),
        item("pkg_tape", "packing", "封箱胶带(按箱摊)", "pcs", 0.45 * rmb_to_vnd),

        # --- ASSEMBLED / SZ Domestic Engineering RMB Materials ---
        board("hdf_pet_18", "18mm一面三胺一面PET HDF", price_rmb=83.0, yield_rate=0.70, note="吊柜PET门板"),
        board("hdf_mel_18", "18mm双贴三聚氰胺HDF", price_rmb=65.9014, yield_rate=0.70, note="地柜三胺门抽"),
        board("ply_mel_18_cn", "18mm双贴三聚氰胺夹板(多层)", price_rmb=69.1058, yield_rate=0.70, note="国内多层板柜体"),
        board("ply_mel_5_cn", "5mm双贴三聚氰胺夹板(背板)", price_rmb=28.7941, yield_rate=0.70, note="国内多层背板/踢脚"),
        board("ply_birch_9_cn", "9mm单贴桦木皮夹板(抽底)", price_rmb=35.5127, yield_rate=0.70, note="国内抽底板"),
        solid("rw_fj_16_cn", "16mm橡胶木指接板(清漆抽盒)", yield_rate=0.70, note="国内抽盒", price_rmb=4430.0),
        item("paint_drawer_cn", "finish", "抽盒清漆(PU/NC)", "m2", price_rmb=8.5),
        item("edge_pvc_cn", "edge", "同色PVC封边条(国内)", "m", price_rmb=0.80),
        item("hw_hinge_fl_cn", "hardware", "直臂阻尼铰链-DTC(国内)", "pcs", price_rmb=5.51163),
        item("hw_hinge_165_cn", "hardware", "165°铰链-DTC(国内)", "pcs", price_rmb=7.7968),
        item("hw_hinge_135_cn", "hardware", "135°铰链-DTC(国内)", "pcs", price_rmb=4.57003),
        item("hw_slide_21_cn", "hardware", "21寸托底阻尼滑轨-DTC(国内)", "pair", price_rmb=52.25126),
        item("hw_slide_18_cn", "hardware", "18寸托底阻尼滑轨-DTC(国内)", "pair", price_rmb=48.13977),
        item("hw_shelf_pin_cn", "hardware", "层板托(国内)", "pcs", price_rmb=0.209),
        item("hw_conn_lock_cn", "hardware", "乐扣隐形连接件(国内)", "pcs", price_rmb=1.10),
        item("hw_wood_dowel_cn", "hardware", "木榫φ8*40(国内)", "pcs", price_rmb=0.01727),
        item("hw_bag_cn", "hardware", "五金小配件包(国内)", "pcs", price_rmb=5.0),

        # --- White Shaker VN Project Materials (BOKE / 7.5 paint / 16mm rubberwood) ---
        board("rw_fj_16_vn", "16mm橡胶木指接板(抽盒)", sheet_vnd=787044.0, note="White Shaker 抽盒料"),
        item("paint_carcass_75", "finish", "柜体油漆(7.5元/㎡)", "m2", 7.5 * rmb_to_vnd),
        item("glass_tempered", "board", "钢化玻璃(5mm)", "m2", 100.0 * rmb_to_vnd),
        item("hw_hinge_boke", "hardware", "1-1/4阻尼铰链-BOKE", "pcs", 12320.0),
        item("hw_slide_21_boke", "hardware", "21寸托底阻尼滑轨-BOKE", "pair", 150142.0),
        item("hw_slide_18_boke", "hardware", "18寸托底阻尼滑轨-BOKE", "pair", 142026.0),

        # --- SS / W-US Unfinished Framed Costing Materials (1 RMB = 3500 VND, 1 USD = 7.0 RMB) ---
        solid("ss_birch_planed", "桦木刨光材(前框)", yield_rate=1.0, price_rmb=50000000.0 / 3500.0, note="5000万越盾/m³"),
        solid("ss_birch_spec", "桦木规格材(门抽边框)", yield_rate=0.85, price_rmb=8000.0, note="8000元/m³"),
        board("ss_mdf_birch_5", "5mm双贴桦木皮MDF(门芯)", yield_rate=0.85, price_rmb=115.0 / 1.22 / 2.44),
        board("ss_mdf_birch_5_acc", "5mm双贴桦木皮MDF(SS大面饰板)", yield_rate=0.85, price_rmb=265000.0 / 1.22 / 2.44 / 3500.0),
        board("ss_mdf_birch_12", "12mm双贴桦木皮MDF(抽芯)", yield_rate=0.85, price_rmb=156.0 / 1.22 / 2.44),
        board("ss_ply_birch_12", "12mm双贴桦木皮夹板(SS柜体)", yield_rate=0.85, price_rmb=400000.0 / 1.22 / 2.44 / 3500.0),
        board("ss_ply_birch_12_single", "12mm单贴桦木皮夹板(SS背板)", yield_rate=0.85, price_rmb=370000.0 / 1.22 / 2.44 / 3500.0),
        board("ss_ply_birch_18", "18mm双贴桦木皮夹板(SS层板)", yield_rate=0.85, price_rmb=510000.0 / 1.22 / 2.44 / 3500.0),
        solid("ss_rw_fj_15", "15mm橡胶木指接板(SS抽盒)", yield_rate=0.85, price_rmb=4430.0),
        board("ss_ply_dr_bot_5", "5mm单贴桦木皮杂木芯夹板(抽底)", yield_rate=0.85, price_rmb=225000.0 / 1.22 / 2.44 / 3500.0),
        item("ss_glass", "board", "钢化玻璃(SS门芯)", "m2", price_rmb=56.0, yield_rate=1.0),
        item("ss_paint_clear", "finish", "柜体清漆(SS 5.5元/㎡)", "m2", price_rmb=5.5),
        item("ss_carton", "packing", "黄牛卡纸箱(SS 5.5元/㎡)", "m2", price_rmb=5.5),
        item("ss_hw_hinge", "hardware", "DTC阻尼铰链(SS)", "pcs", price_rmb=4.40),
        item("ss_hw_slide_21", "hardware", "DTC 2节21寸阻尼导轨(SS)", "pair", price_rmb=105366.0 / 3500.0),
        item("ss_hw_slide_18", "hardware", "DTC 2节18寸阻尼导轨(SS)", "pair", price_rmb=99429.0 / 3500.0),
        item("ss_hw_comlock", "hardware", "公母榫连接件(SS)", "pcs", price_rmb=0.39),
        item("ss_hw_pin", "hardware", "合金膨胀吸盘板托(SS)", "pcs", price_rmb=0.19),
        item("ss_hw_block", "hardware", "木质三角块(SS)", "pcs", price_rmb=0.70),
        item("ss_hw_cross_hinge", "hardware", "十字铰链(SS)", "pcs", price_rmb=3.0),
        item("ss_hw_hinge_165", "hardware", "165°四孔快装门铰(SS)", "pcs", price_rmb=7.10),
        item("ss_hw_iron_susan", "hardware", "6寸黑色铁转盘(SS)", "pcs", price_rmb=6.90),
        item("ss_hw_bag", "hardware", "五金安装配件包(SS)", "pcs", price_rmb=10.0),

        # --- PB Lockdowel / Additional Standard Engineering Materials (v1.3.0) ---
        board("pb_mel_15", "15mm双贴三聚氰胺刨花板(抽盒)", price_vnd=115204.5955, yield_rate=0.80, note="无框工程PB抽盒料"),
        board("pb_mel_9", "9mm双贴三聚氰胺刨花板(抽底)", price_vnd=92969.3228, yield_rate=0.80, note="无框工程PB抽底板"),
        item("hw_lift_support", "hardware", "中型小精灵上翻门支撑", "pcs", 116010.85),
        item("pkg_carton_165", "packing", "165磅黄牛卡纸箱(工程单)", "m2", 32725.0),
        item("edge_pvc_gong", "edge", "封边条(工程PB四边封)", "m", 3080.0),
    ]
    return {e["id"]: e for e in entries}


def _make_zone_cfg(
    *,
    mode: str,
    mat_border: str,
    mat_panel: str,
    slab_t_mm: float = 18.0,
    border_w_mm: float = 70.0,
    border_t_mm: float = 19.0,
    rail_w_mm: float = 70.0,
    joint_mode: str = "cope_tenon",
    tenon_depth_mm: float = 15.0,
    groove_depth_mm: float = 14.0,
    expansion_gap_mm: float = 2.0,
    panel_t_mm: float = 7.8,
    finish_id: str = "paint_cover",
    edge_id: str = "edge_none",
    veneer_id: str = "veneer_none",
    wall_mat_border: str = "",
    edge_allow_mm: float = 0.0,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "mode": mode,  # "one_piece" | "five_piece"
        "mat_border": mat_border,
        "mat_panel": mat_panel,
        "slab_t_mm": slab_t_mm,
        "border_w_mm": border_w_mm,
        "border_t_mm": border_t_mm,
        "rail_w_mm": rail_w_mm,
        "joint_mode": joint_mode,  # "cope_tenon" | "miter_or_butt"
        "tenon_depth_mm": tenon_depth_mm,
        "groove_depth_mm": groove_depth_mm,
        "expansion_gap_mm": expansion_gap_mm,
        "panel_t_mm": panel_t_mm,
        "finish_id": finish_id,
        "edge_id": edge_id,
        "veneer_id": veneer_id,
    }
    if wall_mat_border:
        out["wall_mat_border"] = wall_mat_border
    if edge_allow_mm:
        out["edge_allow_mm"] = edge_allow_mm
    return out


def _eg_finish_profiles() -> list[dict[str, Any]]:
    """Return the 6 EG finish profiles from 报价模板---EG---更新报价单2026.09.24.xlsx."""
    return [
        {
            "id": "white_wide",
            "name": "白色宽边覆盖",
            "spec_summary": "橡胶木38mm前框 / 20mm HDF 70mm宽边门抽 / 7.8+12mm MDF芯 / 覆盖漆",
            "profit_rate": 0.09,
            "frame": {
                "mat_id": "rubberwood_board",
                "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                "tenon_add_mm": 32.0,
                "finish_id": "paint_cover", "edge_id": "edge_none", "veneer_id": "veneer_none",
            },
            "door": _make_zone_cfg(
                mode="five_piece", mat_border="hdf_20", mat_panel="mdf_7_8",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=7.8, finish_id="paint_cover",
            ),
            "drawer_t1": _make_zone_cfg(
                mode="five_piece", mat_border="hdf_20", mat_panel="mdf_12",
                border_w_mm=70.0, rail_w_mm=50.0, panel_t_mm=12.0, finish_id="paint_cover",
            ),
            "drawer_t2": _make_zone_cfg(
                mode="five_piece", mat_border="hdf_20", mat_panel="mdf_12",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=12.0, finish_id="paint_cover",
            ),
            "drawer_t3": _make_zone_cfg(
                mode="five_piece", mat_border="hdf_20", mat_panel="mdf_12",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=12.0, finish_id="paint_cover",
            ),
        },
        {
            "id": "white_narrow",
            "name": "白色窄边覆盖",
            "spec_summary": "橡胶木38mm前框 / 桦木19mm窄边门抽 / 15mm MDF芯 / 覆盖漆",
            "profit_rate": 0.15,
            "frame": {
                "mat_id": "rubberwood_board",
                "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                "tenon_add_mm": 32.0,
                "finish_id": "paint_cover", "edge_id": "edge_none", "veneer_id": "veneer_none",
            },
            "door": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch_narrow", mat_panel="mdf_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_cover",
            ),
            "drawer_t1": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch_narrow", mat_panel="mdf_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_cover",
            ),
            "drawer_t2": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch_narrow", mat_panel="mdf_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_cover",
            ),
            "drawer_t3": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch_narrow", mat_panel="mdf_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_cover",
            ),
        },
        {
            "id": "white_oak_veneer",
            "name": "橡胶木贴白橡修色",
            "spec_summary": "橡胶木单贴1mm白橡皮前框 / 橡胶木双贴白橡皮70mm门抽 / 白橡MDF芯 / 修色漆",
            "profit_rate": 0.15,
            "frame": {
                "mat_id": "rubberwood_board",
                "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                "tenon_add_mm": 32.0,
                "finish_id": "paint_stain", "edge_id": "edge_wo", "veneer_id": "veneer_wo_1s",
            },
            "door": _make_zone_cfg(
                mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_wo_7_8",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=7.8,
                finish_id="paint_stain", edge_id="edge_wo", veneer_id="veneer_wo_2s",
            ),
            "drawer_t1": _make_zone_cfg(
                mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_wo_12",
                border_w_mm=70.0, rail_w_mm=50.0, panel_t_mm=12.0,
                finish_id="paint_stain", edge_id="edge_wo", veneer_id="veneer_wo_2s",
            ),
            "drawer_t2": _make_zone_cfg(
                mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_wo_12",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=12.0,
                finish_id="paint_stain", edge_id="edge_wo", veneer_id="veneer_wo_2s",
            ),
            "drawer_t3": _make_zone_cfg(
                mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_wo_12",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=12.0,
                finish_id="paint_stain", edge_id="edge_wo", veneer_id="veneer_wo_2s",
            ),
        },
        {
            "id": "red_oak_wide",
            "name": "红橡修色宽边",
            "spec_summary": "红橡38mm前框 / 红橡70mm宽边门抽 / 红橡MDF芯 / 修色漆",
            "profit_rate": 0.15,
            "frame": {
                "mat_id": "wood_red_oak",
                "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                "tenon_add_mm": 32.0,
                "finish_id": "paint_stain", "edge_id": "edge_none", "veneer_id": "veneer_none",
            },
            "door": _make_zone_cfg(
                mode="five_piece", mat_border="wood_red_oak", mat_panel="mdf_ro_7_8",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=7.8, finish_id="paint_stain",
            ),
            "drawer_t1": _make_zone_cfg(
                mode="five_piece", mat_border="wood_red_oak", mat_panel="mdf_ro_12",
                border_w_mm=70.0, rail_w_mm=50.0, panel_t_mm=12.0, finish_id="paint_stain",
            ),
            "drawer_t2": _make_zone_cfg(
                mode="five_piece", mat_border="wood_red_oak", mat_panel="mdf_ro_12",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=12.0, finish_id="paint_stain",
            ),
            "drawer_t3": _make_zone_cfg(
                mode="five_piece", mat_border="wood_red_oak", mat_panel="mdf_ro_12",
                border_w_mm=70.0, rail_w_mm=70.0, panel_t_mm=12.0, finish_id="paint_stain",
            ),
        },
        {
            "id": "birch_narrow",
            "name": "桦木窄边修色",
            "spec_summary": "桦木38mm前框 / 桦木19mm窄边门抽 / 15mm贴桦木皮MDF芯 / 修色漆",
            "profit_rate": 0.15,
            "frame": {
                "mat_id": "wood_birch",
                "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                "tenon_add_mm": 32.0,
                "finish_id": "paint_stain", "edge_id": "edge_none", "veneer_id": "veneer_none",
            },
            "door": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch", mat_panel="mdf_birch_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
            "drawer_t1": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch", mat_panel="mdf_birch_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
            "drawer_t2": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch", mat_panel="mdf_birch_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
            "drawer_t3": _make_zone_cfg(
                mode="five_piece", mat_border="wood_birch", mat_panel="mdf_birch_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
        },
        {
            "id": "walnut_narrow",
            "name": "胡桃木窄边修色",
            "spec_summary": "胡桃木38mm前框 / 胡桃木19mm窄边门抽 / 15mm贴胡桃木皮MDF芯 / 修色漆",
            "profit_rate": 0.15,
            "frame": {
                "mat_id": "wood_walnut",
                "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                "tenon_add_mm": 32.0,
                "finish_id": "paint_stain", "edge_id": "edge_none", "veneer_id": "veneer_none",
            },
            "door": _make_zone_cfg(
                mode="five_piece", mat_border="wood_walnut", mat_panel="mdf_wal_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
            "drawer_t1": _make_zone_cfg(
                mode="five_piece", mat_border="wood_walnut", mat_panel="mdf_wal_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
            "drawer_t2": _make_zone_cfg(
                mode="five_piece", mat_border="wood_walnut", mat_panel="mdf_wal_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
            "drawer_t3": _make_zone_cfg(
                mode="five_piece", mat_border="wood_walnut", mat_panel="mdf_wal_15",
                border_w_mm=19.0, rail_w_mm=19.0, joint_mode="miter_or_butt",
                tenon_depth_mm=0.0, groove_depth_mm=0.0, expansion_gap_mm=0.0,
                panel_t_mm=15.0, finish_id="paint_stain",
            ),
        },
    ]


def _make_row(
    sku: str,
    qty: float | None,
    default_depths: dict[str, float],
    remark_override: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parsed = parse_sku(sku, default_depths=default_depths)
    if remark_override:
        parsed["remark"] = remark_override
    return {
        "sku": sku,
        "qty": qty,
        "w_in": parsed["w_in"],
        "h_in": parsed["h_in"],
        "d_in": parsed["d_in"],
        "category": parsed["category"],
        "archetype": parsed["archetype"],
        "doors": parsed["doors"],
        "upper_doors": parsed["upper_doors"],
        "drawers_t1": parsed["drawers_t1"],
        "drawers_t2": parsed["drawers_t2"],
        "drawers_t3": parsed["drawers_t3"],
        "drawers_t4": parsed["drawers_t4"],
        "false_drawers": parsed["false_drawers"],
        "shelves": parsed["shelves"],
        "ada_removable": parsed["ada_removable"],
        "pack_share": parsed["pack_share"],
        "special_hw": parsed["special_hw"],
        "remark": parsed["remark"],
        "parsed_ok": parsed["parsed_ok"],
        "overrides": overrides or {},
    }


def _frameless_melamine_config(factory_mode: str = "VN_VND_USD") -> dict[str, Any]:
    depths = {"base": 23.8, "tall": 23.8, "wall": 12.0, "vanity": 21.0}
    slab_door = _make_zone_cfg(
        mode="one_piece", mat_border="pb_mel_18", mat_panel="pb_mel_18",
        slab_t_mm=18.0, finish_id="finish_none", edge_id="edge_pvc_fl",
    )
    slab_dr = _make_zone_cfg(
        mode="one_piece", mat_border="pb_mel_18", mat_panel="pb_mel_18",
        slab_t_mm=18.0, finish_id="finish_none", edge_id="edge_pvc_fl",
    )
    return {
        "factory_mode": factory_mode,  # VN_VND_USD | CN_RMB_RMB | CN_RMB_USD
        "quote_mode": "project_whole",  # project_whole | catalog_split
        "exchange_rates": copy.deepcopy(DEFAULT_EXCHANGE_RATES),
        "tier1": {
            "structure": "frameless",
            "outer_margin_w_mm": 2.0,
            "outer_margin_h_mm": 2.0,
            "gap_h_mm": 3.0,
            "gap_v_mm": 3.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,  # 0 = auto split remaining height
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
        },
        "carcass": {
            "side_mat_id": "pb_mel_18",
            "side_t_mm": 18.0,
            "top_bottom_mat_id": "pb_mel_18",
            "top_bottom_t_mm": 18.0,
            "back_mat_id": "mdf_mel_5",
            "back_t_mm": 5.0,
            "shelf_mat_id": "pb_mel_18",
            "shelf_t_mm": 18.0,
            "shelf_setback_mm": 95.0,
            "toekick_mat_id": "pb_mel_18",
            "toekick_t_mm": 18.0,
            "toekick_strip_h_mm": 114.0,
            "use_back_stretchers": False,
            "finish_id": "finish_none",
            "edge_id": "edge_pvc_fl",
            "drawer_side_mat_id": "fj_poplar_16",
            "drawer_side_t_mm": 16.0,
            "drawer_front_t_mm": 16.0,
            "drawer_bottom_mat_id": "ply_birch_9_single",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "paint_carcass",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 21.0,
        },
        "finish_profiles": [
            {
                "id": "melamine_slab",
                "name": "18mm三胺刨花板一片门",
                "spec_summary": "18mm贴三聚氰胺刨花板 一片式平板门 + 四周PVC封边",
                "profit_rate": 0.1935,
                "frame": {
                    "mat_id": "pb_mel_18",
                    "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                    "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                    "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                    "tenon_add_mm": 32.0,
                    "finish_id": "finish_none", "edge_id": "edge_pvc_fl", "veneer_id": "veneer_none",
                },
                "door": slab_door,
                "drawer_t1": slab_dr,
                "drawer_t2": copy.deepcopy(slab_dr),
                "drawer_t3": copy.deepcopy(slab_dr),
            }
        ],
        "active_profile_id": "melamine_slab",
        "hardware": {
            "hinge_id": "hw_hinge_frameless",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 36.0,
            "hinges_per_door_tall": 3,
            "slide_21_id": "hw_slide_21_fl",
            "slide_18_id": "hw_slide_18_fl",
            "ada_pullout_id": "hw_ada_pullout",
            "connector_id": "hw_conn_lockdowel",
            "base_conn_qty": 12,
            "wall_conn_qty": 8,
            "conn_w_threshold_in": 24.0,
            "conn_w_extra": 2,
            "conn_h_threshold_in": 36.0,
            "conn_h_extra": 2,
            "include_corner_blocks": True,
            "include_bumpers": True,
            "bumpers_per_drawer": 4,
            "bumpers_per_door": 2,
            "include_handles": True,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "carton_style": "side_flap",  # lid_tray | center_seal | side_flap | a1_carton
            "carton_w_allow_mm": 60.0,
            "carton_mat_id": "pkg_carton_white",
            "epe_formula": "mindmap_9layer",  # eg_volume | mindmap_9layer
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 143.0,
            "drawer_box_h_mm": 165.0,
            "front_box_h_mm": 50.0,
        },
        "finance": {
            "carcass_labor_rate": 0.1988,
            "frame_labor_rate": 0.05,
            "door_labor_rate": 0.205,
            "hw_labor_rate": 0.05,
            "pkg_labor_rate": 0.13,
            "base_profit_rate": 0.1935,
            "tall_profit_rate": 0.204,
            "wall_profit_rate": 0.2175,
            "accessory_profit_rate": 0.20,
            "markup_scope": "full_cost",  # wood_only | full_cost
            "pricing_basis": "lg_batch",  # lg_batch | eg_rough
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "无框柜，乐扣连接柜体结构",
            "door_desc": "18mm贴三聚氰胺刨花板",
            "carcass_desc": "18mm贴三聚氰胺刨花板",
            "back_desc": "5mm贴三聚氰胺MDF",
            "drawer_box_desc": "16mm杨木直拼板",
            "drawer_bottom_desc": "9mm贴桦木皮夹板",
            "hardware_desc": "DTC，直臂阻尼铰链，托底阻尼滑轨",
            "handle_desc": "空心拉丝拉手",
            "connector_desc": "乐扣连接件",
            "footer_text": (
                "公司名：SEAJOIN COMPANY LIMITED\n"
                "税号： 3703225073\n"
                "地址：Lot H5, Road D3, Nam Tan Nguyen Industrial Park, Khanh Binh District, "
                "Tan Nguyen City, Binh Duong Province"
            ),
        },
    }


def _eg_framed_config() -> dict[str, Any]:
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    profiles = _eg_finish_profiles()
    return {
        "factory_mode": "VN_VND_USD",
        "quote_mode": "catalog_split",
        "exchange_rates": copy.deepcopy(DEFAULT_EXCHANGE_RATES),
        "tier1": {
            "structure": "framed",
            "outer_margin_w_mm": 6.0,
            "outer_margin_h_mm": 6.0,
            "gap_h_mm": 2.0,
            "gap_v_mm": 2.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
        },
        "carcass": {
            "side_mat_id": "ply_birch_12",
            "side_t_mm": 12.0,
            "top_bottom_mat_id": "ply_birch_12",
            "top_bottom_t_mm": 12.0,
            "back_mat_id": "ply_birch_5",
            "back_t_mm": 5.0,
            "shelf_mat_id": "ply_birch_18",
            "shelf_t_mm": 18.0,
            "toekick_mat_id": "ply_birch_12",
            "toekick_t_mm": 12.0,
            "toekick_strip_h_mm": 140.0,
            "use_back_stretchers": True,
            "finish_id": "paint_carcass",
            "edge_id": "edge_none",
            "drawer_side_mat_id": "fj_birch_16",
            "drawer_side_t_mm": 16.0,
            "drawer_front_t_mm": 16.0,
            "drawer_bottom_mat_id": "ply_birch_9_single",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "paint_carcass",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 16.0,
        },
        "finish_profiles": profiles,
        "active_profile_id": "white_wide",
        "hardware": {
            "hinge_id": "hw_hinge_framed",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 36.0,
            "hinges_per_door_tall": 3,
            "connector_id": "hw_conn_corner",
            "base_conn_qty": 11,
            "wall_conn_qty": 16,
            "wall_conn_fixed": True,
            "conn_w_threshold_in": 24.0,
            "conn_w_extra": 2,
            "conn_h_threshold_in": 36.0,
            "conn_h_extra": 2,
            "include_corner_blocks": True,
            "include_bumpers": False,
            "bumpers_per_drawer": 4,
            "bumpers_per_door": 2,
            "include_handles": False,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "carton_style": "side_flap",
            "carton_w_allow_mm": 60.0,
            "carton_mat_id": "pkg_carton_yellow",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 120.0,
            "drawer_box_h_mm": 150.0,
            "front_box_h_mm": 50.0,
        },
        "finance": {
            "carcass_labor_rate": 0.20,
            "frame_labor_rate": 0.05,
            "door_labor_rate": 0.35,
            "hw_labor_rate": 0.0,
            "carcass_pkg_labor_rate": 0.0,
            "pkg_labor_rate": 0.13,
            "base_profit_rate": 0.10,
            "wall_profit_rate": 0.13,
            "accessory_profit_rate": 0.20,
            "markup_scope": "wood_only",
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "美式有框拼装柜体结构 (通用柜体包 + 分色三件套)",
            "door_desc": "20mm HDF 五片式覆盖漆 / 实木修色门抽",
            "carcass_desc": "12mm双贴桦木皮夹板 (层板18mm)",
            "back_desc": "5mm双贴桦木皮夹板 + 12mm背拉条",
            "drawer_box_desc": "16mm桦木指接板",
            "drawer_bottom_desc": "9mm单贴桦木皮夹板",
            "hardware_desc": "DTC，1-1/4阻尼铰链，托底阻尼滑轨",
            "handle_desc": "不含拉手",
            "connector_desc": "90°角码 + 三角块",
            "footer_text": (
                "公司名：SEAJOIN COMPANY LIMITED\n"
                "税号： 3703225073\n"
                "地址：Lot H5, Road D3, Nam Tan Nguyen Industrial Park, Khanh Binh District, "
                "Tan Nguyen City, Binh Duong Province"
            ),
        },
    }


def _lg_framed_config() -> dict[str, Any]:
    """Return LG White Cover framed project configuration per LG26-01Y production BOM."""
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    lg_profile = {
        "id": "lg_white_cover",
        "name": "LG白色覆盖 (57mm窄边五片门)",
        "spec_summary": "20mm橡胶木前框 / 20mm HDF 57mm宽门抽 / 5mm+12mm MDF芯 / 覆盖漆",
        "profit_rate": 0.12,
        "frame": {
            "mat_id": "rubberwood_fj_20",
            "stile_w_mm": 38.0, "stile_t_mm": 19.0,
            "rail_w_mm": 38.0, "rail_t_mm": 19.0,
            "mid_rail_w_mm": 50.0, "mid_stile_w_mm": 67.0,
            "tenon_add_mm": 30.0,
            "top_dr_uses_mid_rail": True,
            "finish_id": "paint_cover", "edge_id": "edge_none", "veneer_id": "veneer_none",
        },
        "door": _make_zone_cfg(
            mode="five_piece", mat_border="hdf_20", mat_panel="mdf_5",
            border_w_mm=57.0, rail_w_mm=57.0, tenon_depth_mm=13.0,
            groove_depth_mm=12.0, expansion_gap_mm=2.0, panel_t_mm=5.0,
            finish_id="paint_cover",
        ),
        "drawer_t1": _make_zone_cfg(
            mode="five_piece", mat_border="hdf_20", mat_panel="mdf_12",
            border_w_mm=57.0, rail_w_mm=57.0, tenon_depth_mm=13.0,
            groove_depth_mm=12.0, expansion_gap_mm=2.0, panel_t_mm=12.0,
            finish_id="paint_cover",
        ),
        "drawer_t2": _make_zone_cfg(
            mode="five_piece", mat_border="hdf_20", mat_panel="mdf_12",
            border_w_mm=57.0, rail_w_mm=57.0, tenon_depth_mm=13.0,
            groove_depth_mm=12.0, expansion_gap_mm=2.0, panel_t_mm=12.0,
            finish_id="paint_cover",
        ),
        "drawer_t3": _make_zone_cfg(
            mode="five_piece", mat_border="hdf_20", mat_panel="mdf_12",
            border_w_mm=57.0, rail_w_mm=57.0, tenon_depth_mm=13.0,
            groove_depth_mm=12.0, expansion_gap_mm=2.0, panel_t_mm=12.0,
            finish_id="paint_cover",
        ),
    }
    return {
        "factory_mode": "VN_VND_USD",
        "quote_mode": "lg_batch_cost",
        "exchange_rates": copy.deepcopy(DEFAULT_EXCHANGE_RATES),
        "tier1": {
            "structure": "framed",
            "outer_margin_w_mm": 6.0,
            "outer_margin_h_mm": 6.0,
            "wall_top_margin_h_mm": 25.0,
            "gap_h_mm": 25.0,
            "gap_v_mm": 2.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 165.0,
            "drawer_t2_h_mm": 277.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 102.0,
            "drawer_box_t2_h_mm": 175.0,
            "drawer_box_t3_h_mm": 175.0,
            "drawer_box_t4_h_mm": 102.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
        },
        "carcass": {
            "carcass_style": "lg",
            "side_mat_id": "ply_birch_12",
            "side_t_mm": 12.0,
            "top_bottom_mat_id": "ply_birch_12",
            "top_bottom_t_mm": 12.0,
            "back_mat_id": "ply_birch_12",
            "back_t_mm": 12.0,
            "shelf_mat_id": "ply_birch_18",
            "shelf_t_mm": 18.0,
            "toekick_mat_id": "ply_birch_12",
            "toekick_t_mm": 12.0,
            "toekick_strip_h_mm": 113.0,
            "use_back_stretchers": False,
            "finish_id": "paint_carcass",
            "edge_id": "edge_pvc",
            "drawer_side_mat_id": "fj_birch_15",
            "drawer_side_t_mm": 15.0,
            "drawer_front_t_mm": 15.0,
            "drawer_bottom_mat_id": "ply_birch_9_single",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "paint_carcass",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 20.0,
            "drawer_joint": "dovetail_10",
            "drawer_mid_stile_w_mm": 67.0,
        },
        "finish_profiles": [lg_profile],
        "active_profile_id": "lg_white_cover",
        "hardware": {
            "hinge_id": "hw_hinge_framed",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 36.0,
            "hinges_per_door_tall": 3,
            "connector_id": "hw_conn_corner",
            "base_conn_qty": 2,
            "wall_conn_qty": 8,
            "wall_conn_fixed": True,
            "include_lg_screws": True,
            "conn_w_threshold_in": 24.0,
            "conn_w_extra": 2,
            "conn_h_threshold_in": 36.0,
            "conn_h_extra": 2,
            "include_corner_blocks": False,
            "include_bumpers": True,
            "bumpers_per_drawer": 4,
            "bumpers_per_door": 2,
            "include_handles": False,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "carton_style": "lid_tray",
            "carton_mat_id": "pkg_carton_yellow",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 125.0,
            "drawer_box_h_mm": 150.0,
            "front_box_h_mm": 50.0,
        },
        "finance": {
            "carcass_labor_rate": 0.20,
            "frame_labor_rate": 0.05,
            "door_labor_rate": 0.35,
            "hw_labor_rate": 0.0,
            "carcass_pkg_labor_rate": 0.0,
            "pkg_labor_rate": 0.13,
            "base_profit_rate": 0.12,
            "wall_profit_rate": 0.13,
            "accessory_profit_rate": 0.20,
            "markup_scope": "wood_only",
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "LG有框白色覆盖结构 (57mm五片门 + 12mm整张背板 + 燕尾桦木抽盒)",
            "door_desc": "20mm HDF 57mm框 + 5mm门芯 / 12mm抽芯，LG白色覆盖漆",
            "carcass_desc": "12mm双桦旋切D/D夹板滚涂 (层板18mm)",
            "back_desc": "12mm双桦旋切D/D夹板整张背板",
            "drawer_box_desc": "15.5mm桦木直拼板燕尾榫 (10mm榫)",
            "drawer_bottom_desc": "9mm单贴桦木/科技木夹板",
            "hardware_desc": "DTC-E9Q115H 1-1/4阻尼铰链 + 21/18寸托底滑轨 + 镀镍角码",
            "handle_desc": "不含拉手",
            "connector_desc": "90°/L型镀镍角码",
            "footer_text": (
                "公司名：SEAJOIN COMPANY LIMITED\n"
                "税号： 3703225073\n"
                "地址：Lot H5, Road D3, Nam Tan Nguyen Industrial Park, Khanh Binh District, "
                "Tan Nguyen City, Binh Duong Province"
            ),
        },
    }


def _demo_assembled_config() -> dict[str, Any]:
    """Return ASSEMBLED / SZ assembled frameless plywood + two-tone PET/melamine engineering config (CN RMB->USD)."""
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    base_door = _make_zone_cfg(
        mode="one_piece", mat_border="hdf_mel_18", mat_panel="hdf_mel_18",
        wall_mat_border="hdf_pet_18", slab_t_mm=19.0,
        finish_id="finish_none", edge_id="edge_pvc_cn", edge_allow_mm=120.0,
    )
    base_dr = _make_zone_cfg(
        mode="one_piece", mat_border="hdf_mel_18", mat_panel="hdf_mel_18",
        slab_t_mm=19.0, finish_id="finish_none", edge_id="edge_pvc_cn", edge_allow_mm=120.0,
    )
    return {
        "factory_mode": "CN_RMB_USD",
        "quote_mode": "project_whole",
        "exchange_rates": {**DEFAULT_EXCHANGE_RATES, "usd_to_rmb": 7.0},
        "tier1": {
            "structure": "frameless",
            "outer_margin_w_mm": 2.0,
            "outer_margin_h_mm": 2.0,
            "gap_h_mm": 2.0,
            "gap_v_mm": 2.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
        },
        "carcass": {
            "carcass_style": "assembled_frameless",
            "side_mat_id": "ply_mel_18_cn",
            "side_t_mm": 18.0,
            "top_bottom_mat_id": "ply_mel_18_cn",
            "top_bottom_t_mm": 18.0,
            "back_mat_id": "ply_mel_5_cn",
            "back_t_mm": 5.0,
            "shelf_mat_id": "ply_mel_18_cn",
            "shelf_t_mm": 18.0,
            "shelf_setback_mm": 31.0,
            "toekick_mat_id": "ply_mel_18_cn",
            "toekick_t_mm": 18.0,
            "toekick_strip_h_mm": 114.0,
            "use_back_stretchers": False,
            "finish_id": "finish_none",
            "edge_id": "edge_pvc_cn",
            "edge_allow_mm": 120.0,
            "drawer_side_mat_id": "rw_fj_16_cn",
            "drawer_side_t_mm": 16.0,
            "drawer_front_t_mm": 16.0,
            "drawer_bottom_mat_id": "ply_birch_9_cn",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "paint_drawer_cn",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 16.0,
        },
        "finish_profiles": [
            {
                "id": "two_tone_pet",
                "name": "吊柜PET白+地柜仿白橡三胺(无框组装)",
                "spec_summary": "吊柜18mm PET白HDF / 地柜18mm双面三胺HDF / 18mm三胺多层板柜体 / 组装出货",
                "profit_rate": 0.23,
                "frame": {
                    "mat_id": "ply_mel_18_cn",
                    "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                    "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                    "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                    "tenon_add_mm": 32.0,
                    "finish_id": "finish_none", "edge_id": "edge_pvc_cn", "veneer_id": "veneer_none",
                },
                "door": base_door,
                "drawer_t1": base_dr,
                "drawer_t2": copy.deepcopy(base_dr),
                "drawer_t3": copy.deepcopy(base_dr),
            }
        ],
        "active_profile_id": "two_tone_pet",
        "hardware": {
            "hw_style": "demo_assembled",
            "hinge_id": "hw_hinge_fl_cn",
            "hinge_165_id": "hw_hinge_165_cn",
            "hinge_135_id": "hw_hinge_135_cn",
            "slide_21_id": "hw_slide_21_cn",
            "slide_18_id": "hw_slide_18_cn",
            "shelf_pin_id": "hw_shelf_pin_cn",
            "connector_id": "hw_conn_lock_cn",
            "wood_dowel_id": "hw_wood_dowel_cn",
            "hw_bag_id": "hw_bag_cn",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 36.0,
            "hinges_per_door_tall": 3,
            "include_corner_blocks": False,
            "include_bumpers": False,
            "include_handles": False,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "pack_mode": "assembled",
            "carton_style": "side_flap",
            "carton_w_allow_mm": 60.0,
            "carton_mat_id": "pkg_carton_yellow",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 143.0,
            "drawer_box_h_mm": 165.0,
            "front_box_h_mm": 50.0,
        },
        "finance": {
            "carcass_labor_rate": 0.275,
            "frame_labor_rate": 0.0,
            "door_labor_rate": 0.375,
            "hw_labor_rate": 0.17,
            "slide_labor_rate": 0.03,
            "pkg_labor_rate": 0.425,
            "carcass_pkg_labor_rate": 0.425,
            "base_profit_rate": 0.20,
            "wall_profit_rate": 0.23,
            "tall_profit_rate": 0.23,
            "accessory_profit_rate": 0.23,
            "markup_scope": "assembled_wood_pkg",
            "pricing_basis": "eg_rough",
            "discount_steps": [],
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "无框柜（组装出货）",
            "door_desc": "吊柜18mm一面三胺一面PET HDF；地柜18mm双面仿白橡三胺HDF",
            "carcass_desc": "18mm内白外同门板三聚氰胺多层板",
            "back_desc": "5mm单面白色三聚氰胺多层板",
            "drawer_box_desc": "16mm橡胶木指接板 清漆色",
            "drawer_bottom_desc": "9mm贴桦木皮多层板 清漆色",
            "hardware_desc": "DTC直臂阻尼铰链 / 欧式托底阻尼滑轨 / 乐扣连接件+木榫螺丝",
            "handle_desc": "不含拉手等五金",
            "connector_desc": "乐扣隐形连接件 + 140磅组装纸箱",
            "footer_text": "公司名：SEAJOIN CABINETRY CO.,LTD\n结算币种：人民币成本核价转美元 (USD, ÷7.0)，组装出货",
        },
    }


def _white_shaker_vn_config() -> dict[str, Any]:
    """Return White Shaker Vietnam framed rubberwood + BOKE hardware engineering config (工程橱柜-White Shaker / GR口径)."""
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    ws_profile = {
        "id": "white_shaker_rw",
        "name": "White Shaker 橡胶木白漆",
        "spec_summary": "橡胶木38mm前框 / 橡胶木70mm门框 + 7.8/12mm MDF芯 / 覆盖白漆",
        "profit_rate": 0.15,
        "frame": {
            "mat_id": "rubberwood_board",
            "stile_w_mm": 38.0, "stile_t_mm": 19.0,
            "rail_w_mm": 38.0, "rail_t_mm": 19.0,
            "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 38.0,
            "mid_stile_l_mm": 182.0, "tenon_add_mm": 32.0,
            "finish_id": "paint_cover", "edge_id": "edge_none", "veneer_id": "veneer_none",
        },
        "door": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_7_8",
            border_w_mm=70.0, rail_w_mm=70.0, tenon_depth_mm=15.0, groove_depth_mm=14.0,
            expansion_gap_mm=2.0, panel_t_mm=7.8, finish_id="paint_cover",
        ),
        "drawer_t1": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_12",
            border_w_mm=70.0, rail_w_mm=50.0, tenon_depth_mm=15.0, groove_depth_mm=14.0,
            expansion_gap_mm=2.0, panel_t_mm=12.0, finish_id="paint_cover",
        ),
        "drawer_t2": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_12",
            border_w_mm=70.0, rail_w_mm=70.0, tenon_depth_mm=15.0, groove_depth_mm=14.0,
            expansion_gap_mm=2.0, panel_t_mm=12.0, finish_id="paint_cover",
        ),
        "drawer_t3": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_board", mat_panel="mdf_12",
            border_w_mm=70.0, rail_w_mm=70.0, tenon_depth_mm=15.0, groove_depth_mm=14.0,
            expansion_gap_mm=2.0, panel_t_mm=12.0, finish_id="paint_cover",
        ),
    }
    return {
        "factory_mode": "VN_VND_USD",
        "quote_mode": "project_whole",
        "exchange_rates": {"usd_to_vnd": 25600.0, "rmb_to_vnd": 3850.0, "usd_to_rmb": 7.10},
        "tier1": {
            "structure": "framed",
            "outer_margin_w_mm": 6.0,
            "outer_margin_h_mm": 6.0,
            "gap_h_mm": 3.0,
            "gap_v_mm": 2.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
            "base_split_drawer_w_in": 30.0,
        },
        "carcass": {
            "side_mat_id": "ply_birch_12",
            "side_t_mm": 12.0,
            "top_bottom_mat_id": "ply_birch_12",
            "top_bottom_t_mm": 12.0,
            "back_mat_id": "ply_birch_5",
            "back_t_mm": 5.0,
            "shelf_mat_id": "ply_birch_18",
            "shelf_t_mm": 18.0,
            "toekick_mat_id": "ply_birch_12",
            "toekick_t_mm": 12.0,
            "toekick_strip_h_mm": 140.0,
            "use_back_stretchers": True,
            "back_h_str_no_deduct": True,
            "finish_id": "paint_carcass_75",
            "edge_id": "edge_none",
            "drawer_side_mat_id": "rw_fj_16_vn",
            "drawer_side_t_mm": 16.0,
            "drawer_front_t_mm": 16.0,
            "drawer_bottom_mat_id": "ply_birch_9_single",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "paint_carcass_75",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 10.0,
        },
        "finish_profiles": [ws_profile],
        "active_profile_id": "white_shaker_rw",
        "hardware": {
            "hinge_id": "hw_hinge_boke",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 36.0,
            "hinges_per_door_tall": 3,
            "slide_21_id": "hw_slide_21_boke",
            "slide_18_id": "hw_slide_18_boke",
            "connector_id": "hw_conn_corner",
            "base_conn_qty": 11,
            "wall_conn_qty": 16,
            "wall_conn_fixed": True,
            "conn_w_threshold_in": 24.0,
            "conn_w_extra": 2,
            "conn_h_threshold_in": 36.0,
            "conn_h_extra": 2,
            "include_corner_blocks": True,
            "include_bumpers": False,
            "include_handles": False,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "carton_style": "side_flap",
            "carton_w_allow_mm": 60.0,
            "carton_mat_id": "pkg_carton_yellow",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 120.0,
            "wall_box_h_mm": 120.0,
            "drawer_box_h_mm": 140.0,
            "front_box_h_mm": 50.0,
            "box_margin_mm": 20.0,
            "outer_vol_pad_mm": [25.0, 20.0, 15.0],
        },
        "finance": {
            "carcass_labor_rate": 0.275,
            "frame_labor_rate": 0.275,
            "door_labor_rate": 0.35,
            "hw_labor_rate": 0.03,
            "carcass_pkg_labor_rate": 0.17,
            "pkg_labor_rate": 0.17,
            "base_profit_rate": 0.15,
            "wall_profit_rate": 0.18,
            "tall_profit_rate": 0.18,
            "accessory_profit_rate": 0.18,
            "accessory_misc_factor": 1.05,
            "accessory_yield": 0.80,
            "markup_scope": "wood_only",
            "profit_split_by_drawer": True,
            "unified_cat_profit": True,
            "pricing_basis": "eg_rough",
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "有框柜，橡胶木，38mm宽",
            "door_desc": "五片式门抽，橡胶木边码，MDF芯板",
            "carcass_desc": "12mm贴桦木皮夹板（层板18mm）",
            "back_desc": "5mm+12mm贴桦木皮夹板",
            "drawer_box_desc": "16mm橡胶木指接板",
            "drawer_bottom_desc": "9mm贴桦木皮夹板",
            "hardware_desc": "国产五金，1-1/4阻尼铰链，托底阻尼滑轨",
            "handle_desc": "不含拉手等五金",
            "connector_desc": "90°米黄色角码 + 整柜单箱外径计费",
            "footer_text": (
                "公司名：SEAJOIN COMPANY LIMITED\n"
                "税号： 3703225073\n"
                "地址：Lot H5, Road D3, Nam Tan Nguyen Industrial Park, Khanh Binh District, "
                "Tan Nguyen City, Binh Duong Province"
            ),
        },
    }


def _ss_unfinished_vn_config() -> dict[str, Any]:
    """Return SS / W-US unfinished birch framed costing config (RMB->USD ÷7.0, 3500 VND/RMB)."""
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    ss_profile = {
        "id": "ss_birch_unfinished",
        "name": "美式有框桦木白身 (Shaker Sand)",
        "spec_summary": "桦木38mm白身前框 / 桦木70mm白身门框 + 5/12mm双桦MDF芯 / 12mm桦木柜体清漆",
        "profit_rate": 0.12,
        "frame": {
            "mat_id": "ss_birch_planed",
            "stile_w_mm": 38.0, "stile_t_mm": 19.0,
            "rail_w_mm": 38.0, "rail_t_mm": 19.0,
            "mid_rail_w_mm": 38.0, "mid_stile_w_mm": 38.0,
            "mid_stile_l_mm": 154.0, "tenon_add_mm": 32.0,
            "finish_id": "finish_none", "edge_id": "edge_none", "veneer_id": "veneer_none",
        },
        "door": _make_zone_cfg(
            mode="five_piece", mat_border="ss_birch_spec", mat_panel="ss_mdf_birch_5",
            border_w_mm=70.0, rail_w_mm=70.0, tenon_depth_mm=13.0, groove_depth_mm=13.0,
            expansion_gap_mm=0.0, panel_t_mm=5.0, finish_id="finish_none",
        ),
        "drawer_t1": _make_zone_cfg(
            mode="five_piece", mat_border="ss_birch_spec", mat_panel="ss_mdf_birch_12",
            border_w_mm=70.0, rail_w_mm=50.0, tenon_depth_mm=13.0, groove_depth_mm=13.0,
            expansion_gap_mm=0.0, panel_t_mm=12.0, finish_id="finish_none",
        ),
        "drawer_t2": _make_zone_cfg(
            mode="five_piece", mat_border="ss_birch_spec", mat_panel="ss_mdf_birch_12",
            border_w_mm=70.0, rail_w_mm=70.0, tenon_depth_mm=13.0, groove_depth_mm=13.0,
            expansion_gap_mm=0.0, panel_t_mm=12.0, finish_id="finish_none",
        ),
        "drawer_t3": _make_zone_cfg(
            mode="five_piece", mat_border="ss_birch_spec", mat_panel="ss_mdf_birch_12",
            border_w_mm=70.0, rail_w_mm=70.0, tenon_depth_mm=13.0, groove_depth_mm=13.0,
            expansion_gap_mm=0.0, panel_t_mm=12.0, finish_id="finish_none",
        ),
    }
    return {
        "factory_mode": "CN_RMB_USD",
        "quote_mode": "project_whole",
        "exchange_rates": {"usd_to_vnd": 24500.0, "rmb_to_vnd": 3500.0, "usd_to_rmb": 7.0},
        "tier1": {
            "structure": "framed",
            "outer_margin_w_mm": 6.0,
            "outer_margin_h_mm": 6.0,
            "gap_h_mm": 4.0,
            "gap_v_mm": 2.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
            "base_split_drawer_w_in": 27.0,
        },
        "carcass": {
            "carcass_style": "ss_framed",
            "side_mat_id": "ss_ply_birch_12",
            "side_t_mm": 12.0,
            "top_bottom_mat_id": "ss_ply_birch_12",
            "top_bottom_t_mm": 12.0,
            "back_mat_id": "ss_ply_birch_12_single",
            "back_t_mm": 12.0,
            "shelf_mat_id": "ss_ply_birch_18",
            "shelf_t_mm": 18.0,
            "toekick_mat_id": "ss_ply_birch_12",
            "toekick_t_mm": 12.0,
            "toekick_strip_h_mm": 140.0,
            "use_back_stretchers": False,
            "finish_id": "ss_paint_clear",
            "edge_id": "edge_none",
            "drawer_side_mat_id": "ss_rw_fj_15",
            "drawer_side_t_mm": 15.0,
            "drawer_front_t_mm": 15.0,
            "drawer_bottom_mat_id": "ss_ply_dr_bot_5",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "ss_paint_clear",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 12.0,
        },
        "finish_profiles": [ss_profile],
        "active_profile_id": "ss_birch_unfinished",
        "hardware": {
            "hw_style": "ss_framed",
            "hinge_id": "ss_hw_hinge",
            "hinge_165_id": "ss_hw_hinge_165",
            "cross_hinge_id": "ss_hw_cross_hinge",
            "iron_susan_id": "ss_hw_iron_susan",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 36.0,
            "hinges_per_door_tall": 3,
            "slide_21_id": "ss_hw_slide_21",
            "slide_18_id": "ss_hw_slide_18",
            "connector_id": "ss_hw_comlock",
            "shelf_pin_id": "ss_hw_pin",
            "corner_block_id": "ss_hw_block",
            "hw_bag_id": "ss_hw_bag",
            "include_corner_blocks": True,
            "include_bumpers": False,
            "include_handles": False,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "carton_style": "side_flap",
            "carton_w_allow_mm": 60.0,
            "carton_mat_id": "ss_carton",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 120.0,
            "wall_box_h_mm": 100.0,
            "drawer_box_h_mm": 120.0,
            "front_box_h_mm": 50.0,
            "box_margin_mm": 15.0,
        },
        "finance": {
            "carcass_labor_rate": 0.23,
            "frame_labor_rate": 0.0,
            "door_labor_rate": 0.23,
            "hw_labor_rate": 0.15,
            "carcass_pkg_labor_rate": 0.15,
            "pkg_labor_rate": 0.15,
            "base_profit_rate": 0.06,
            "wall_profit_rate": 0.12,
            "tall_profit_rate": 0.12,
            "accessory_profit_rate": 0.12,
            "markup_scope": "full_cost",
            "profit_split_by_drawer": True,
            "pricing_basis": "eg_rough",
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "有框柜，38mm宽，白身",
            "door_desc": "70mm桦木门边框，小抽上下边框50mm，白身，5/12mm双贴桦木皮MDF芯",
            "carcass_desc": "12mm双贴桦木皮夹板，内侧清漆，外侧不做漆（层板18mm两面清漆）",
            "back_desc": "12mm单贴桦木皮夹板，内侧清漆，外侧不做漆",
            "drawer_box_desc": "15mm橡胶木指接板，清漆",
            "drawer_bottom_desc": "5mm一面桦木皮一面科技木皮杂木芯夹板，清漆",
            "hardware_desc": "DTC阻尼铰链，DTC美式隐藏轨G系列",
            "handle_desc": "含五金包(¥10)",
            "connector_desc": "十字双脚件/公母榫连接",
            "footer_text": (
                "公司名：SEAJOIN COMPANY LIMITED\n"
                "税号： 3703225073\n"
                "地址：Lot H5, Road D3, Nam Tan Nguyen Industrial Park, Khanh Binh District, "
                "Tan Nguyen City, Binh Duong Province"
            ),
        },
    }


def _gongzong_pb_lockdowel_config() -> tuple[dict[str, Any], dict[str, tuple[float, float | None]]]:
    """Return Gongzong frameless PB Lockdowel costing config & local material price overrides."""
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    slab = _make_zone_cfg(
        mode="one_piece", mat_border="pb_mel_18", mat_panel="pb_mel_18",
        slab_t_mm=18.0, finish_id="finish_none", edge_id="edge_pvc_gong",
        edge_allow_mm=120.0,
    )
    cfg: dict[str, Any] = {
        "factory_mode": "VN_VND_USD",
        "quote_mode": "project_whole",
        "exchange_rates": {"usd_to_vnd": 26100.0, "rmb_to_vnd": 3850.0, "usd_to_rmb": 7.10},
        "tier1": {
            "structure": "frameless",
            "outer_margin_w_mm": 1.5,
            "outer_margin_h_mm": 1.5,
            "gap_h_mm": 3.0,
            "gap_v_mm": 3.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
            "base_split_drawer_w_in": 33.0,
            "wall_36_shelves": 3,
        },
        "carcass": {
            "side_mat_id": "pb_mel_18",
            "side_t_mm": 18.0,
            "top_bottom_mat_id": "pb_mel_18",
            "top_bottom_t_mm": 18.0,
            "back_mat_id": "mdf_mel_5",
            "back_t_mm": 5.0,
            "shelf_mat_id": "pb_mel_18",
            "shelf_t_mm": 18.0,
            "shelf_setback_mm": 31.0,
            "toekick_mat_id": "pb_mel_18",
            "toekick_t_mm": 18.0,
            "toekick_strip_h_mm": 114.0,
            "use_back_stretchers": False,
            "frameless_back_stretchers": True,
            "frameless_wall_stretcher_qty": 3,
            "frameless_base_stretcher_qty": 6,
            "edge_band_mode": "all_four",
            "edge_allow_mm": 120.0,
            "finish_id": "finish_none",
            "edge_id": "edge_pvc_gong",
            "drawer_side_mat_id": "pb_mel_15",
            "drawer_side_t_mm": 15.0,
            "drawer_front_t_mm": 15.0,
            "drawer_bottom_mat_id": "pb_mel_9",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "finish_none",
            "drawer_edge_id": "edge_pvc_gong",
            "drawer_edge_band_mode": "all_four",
            "drawer_slide_clearance_mm": 10.0,
        },
        "finish_profiles": [
            {
                "id": "pb_lockdowel_slab",
                "name": "18mm三胺刨花板(乐扣四边封)",
                "spec_summary": "18mm双贴三胺PB 一片门 / 15mm PB抽盒 + 9mm PB抽底 / 四边封边 + 固定五金包",
                "profit_rate": 0.20,
                "frame": {
                    "mat_id": "pb_mel_18",
                    "stile_w_mm": 38.0, "stile_t_mm": 19.0,
                    "rail_w_mm": 38.0, "rail_t_mm": 19.0,
                    "mid_rail_w_mm": 51.0, "mid_stile_w_mm": 76.0,
                    "tenon_add_mm": 32.0,
                    "finish_id": "finish_none", "edge_id": "edge_pvc_gong", "veneer_id": "veneer_none",
                },
                "door": copy.deepcopy(slab),
                "drawer_t1": copy.deepcopy(slab),
                "drawer_t2": copy.deepcopy(slab),
                "drawer_t3": copy.deepcopy(slab),
            }
        ],
        "active_profile_id": "pb_lockdowel_slab",
        "hardware": {
            "hinge_id": "hw_hinge_frameless",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 35.5,
            "hinges_per_door_tall": 3,
            "slide_21_id": "hw_slide_21_fl",
            "slide_18_id": "hw_slide_18_fl",
            "connector_id": "hw_conn_lockdowel",
            "base_conn_qty": 6,
            "wall_conn_qty": 8,
            "conn_w_threshold_in": 24.0,
            "conn_w_extra": 0,
            "conn_h_threshold_in": 36.0,
            "conn_h_extra": 0,
            "fixed_hw_bag_cost": 19250.0,
            "include_corner_blocks": False,
            "include_bumpers": False,
            "include_handles": False,
            "handle_id": "hw_handle",
        },
        "packaging": {
            "carton_style": "side_flap",
            "carton_w_allow_mm": 60.0,
            "carton_mat_id": "pkg_carton_165",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "base_box_h_mm": 120.0,
            "wall_box_h_mm": 120.0,
            "drawer_box_h_mm": 150.0,
            "front_box_h_mm": 50.0,
            "box_margin_mm": 15.0,
            "outer_vol_pad_mm": [25.0, 20.0, 15.0],
        },
        "finance": {
            "carcass_labor_rate": 0.275,
            "frame_labor_rate": 0.275,
            "door_labor_rate": 0.35,
            "hw_labor_rate": 0.03,
            "carcass_pkg_labor_rate": 0.13,
            "pkg_labor_rate": 0.13,
            "base_profit_rate": 0.20,
            "wall_profit_rate": 0.23,
            "tall_profit_rate": 0.23,
            "accessory_profit_rate": 0.23,
            "accessory_misc_factor": 1.05,
            "accessory_yield": 0.80,
            "markup_scope": "wood_only",
            "profit_split_by_drawer": True,
            "unified_cat_profit": True,
            "pricing_basis": "eg_rough",
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "无框柜，乐扣结构，18mm双贴三聚氰胺刨花板，四边封边",
            "door_desc": "18mm双贴三聚氰胺刨花板一片式平板门，四边封边",
            "carcass_desc": "18mm双贴三聚氰胺刨花板，5mm三胺MDF背板，拉条背框",
            "back_desc": "5mm双贴三聚氰胺MDF",
            "drawer_box_desc": "15mm双贴三聚氰胺刨花板抽盒 + 9mm三胺PB抽底板",
            "drawer_bottom_desc": "9mm双贴三聚氰胺刨花板",
            "hardware_desc": "DTC直臂阻尼铰链，DTC托底阻尼滑轨",
            "handle_desc": "含每柜五金包 (19,250 VND)",
            "connector_desc": "乐扣隐形连接件 + 165磅黄牛卡纸箱",
            "footer_text": (
                "公司名：SEAJOIN COMPANY LIMITED\n"
                "税号： 3703225073\n"
                "地址：Lot H5, Road D3, Nam Tan Nguyen Industrial Park, Khanh Binh District, "
                "Tan Nguyen City, Binh Duong Province"
            ),
        },
    }
    mat_overrides = {
        "pb_mel_18": (351743.04 / 2.44 / 1.22, 0.80),
        "mdf_mel_5": (225533.16 / 2.44 / 1.22, 0.80),
        "hw_hinge_frameless": (24567.84, None),
        "hw_slide_21_fl": (183278.16, None),
        "hw_slide_18_fl": (169777.08, None),
        "hw_conn_lockdowel": (4400.0, None),
    }
    return cfg, mat_overrides


def get_seed_projects() -> list[dict[str, Any]]:
    """Return initial master templates & demo projects seeded on first launch."""
    # 0. Canonical standard framed master template (default landing)
    std_cfg = _standard_framed_vn_config()
    std_depths = std_cfg["tier1"]["default_depths"]
    std_skus = [
        "BFH12", "BFH24", "B12", "B24", "B33", "2DB12", "3DB12",
        "P188424", "P189624", "P248424", "P249624", "SB30",
        "W3012", "W3015", "W3018", "W3024", "W1230", "W2430", "W1236", "W2436", "W1242", "W2442",
    ]
    std_rows = [_make_row(s, 1, std_depths) for s in std_skus]

    # 1. 工程单 frameless project (plus 3 unit-price-only inquiry rows with qty=None)
    xz_cfg = _frameless_melamine_config("VN_VND_USD")
    xz_depths = xz_cfg["tier1"]["default_depths"]
    xz_raw_items: list[tuple[str, float | None]] = [
        ("W2418", 326),
        ("W2727", 326),
        ("W1536L", 8),
        ("W1836L", 326),
        ("W2436", 723),
        ("W3336", 16),
        ("3DB24", 299),
        ("SB24", 212),
        ("TP369024", 174),
        ("V3DB12", 65),
        ("V3DB15", 18),
        ("VSB24", 65),
        ("VSB30", 18),
        ("WF330", 816),
        ("WF336", 559),
        ("TF696", 2),
        ("BEP3/4", 692),
        ("TK96", 759),
        ("D25-1/4*35", 636),
        ("D1336", 339),
        ("D22*32-1/2", 6),
        ("B33-AR", 8),
        ("3DB15-A", 8),
        ("3DB24-A", 106),
        ("SB24-A", 106),
        ("SB33-AR", 8),
        ("V3DB12-A", 235),
        ("VSB24-A", 235),
        ("VSB33-AR", 7),
        ("悬浮层板", 30),
        # Unit-price-only rows (部分没有数量的只看单价)
        ("B18", None),
        ("DB30", None),
        ("W3036", None),
    ]
    xz_rows = [
        _make_row(
            sku, qty, xz_depths,
            overrides={"box_h_override_mm": 165.0} if sku == "SB24" else None,
        )
        for sku, qty in xz_raw_items
    ]

    # 2. EG framed multi-finish catalog
    eg_cfg = _eg_framed_config()
    eg_depths = eg_cfg["tier1"]["default_depths"]
    eg_skus = [
        "B12", "B15", "B18", "B24", "B30", "B36", "B39", "B42",
        "B30MW", "BBC36-42", "BFP9", "TB18",
        "DB12", "DB24", "DBT24", "FB12", "SB33", "LS33",
        "OC3184U", "PW2455-1/2", "PC2484",
        "VDB15", "VSB2421", "V3021DL", "V4821D",
        "W1230", "W2430", "W3036", "WBC2730", "WER2430",
        "WF330", "BP2496", "CM2-1/2", "WS36",
    ]
    eg_rows = [_make_row(s, None, eg_depths) for s in eg_skus]

    # 3. Domestic factory RMB project template
    cn_cfg = _frameless_melamine_config("CN_RMB_RMB")
    cn_cfg["carcass"]["side_mat_id"] = "osb_mel_18"
    cn_cfg["carcass"]["top_bottom_mat_id"] = "osb_mel_18"
    cn_cfg["carcass"]["shelf_mat_id"] = "osb_mel_18"
    cn_cfg["finish_profiles"][0]["name"] = "18mm欧松板三胺平板门"
    cn_cfg["finish_profiles"][0]["door"]["mat_border"] = "osb_mel_18"
    cn_cfg["finish_profiles"][0]["door"]["mat_panel"] = "osb_mel_18"
    cn_cfg["header_spec"]["company_title"] = "SEAJOIN CABINETRY CO.,LTD (国内事业部)"
    cn_cfg["header_spec"]["carcass_desc"] = "18mm贴三胺欧松板/多层板"
    cn_cfg["header_spec"]["door_desc"] = "18mm贴三胺欧松板，同色PVC封边"
    cn_cfg["header_spec"]["footer_text"] = "公司名：Demo 定制家居有限公司\n结算币种：人民币 (RMB)，含标准包装"
    cn_depths = cn_cfg["tier1"]["default_depths"]
    cn_rows = [
        _make_row("B18", 20, cn_depths),
        _make_row("B24", 15, cn_depths),
        _make_row("3DB24", 10, cn_depths),
        _make_row("SB30", 12, cn_depths),
        _make_row("W2436", 18, cn_depths),
        _make_row("PC2484", 4, cn_depths),
        _make_row("B36", None, cn_depths),
        _make_row("W3030", None, cn_depths),
    ]

    # 4. LG Axon WS-01 White Cover framed PO
    lg_cfg = _lg_framed_config()
    lg_depths = lg_cfg["tier1"]["default_depths"]
    lg_raw_items: list[tuple[str, float | None]] = [
        ("B12", 24), ("B15", 33), ("B18", 33), ("B21", 26), ("B24", 58),
        ("B27", 25), ("B30", 50), ("B33", 33), ("B36", 54), ("B42", 14),
        ("DB12", 25), ("DB15", 28), ("DB24", 25), ("SB33", 25),
        ("W1230", 29), ("W2430", 30), ("PC2484", 9), ("BF336", 150),
        ("CM1-1/2", 30), ("CM4-1/2", 100), ("FS1224", 50), ("LS33 TRAY", 37),
    ]
    lg_rows = [_make_row(sku, qty, lg_depths) for sku, qty in lg_raw_items]

    mats = build_default_materials()
    return [
        {
            "id": "proj_std_framed",
            "name": "标准母版① — 常规有框柜报价模板（整数mm/+15榫）",
            "customer_code": "STD-FRAMED",
            "config": std_cfg,
            "materials": copy.deepcopy(mats),
            "rows": std_rows,
        },
        {
            "id": "proj_xz_frameless",
            "name": "标准母版② — 刨花板无框柜工程单 (2026.11)",
            "customer_code": "XZ-202611",
            "config": xz_cfg,
            "materials": copy.deepcopy(mats),
            "rows": xz_rows,
        },
        {
            "id": "proj_eg_framed",
            "name": "纯EG版 — 美式有框多花色快速报价模板",
            "customer_code": "EG-202609",
            "config": eg_cfg,
            "materials": copy.deepcopy(mats),
            "rows": eg_rows,
        },
        {
            "id": "proj_cn_rmb",
            "name": "国内工厂 — 欧松板无框工程单 (RMB)",
            "customer_code": "CN-DEMO",
            "config": cn_cfg,
            "materials": copy.deepcopy(mats),
            "rows": cn_rows,
        },
        {
            "id": "proj_lg_axon",
            "name": "LG×EG细算版 — PO#Axon 整单备料采购核价",
            "customer_code": "LG26-01Y",
            "config": lg_cfg,
            "materials": copy.deepcopy(mats),
            "rows": lg_rows,
        },
    ]


def _standard_framed_vn_config() -> dict[str, Any]:
    """Canonical Framed Master Template (常规有框柜标准母版: 整数mm + +15*2榫 + 7.8/12 MDF + 7.5柜体漆)."""
    depths = {"base": 24.0, "tall": 24.0, "wall": 12.0, "vanity": 21.0}
    rates = copy.deepcopy(DEFAULT_EXCHANGE_RATES)
    rates["usd_to_vnd"] = 25600.0
    std_profile = {
        "id": "std_framed_rubberwood",
        "name": "橡胶木 Shaker 覆盖漆",
        "spec_summary": "38×19 橡胶木前框(+15*2榫) · 70×19 Shaker边码 · 7.8/12 MDF芯板 · 三件套覆盖漆",
        "profit_rate": 0.15,
        "frame": {
            "mat_id": "rubberwood_std_vn",
            "stile_w_mm": 38.0, "stile_t_mm": 19.0,
            "rail_w_mm": 38.0, "rail_t_mm": 19.0,
            "mid_rail_w_mm": 38.0, "tall_mid_rail_w_mm": 38.0,
            "mid_stile_w_mm": 66.0, "mid_stile_l_mm": 157.0,
            "tenon_add_mm": 30.0,
            "finish_id": "paint_cover", "edge_id": "edge_none", "veneer_id": "veneer_none",
        },
        "door": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_std_vn", mat_panel="mdf_7_8",
            border_w_mm=70.0, rail_w_mm=70.0, border_t_mm=19.0, panel_t_mm=7.8,
            tenon_depth_mm=15.0, groove_depth_mm=14.0, expansion_gap_mm=2.0,
            finish_id="paint_cover", edge_id="edge_none",
        ),
        "drawer_t1": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_std_vn", mat_panel="mdf_12",
            border_w_mm=70.0, rail_w_mm=50.0, border_t_mm=19.0, panel_t_mm=12.0,
            tenon_depth_mm=15.0, groove_depth_mm=14.0, expansion_gap_mm=2.0,
            finish_id="paint_cover", edge_id="edge_none",
        ),
        "drawer_t2": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_std_vn", mat_panel="mdf_12",
            border_w_mm=70.0, rail_w_mm=70.0, border_t_mm=19.0, panel_t_mm=12.0,
            tenon_depth_mm=15.0, groove_depth_mm=14.0, expansion_gap_mm=2.0,
            finish_id="paint_cover", edge_id="edge_none",
        ),
        "drawer_t3": _make_zone_cfg(
            mode="five_piece", mat_border="rubberwood_std_vn", mat_panel="mdf_12",
            border_w_mm=70.0, rail_w_mm=70.0, border_t_mm=19.0, panel_t_mm=12.0,
            tenon_depth_mm=15.0, groove_depth_mm=14.0, expansion_gap_mm=2.0,
            finish_id="paint_cover", edge_id="edge_none",
        ),
    }
    return {
        "factory_mode": "VN_VND_USD",
        "quote_mode": "project_whole",
        "exchange_rates": rates,
        "tier1": {
            "structure": "framed",
            "round_inch_to_mm": True,
            "outer_margin_w_mm": 6.0,
            "outer_margin_h_mm": 6.0,
            "gap_h_mm": 2.0,
            "gap_v_mm": 2.0,
            "toe_kick_h_mm": 114.0,
            "default_depths": depths,
            "drawer_t1_h_mm": 160.0,
            "drawer_t2_h_mm": 0.0,
            "drawer_t3_h_mm": 0.0,
            "drawer_t4_h_mm": 0.0,
            "drawer_box_t1_h_mm": 100.0,
            "drawer_box_t2_h_mm": 200.0,
            "drawer_box_t3_h_mm": 200.0,
            "drawer_box_t4_h_mm": 100.0,
            "drawer_depth_base_mm": 533.0,
            "drawer_depth_vanity_mm": 457.0,
            "base_split_drawer_w_in": 33.0,
            "include_frame": True,
            "include_door": True,
            "include_carcass": True,
            "include_drawer": True,
            "include_hardware": True,
            "include_packaging": True,
        },
        "carcass": {
            "side_mat_id": "ply_birch_12",
            "side_t_mm": 12.0,
            "top_bottom_mat_id": "ply_birch_12",
            "top_bottom_t_mm": 12.0,
            "back_mat_id": "ply_birch_5",
            "back_t_mm": 5.0,
            "shelf_mat_id": "ply_birch_18",
            "shelf_t_mm": 18.0,
            "toekick_mat_id": "ply_birch_12",
            "toekick_t_mm": 12.0,
            "toekick_strip_h_mm": 140.0,
            "use_back_stretchers": True,
            "back_h_str_no_deduct": True,
            "deduct_back_t_on_tb_shelf": True,
            "tall_has_mid_partition": True,
            "back_v_str_base_only": True,
            "shelf_setback_mm": 25.0,
            "paint_sides": 2,
            "finish_id": "paint_carcass_75",
            "edge_id": "edge_none",
            "edge_band_mode": "front_only",
            "drawer_side_mat_id": "rw_fj_16_vn",
            "drawer_side_t_mm": 16.0,
            "drawer_front_t_mm": 16.0,
            "drawer_bottom_mat_id": "ply_birch_9_single",
            "drawer_bottom_t_mm": 9.0,
            "drawer_finish_id": "paint_carcass_75",
            "drawer_edge_id": "edge_none",
            "drawer_slide_clearance_mm": 16.0,
            "drawer_mid_stile_w_mm": 66.0,
        },
        "finish_profiles": [std_profile],
        "active_profile_id": "std_framed_rubberwood",
        "hardware": {
            "hinge_id": "hw_hinge_framed",
            "hinges_per_door_std": 2,
            "hinges_tall_threshold_in": 38.0,
            "hinges_per_door_tall": 3,
            "slide_21_id": "hw_slide_21",
            "slide_18_id": "hw_slide_18",
            "connector_id": "hw_conn_corner",
            "base_conn_qty": 11,
            "wall_conn_qty": 16,
            "wall_conn_fixed": True,
            "conn_w_threshold_in": 24.0,
            "conn_w_extra": 2,
            "conn_h_threshold_in": 36.0,
            "conn_h_extra": 0,
            "include_corner_blocks": True,
            "corner_block_id": "hw_corner_block",
            "shelf_pin_id": "hw_shelf_pin",
            "include_bumpers": False,
            "include_handles": False,
            "handle_id": "hw_handle",
            "fixed_hw_bag_cost": 19250.0,
        },
        "packaging": {
            "carton_style": "center_seal",
            "carton_mat_id": "pkg_carton_yellow",
            "epe_formula": "eg_volume",
            "include_corner_protectors": True,
            "corner_qty": 4,
            "include_bubble_wrap": False,
            "include_tape": False,
            "box_margin_mm": 20.0,
            "base_box_h_mm": 135.0,
            "wall_box_h_mm": 135.0,
            "drawer_box_h_mm": 155.0,
            "drawer_box_min_drawers": 2,
            "front_box_h_mm": 50.0,
            "outer_vol_pad_mm": [25.0, 20.0, 15.0],
        },
        "finance": {
            "carcass_labor_rate": 0.275,
            "frame_labor_rate": 0.275,
            "door_labor_rate": 0.35,
            "hw_labor_rate": 0.03,
            "carcass_pkg_labor_rate": 0.17,
            "pkg_labor_rate": 0.17,
            "base_profit_rate": 0.15,
            "wall_profit_rate": 0.18,
            "tall_profit_rate": 0.18,
            "accessory_profit_rate": 0.18,
            "accessory_yield": 0.85,
            "markup_scope": "wood_only",
            "profit_split_by_drawer": True,
            "unified_cat_profit": True,
            "pricing_basis": "eg_rough",
        },
        "nesting": copy.deepcopy(DEFAULT_NESTING_CFG),
        "header_spec": {
            "company_title": "SEAJOIN CABINETRY CO.,LTD",
            "structure_desc": "有框柜，橡胶木，38mm宽 (+15mm双边榫)",
            "door_desc": "SHAKER门抽，橡胶木边码，7.8/12mm MDF芯板",
            "carcass_desc": "12mm贴桦木皮夹板 (油漆六面)",
            "back_desc": "5+12mm贴桦木皮夹板",
            "drawer_box_desc": "16mm橡胶木指接板 (9mm单贴桦木皮夹板抽底)",
            "hardware_desc": "DTC 1-1/4阻尼铰链 + 21/18寸托底滑轨 + 90°角码 + 每柜五金包",
            "handle_desc": "不含拉手",
            "footer_text": "公司名：SEAJOIN COMPANY LIMITED\n币种：USD (1 USD = 25,600 VND)",
        },
    }


def build_new_project_template(preset_key: str, name: str, customer_code: str) -> dict[str, Any]:
    """Build a fresh project payload from a preset identifier."""
    mats = build_default_materials()
    if preset_key == "framed_standard_vn":
        cfg = _standard_framed_vn_config()
        rows = [_make_row(s, 1, cfg["tier1"]["default_depths"]) for s in [
            "BFH12", "BFH24", "B12", "B24", "B33", "2DB12", "3DB12",
            "P188424", "P189624", "P248424", "P249624", "SB30",
            "W3012", "W3015", "W3018", "W3024", "W1230", "W2430", "W1236", "W2436", "W1242", "W2442",
        ]]
    elif preset_key == "framed_catalog_eg":
        cfg = _eg_framed_config()
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in ["B12", "B24", "DB24", "W2430", "PC2484"]]
    elif preset_key == "framed_white_shaker_vn":
        cfg = _white_shaker_vn_config()
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in ["B12", "B24", "DB18", "VDB12", "W3030", "DWR3"]]
    elif preset_key == "framed_ss_unfinished_vn":
        cfg = _ss_unfinished_vn_config()
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in ["B12", "B24", "DB18", "W3030", "ER36", "VSB36"]]
    elif preset_key == "frameless_pb_lockdowel_vn":
        cfg, ov_map = _gongzong_pb_lockdowel_config()
        rmb_to_vnd = float(cfg["exchange_rates"]["rmb_to_vnd"])
        for mid, (p_vnd, y_rate) in ov_map.items():
            if mid in mats:
                mats[mid]["price_vnd"] = round(p_vnd, 4)
                mats[mid]["price_rmb"] = round(p_vnd / rmb_to_vnd, 5)
                if mats[mid].get("unit") == "m2" and mats[mid].get("category") == "board":
                    mats[mid]["sheet_price_vnd"] = round(p_vnd * 1.22 * 2.44, 2)
                if y_rate is not None:
                    mats[mid]["yield_rate"] = y_rate
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in ["B12", "B24", "3DB24", "4DB18", "W3030", "W3012UP"]]
    elif preset_key == "framed_lg_batch":
        cfg = _lg_framed_config()
        rows = [_make_row(s, q, cfg["tier1"]["default_depths"]) for s, q in [("B12", 24), ("B24", 58), ("DB12", 25), ("W2430", 30), ("PC2484", 9)]]
    elif preset_key == "assembled_engineering_cn":
        cfg = _demo_assembled_config()
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in [
            "BFH14.5", "B33-2-REM", "SB36-ADA-REM", "W2742", "W3624-30.5",
            "BF3", "WF342", "TK8", "DWP", "QB73*14.25",
        ]]
    elif preset_key == "domestic_rmb":
        cfg = _frameless_melamine_config("CN_RMB_RMB")
        cfg["header_spec"]["footer_text"] = "公司名：Demo 定制家居有限公司\n结算币种：人民币 (RMB)"
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in ["B18", "B24", "3DB24", "W2436"]]
    else:
        cfg = _frameless_melamine_config("VN_VND_USD")
        rows = [_make_row(s, None, cfg["tier1"]["default_depths"]) for s in ["W2418", "3DB24", "SB24", "TP369024"]]
    return {
        "name": name or "新建报价单",
        "customer_code": customer_code or "CUST-01",
        "config": cfg,
        "materials": mats,
        "rows": rows,
    }
