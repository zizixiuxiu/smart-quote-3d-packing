"""US Cabinetry SKU parser: infers dimensions (in), archetype, and zone counts from SKU codes."""

from __future__ import annotations

import re
from typing import Any

DEFAULT_DEPTHS: dict[str, float] = {
    "base": 24.0,
    "tall": 24.0,
    "wall": 12.0,
    "vanity": 21.0,
}

_KNOWN_MOLDINGS: dict[str, tuple[float, float, float, int, str]] = {
    "SM": (96.0, 0.75, 0.2, 25, "线条"),
    "SM8": (96.0, 0.75, 0.2, 25, "线条"),
    "LMBR": (96.0, 0.75, 0.2, 25, "线条"),
    "BAM8": (96.0, 0.75, 0.25, 20, "线条"),
    "BCM8": (96.0, 3.25, 2.625, 10, "线条"),
    "BEM8": (96.0, 1.125, 0.75, 10, "线条"),
    "CM8": (96.0, 2.25, 2.0, 20, "线条"),
    "COM8": (96.0, 4.25, 2.75, 10, "线条"),
    "FBM8": (96.0, 4.5, 0.75, 10, "线条"),
    "LRM8": (96.0, 2.25, 1.625, 10, "线条"),
    "OCM8": (96.0, 0.75, 0.75, 25, "线条"),
    "RCM8": (96.0, 3.25, 2.75, 10, "线条"),
    "SCM8": (96.0, 3.125, 2.0, 20, "线条"),
    "SCRIBE": (96.0, 0.625, 0.25, 20, "线条"),
    "SHOE": (96.0, 0.6875, 0.6875, 20, "线条"),
    "QR8": (96.0, 0.7, 0.7, 25, "线条"),
    "LM8": (96.0, 1.57, 1.38, 10, "线条"),
    "CM1-1/2": (96.0, 1.5, 0.75, 10, "线条"),
    "CM2-1/2": (96.0, 2.5, 0.75, 10, "线条"),
    "CM3-1/2": (96.0, 3.5, 0.75, 10, "线条"),
    "CM4-1/2": (96.0, 4.5, 0.75, 10, "线条"),
    "CMS1-1/2": (96.0, 1.5, 0.75, 10, "线条"),
    "CMS2-1/2": (96.0, 2.5, 0.75, 10, "线条"),
    "CMS3-1/2": (96.0, 3.5, 0.75, 10, "线条"),
    "CMS4-1/2": (96.0, 4.5, 0.75, 10, "线条"),
    "SC": (96.0, 0.75, 0.2, 25, "碳化杨包覆线条"),
}

_KNOWN_WOOD_DECOR: dict[str, tuple[float, float, float, int, str]] = {
    "CORSM": (3.0, 10.5, 7.5, 5, "实木雕花支撑脚"),
    "CORT": (3.5, 10.5, 7.0, 5, "实木雕花支撑脚"),
    "TBUNFOOT": (3.0, 4.5, 3.0, 10, "实木地脚墩"),
    "TBUNFOOT2": (4.5, 3.5, 2.0, 10, "实木地脚墩"),
    "TPOSTP3": (3.0, 35.5, 3.0, 5, "实木装饰立柱"),
    "TPOSTP5": (5.0, 35.5, 5.0, 5, "实木装饰立柱"),
    "VFURN37": (37.0, 4.5, 0.75, 1, "实木眉板"),
    "VFURN43": (43.0, 4.5, 0.75, 1, "实木眉板"),
}


def parse_fraction(expr: str) -> float | None:
    """Parse an integer, decimal, mixed fraction ('25-1/4', '49 1/2'), or simple fraction ('3/4')."""
    s = str(expr).strip()
    if not s:
        return None
    # Mixed fraction: 25-1/4 or 25 1/4
    m = re.fullmatch(r"(\d+)[-\s]+(\d+)/(\d+)", s)
    if m:
        whole, num, den = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return round(whole + (num / den if den else 0.0), 4)
    # Simple fraction: 3/4
    m = re.fullmatch(r"(\d+)/(\d+)", s)
    if m:
        num, den = int(m.group(1)), int(m.group(2))
        return round(num / den if den else 0.0, 4)
    try:
        return float(s)
    except ValueError:
        return None


def _wall_shelves(h_in: float) -> int:
    if h_in <= 21.0:
        return 0
    if h_in <= 27.0:
        return 1
    if h_in <= 36.0:
        return 2
    return 3


def _tall_shelves(h_in: float) -> int:
    if h_in >= 93.0:
        return 5
    if h_in >= 88.0:
        return 5 if h_in >= 90.0 else 4
    return 4


def _base_result(
    sku: str,
    category: str,
    archetype: str,
    w_in: float | None,
    h_in: float | None,
    d_in: float | None,
    *,
    doors: int = 0,
    upper_doors: int = 0,
    drawers_t1: int = 0,
    drawers_t2: int = 0,
    drawers_t3: int = 0,
    drawers_t4: int = 0,
    false_drawers: int = 0,
    shelves: int = 0,
    ada_removable: bool = False,
    pack_share: int = 1,
    special_hw: list[dict[str, Any]] | None = None,
    remark: str = "",
    parsed_ok: bool | None = None,
) -> dict[str, Any]:
    ok = (w_in is not None and h_in is not None and d_in is not None) if parsed_ok is None else parsed_ok
    return {
        "sku": sku,
        "category": category,
        "archetype": archetype,
        "w_in": w_in,
        "h_in": h_in,
        "d_in": d_in,
        "doors": doors,
        "upper_doors": upper_doors,
        "drawers_t1": drawers_t1,
        "drawers_t2": drawers_t2,
        "drawers_t3": drawers_t3,
        "drawers_t4": drawers_t4,
        "false_drawers": false_drawers,
        "shelves": shelves,
        "ada_removable": ada_removable,
        "pack_share": pack_share,
        "special_hw": special_hw or [],
        "remark": remark,
        "parsed_ok": ok,
        "overrides": {},
    }


def parse_sku(sku_raw: str, default_depths: dict[str, float] | None = None) -> dict[str, Any]:
    """Parse a cabinetry SKU code into dimensions (in), archetype, zones, and remarks."""
    depths = {**DEFAULT_DEPTHS, **(default_depths or {})}
    sku = str(sku_raw or "").strip()
    if not sku:
        return _base_result("", "accessory", "unknown", None, None, None, parsed_ok=False)

    # Direct Chinese / descriptive SKUs (e.g., 悬浮层板, 样品门, CABINET ACCESSORY SKIN)
    if "悬浮层板" in sku:
        return _base_result(
            sku, "accessory", "floating_shelf", 26.0, 80.0, 1.375,
            remark="悬浮层板，不含五金", parsed_ok=True,
        )
    if sku == "样品门":
        return _base_result(
            sku, "accessory", "sample_door", 11.0, 15.0, 0.75,
            doors=1, remark="样品门 (279×381×19mm)", parsed_ok=True,
        )

    raw_up = sku.upper().strip()

    if "样品门" in raw_up or raw_up in ("SAMPLE", "SAMPLE DOOR-15"):
        m_sd = re.search(r"(\d+(?:\.\d+)?)\"?\*(\d+(?:\.\d+)?)\"?", raw_up)
        if m_sd:
            w, h = float(m_sd.group(1)), float(m_sd.group(2))
        else:
            w, h = 15.0, 15.0
        return _base_result(sku, "accessory", "sample_door", w, h, 0.75, doors=1, pack_share=5, remark="样品门")

    m_acc_skin = re.search(r"CABINET\s+ACCESSORY\s+(?:WALL|BASE)\s+SKIN\s*\(\s*(\d+(?:\.\d+)?)\"?H\*(\d+(?:\.\d+)?)\"?W\*(\d+(?:\.\d+)?)\"?D\s*\)", raw_up)
    if m_acc_skin:
        h, w, d = float(m_acc_skin.group(1)), float(m_acc_skin.group(2)), float(m_acc_skin.group(3))
        return _base_result(sku, "accessory", "panel_skin", w, h, d, remark="5mm拉槽侧饰板")

    # Known fixed moldings & solid wood decorative items
    if raw_up in _KNOWN_MOLDINGS:
        w, h, d, share, rem = _KNOWN_MOLDINGS[raw_up]
        return _base_result(sku, "accessory", "molding", w, h, d, pack_share=share, remark=rem)
    if raw_up in _KNOWN_WOOD_DECOR:
        w, h, d, share, rem = _KNOWN_WOOD_DECOR[raw_up]
        return _base_result(sku, "accessory", "wood_decor", w, h, d, pack_share=share, remark=rem)

    # Handle ADA, removable-front, butt-double-door (B), single-door (-1), and double-door (-2) suffixes
    ada_height = False
    ada_removable = False
    need_drawing_af = False
    force_drawers_t1: int | None = None
    butt_double_door = False
    force_single_door = False
    force_double_door = False
    core = raw_up
    if core.endswith("-ADA-REM"):
        ada_height = True
        ada_removable = True
        core = core[:-8]
    elif core.endswith("-2-REM"):
        ada_removable = True
        force_drawers_t1 = 2
        core = core[:-6]
    elif core.endswith("-REM"):
        ada_removable = True
        core = core[:-4]
    elif core.endswith("-ADA"):
        ada_height = True
        core = core[:-4]
    elif core.endswith("-AR"):
        ada_height = True
        ada_removable = True
        core = core[:-3]
    elif core.endswith("-AF"):
        ada_height = True
        ada_removable = True
        need_drawing_af = True
        core = core[:-3]
    elif core.endswith("-A"):
        ada_height = True
        core = core[:-2]
    else:
        m_h = re.fullmatch(r"((?:VA|SB|B)\d+(?:\.\d+)?)-H", core)
        if m_h:
            ada_height = True
            core = m_h.group(1)

    if core.endswith("-F") and len(core) >= 5:
        core = core[:-2]
    if core.startswith("V") and core.endswith("VH") and len(core) >= 6:
        core = core[:-2]

    m_1 = re.fullmatch(r"((?:W\d{4})|(?:B\d+(?:\.\d+)?))-1", core)
    if m_1:
        force_single_door = True
        core = m_1.group(1)

    if core.endswith("-2") and not re.match(r"^(?:V?DB)\d+", core):
        force_double_door = True
        core = core[:-2]

    m_b = re.fullmatch(r"((?:B\d+(?:\.\d+)?)|(?:W\d{4}))B", core)
    if m_b:
        butt_double_door = True
        core = m_b.group(1)

    # Trailing L / R hinge hand indicator (e.g., W1536L, W1836L, V3021DL, B18R)
    hinge_hand = ""
    if len(core) >= 4 and core[-1] in ("L", "R") and core[-2].isdigit():
        hinge_hand = core[-1]
        core = core[:-1]
    elif len(core) >= 5 and core.endswith(("DL", "DR")):
        hinge_hand = core[-1]
        # keep DL/DR for vanity V3021DL matching below

    base_h = 32.5 if ada_height else 34.5
    base_d = float(depths["base"])
    wall_d = float(depths["wall"])
    vanity_d = float(depths["vanity"])
    tall_d = float(depths["tall"])

    def ada_suffix(text: str) -> str:
        if need_drawing_af:
            return f"{text}残疾人柜[AF需确认图纸]"
        return f"{text}残疾人柜，底部可抽拉" if ada_removable else text

    # 1. Sample doors & special decorative panels
    if core == "SD":
        return _base_result(sku, "accessory", "sample_door", 11.0, 14.0, 0.75, doors=1, remark="样品门")
    if core == "FS1224":
        return _base_result(sku, "accessory", "sample_door_frame", 12.0, 24.0, 1.5, doors=1, remark="样品门+前框组合，含2个铰链")
    if core == "SAMPLEB15":
        return _base_result(sku, "accessory", "sample_door_frame", 15.0, 34.5, 0.75, doors=1, false_drawers=1, remark="样品三件套")
    if core == "CSF42":
        return _base_result(sku, "accessory", "sample_door_frame", 27.0, 34.5, 0.75, doors=1, false_drawers=1, remark="前框+单门单假抽")
    if core == "OP3353":
        return _base_result(sku, "accessory", "filler", 33.0, 53.0, 0.75, remark="开放前框")
    m = re.fullmatch(r"DWP(\d{2})(\d{2})", core)
    if m:
        return _base_result(
            sku, "accessory", "sample_door", float(m.group(1)), float(m.group(2)), 0.75,
            doors=1, remark="样品门/装饰门板",
        )
    if core == "MBEP24":
        return _base_result(sku, "accessory", "sample_door", 23.7, 28.8, 0.75, doors=1, remark="样品装饰门")
    m = re.fullmatch(r"MWEP(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        return _base_result(sku, "accessory", "sample_door", round(w - 0.3, 2), round(h - 1.2, 2), 0.75, doors=1, remark="样品装饰门")
    m = re.fullmatch(r"LS(\d{2})\s*TRAY", core)
    if m:
        sz = float(m.group(1))
        tray_d = 26.0 if sz <= 33 else 27.4
        return _base_result(
            sku, "accessory", "lazy_susan_tray", tray_d, tray_d, 1.5,
            special_hw=[{"code": "lazy_susan_wood", "qty": 2}],
            remark="转角柜双层木转盘组",
        )

    # 2. Floating shelves & wine/glass racks & roll-out trays
    m = re.fullmatch(r"WS(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        doors = 2 if (force_double_door or w >= 24) else 1
        return _base_result(
            sku, "wall", "wall_glass", w, h, wall_d,
            doors=doors, shelves=0, remark=f"{'单' if doors == 1 else '双'}玻璃门",
        )
    m = re.fullmatch(r"WS(\d{2})", core)
    if m:
        w = float(m.group(1))
        b_qty = 2 if w >= 48 else 1
        return _base_result(
            sku, "accessory", "floating_shelf", w, 2.0, 12.0,
            special_hw=[{"code": "floating_bracket", "qty": b_qty}],
            remark=f"2寸厚悬浮隔板，含{b_qty}个金属支架",
        )
    m = re.fullmatch(r"(\d{2})(\d{2})WR", core)
    if m:
        return _base_result(sku, "accessory", "wine_rack", float(m.group(1)), float(m.group(2)), 12.0, remark="网格架")
    m = re.fullmatch(r"SWR(\d{2})(\d{2})", core)
    if m:
        return _base_result(sku, "accessory", "stem_glass_rack", float(m.group(1)), 1.5, float(m.group(2)), remark="酒杯架")
    m = re.fullmatch(r"(\d{2})GR", core)
    if m:
        return _base_result(sku, "accessory", "stem_glass_rack", float(m.group(1)), 1.5, 12.0, remark="酒杯架")
    m = re.fullmatch(r"T(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "rollout_tray", float(m.group(1)), 4.0, 21.0,
            drawers_t1=1, remark="ROT滑轨，含一副滑轨",
        )

    # 3. Toe kicks, skin panels, structural end panels, fillers, engineering island/apron/pillar panels
    if core in ("TK8", "TK96", "TKS8"):
        d_tk = 0.25 if core == "TKS8" else 0.2
        return _base_result(sku, "accessory", "toekick", 96.0, 4.5, d_tk, pack_share=20, remark="5mm踢脚板封板")
    if core == "DWP":
        return _base_result(sku, "accessory", "dwp_panel", 24.0, base_h, 0.75, pack_share=5, remark="洗碗机侧封板")
    if core == "KINSERT58":
        return _base_result(sku, "accessory", "kinsert_apron", 58.0, 4.0, 21.0, pack_share=1, remark="18mm柜体板组合，不含铁支架")
    m = re.fullmatch(r"QB\s*(\d+(?:\.\d+)?)\s*\*\s*(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(
            sku, "accessory", "qb_island_panel", float(m.group(1)), 35.2, float(m.group(2)),
            pack_share=1, remark="中岛背板(含两侧回板)",
        )
    m = re.fullmatch(r"REP(\d+(?:\.\d+)?)(\d{2})", core)
    if m:
        return _base_result(
            sku, "accessory", "return_end_panel", float(m.group(1)), float(m.group(2)), 24.75,
            pack_share=1, remark="18mm同门抽塞板+18mm同柜体封板",
        )
    m = re.fullmatch(r"REP(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(
            sku, "accessory", "rep_panel", float(m.group(1)), float(m.group(2)), 0.75,
            pack_share=1, remark="冰箱侧封板",
        )
    m = re.fullmatch(r"(?:TEP|BCE)(\d{2})(\d{2})", core)
    if m:
        d_ret = float(m.group(1))
        h_ret = float(m.group(2))
        # TEP3096 in SS is 24" deep (1.5" face stile x 96" H x 24" D); BCE1596 is 15" deep
        eff_d = 24.0 if (core.startswith("TEP") and d_ret >= 24.0) else d_ret
        return _base_result(
            sku, "accessory", "return_end_panel", 1.5, h_ret, eff_d,
            pack_share=1, remark="侧板一面清漆一面白身，柱子白身",
        )
    m = re.fullmatch(r"RPNL(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)X1/2", core)
    if m:
        return _base_result(
            sku, "accessory", "return_end_panel", 1.5, float(m.group(1)), float(m.group(2)),
            pack_share=1, remark="前框材质塞板+柜体板山板",
        )
    m = re.fullmatch(r"DWPNL(\d{2})", core)
    if m:
        return _base_result(
            sku, "accessory", "return_end_panel", 1.5, base_h, float(m.group(1)),
            pack_share=1, remark="前框材质塞板+柜体板山板",
        )
    m = re.fullmatch(r"BPC(\d+(?:\.\d+)?)(\d{2})", core)
    if m:
        return _base_result(
            sku, "accessory", "bpc_pillar", float(m.group(1)), base_h, float(m.group(2)),
            pack_share=1, remark="地柜装饰塞板盒",
        )
    if core == "BEP3/4":
        return _base_result(sku, "accessory", "panel_struct", base_d, base_h, 0.75, remark="门抽材质封板")
    if core == "DWR":
        return _base_result(sku, "accessory", "panel_struct", base_d, base_h, 0.5, remark="12mm柜体板材质山板")
    if core == "DWR1-1/2":
        return _base_result(sku, "accessory", "filler", 1.5, base_h, 0.75, pack_share=10, remark="前框材质塞板")
    if core == "DWR3":
        return _base_result(sku, "accessory", "filler", 3.0, base_h, 0.75, pack_share=10, remark="前框材质塞板")
    if core == "RRP96":
        return _base_result(sku, "accessory", "panel_struct", 24.0, 96.0, 0.5, remark="12mm柜体板材质山板")
    if core in ("RRP96 1-1/2", "RRP96-1-1/2"):
        return _base_result(sku, "accessory", "filler", 1.5, 96.0, 0.75, pack_share=10, remark="前框材质塞板")
    if core == "RRP96-3":
        return _base_result(sku, "accessory", "filler", 3.0, 96.0, 0.75, pack_share=10, remark="前框材质塞板")
    if core == "S2496-3/4":
        return _base_result(sku, "accessory", "panel_struct", 24.0, 96.0, 0.75, remark="18mm层板材质封板")
    m = re.fullmatch(r"SHELF(\d{2})(\d{2})", core)
    if m:
        return _base_result(
            sku, "accessory", "panel_shelf", float(m.group(2)), float(m.group(1)), 0.7,
            remark="层板双面清漆",
        )
    if core == "BPLG4896":
        return _base_result(sku, "accessory", "panel_skin", 48.0, 96.0, 0.25, remark="封板一面清漆一面白身")
    if core == "PSP4896":
        return _base_result(sku, "accessory", "panel_struct", 96.0, 48.0, 0.5, remark="12mm封板一面清漆一面白身")
    if core == "BBP4842":
        return _base_result(sku, "accessory", "panel_skin", 48.0, 42.0, 0.25, remark="拉槽板,双面清漆")
    if core == "PNL":
        return _base_result(sku, "accessory", "panel_skin", 96.0, 34.5, 0.2, remark="5mm夹板封板")
    m = re.fullmatch(r"PNL(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)X1/4", core)
    if m:
        return _base_result(
            sku, "accessory", "panel_skin", float(m.group(2)), float(m.group(1)), 0.2,
            remark="5mm封板",
        )
    m = re.fullmatch(r"BSK(\d+(?:\.\d+)?)\s*X\s*(\d+(?:\.\d+)?)X1/4", core)
    if m:
        return _base_result(
            sku, "accessory", "panel_skin", float(m.group(1)), float(m.group(2)), 0.2,
            remark="5mm封板",
        )
    m = re.fullmatch(r"BP(\d{2})(\d{2})\.(\d+)", core)
    if m:
        return _base_result(
            sku, "accessory", "panel_thick", float(m.group(1)), float(m.group(2)),
            float("0." + m.group(3)), remark="18mm同柜体封板",
        )
    m = re.fullmatch(r"([BW]EP|BP)(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(2)), float(m.group(3))
        if m.group(1) == "BP" and w == 96 and h == 36:
            w, h = 36.0, 96.0
        return _base_result(sku, "accessory", "panel_skin", w, h, 0.2, remark="5mm单面饰面板封板")
    m = re.fullmatch(r"BEP(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(sku, "accessory", "filler", float(m.group(1)), base_h, 0.75, pack_share=5, remark="18mm同门抽塞板")
    m = re.fullmatch(r"OLF(\d)(\d{2})", core)
    if m:
        w = float(m.group(1)) - 0.5
        h = float(m.group(2)) - 1.25
        return _base_result(sku, "accessory", "filler", w, h, 0.75, pack_share=10, remark="前框材质叠门塞板")
    m = re.fullmatch(r"WF(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(sku, "accessory", "filler", float(m.group(1)), float(m.group(2)), 0.75, pack_share=10, remark="前框材质塞板")
    m = re.fullmatch(r"([BWT]?F)(\d)(\d{2})", core)
    if m:
        pref, w, h = m.group(1), float(m.group(2)), float(m.group(3))
        share = 5 if pref in ("BF", "TF") else (20 if (pref == "F" and w <= 3) else 10)
        return _base_result(sku, "accessory", "filler", w, h, 0.75, pack_share=share, remark="门抽/前框材质塞板")
    m = re.fullmatch(r"BF(\d+(?:\.\d+)?)", core)
    if m and float(m.group(1)) <= 12.0:
        return _base_result(
            sku, "accessory", "filler_base_3pc", float(m.group(1)), base_h, 0.75,
            pack_share=5, remark="地柜门抽材质塞板",
        )
    # Dimension-coded panel: D25-1/4*35, D22*32-1/2, D25 1/4 x 35, D1336
    m = re.fullmatch(r"D([0-9\-\s/]+)\s*[X*×]\s*([0-9\-\s/]+)", core)
    if m:
        w = parse_fraction(m.group(1))
        h = parse_fraction(m.group(2))
        if w is not None and h is not None:
            is_space_x = " X " in core or (" " in m.group(1).strip() and "*" not in core)
            arch_d = "panel_thick" if is_space_x else "panel_door_mat"
            rem_d = "18mm同柜体封板" if is_space_x else "门抽材质封板"
            return _base_result(sku, "accessory", arch_d, w, h, 0.75, remark=rem_d)
    m = re.fullmatch(r"D(\d{2})(\d{2})", core)
    if m:
        return _base_result(sku, "accessory", "panel_door_mat", float(m.group(1)), float(m.group(2)), 0.75, remark="门抽材质封板")

    # 4. Oven / knee / desk drawer units (OVD31, OCD337, KD24, DKD)
    if core == "OCD337":
        return _base_result(sku, "base", "oven_drawer", 33.0, 7.0, 21.0, drawers_t2=1, remark="烤箱下抽")
    m = re.fullmatch(r"KD(\d{2})", core)
    if m:
        return _base_result(sku, "base", "desk_drawer", float(m.group(1)), 4.75, 21.0, drawers_t1=1, remark="单抽")
    m = re.fullmatch(r"OVD(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "oven_drawer", float(m.group(1)), 6.0, 21.0,
            drawers_t2=1, remark="下单抽，含一副滑轨，一个下抽",
        )
    m = re.fullmatch(r"DKD(\d{2})(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "desk_drawer", float(m.group(1)), 8.0, float(m.group(2)),
            drawers_t1=1, remark="单抽",
        )

    # 5. Tall / Pantry / Oven / Linen cabinets (P, PC, TP, OC, PW, DWR15xx)
    m = re.fullmatch(r"DWR15(\d{2})", core)
    if m:
        h = float(m.group(1))
        return _base_result(
            sku, "tall", "vanity_linen", 15.0, h, 15.0,
            doors=1, drawers_t1=1, drawers_t2=2, shelves=1, remark="三抽单门",
        )
    m = re.fullmatch(r"(?:PC|TP|TU|P)(\d{2})(\d{2})(\d{2})?", core)
    if m:
        w = float(m.group(1))
        h = float(m.group(2))
        d = float(m.group(3)) if m.group(3) else tall_d
        if m.group(3) and float(m.group(3)) == 24 and tall_d != 24.0:
            d = tall_d
        leaf = 1 if w <= 21 else 2
        if core.startswith("PC") and h <= 48:
            sh = _wall_shelves(h)
            sh_txt = {0: "", 1: "单层板", 2: "双层板", 3: "三层板"}.get(sh, f"{sh}层板")
            return _base_result(
                sku, "wall", "wall_standard", w, h, d,
                doors=leaf, upper_doors=0, shelves=sh,
                remark=f"{'单' if leaf == 1 else '双'}门{sh_txt}",
            )
        if core.startswith("PC") and 48 < h <= 60:
            return _base_result(
                sku, "tall", "tall_pantry_lower", w, h, d,
                doors=leaf, upper_doors=0, shelves=2,
                remark=f"{'单' if leaf == 1 else '双'}全高门双层板",
            )
        sh = _tall_shelves(h)
        door_desc = "单门" if leaf == 1 else "双门"
        sh_desc = "四层板" if sh == 4 else "五层板"
        return _base_result(
            sku, "tall", "tall_pantry", w, h, d,
            doors=leaf, upper_doors=leaf, shelves=sh,
            remark=f"上下{door_desc}{sh_desc}",
        )
    m = re.fullmatch(r"OCU?(\d{2})(\d{2})(\d{2})?U?", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        d = float(m.group(3)) if m.group(3) else tall_d
        if h <= 30:
            sh = _wall_shelves(h)
            sh_txt = {0: "", 1: "单层板", 2: "双层板", 3: "三层板"}.get(sh, f"{sh}层板")
            return _base_result(
                sku, "wall", "wall_standard", w, h, d,
                doors=2, shelves=sh, remark=f"双门{sh_txt}",
            )
        if 60 <= h <= 78:
            return _base_result(
                sku, "tall", "tall_oven_lower", w, h, d,
                doors=0, upper_doors=0, drawers_t2=2, shelves=1, remark="下双抽",
            )
        return _base_result(
            sku, "tall", "tall_oven", w, h, d,
            upper_doors=2, drawers_t2=1, shelves=1,
            remark="上双门下单抽",
        )
    m = re.fullmatch(r"PW(\d{2})(\d{2})(?:-(\d+/\d+))?", core)
    if m:
        w = float(m.group(1))
        h = float(m.group(2)) + (parse_fraction(m.group(3)) or 0.0)
        leaf = 1 if w <= 21 else 2
        return _base_result(
            sku, "wall", "pantry_wall", w, h, tall_d,
            doors=leaf, shelves=3, remark=f"{'单' if leaf == 1 else '双'}门三层板",
        )

    # 6. Vanity cabinets (V4DB / VDB / V3DB / VSB / VSBD / VSD / VCD / EVSB / DVSB / VB / V..DL/DR / V)
    m = re.fullmatch(r"V4DB(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(
            sku, "vanity", "vanity_4dr", float(m.group(1)), base_h, vanity_d,
            drawers_t1=1, drawers_t2=3, ada_removable=ada_removable,
            remark=ada_suffix("四抽"),
        )
    m = re.fullmatch(r"V(?:3)?DB(\d{2})(?:21)?(?:-(\d))?", core)
    if m:
        w = float(m.group(1))
        dr_cnt = m.group(2)
        if dr_cnt == "2":
            return _base_result(
                sku, "vanity", "vanity_2dr", w, base_h, vanity_d,
                drawers_t2=2, ada_removable=ada_removable,
                remark=ada_suffix("双抽"),
            )
        return _base_result(
            sku, "vanity", "vanity_3dr", w, base_h, vanity_d,
            drawers_t1=1, drawers_t2=2, ada_removable=ada_removable,
            remark=ada_suffix("三抽"),
        )
    m = re.fullmatch(r"VSBOS(\d{2})", core)
    if m:
        return _base_result(
            sku, "vanity", "vanity_sink", float(m.group(1)), base_h, vanity_d,
            doors=2, false_drawers=1, shelves=1, remark="开放层板洗漱水槽柜",
        )
    m = re.fullmatch(r"VSBD([LR])(\d{2})", core)
    if m:
        w = float(m.group(2))
        doors = 1 if w <= 30 else 2
        return _base_result(
            sku, "vanity", "vanity_combo", w, base_h, vanity_d,
            doors=doors, drawers_t2=2, false_drawers=1,
            remark=f"单假抽双真抽{'单' if doors == 1 else '双'}门",
        )
    m = re.fullmatch(r"VSD(\d{2})21([LR])?", core)
    if m:
        w = float(m.group(1))
        if w >= 48:
            return _base_result(
                sku, "vanity", "vanity_2d6dr1fd", w, base_h, vanity_d,
                doors=2, drawers_t1=2, drawers_t2=4, false_drawers=1,
                remark="双门六抽单假抽",
            )
        doors = 1 if w <= 30 else 2
        return _base_result(
            sku, "vanity", "vanity_combo", w, base_h, vanity_d,
            doors=doors, drawers_t2=2, false_drawers=1,
            remark=f"{'单' if doors == 1 else '双'}门下双抽单假抽",
        )
    m = re.fullmatch(r"(?:VCD(\d{2})21|EVSB(\d{2}))", core)
    if m:
        w = float(m.group(1) or m.group(2))
        return _base_result(
            sku, "vanity", "vanity_4d3dr2fd", w, base_h, vanity_d,
            doors=4, drawers_t1=1, drawers_t2=2, false_drawers=2,
            remark="四门三抽双假抽",
        )
    m = re.fullmatch(r"DVSB(\d{2})", core)
    if m:
        return _base_result(
            sku, "vanity", "vanity_4d6dr1fd", float(m.group(1)), base_h, vanity_d,
            doors=4, drawers_t1=2, drawers_t2=4, false_drawers=1,
            remark="四门六抽单假抽",
        )
    m = re.fullmatch(r"VSB(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        return _base_result(
            sku, "vanity", "vanity_sink", w, h, vanity_d,
            doors=0, false_drawers=1, ada_removable=ada_removable,
            remark=ada_suffix("洗漱假抽面板柜"),
        )
    m = re.fullmatch(r"VSB(\d{2})21", core) or re.fullmatch(r"VSB(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        doors = 1 if w <= 21 else 2
        return _base_result(
            sku, "vanity", "vanity_sink", w, base_h, vanity_d,
            doors=doors, false_drawers=1, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}门单假抽"),
        )
    m = re.fullmatch(r"VB(\d{2})", core)
    if m:
        w = float(m.group(1))
        doors = 1 if w <= 21 else 2
        return _base_result(
            sku, "vanity", "base_standard", w, base_h, vanity_d,
            doors=doors, drawers_t1=1, shelves=1,
            remark=f"{'单' if doors == 1 else '双'}门单抽单层板",
        )
    m = re.fullmatch(r"VA(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?", core)
    if m:
        w = float(m.group(1))
        d = float(m.group(2)) if m.group(2) else base_d
        doors = 2 if (butt_double_door or w >= 24) else 1
        return _base_result(
            sku, "base", "base_sink", w, base_h, d,
            doors=doors, false_drawers=1, shelves=0, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}门单假抽"),
        )
    m = re.fullmatch(r"V(\d{2})21D([LR])?", core)
    if m:
        w = float(m.group(1))
        if w >= 48:
            return _base_result(
                sku, "vanity", "vanity_2d4dr1fd", w, base_h, vanity_d,
                doors=2, drawers_t2=4, false_drawers=1,
                remark="双门下四抽单假抽",
            )
        doors = 1 if w <= 30 else 2
        return _base_result(
            sku, "vanity", "vanity_combo", w, base_h, vanity_d,
            doors=doors, drawers_t2=2, false_drawers=1,
            remark=f"{'单' if doors == 1 else '双'}门下双抽单假抽",
        )
    m = re.fullmatch(r"V(\d{2})(21)?", core)
    if m:
        w = float(m.group(1))
        has_21 = bool(m.group(2))
        doors = 2 if (force_double_door or w >= 24) else 1
        fd = 2 if (w >= 27 and not has_21) else 1
        return _base_result(
            sku, "vanity", "vanity_sink", w, base_h, vanity_d,
            doors=doors, false_drawers=fd, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}门{'双' if fd == 2 else '单'}假抽"),
        )

    # 7. Base specialty & standard cabinets
    m = re.fullmatch(r"DB(\d{2})-(\d)", core)
    if m:
        w, cnt = float(m.group(1)), int(m.group(2))
        if cnt == 2:
            return _base_result(
                sku, "base", "base_2dr", w, base_h, base_d,
                drawers_t2=2, ada_removable=ada_removable, remark=ada_suffix("双抽"),
            )
        return _base_result(
            sku, "base", "base_3dr", w, base_h, base_d,
            drawers_t1=1, drawers_t2=max(cnt - 1, 1), ada_removable=ada_removable,
            remark=ada_suffix("三抽" if cnt == 3 else f"{cnt}抽"),
        )
    m = re.fullmatch(r"4DB(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(
            sku, "base", "base_4dr", float(m.group(1)), base_h, base_d,
            drawers_t1=1, drawers_t2=3, ada_removable=ada_removable,
            remark=ada_suffix("四抽"),
        )
    m = re.fullmatch(r"(?:3DB|DB)(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_3dr", float(m.group(1)), base_h, base_d,
            drawers_t1=1, drawers_t2=2, ada_removable=ada_removable,
            remark=ada_suffix("三抽"),
        )
    m = re.fullmatch(r"(?:DBT|2DB)(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_2dr", float(m.group(1)), base_h, base_d,
            drawers_t2=2, ada_removable=ada_removable,
            remark=ada_suffix("双抽"),
        )
    m = re.fullmatch(r"(?:B(\d{2})MW|(?:BMC|MBC|BMW|BMO|BOC)(\d{2}))", core)
    if m:
        w = float(m.group(1) or m.group(2))
        return _base_result(
            sku, "base", "base_1dr_mw", w, base_h, base_d,
            drawers_t2=1, shelves=0 if core.startswith(("BMO", "BOC")) else 1,
            remark="地柜嵌入式烤箱柜" if core.startswith("BOC") else "下单抽微波炉柜",
        )
    m = re.fullmatch(r"BWB(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_trash", float(m.group(1)), base_h, base_d,
            drawers_t2=1, special_hw=[{"code": "trash_bin_20l", "qty": 2}],
            remark="单全高抽垃圾桶柜，含2个垃圾桶",
        )
    m = re.fullmatch(r"B(\d{2})SP", core)
    if m:
        return _base_result(
            sku, "base", "base_pullout", float(m.group(1)), base_h, base_d,
            doors=1, special_hw=[{"code": "bb_slide_550", "qty": 1.5}],
            remark="拉篮柜，含1.5副三节滚珠轨",
        )
    m = re.fullmatch(r"B(\d{2})FH", core)
    if m:
        w = float(m.group(1))
        doors = 2 if (butt_double_door or w >= 24) else 1
        return _base_result(
            sku, "base", "base_full_door", w, base_h, base_d,
            doors=doors, shelves=1, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}全高门单层板"),
        )
    m = re.fullmatch(r"SBFH(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        doors = 1 if w <= 21 else 2
        return _base_result(
            sku, "base", "sink_full", w, base_h, base_d,
            doors=doors, shelves=0, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}全高门水槽柜"),
        )
    m = re.fullmatch(r"FS(\d{2})", core)
    if m:
        w = float(m.group(1))
        doors = 1 if w <= 21 else 2
        return _base_result(
            sku, "base", "sink_farm", w, base_h, base_d,
            doors=doors, shelves=0, ada_removable=ada_removable,
            remark=ada_suffix("双半高门水槽柜" if doors == 2 else "单半高门水槽柜"),
        )
    m = re.fullmatch(r"BLBFH(\d+(?:\.\d+)?)", core)
    if m:
        return _base_result(
            sku, "base", "base_blind", float(m.group(1)), base_h, base_d,
            doors=1, drawers_t1=0, shelves=1, ada_removable=ada_removable,
            remark=ada_suffix("单全高门单层板盲角地柜"),
        )
    m = re.fullmatch(r"BLB(\d{2})/(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_blind", float(m.group(1)), base_h, base_d,
            doors=1, drawers_t1=1, shelves=1, ada_removable=ada_removable,
            remark=ada_suffix("单门单抽单层板盲角地柜"),
        )
    m = re.fullmatch(r"LSB(\d{2})", core)
    if m:
        w = float(m.group(1))
        return _base_result(
            sku, "base", "base_lazysusan_notray", w, base_h, w,
            doors=2, shelves=2, special_hw=[],
            remark="双全高门双层板转角地柜，不含木转盘",
        )
    m = re.fullmatch(r"CC(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_cooktop_4dr", float(m.group(1)), base_h, base_d,
            drawers_t1=3, drawers_t2=1, remark="左右三抽+下大抽",
        )
    m = re.fullmatch(r"BBC(\d{2})(?:[/-]?\d{2})?", core)
    if m:
        return _base_result(
            sku, "base", "base_blind", float(m.group(1)), base_h, base_d,
            doors=1, drawers_t1=1, shelves=1, remark="单门单抽单层板盲角地柜",
        )
    m = re.fullmatch(r"BB(\d{2})", core)
    if m:
        w = float(m.group(1))
        dr1 = 0 if w <= 36 else 1
        rem = "单门单层板盲角地柜" if dr1 == 0 else "单门单抽单层板盲角地柜"
        return _base_result(
            sku, "base", "base_blind", w, base_h, base_d,
            doors=1, drawers_t1=dr1, shelves=1, remark=rem,
        )
    m = re.fullmatch(r"ER(\d{2})", core)
    if m:
        w = float(m.group(1))
        return _base_result(
            sku, "base", "base_corner_er", w, base_h, w,
            doors=2, shelves=1, remark="双门单层板不含木转盘",
        )
    m = re.fullmatch(r"BPP(\d{1,2})", core)
    if m:
        return _base_result(
            sku, "base", "base_pullout", float(m.group(1)), base_h, base_d,
            doors=1, special_hw=[{"code": "bb_slide_550", "qty": 1.0}],
            remark="拉篮柜，含一副三节滚珠轨",
        )
    m = re.fullmatch(r"BFP(\d{1,2})", core)
    if m:
        return _base_result(
            sku, "base", "base_pullout", float(m.group(1)), base_h, base_d,
            doors=1, special_hw=[{"code": "bb_slide_550", "qty": 1.5}],
            remark="拉篮柜，含1.5副三节滚珠轨",
        )
    m = re.fullmatch(r"TRB(\d{2})FH", core)
    if m:
        return _base_result(
            sku, "base", "base_full_door", float(m.group(1)), base_h, base_d,
            doors=1, shelves=0, remark="垃圾桶柜，不含垃圾桶",
        )
    m = re.fullmatch(r"DDB(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_trash", float(m.group(1)), 29.5, base_d,
            drawers_t2=1, remark="垃圾桶柜",
        )
    m = re.fullmatch(r"TB(\d{2})", core)
    if m:
        return _base_result(
            sku, "base", "base_trash", float(m.group(1)), base_h, base_d,
            drawers_t1=1, drawers_t2=1,
            special_hw=[{"code": "trash_bin_20l", "qty": 2}],
            remark="上单抽下垃圾桶抽，含两个垃圾桶",
        )
    m = re.fullmatch(r"KINSERT(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        fd = 2 if w >= 48 else 1
        return _base_result(
            sku, "base", "kinsert_sink", w, 25.0, 21.0,
            doors=0, false_drawers=fd, shelves=1,
            remark="单假抽悬浮水槽柜" if fd == 1 else "双假抽悬浮水槽柜",
        )
    m = re.fullmatch(r"BFH(\d+(?:\.\d+)?)(?:-(\d+(?:\.\d+)?))?", core)
    if m:
        w = float(m.group(1))
        d = float(m.group(2)) if m.group(2) else base_d
        doors = 2 if (butt_double_door or w >= 24) else 1
        return _base_result(
            sku, "base", "base_full_door", w, base_h, d,
            doors=doors, shelves=1, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}全高门单层板"),
        )
    m = re.fullmatch(r"FB(\d{2})", core)
    if m:
        w = float(m.group(1))
        doors = 1 if (w <= 21 or hinge_hand) else 2
        return _base_result(
            sku, "base", "base_full_door", w, base_h, base_d,
            doors=doors, shelves=1, remark=f"{'单' if doors == 1 else '双'}全高门单层板",
        )
    m = re.fullmatch(r"FSB(\d{2})", core)
    if m:
        w = float(m.group(1))
        doors = 1 if w <= 21 else 2
        return _base_result(
            sku, "base", "sink_full", w, base_h, base_d,
            doors=doors, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}门"),
        )
    m = re.fullmatch(r"SB(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        doors = 1 if w <= 21 else 2
        return _base_result(
            sku, "base", "sink_false_drawer", w, base_h, base_d,
            doors=doors, false_drawers=1, ada_removable=ada_removable,
            remark=ada_suffix(f"{'单' if doors == 1 else '双'}门单假抽"),
        )
    if core == "NCSB36":
        return _base_result(
            sku, "base", "sink_corner", 36.0, base_h, 36.0,
            doors=1, false_drawers=1, remark="单门单假抽转角水槽柜",
        )
    m = re.fullmatch(r"BLS(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        return _base_result(
            sku, "base", "base_lazysusan_notray", w, base_h, w,
            doors=2, shelves=1, special_hw=[],
            remark="双全高门单层板转角地柜，不含木转盘",
        )
    m = re.fullmatch(r"LS(\d{2})(12)?", core)
    if m:
        w = float(m.group(1))
        return _base_result(
            sku, "base", "base_lazysusan", w, base_h, w,
            doors=2, shelves=1,
            special_hw=[{"code": "lazy_susan_wood", "qty": 2}, {"code": "lazy_susan_iron", "qty": 2}],
            remark="双门地柜转角柜，含两个木转盘",
        )
    m = re.fullmatch(r"B(\d+(?:\.\d+)?)", core)
    if m:
        w = float(m.group(1))
        sh = 0 if raw_up.endswith("-AR") else 1
        if w <= 9.0:
            return _base_result(
                sku, "base", "base_full_door", w, base_h, base_d,
                doors=1, drawers_t1=0, shelves=sh, ada_removable=ada_removable,
                remark=ada_suffix("单全高门单层板"),
            )
        if force_single_door:
            doors, dr1, rem = 1, 1, "单门单抽单层板"
        elif force_double_door or butt_double_door:
            doors, dr1, rem = 2, 1, "双门单抽" if raw_up.endswith("-AR") else "双门单抽单层板"
        elif w <= 21 or hinge_hand:
            doors, dr1, rem = 1, 1, "单门单抽" if raw_up.endswith("-AR") else "单门单抽单层板"
        elif w >= 39:
            doors, dr1, rem = 2, 2, "双门双抽" if raw_up.endswith("-AR") else "双门双抽单层板"
        else:
            doors, dr1, rem = 2, 1, "双门单抽" if raw_up.endswith("-AR") else "双门单抽单层板"
        if force_drawers_t1 is not None:
            dr1 = force_drawers_t1
            if dr1 >= 2:
                rem = "双门双抽单层板"
        return _base_result(
            sku, "base", "base_standard", w, base_h, base_d,
            doors=doors, drawers_t1=dr1, shelves=sh, ada_removable=ada_removable,
            remark=ada_suffix(rem),
        )

    # 8. Wall cabinets (W*UP, W, WK, WBC, BW, WDC, CW, CWS, WER, WM, WR, MWC)
    m = re.fullmatch(r"W(\d{2})(\d{2})(\d{2})?UP", core)
    if m:
        w = float(m.group(1))
        h = float(m.group(2))
        d = float(m.group(3)) if m.group(3) else wall_d
        sh = _wall_shelves(h)
        return _base_result(
            sku, "wall", "wall_flip_up", w, h, d,
            doors=1, shelves=sh,
            special_hw=[{"code": "lift_support", "qty": 2}],
            remark="单上翻门",
        )
    m = re.fullmatch(r"WK(\d{2})(\d{2})(?:-(\d+(?:\.\d+)?))?", core)
    if m:
        w = float(m.group(1))
        h = float(m.group(2))
        d = float(m.group(3)) if m.group(3) else wall_d
        sh = _wall_shelves(h)
        return _base_result(
            sku, "wall", "wall_open", w, h, d,
            doors=0, shelves=sh, remark="开放柜，单层板" if sh == 1 else f"开放柜，{sh}层板",
        )
    m = re.fullmatch(r"MWC(\d{2})(\d{2})", core)
    if m:
        return _base_result(
            sku, "wall", "wall_open", float(m.group(1)), float(m.group(2)), wall_d,
            doors=0, shelves=0, remark="微波炉吊柜",
        )
    m = re.fullmatch(r"WR(\d{2})(\d{2})", core)
    if m:
        return _base_result(
            sku, "wall", "wall_open", float(m.group(1)), float(m.group(2)), wall_d,
            doors=0, shelves=2, remark="酒格吊柜",
        )
    m = re.fullmatch(r"(?:WBC|BW)(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        sh = _wall_shelves(h)
        return _base_result(sku, "wall", "wall_blind", w, h, wall_d, doors=1, shelves=sh, remark=f"单门{sh}层板盲角吊柜")
    m = re.fullmatch(r"CWS?(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        sh = 0 if core.startswith("CWS") else _wall_shelves(h)
        return _base_result(sku, "wall", "wall_diag", w, h, w, doors=1, shelves=sh, remark=f"单门{sh}层板转角吊柜" if sh else "单门转角叠柜")
    m = re.fullmatch(r"(?:WDC|WCD)(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        sh = _wall_shelves(h)
        return _base_result(sku, "wall", "wall_diag", w, h, 24.0, doors=1, shelves=sh, remark=f"单门{sh}层板转角吊柜")
    m = re.fullmatch(r"WER(\d{2})(\d{2})", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        sh = _wall_shelves(h)
        return _base_result(sku, "wall", "wall_corner", w, h, 24.0, doors=2, shelves=sh, remark=f"双门{sh}层板转角吊柜")
    m = re.fullmatch(r"WM(\d{2})(\d{2})(\d{2})", core)
    if m:
        w, h, d = float(m.group(1)), float(m.group(2)), float(m.group(3))
        return _base_result(sku, "wall", "wall_mw", w, h, d, doors=2, shelves=1, remark="上双门下加长隔板微波炉吊柜")
    m = re.fullmatch(r"WMW(\d{2})(\d{2})(\d{2})?", core)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        d = float(m.group(3)) if m.group(3) else wall_d
        return _base_result(sku, "wall", "wall_mw", w, h, d, doors=2, shelves=1, remark="上双门微波炉吊柜")
    m_w9 = re.fullmatch(r"W(0?9)(\d{2})", core)
    if m_w9:
        h = float(m_w9.group(2))
        sh = _wall_shelves(h)
        sh_txt = {0: "", 1: "单层板", 2: "双层板", 3: "三层板"}.get(sh, f"{sh}层板")
        return _base_result(sku, "wall", "wall_standard", 9.0, h, wall_d, doors=1, shelves=sh, remark=f"单门{sh_txt}")
    m_whd = (
        re.fullmatch(r"W(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", core)
        or re.fullmatch(r"W(\d{2})(\d{2})-(\d+(?:\.\d+)?)", core)
        or re.fullmatch(r"W(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", core)
        or re.fullmatch(r"W(\d{2})(\d{2})(\d{2})?", core)
    )
    if m_whd:
        w = float(m_whd.group(1))
        h = float(m_whd.group(2))
        d = float(m_whd.group(3)) if (m_whd.lastindex and m_whd.lastindex >= 3 and m_whd.group(3)) else wall_d
        if force_single_door:
            doors = 1
        elif force_double_door or butt_double_door:
            doors = 2
        else:
            doors = 1 if (w < 23.0 or hinge_hand) else 2
        sh = _wall_shelves(h)
        sh_txt = {0: "", 1: "单层板", 2: "双层板", 3: "三层板"}.get(sh, f"{sh}层板")
        return _base_result(
            sku, "wall", "wall_standard", w, h, d,
            doors=doors, shelves=sh,
            remark=f"{'单' if doors == 1 else '双'}门{sh_txt}",
        )

    # 9. Customer prefix fallback (e.g., US-B09, US-SAMPLE, CU-B12)
    m_pref = re.fullmatch(r"[A-Z]{2}-(.+)", raw_up)
    if m_pref:
        sub = parse_sku(m_pref.group(1), default_depths=depths)
        if sub.get("archetype") != "unknown":
            sub["sku"] = sku
            return sub

    return _base_result(sku, "accessory", "unknown", None, None, None, remark="未识别型号，请核对尺寸", parsed_ok=False)
