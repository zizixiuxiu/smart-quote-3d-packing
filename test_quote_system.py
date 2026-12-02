"""In-process automated test suite for Cabinetry Smart Quoting Workbench."""

from __future__ import annotations

import copy
import gzip
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

import openpyxl

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import calc_engine  # noqa: E402
import excel_io  # noqa: E402
import nesting_engine  # noqa: E402
import presets  # noqa: E402
import quote_server  # noqa: E402
import sku_parser  # noqa: E402

XZ_XLSX = Path(os.environ.get("QUOTE_SAMPLE_XLSX", "sample_frameless_quote.xlsx"))


class QuoteSystemTests(unittest.TestCase):
    def test_sku_parser_comprehensive(self) -> None:
        d238 = {"base": 23.8, "tall": 23.8, "wall": 12.0, "vanity": 21.0}
        cases = [
            ("W2418", 24.0, 18.0, 12.0, 2, 0, 0),
            ("W1536L", 15.0, 36.0, 12.0, 1, 0, 0),
            ("3DB24", 24.0, 34.5, 23.8, 0, 1, 2),
            ("DB12", 12.0, 34.5, 23.8, 0, 1, 2),
            ("DBT24", 24.0, 34.5, 23.8, 0, 0, 2),
            ("B12", 12.0, 34.5, 23.8, 1, 1, 0),
            ("B39", 39.0, 34.5, 23.8, 2, 2, 0),
            ("SB24", 24.0, 34.5, 23.8, 2, 0, 0),
            ("TP369024", 36.0, 90.0, 23.8, 2, 0, 0),
            ("PC2484", 24.0, 84.0, 23.8, 2, 0, 0),
            ("V3DB12", 12.0, 34.5, 21.0, 0, 1, 2),
            ("VSB24-A", 24.0, 32.5, 21.0, 2, 0, 0),
            ("B33-AR", 33.0, 32.5, 23.8, 2, 1, 0),
            ("WF330", 3.0, 30.0, 0.75, 0, 0, 0),
            ("BEP3/4", 23.8, 34.5, 0.75, 0, 0, 0),
            ("TK96", 96.0, 4.5, 0.2, 0, 0, 0),
            ("D25-1/4*35", 25.25, 35.0, 0.75, 0, 0, 0),
            ("D22*32-1/2", 22.0, 32.5, 0.75, 0, 0, 0),
            ("D1336", 13.0, 36.0, 0.75, 0, 0, 0),
            ("TB18", 18.0, 34.5, 23.8, 0, 1, 1),
            ("LS33", 33.0, 34.5, 33.0, 2, 0, 0),
        ]
        for sku, w, h, d, doors, t1, t2 in cases:
            res = sku_parser.parse_sku(sku, default_depths=d238)
            self.assertTrue(res["parsed_ok"], msg=f"{sku} failed to parse")
            self.assertEqual(res["w_in"], w, msg=f"{sku} width")
            self.assertEqual(res["h_in"], h, msg=f"{sku} height")
            self.assertEqual(res["d_in"], d, msg=f"{sku} depth")
            self.assertEqual(res["doors"], doors, msg=f"{sku} doors")
            self.assertEqual(res["drawers_t1"], t1, msg=f"{sku} t1")
            self.assertEqual(res["drawers_t2"], t2, msg=f"{sku} t2")

        b33ar = sku_parser.parse_sku("B33-AR", default_depths=d238)
        self.assertTrue(b33ar["ada_removable"])
        self.assertIn("残疾人柜", b33ar["remark"])

    def test_eg_framed_benchmark_and_fixed_omissions(self) -> None:
        seed = {p["id"]: p for p in presets.get_seed_projects()}
        eg = seed["proj_eg_framed"]
        res = calc_engine.calculate_project(eg)
        by_sku = {r["sku"]: r for r in res["rows"]}

        # B12 Carcass ~$36.25, White Wide Shaker ~$9.32
        b12 = by_sku["B12"]
        self.assertAlmostEqual(b12["carcass_price"], 36.25, delta=0.50)
        self.assertAlmostEqual(b12["front_prices"]["white_wide"], 9.32, delta=0.25)

        # Verify TB18 includes 2x 20L trash bins in BOM!
        tb18 = by_sku["TB18"]
        tb_parts = [l["part"] for l in tb18["bom_preview"]["bom_lines"]]
        self.assertIn("20L垃圾桶", tb_parts)

        # Verify white_oak_veneer includes edge-banding on B15 (not omitted like in old Excel!)
        eg_wo = copy.deepcopy(eg)
        eg_wo["config"]["active_profile_id"] = "white_oak_veneer"
        res_wo = calc_engine.calculate_project(eg_wo)
        b15_wo = {r["sku"]: r for r in res_wo["rows"]}["B15"]
        frame_edge_costs = [
            l["edge_cost"] for l in b15_wo["bom_preview"]["bom_lines"] if l["section"] == "前框"
        ]
        self.assertTrue(all(ec > 0 for ec in frame_edge_costs), "B15 white oak frame must include edge banding cost")

    def test_frameless_blank_quantity_and_currency_switching(self) -> None:
        seed = {p["id"]: p for p in presets.get_seed_projects()}
        xz = copy.deepcopy(seed["proj_xz_frameless"])
        res_vn = calc_engine.calculate_project(xz)

        # Verify inquiry-only rows (B18, DB30, W3036) have unit_price and volume_cbm, but None totals!
        by_sku = {r["sku"]: r for r in res_vn["rows"]}
        for inq_sku in ("B18", "DB30", "W3036"):
            r = by_sku[inq_sku]
            self.assertIsNone(r["qty"])
            self.assertIsNotNone(r["volume_cbm"])
            self.assertIsNotNone(r["unit_price"])
            self.assertIsNone(r["total_volume_cbm"])
            self.assertIsNone(r["total_amount"])

        # Summary totals should equal sum of quantified rows ONLY
        expected_amt = round(sum(r["total_amount"] for r in res_vn["rows"] if r["total_amount"] is not None), 2)
        self.assertAlmostEqual(res_vn["summary"]["total_amount"], expected_amt, delta=0.05)

        # Switch to Domestic RMB->RMB
        xz_cn = copy.deepcopy(xz)
        xz_cn["config"]["factory_mode"] = "CN_RMB_RMB"
        res_cn_rmb = calc_engine.calculate_project(xz_cn)
        self.assertEqual(res_cn_rmb["currency"]["quote_currency"], "RMB")
        self.assertEqual(res_cn_rmb["currency"]["symbol"], "¥")
        b18_vn = by_sku["B18"]["unit_price"]
        b18_rmb = {r["sku"]: r for r in res_cn_rmb["rows"]}["B18"]["unit_price"]
        # Since 1 USD = 26100 VND and 1 RMB = 3850 VND -> ~6.78x ratio
        self.assertAlmostEqual(b18_rmb / b18_vn, 26100.0 / 3850.0, delta=0.2)

        # Switch to Domestic RMB->USD
        xz_cn["config"]["factory_mode"] = "CN_RMB_USD"
        res_cn_usd = calc_engine.calculate_project(xz_cn)
        self.assertEqual(res_cn_usd["currency"]["quote_currency"], "USD")
        b18_cn_usd = {r["sku"]: r for r in res_cn_usd["rows"]}["B18"]["unit_price"]
        self.assertAlmostEqual(b18_cn_usd, round(b18_rmb / 7.10, 2), delta=0.05)

    def test_excel_import_and_frameless_export_roundtrip(self) -> None:
        if XZ_XLSX.exists():
            raw = XZ_XLSX.read_bytes()
            imported = excel_io.parse_uploaded_excel(
                raw, XZ_XLSX.name, {"base": 23.8, "tall": 23.8, "wall": 12.0, "vanity": 21.0}
            )
            self.assertEqual(len(imported), 30, f"Expected 30 rows from frameless engineering template, got {len(imported)}")
            self.assertEqual(imported[0]["sku"], "W2418")
            self.assertEqual(imported[0]["qty"], 326)

        # Test pasted text with blank qty rows
        pasted = excel_io.parse_pasted_text("W2418\t10\nB18\nDB24\t5\nTP369024", {"base": 23.8, "tall": 23.8, "wall": 12.0, "vanity": 21.0})
        self.assertEqual(len(pasted), 4)
        self.assertEqual(pasted[0]["qty"], 10.0)
        self.assertIsNone(pasted[1]["qty"])
        self.assertEqual(pasted[2]["qty"], 5.0)
        self.assertIsNone(pasted[3]["qty"])

        # Export Customer (frameless engineering format) + Internal BOM
        seed = {p["id"]: p for p in presets.get_seed_projects()}
        xz = seed["proj_xz_frameless"]
        calc_res = calc_engine.calculate_project(xz)
        cust_xlsx = excel_io.export_quote_excel(xz, calc_res, include_bom=False)
        int_xlsx = excel_io.export_quote_excel(xz, calc_res, include_bom=True)

        wb_c = openpyxl.load_workbook(io.BytesIO(cust_xlsx), data_only=False)
        self.assertEqual(wb_c.sheetnames, ["Sheet1"])
        ws = wb_c["Sheet1"]
        self.assertEqual(ws["A1"].value, "SEAJOIN CABINETRY CO.,LTD")
        self.assertEqual(ws["A2"].value, "结构")
        self.assertEqual(ws["A11"].value, "型号")
        self.assertEqual(ws["A12"].value, "W2418")
        # Inquiry-only row B18 (index 30 -> Excel row 42) must have blank qty, blank H, blank J, but valid G & I!
        b18_row = 12 + 30
        self.assertEqual(ws.cell(b18_row, 1).value, "B18")
        self.assertIsNone(ws.cell(b18_row, 2).value)
        self.assertIsNotNone(ws.cell(b18_row, 7).value)
        self.assertIsNone(ws.cell(b18_row, 8).value)
        self.assertIsNotNone(ws.cell(b18_row, 9).value)
        self.assertIsNone(ws.cell(b18_row, 10).value)

        # Quantified row 12 must have =ROUND(...) formulas
        self.assertEqual(ws.cell(12, 8).value, "=ROUND(G12*B12,3)")
        self.assertEqual(ws.cell(12, 10).value, "=ROUND(I12*B12,2)")

        wb_i = openpyxl.load_workbook(io.BytesIO(int_xlsx), data_only=False)
        self.assertEqual(wb_i.sheetnames, ["Sheet1", "部件拆单核价明细"])
        self.assertGreater(wb_i["部件拆单核价明细"].max_row, 50)

    def test_sqlite_persistence_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "test_quote.db"
            quote_server.init_db(db)
            projs = quote_server.list_projects(db)
            self.assertEqual(len(projs), 5)
            self.assertEqual(
                [p["id"] for p in quote_server.list_projects(db, edition="xz")],
                ["proj_std_framed", "proj_xz_frameless", "proj_cn_rmb"],
            )
            self.assertEqual(
                [p["id"] for p in quote_server.list_projects(db, edition="eg")],
                ["proj_eg_framed"],
            )
            self.assertEqual(
                [p["id"] for p in quote_server.list_projects(db, edition="lg")],
                ["proj_lg_axon"],
            )
            created = quote_server.create_project({"name": "Test Q", "customer_code": "TST", "preset": "frameless_project_vn"}, db)
            loaded = quote_server.load_project(created["id"], db)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["customer_code"], "TST")

    def test_nesting_lru_cache_hit_and_invalidation(self) -> None:
        nesting_engine.clear_nesting_cache()
        self.assertEqual(len(nesting_engine._NEST_CACHE), 0)
        parts = [
            {"sku": "B18", "part": "侧板", "section": "柜体", "grain_l_mm": 762.0, "grain_w_mm": 605.0, "qty": 12, "grain_dir": "L"},
            {"sku": "B18", "part": "底板", "section": "柜体", "grain_l_mm": 419.0, "grain_w_mm": 605.0, "qty": 6, "grain_dir": "W"},
        ]
        cfg1 = {"grain_mode": "locked", "kerf_mm": 4.5}
        res1 = nesting_engine.nest_board_parts(parts, cfg1)
        self.assertEqual(len(nesting_engine._NEST_CACHE), 1)
        res2 = nesting_engine.nest_board_parts(copy.deepcopy(parts), dict(cfg1))
        self.assertEqual(len(nesting_engine._NEST_CACHE), 1)
        self.assertEqual(res1, res2)

        # Modify part quantity -> cache miss, new entry stored
        parts_mod = copy.deepcopy(parts)
        parts_mod[0]["qty"] = 24
        res3 = nesting_engine.nest_board_parts(parts_mod, cfg1)
        self.assertEqual(len(nesting_engine._NEST_CACHE), 2)
        self.assertGreater(res3["actual_sheets"], res1["actual_sheets"])

        # Modify nesting_cfg -> cache miss, new entry stored
        cfg2 = {"grain_mode": "free", "kerf_mm": 4.5}
        res4 = nesting_engine.nest_board_parts(parts, cfg2)
        self.assertEqual(len(nesting_engine._NEST_CACHE), 3)
        self.assertEqual(res4["grain_mode"], "free")

        nesting_engine.clear_nesting_cache()
        self.assertEqual(len(nesting_engine._NEST_CACHE), 0)

    def test_calculate_project_skip_batch_procurement(self) -> None:
        seed = {p["id"]: p for p in presets.get_seed_projects()}
        xz_eg = copy.deepcopy(seed["proj_xz_frameless"])
        xz_eg["config"].setdefault("finance", {})["pricing_basis"] = "eg_rough"
        res_full = calc_engine.calculate_project(xz_eg)
        res_fast = calc_engine.calculate_project(xz_eg, include_batch_procurement=False)
        self.assertIsNone(res_fast["batch_procurement"])
        self.assertEqual(res_fast["summary"]["total_actual_sheets"], 0)
        self.assertEqual(res_fast["summary"]["total_amount"], res_full["summary"]["total_amount"])
        self.assertEqual(len(res_fast["rows"]), len(res_full["rows"]))
        for rf, rs in zip(res_full["rows"], res_fast["rows"]):
            self.assertEqual(rs.get("unit_price"), rf.get("unit_price"))
            self.assertEqual(rs.get("bom_preview"), rf.get("bom_preview"))

        # Under lg_batch pricing, include_batch_procurement=False must still compute batch_procurement
        xz_lg = copy.deepcopy(seed["proj_xz_frameless"])
        xz_lg["config"].setdefault("finance", {})["pricing_basis"] = "lg_batch"
        res_lg = calc_engine.calculate_project(xz_lg, include_batch_procurement=False)
        self.assertIsNotNone(res_lg["batch_procurement"])
        self.assertGreater(res_lg["summary"]["total_actual_sheets"], 0)

    def test_http_gzip_etag_keepalive_and_lazy_patterns(self) -> None:
        seed = {p["id"]: p for p in presets.get_seed_projects()}
        xz_full = calc_engine.calculate_project(seed["proj_xz_frameless"])
        expected_boards = {b["mat_id"]: b for b in xz_full["batch_procurement"]["boards"]}
        sheet_board = next(b for b in xz_full["batch_procurement"]["boards"] if b["unit"] == "张" and b["pattern_count"] > 0)
        mat_id = sheet_board["mat_id"]

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "http_test.db"
            quote_server.init_db(db)

            class _TestHandler(quote_server.QuoteHandler):
                db_path = db

            orig_pwd = quote_server.ACCESS_PASSWORD
            quote_server.ACCESS_PASSWORD = ""
            srv = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            conn = None
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                # 1. GET / returns gzipped index.html + ETag
                conn.request("GET", "/", headers={"Accept-Encoding": "gzip"})
                r1 = conn.getresponse()
                b1 = r1.read()
                self.assertEqual(r1.status, 200)
                self.assertEqual(r1.getheader("Content-Encoding"), "gzip")
                self.assertEqual(r1.getheader("Cache-Control"), "no-cache")
                etag = r1.getheader("ETag")
                self.assertTrue(etag)
                self.assertEqual(gzip.decompress(b1), quote_server.INDEX_PATH.read_bytes())

                # 2. Reuse SAME keep-alive connection with If-None-Match -> 304 Not Modified
                conn.request("GET", "/", headers={"Accept-Encoding": "gzip", "If-None-Match": etag})
                r2 = conn.getresponse()
                b2 = r2.read()
                self.assertEqual(r2.status, 304)
                self.assertEqual(b2, b"")

                # 3. Bootstrap is gzipped and slimmed (< 35 KB, no nesting_patterns in boards)
                conn.request("GET", "/api/bootstrap?edition=xz", headers={"Accept-Encoding": "gzip"})
                r3 = conn.getresponse()
                b3 = r3.read()
                self.assertEqual(r3.status, 200)
                self.assertEqual(r3.getheader("Content-Encoding"), "gzip")
                self.assertLess(len(b3), 35 * 1024)
                boot = json.loads(gzip.decompress(b3).decode("utf-8"))
                boards = boot["active"]["calc"]["batch_procurement"]["boards"]
                self.assertGreater(len(boards), 0)
                for b in boards:
                    self.assertNotIn("nesting_patterns", b)
                    self.assertIn("pattern_count", b)
                    self.assertIn("actual_sheets", b)

                # 4. Lazy-load cutting patterns for a specific board
                pat_url = f"/api/projects/proj_xz_frameless/boards/{urllib.parse.quote(mat_id, safe='')}/patterns"
                conn.request("GET", pat_url, headers={"Accept-Encoding": "gzip"})
                r4 = conn.getresponse()
                b4 = r4.read()
                self.assertEqual(r4.status, 200)
                self.assertEqual(r4.getheader("Content-Encoding"), "gzip")
                pat_data = json.loads(gzip.decompress(b4).decode("utf-8"))
                self.assertEqual(pat_data["mat_id"], mat_id)
                self.assertEqual(len(pat_data["nesting_patterns"]), expected_boards[mat_id]["pattern_count"])
                self.assertEqual(pat_data["nesting_patterns"], expected_boards[mat_id]["nesting_patterns"])

                # 5. Fast single-row BOM endpoint
                conn.request("GET", "/api/projects/proj_xz_frameless/sku/0/bom", headers={"Accept-Encoding": "gzip"})
                r5 = conn.getresponse()
                b5 = r5.read()
                self.assertEqual(r5.status, 200)
                bom_raw = gzip.decompress(b5) if r5.getheader("Content-Encoding") == "gzip" else b5
                bom_data = json.loads(bom_raw.decode("utf-8"))
                self.assertTrue(bom_data["ok"])
                self.assertGreater(len(bom_data["row"]["bom_preview"]["bom_lines"]), 0)

                # 6. Cutting plan HTML & Excel exports still work with full patterns
                conn.request("GET", "/api/projects/proj_xz_frameless/cutting-plan.html", headers={"Accept-Encoding": "gzip"})
                r6 = conn.getresponse()
                b6 = r6.read()
                self.assertEqual(r6.status, 200)
                html_raw = gzip.decompress(b6) if r6.getheader("Content-Encoding") == "gzip" else b6
                self.assertIn(b"<svg", html_raw)

                conn.request("GET", "/api/projects/proj_xz_frameless/export.xlsx?type=cutting_plan")
                r7 = conn.getresponse()
                b7 = r7.read()
                self.assertEqual(r7.status, 200)
                self.assertTrue(b7.startswith(b"PK"))
            finally:
                if conn is not None:
                    conn.close()
                srv.shutdown()
                srv.server_close()
                quote_server.ACCESS_PASSWORD = orig_pwd

    def test_36_standard_framed_master_template_and_custom_bom(self) -> None:
        """Canonical framed master matches 22/22 template prices/CBMs and supports append/replace custom BOM."""
        seeds = presets.get_seed_projects()
        self.assertEqual(seeds[0]["id"], "proj_std_framed")
        std_proj = copy.deepcopy(seeds[0])

        expected = {
            "BFH12": (40.37, 0.09), "BFH24": (60.61, 0.09),
            "B12": (52.18, 0.09), "B24": (75.95, 0.09), "B33": (100.54, 0.121),
            "2DB12": (66.28, 0.102), "3DB12": (78.75, 0.102),
            "P188424": (120.36, 0.212), "P189624": (136.86, 0.242),
            "P248424": (151.18, 0.212), "P249624": (172.13, 0.242),
            "SB30": (64.72, 0.111),
            "W3012": (29.11, 0.042), "W3015": (32.33, 0.051),
            "W3018": (35.55, 0.06), "W3024": (45.26, 0.079),
            "W1230": (28.99, 0.042), "W2430": (47.62, 0.079),
            "W1236": (32.86, 0.05), "W2436": (53.35, 0.094),
            "W1242": (38.73, 0.058), "W2442": (63.09, 0.108),
        }
        calc_res = calc_engine.calculate_project(std_proj)
        by_sku = {r["sku"]: r for r in calc_res["rows"]}
        self.assertEqual(len(by_sku), 22)
        for sku, (ref_p, ref_v) in expected.items():
            got = by_sku[sku]
            self.assertAlmostEqual(got["unit_price"], ref_p, delta=0.10, msg=f"{sku} price")
            self.assertAlmostEqual(got["volume_cbm"], ref_v, delta=0.001, msg=f"{sku} cbm")

        # 2DB12 manual append mode with 6-side paint + hardware + custom carton
        p_append = copy.deepcopy(std_proj)
        p_append["rows"] = [copy.deepcopy(std_proj["rows"][2])]  # B12
        base_b12_price = calc_engine.calculate_project(p_append)["rows"][0]["unit_price"]
        p_append["rows"][0]["custom_bom_mode"] = "append"
        p_append["rows"][0]["custom_bom_lines"] = [
            {
                "section": "门抽", "part": "加厚装饰线", "mat_id": "rubberwood_std_vn",
                "l_mm": 600.0, "w_mm": 100.0, "t_mm": 19.0, "qty": 2, "finish_mode": "paint_6",
            },
            {
                "section": "五金", "part": "定制拉篮", "mat_id": "hw_hinge_framed", "qty": 4,
            },
        ]
        res_app = calc_engine.calculate_project(p_append)["rows"][0]
        self.assertEqual(res_app["custom_bom_mode"], "append")
        self.assertEqual(res_app["custom_bom_count"], 2)
        self.assertGreater(res_app["unit_price"], base_b12_price + 2.0)

        # Unknown irregular SKU priced purely in replace mode with edge_4 + custom carton
        p_rep = copy.deepcopy(std_proj)
        p_rep["rows"] = [{
            "sku": "CUSTOM-ARC-36",
            "qty": 2,
            "w_in": None, "h_in": None, "d_in": None,
            "category": "base", "archetype": "unknown", "parsed_ok": False, "unknown_sku": True,
            "custom_bom_mode": "replace",
            "custom_bom_lines": [
                {
                    "section": "柜体", "part": "异形弧形侧板", "mat_id": "ply_birch_18",
                    "l_mm": 800.0, "w_mm": 550.0, "t_mm": 18.0, "qty": 2, "finish_mode": "edge_4",
                },
            ],
            "custom_box": {"l_mm": 900.0, "w_mm": 600.0, "h_mm": 180.0},
        }]
        res_rep = calc_engine.calculate_project(p_rep)
        rep_row = res_rep["rows"][0]
        self.assertEqual(res_rep["summary"]["unparsed_count"], 0)
        self.assertGreater(rep_row["unit_price"], 5.0)
        # (900+25)*(600+20)*(180+15)/1e9 = 925*620*195/1e9 = 0.1118325 -> 0.112
        self.assertAlmostEqual(rep_row["volume_cbm"], 0.112, delta=0.001)

        tpl_path = Path(os.environ.get("QUOTE_FRAMED_TEMPLATE_XLSX", "sample_framed_quote.xlsx"))
        if tpl_path.exists():
            import template_extractor
            ext = template_extractor.extract_template_from_excel(tpl_path.read_bytes(), tpl_path.name)
            v = ext["validation"]
            self.assertEqual(v["compared_count"], 22)
            self.assertEqual(v["within_3pct"], 22)
            self.assertLessEqual(v["median_abs_pct"], 0.5)

    def test_37_3d_carton_packer_accuracy_and_api(self) -> None:
        """3D Extreme-Point carton packer produces valid non-overlapping flat layouts and serves HTTP API."""
        import carton_packer

        seeds = presets.get_seed_projects()
        std_proj = copy.deepcopy(seeds[0])
        calc_res = calc_engine.calculate_project(std_proj, include_batch_procurement=False)
        mats = std_proj["materials"]
        pkg_cfg = std_proj["config"]["packaging"]
        curr = calc_res["currency"]

        for sku_target in ("BFH12", "BFH24", "B12", "B33", "3DB12", "P188424", "W3012"):
            row = next(r for r in calc_res["rows"] if r["sku"] == sku_target)
            res = carton_packer.optimize_carton_for_sku(
                row, pkg_cfg, mats, curr["base_currency"], curr["divisor"],
                options={"opt_goal": "lock_footprint", "assembled_front": True, "include_hw": True, "epe_mm": 1.5},
            )
            pls = res["placements"]
            il = res["interior"]["l_mm"]
            iw = res["interior"]["w_mm"]
            ih = res["interior"]["h_mm"]
            self.assertGreater(len(pls), 5)
            self.assertGreater(res["weights"]["gross_kg"], 5.0)
            # Verify bounds, flat orientation, zero 3D AABB overlaps, and physical support (no floating slabs)
            for i, a in enumerate(pls):
                self.assertGreaterEqual(a["x"], -0.01)
                self.assertGreaterEqual(a["y"], -0.01)
                self.assertGreaterEqual(a["z"], -0.01)
                self.assertLessEqual(a["x"] + a["eff_l"], il + 0.1)
                self.assertLessEqual(a["y"] + a["eff_w"], iw + 0.1)
                self.assertLessEqual(a["z"] + a["eff_t"], ih + 0.1)
                if a["z"] > 0.5:
                    has_support = any(
                        abs((b["z"] + b["eff_t"]) - a["z"]) <= 2.5
                        and min(a["x"] + a["eff_l"], b["x"] + b["eff_l"]) > max(a["x"], b["x"]) + 1e-3
                        and min(a["y"] + a["eff_w"], b["y"] + b["eff_w"]) > max(a["y"], b["y"]) + 1e-3
                        for j, b in enumerate(pls)
                        if j != i
                    )
                    self.assertTrue(has_support, f"{sku_target} floating piece: {a['part']} @ z={a['z']}")
                for b in pls[i + 1 :]:
                    ov_x = min(a["x"] + a["eff_l"], b["x"] + b["eff_l"]) > max(a["x"], b["x"]) + 1e-3
                    ov_y = min(a["y"] + a["eff_w"], b["y"] + b["eff_w"]) > max(a["y"], b["y"]) + 1e-3
                    ov_z = min(a["z"] + a["eff_t"], b["z"] + b["eff_t"]) > max(a["z"], b["z"]) + 1e-3
                    self.assertFalse(ov_x and ov_y and ov_z, f"{sku_target} overlap: {a['part']} vs {b['part']}")

        bfh24_row = next(r for r in calc_res["rows"] if r["sku"] == "BFH24")
        bfh24_res = carton_packer.optimize_carton_for_sku(
            bfh24_row, pkg_cfg, mats, curr["base_currency"], curr["divisor"],
            options={"opt_goal": "lock_footprint", "assembled_front": True, "include_hw": True, "epe_mm": 1.5},
        )
        self.assertLessEqual(bfh24_res["optimal_box"]["box_h_mm"], 160.0)
        self.assertGreaterEqual(bfh24_res["stats"]["fill_ratio_pct"], 60.0)

        # min_volume CBM <= lock_footprint CBM and low max_weight triggers warning
        b12_row = next(r for r in calc_res["rows"] if r["sku"] == "B12")
        res_lock = carton_packer.optimize_carton_for_sku(
            b12_row, pkg_cfg, mats, curr["base_currency"], curr["divisor"], options={"opt_goal": "lock_footprint"}
        )
        res_minv = carton_packer.optimize_carton_for_sku(
            b12_row, pkg_cfg, mats, curr["base_currency"], curr["divisor"], options={"opt_goal": "min_volume", "max_weight_kg": 5.0}
        )
        self.assertLessEqual(res_minv["optimal_box"]["outer_cbm"], res_lock["optimal_box"]["outer_cbm"])
        self.assertTrue(res_minv["weights"]["overweight"])

        # HTTP POST /api/projects/proj_std_framed/sku/2/pack-carton (B12)
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pack.db"
            quote_server.init_db(db)

            class IsolatedHandler(quote_server.QuoteHandler):
                db_path = db

            orig_pwd = quote_server.ACCESS_PASSWORD
            quote_server.ACCESS_PASSWORD = ""
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), IsolatedHandler)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            conn = None
            try:
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                body = json.dumps({"options": {"opt_goal": "lock_footprint", "epe_mm": 1.5}}).encode("utf-8")
                conn.request("POST", "/api/projects/proj_std_framed/sku/2/pack-carton", body=body, headers={"Content-Type": "application/json"})
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, 200)
                self.assertTrue(data["ok"])
                self.assertEqual(data["pack"]["sku"], "B12")
                self.assertGreater(data["pack"]["optimal_box"]["box_h_mm"], 80.0)
            finally:
                if conn is not None:
                    conn.close()
                srv.shutdown()
                srv.server_close()
                quote_server.ACCESS_PASSWORD = orig_pwd

    def test_38_dual_backend_db_store_backup_and_optimistic_lock(self) -> None:
        """Multi-backend db_store URL parsing, optimistic locking (HTTP 409), backup/restore & migration."""
        import db_store

        # 1. URL backend detection, password masking & SQL placeholder adaptation
        self.assertEqual(db_store.detect_backend(Path("/tmp/x.db")), "sqlite")
        self.assertEqual(db_store.detect_backend("sqlite:///tmp/x.db"), "sqlite")
        self.assertEqual(db_store.detect_backend("postgresql://u:secret@db.host:5432/quote"), "postgresql")
        self.assertEqual(db_store.detect_backend("postgres://u:secret@db.host/quote"), "postgresql")
        self.assertEqual(db_store.detect_backend("mysql://u:secret@127.0.0.1:3306/quote"), "mysql")
        self.assertEqual(db_store.detect_backend("mysql+pymysql://u:secret@127.0.0.1/quote"), "mysql")
        masked = db_store.mask_target("postgresql://admin:TopSecret123@10.0.0.5:5432/sj_quote")
        self.assertNotIn("TopSecret123", masked)
        self.assertIn("***@10.0.0.5:5432/sj_quote", masked)
        self.assertEqual(db_store._adapt_sql("SELECT * FROM projects WHERE id = ?", "postgresql"), "SELECT * FROM projects WHERE id = %s")
        self.assertEqual(db_store._adapt_sql("SELECT * FROM projects WHERE id = ?", "mysql"), "SELECT * FROM projects WHERE id = %s")
        self.assertIn("LONGTEXT", db_store._ddl_statements("mysql")[0])
        self.assertIn("ON DUPLICATE KEY UPDATE", db_store._upsert_project_sql("mysql"))
        self.assertIn("ON CONFLICT(id) DO UPDATE", db_store._upsert_project_sql("postgresql"))

        # 2. Optimistic locking (HTTP 409) + Backup / Restore / SQLite->SQLite migration
        with tempfile.TemporaryDirectory() as td:
            db1 = Path(td) / "src.db"
            db2 = Path(td) / "dst.db"
            db_store.init_db(db1)
            db_store.save_template(
                {"name": "容灾模板", "source_project_id": "proj_std_framed"},
                db1,
            )

            class IsolatedHandler(quote_server.QuoteHandler):
                db_path = db1

            orig_pwd = quote_server.ACCESS_PASSWORD
            quote_server.ACCESS_PASSWORD = ""
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), IsolatedHandler)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            conn = None
            try:
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                conn.request("GET", "/api/health")
                hr = conn.getresponse()
                hdata = json.loads(hr.read().decode("utf-8"))
                self.assertEqual(hr.status, 200)
                self.assertEqual(hdata["backend"], "sqlite")
                self.assertGreaterEqual(hdata["projects_count"], 5)
                self.assertEqual(hdata["templates_count"], 1)

                # Consecutive PUT with valid expected_updated_at succeeds; stale timestamp triggers 409
                p0 = db_store.load_project("proj_std_framed", db1)
                assert p0 is not None
                stale_ts = p0["updated_at"]
                put_ok = json.dumps({
                    "name": p0["name"],
                    "customer_code": "STD-LOCK1",
                    "expected_updated_at": stale_ts,
                }).encode("utf-8")
                conn.request("PUT", "/api/projects/proj_std_framed", body=put_ok, headers={"Content-Type": "application/json"})
                r1 = conn.getresponse()
                d1 = json.loads(r1.read().decode("utf-8"))
                self.assertEqual(r1.status, 200)
                self.assertNotEqual(d1["project"]["updated_at"], stale_ts)

                # Retry with old stale_ts -> HTTP 409 conflict
                put_stale = json.dumps({
                    "name": p0["name"],
                    "customer_code": "STD-STALE",
                    "expected_updated_at": stale_ts,
                }).encode("utf-8")
                conn.request("PUT", "/api/projects/proj_std_framed", body=put_stale, headers={"Content-Type": "application/json"})
                r2 = conn.getresponse()
                d2 = json.loads(r2.read().decode("utf-8"))
                self.assertEqual(r2.status, 409)
                self.assertTrue(d2["conflict"])

                # Force overwrite bypasses conflict check -> HTTP 200
                put_force = json.dumps({
                    "name": p0["name"],
                    "customer_code": "STD-FORCED",
                    "expected_updated_at": stale_ts,
                    "force_overwrite": True,
                }).encode("utf-8")
                conn.request("PUT", "/api/projects/proj_std_framed", body=put_force, headers={"Content-Type": "application/json"})
                r3 = conn.getresponse()
                d3 = json.loads(r3.read().decode("utf-8"))
                self.assertEqual(r3.status, 200)
                self.assertEqual(d3["project"]["customer_code"], "STD-FORCED")

                # Backup endpoint -> JSON snapshot -> restore replace into clean db via API
                conn.request("GET", "/api/admin/backup")
                rb = conn.getresponse()
                snap = json.loads(rb.read().decode("utf-8"))
                self.assertEqual(rb.status, 200)
                self.assertEqual(len(snap["custom_templates"]), 1)

                # Migrate db1 -> db2 directly via db_store.migrate_database
                mig = db_store.migrate_database(db1, db2, mode="replace")
                self.assertTrue(mig["ok"])
                self.assertEqual(mig["templates_imported"], 1)
                loaded_dst = db_store.load_project("proj_std_framed", db2)
                self.assertIsNotNone(loaded_dst)
                self.assertEqual(loaded_dst["customer_code"], "STD-FORCED")

                # Restore endpoint round-trip
                conn.request(
                    "POST",
                    "/api/admin/restore",
                    body=json.dumps({"mode": "replace", "backup": snap}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                rr = conn.getresponse()
                rd = json.loads(rr.read().decode("utf-8"))
                self.assertEqual(rr.status, 200)
                self.assertEqual(rd["templates_imported"], 1)
            finally:
                if conn is not None:
                    conn.close()
                srv.shutdown()
                srv.server_close()
                quote_server.ACCESS_PASSWORD = orig_pwd


if __name__ == "__main__":
    unittest.main(verbosity=2)
