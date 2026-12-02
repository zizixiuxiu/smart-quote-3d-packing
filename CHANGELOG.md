# 更新日志 (Changelog)

本文件记录工程单整柜快速报价工作台（`quote-system`）每次版本更新的功能改动、接口/引擎调整与校验结果，所有改动均与 Git 提交说明保持一一对应。

---

## [v1.5.0] - 2026-11-28

### 内置开源 3D 极点纸箱智能排箱器与交互式 3D 装箱视图
- **纯 Python 橱柜平装 3D 排箱与寻优引擎 (`carton_packer.py`, `quote_server.py`)**：
  - 基于 MIT 协议 3D Extreme-Point 启发式算法自研轻量纯 Python 引擎（零外部重依赖），结合橱柜平装工艺约束：严格锁定板件水平 0°/90° 平放（禁止竖插）、按部件承重优先底部重板 (`loadbear`)、重力落位 + 底部支撑面积稳定性校验（`≥45%`）、可调每件珍珠棉垫厚 / 四周留边 / 箱高加厚，并支持成品整装前框门抽或全散件平放两种装法，同时计入滑轨与五金包占空。
  - 支持「锁最大板底面(最低箱高)」与「全局多底面求最小 CBM」双模式寻优、自动估算单箱毛重（含纸箱皮重 `0.90kg/m²`）与超限重拆分预警（默认 `28kg`）。
  - 新增后端接口 `POST /api/projects/<id>/sku/<idx>/pack-carton`，支持传入未保存草稿实时重算最优箱规、CBM 与包材费差额对比。
- **单柜拆单弹窗第 4 页签「纸箱智能排箱 (3D)」(`index.html`)**：
  - 支持参数实时重算、最优箱规 vs 当前箱规 KPI 对比卡片（箱规、`CBM`、包材费、估算毛重与填充率）。
  - 内置交互式 `<canvas>` 3D 立体装箱图：支持左键拖拽旋转视角、`Z轴层间展开` 滑块、按分部着色（前框/门抽/柜体/抽盒/五金）以及图表与右侧部件坐标清单双向悬停高亮定位。
  - 支持一键 **「采用此最优箱规 (回填报价)」** 直接写入该柜 `custom_box` 并同步重算报价总表与海运体积，同时优化顶栏计价口径名称为专业术语（**「单柜定额计价」** / **「整单排板核价」**，commit `0a79d7d`）。
- **测试与浏览器验收 (`test_quote_system.py`, `test_excel_parity.py`)**：
  - 新增 `test_37_3d_carton_packer_accuracy_and_api` 验证多款典型有框/高柜 3D 无重叠、边界合法、多底面求最小 CBM 与 `/pack-carton` 接口返回；`node --check` 返回 `0`，**46/46** 回归测试全量通过。
  - 浏览器实测 `http://127.0.0.1:8792` 对 `B12` 实测：「锁底面」最优箱规 `898×630×127mm`（`0.085 m³`），「最小 CBM」最优箱规 `898×690×109mm`（`0.081 m³`，省 `0.009 m³`），一键回填 + 重载持久化 + 重置恢复正常，0 报错。

## [v1.4.0] - 2026-11-28

### 标准有框母版默认落地、两大母版复制微调体系与异形柜手工 BOM 录入
- **标准有框柜默认母版 (`presets.py`, `quote_server.py`)**：
  - 按最新《常规有框柜报价模板》建立规范预设 `framed_standard_vn` 与首行默认项目 `proj_std_framed`（**标准母版① — 常规有框柜报价模板（整数mm/+15榫）**），覆盖 `BFH12`~`W2442` 全部 **22 款常规有框型号**，并与现有无框母版 `proj_xz_frameless`（**标准母版②**）共同构成两大基准母版；首次启动及已有 SQLite 数据库均自动置顶默认打开。
- **英寸整数取整与结构细则扩展 (`calc_engine.py`, `excel_io.py`, `template_extractor.py`)**：
  - 新增 `tier1.round_inch_to_mm`（按 Excel `ROUND(in*25.4, 0)` 先取整至整数毫米再计算全套部件），支持 `+15mm*2 = +30mm` 前框加榫、`deduct_back_t_on_tb_shelf`（顶底板/层板扣除背板 5mm）、`tall_has_mid_partition`（高柜固定中隔板）、`back_v_str_base_only`（背竖/背横拉条分布规则）、`drawer_mid_stile_w_mm = 66`、`wall_conn_fixed` 及 `drawer_box_min_drawers = 2`（双抽以上立面叠层加高纸箱 `155mm`）。
  - 修复 `excel_io.py` 双套 W/H/D 表头列覆写问题（保留首个英寸列）；升级 `template_extractor.py` 对整数 mm 取整、`G4+15*2` 加榫公式、`前框中柱` 宽高、抽盒 `66mm` 中立柱与纸箱 `J=G+15` 高度的自动识别，实测《常规有框柜报价模板》**22/22（100%）** 误差 ≤ 3%（中位误差 **0.06%**、最大 **0.10%**）。
- **两大母版快捷复制与异形手工 BOM 工作台 (`index.html`, `calc_engine.py`, `quote_server.py`)**：
  - 顶部栏新增「复制当前新建」快捷按钮，新建项目下拉置顶「★ 两大标准母版」，并在左侧步骤条开放 `英寸转毫米取整` 与 `横框加榫总长 (mm)` 配置项（完整保留页面既有 favicon 设置）。
  - `#bom-dialog` 新增第 3 页签 **「异形/手工部件录入」**：支持「自动公式 / 在公式基础上追加 / 纯手工接管本柜 BOM」、一键「从当前公式带出全部件初始化」、逐行编辑 `分部 / 部件名 / 材质或五金 / L×W×T / 数量 / 六面油漆或四边封边(+120mm)` 及「手工指定纸箱内尺寸 (mm)」，未知命名异形 SKU 可直接手工录入全套部件并按模板出材率、人工率、利润率与汇率实时核算报价，刷新重载持久化正常。
- **回归测试与实测验证 (`test_quote_system.py`, `test_excel_parity.py`)**：
  - 新增 `test_36_standard_framed_master_template_and_custom_bom` 固化 22 款有框母版单价/体积对账及手工 BOM 追加/接管+手工纸箱测试；`node --check` 退出码 `0`；`test_quote_system.py`（9 项）+ `test_excel_parity.py`（36 项）共 **45/45** 全量通过，浏览器端到端实测 0 报错。

## [v1.3.10] - 2026-11-23

### 修复公式模板提取器高柜中横宽度被烤箱饰板误污染的回退
- **严格限定前框中横提取范围 (`template_extractor.py`)**：
  - 将 `前框`「中横」宽度采样收紧为合理结构宽度区间 `25mm ~ 100mm` 并剔除 `OC*`（烤箱电器装饰框，如 `SS` 表 `OC3390/OC3396` 的 `188mm` 门板中横），防止高柜/单身立柱中横 `tall_mid_rail_w_mm` 被大块装饰饰板拉偏导致高柜虚高。
  - 同步补充高柜（`TU` / `TP` / `PC` / `P*`）在「前框上下横」`qty >= 3` 时自动回落沿用 `rail_w_mm`（如 `SS` `38mm`）的兜底逻辑，保留 `S客户` `50mm` 高柜/微波炉中横提取准确性。
- **全量回归与跨版本对账 (`test_excel_parity.py`)**：
  - 在 `test_28_template_extractor_white_shaker_and_ss` 固化断言：`tall_mid_rail_w_mm == 38.0`、`within_3pct >= 131`、`median_abs_pct <= 1.35`。
  - 实测 `SS Pricing-KCD` 恢复至 `131/207 ≤3%` / `143/207 ≤5%` / 中位 `1.31%`；`S客户` 保持 `81/87 ≤3%`（标准柜 **76/76 = 100%**，中位 `0.00%`）；`White Shaker` `40/40 ≤3%`（中位 `0.05%`）；`贡总` `199/242 ≤3%`（中位 `0.79%`）；全量 **44/44** 测试通过。

## [v1.3.9] - 2026-11-23

### 聚焦标准柜精准度与异形/特殊柜型全链路提醒机制
- **异形/特殊柜型分类器与核对追踪 (`calc_engine.py`, `template_extractor.py`)**：
  - 在 `calc_engine.py` 新增 25 类异形/特殊原型提示映射 `IRREGULAR_ARCHETYPE_WARNINGS` 与 `get_irregular_warning()`，覆盖转角/盲角/斜角柜（`base_blind` / `base_lazysusan*` / `base_corner_er` / `sink_corner` / `wall_blind` / `wall_corner` / `wall_diag`）、微波炉/烤箱/炉灶/农场盆特型柜、多列组合浴室柜以及酒格/酒杯架/立柱/悬空层板等特种装饰件；标准地/吊/高/浴室柜及常规挡板配件保持零误报。
  - `calculate_project()` 为每行输出 `is_irregular`、`irregular_tag`、`irregular_reason`、`irregular_verified`，并在 `summary` 汇总 `irregular_count` 与 `irregular_unverified_count`。
  - `template_extractor.py` 对账检验结果拆分标准柜与异形柜统计（`irregular_count`、`irregular_skus`、`standard_compared_count`、`standard_within_3pct`）并在抽样明细标注异形提示；实测 `S客户---白橡虎斑文三件套报价.xlsx` 中 **76/76（100%）标准柜误差均 ≤3%**，11 款异形柜（`BBC*` / `BLS36` / `WER*` / `WCD*` / `WMW*`）均被准确标出提醒人工复核。
- **工作台异形提醒徽标、快捷筛选与 BOM 核对开关 (`index.html`)**：
  - 顶部状态台账 `#ld-health` 新增可点击徽标 `异形待核 N 款`（全部核对后转为绿色 `异形已核 N 款`），点击一键切换总表异形筛选。
  - `① 导入与报价总表` 状态筛选新增「异形柜 (全部)」与「异形·待核对」；SKU 单元格展示紧凑琥珀色分类角标（如 `异形·盲角地柜`），悬停显示需核对的具体结构理由，点击直接打开单柜 `#bom-dialog`。
  - `#bom-dialog` 顶部针对异形柜展示专属琥珀色警示横幅与「标记已核对 / 取消已核对」一键按钮并实时持久化到 SQLite；`saveProjectNow()` 保存时自动剥离只读推导字段、仅持久化核对标记。
  - `② 调参与联动透视` 列表新增「选异形」快捷勾选按钮与行内 `异形`/`异形已核` 标识；`#template-dialog` 公式模板校验弹窗同步显示标准柜命中率与异形待核 SKU 清单。
- **回归测试与实测 (`test_excel_parity.py`)**：
  - 新增 `test_35_irregular_cabinet_warnings_and_verification` 验证标准/异形分类、手动核对计数变化及 `S客户` 模板对账拆分统计；`node --check` 退出码 `0`；`test_quote_system.py` **8/8** + `test_excel_parity.py` **36/36** = **44/44** 全量通过；浏览器实测 `http://127.0.0.1:8792/eg` 与 `/` 过滤、BOM 横幅、「标记已核对」重载持久化/取消恢复及「选异形」全部正常，0 报错。

## [v1.3.8] - 2026-11-23

### 纯三件套公式模板智能识别、低出材实木与窄边 Shaker 对齐
- **通用 SKU 解析与表格备注扩展 (`sku_parser.py`, `excel_io.py`, `calc_engine.py`)**：
  - `sku_parser.py` 新增支持三件套 `-F`（如 `TU1884-F`..`TU3096-F`、`OCU3384-F`..`OCU3396-F`）、浴室 `VH`（如 `VDB12VH`、`VSB24VH`）、无横杠盲角地柜 `BBC3942`/`BBC4245`、转角斜切吊柜 `WCD2430`..`WCD2442` 以及微波炉吊柜 `WMW3030`..`WMW3042`。
  - `excel_io.py` 支持备注「上下单门」正确锁定上下单扇门，不再误覆写全高 `P1884` 等「上下双门」规则。
  - `calc_engine.py` 补全 `wall_mw` 前件门扇分区分格（扣除 18" 微波炉敞口）与可配置的 `tall_mid_rail_w_mm` 高柜/微波炉前框中横宽度。
- **纯三件套、低出材实木（25%）与窄边 Slim Shaker 自动提取 (`template_extractor.py`)**：
  - 按工作簿实际存在的公式页签自动配置 6 大核算模块开关（缺少《柜体》《抽盒》《五金》页签时自动关闭对应模块并在汇总摘要明确标示）；`_find_mat_entry(..., board_only=True)` 严格排除油漆/包材/封边行避免误匹配。
  - `_parse_yield_from_sheet()` 与 `报价材料` 出材率提示下探至 `0.10`（10%），同时识别跨页签引用（如 `门抽` 实木边码引用 `前框!$Q$2` 的 `0.25` 出材率）；提取结果仍可在「单价库」或左侧栏随时手改调整。
  - 新增纯前框净高（不扣踢脚线 `toe_kick_h_mm = 0`）、窄边 `Slim Shaker` 门抽参数（如 `19×20mm` 门框、`8mm` 榫深、`7mm` 入槽、`16mm` 门芯涂装厚、`178mm` 上抽高、`6mm` 门抽横缝、全宽单抽不拆分）、`前框` 高柜中横宽、`front_box_h_mm`（`55mm`）薄纸箱及《纸箱》CBM 自动对账提取。
- **全量回归与 S 客户白橡虎斑纹三件套对账 (`test_excel_parity.py`)**：
  - 新增 `test_34_s_customer_front_kit_slim_shaker_template_parity`：导入 `S客户---白橡虎斑文三件套报价.xlsx` 全量 **87/87** 有价 SKU 识别（`0` 未识别）、**`81/87`（93.1%）误差 ≤3%**、**`83/87`（95.4%）≤5%**、**中位绝对误差 `0.00%`**（56+ 款核心地/吊/三抽柜精确到 `\$0.00`）。
  - 全量测试套件：`test_quote_system.py` **8/8** + `test_excel_parity.py` **35/35** = **43/43** 全数通过，White Shaker（`0.05%` 中位误差）/ SS（`1.71%` 中位误差）/ 贡总（`0.79%` 中位误差）零回退。

## [v1.3.7] - 2026-11-23

### 第 1 层性能优化：跨国低带宽瘦身、Gzip/HTTP 1.1、2D 排板缓存与裁板图按需加载
- **2D 排板有界 LRU 缓存 (`nesting_engine.py`)**：
  - 在 `nest_board_parts()` 引入线程安全有界 LRU 缓存（`_NEST_CACHE`，容量 `256`，新增 `clear_nesting_cache()`），按规范化 `nesting_cfg` 与零件分组元组精准命中复用。
  - 修改利润率、汇率、人工、五金、包装等非排板参数或运行 `preview_impact` 调参试算时免于重复全量排板，85 行模拟大单 `preview_impact` 耗时由 **`1,539.5ms`** 降至 **`21.17ms`**（热计算提速 **~72.7 倍**），整单重算热命中降至 **`2.56ms ~ 10.20ms`**。
- **单行 BOM 弹窗轻量直算 (`calc_engine.py`, `quote_server.py`)**：
  - `calculate_project()` 新增只读关键字参数 `include_batch_procurement: bool = True`（`lg_batch` 口径自动保持计算）；`GET /api/projects/<id>/sku/<idx>/bom` 在非 `lg_batch` 下跳过整单 2D 排板，热路径仅 **`1.87ms ~ 7.37ms`**。
- **HTTP/1.1 长连接、Gzip 压缩、`ETag` 304、SQLite WAL 与响应体瘦身 (`quote_server.py`)**：
  - `QuoteHandler` 启用 `protocol_version = "HTTP/1.1"`、SQLite `WAL` (`synchronous=NORMAL`)、紧凑 JSON + 动态 Gzip 压缩（`>=1KB` 自动压缩）；`index.html` 内置内存级预压缩与 `ETag` / `If-None-Match` (`304 Not Modified`) 校验（首次 **`385.2 KB → 89.1 KB`**，刷新 **`0 KB`**）。
  - `_slim_calc_result()` 从主接口（`/api/bootstrap`、`GET/PUT /api/projects/<id>`、`/import`）剥离仅用于裁板图页签的 `nesting_patterns` 坐标明文（保留汇总 `pattern_count`、`actual_sheets`、`budget_sheets`），新增按需接口 `GET /api/projects/<id>/boards/<mat_id>/patterns`；Excel 与 HTML 排板导出接口保持完整全量数据不变：
    - `proj_xz_frameless`（33 行）：`1,206.4 KB` → **`15.8 KB`**（**76.5 倍**瘦身）
    - `proj_lg_axon`（22 行）：`3,128.4 KB` → **`12.5 KB`**（**249.5 倍**瘦身）
    - 85 行模拟大单：`6,746.2 KB` → **`15.3 KB`**（**442.0 倍**瘦身）
- **前端按需加载、防抖保护与过期请求取消 (`index.html`)**：
  - 「③ 整单板材与备料 → `2. 大板开料排板图`」切换为按 `mat_id` 懒加载并按 `project_id + updated_at + calcVersion + mat_id` 分版本缓存，并在保存/导入/切换项目时自动失效清理。
  - 保存防抖调优为 `450ms` 并加入 `saveSeq` 防乱序回写；调参试算防抖调优为 `320ms` 并引入 `AbortController` 自动取消过期未完成请求。
- **回归测试与实测 (`test_quote_system.py`, `test_excel_parity.py`)**：
  - 新增 `test_nesting_lru_cache_hit_and_invalidation`、`test_calculate_project_skip_batch_procurement`、`test_http_gzip_etag_keepalive_and_lazy_patterns`。
  - `node --check` 退出码 `0`；`test_quote_system.py` **8/8** 与 `test_excel_parity.py` **34/34**（合计 **42/42**）全量通过；`http://127.0.0.1:8792/` 浏览器实测总表、`W2418` 单行拆单、多材质排板图懒加载切换、木纹/素色重算刷新与调参试算撤销全部正常，0 报错。

## [v1.3.6] - 2026-11-23

### 对齐《报价大致计算公式.xlsx》4 种通用纸箱展开公式与最长边排序规则
- **校准 4 种标准纸箱展开面积公式 (`calc_engine.py`, `presets.py`, `template_extractor.py`)**：
  - 在 `_calc_packaging()` 入口强制执行纸箱三维通用规范「最长边作 `L`、次长边作 `W`」，返回字段新增 `carton_m2`。
  - 严格对齐通用公式表后 4 项（前 4 项板材 `m²` / 实木 `m³` / 油漆 6 面 / 封边损耗 `+120mm` 原已 100% 一致，保持不动）：
    - **天地盖 (`lid_tray`)**：`(L + 2H + 50) × (W + 2H + 50) × 2 / 10⁶`（示例 `600×400×120` 精确得 `1.2282 m²`）
    - **中封箱 (`center_seal`)**：`(L + 2H + 50) × (2W + 2H + 50) / 10⁶`（示例精确得 `0.9701 m²`）
    - **侧封箱 (`side_flap`)**：`(L + 2H + 50) × (2W + 3H + 50) / 10⁶`（示例精确得 `1.0769 m²`；兼容历史表 `+60` 余量得 `1.0858 m²`）
    - **A1 卡通箱 (`a1_carton`)**：`(L + W + 80) × 2 × (W + H + 50) / 10⁶`（示例精确得 `1.2312 m²`）
  - 将 6 套历史标杆预设（EG / 工程单 / ASSEMBLED / White Shaker / SS / 贡总）由旧 `center_seal` 标签更正为实际对应的 `side_flap` + `carton_w_allow_mm: 60.0`，确保已有标杆报价 0 偏差；用户手动切选或单柜覆写盒型时自动清除历史 `+60`，切回纯正通用 `+50` 公式。
  - `template_extractor._detect_carton_style_from_formula` 新增自动识别导入工作表《纸箱》列算式对应盒型与 `+50/+60` 余量。
- **前端 4 选 1 卡片与单柜独立配置 (`index.html`)**：
  - 全局底盘与「② 调参与联动透视」步骤 `7.包装` 由 3 选 1 升级为 2×2 四宫格卡片（天地盖 / 中封箱 / 侧封箱 / A1 卡通箱 + 直接标注展开公式），`#bom-dialog`「单柜独立参数配置」下拉框同步补齐 `A1 卡通箱`。
- **回归测试与实测 (`test_excel_parity.py`)**：
  - 新增 `test_33_universal_carton_formulas_and_dim_ordering` 验证 4 种公式数值、`600×400` / `400×600` 长宽自动规范化、单柜 `carton_style` 覆写及提取器公式自动识别；`node --check` 与 **39/39** 全量测试通过；`http://127.0.0.1:8792/` 实测 `W2418` 试算 `A1 卡通箱`（`+$0.36`）/ `天地盖`（`+$0.33`）联动与撤销还原全部正常，0 报错。

## [v1.3.5] - 2026-11-23

### 材质厚度自动默认与单柜/批量/全局手工覆写闭环
- **选择 `<N>mm` 板材自动默认填充/提示对应厚度，同时支持任意手工修改 (`calc_engine.py`, `index.html`)**：
  - **全局底盘向导**：新增 `inferMatThicknessMm()`，在 `2.前框` / `3.门板` / `4.抽屉` / `5.柜体` 切换带 `<数字>mm` 前缀的材质（如 `12mm双贴红橡木皮MDF`、`15mm指接板`）时，自动将对应厚度输入框默认值同步为该规格厚度（例如 `12`），用户可继续直接手改覆盖为任意厚度。
  - **② 调参与联动透视 & `#bom-dialog` 单柜独立参数配置**：补全 `door_t_mm`（门板/门边厚）、`door_panel_t_mm`（门芯板厚）、`drawer_side_t_mm`（抽侧/抽堵厚）、`drawer_bottom_t_mm`（抽底厚）、`side_t_mm`（柜体板厚）、`back_t_mm`（背板厚）可选覆写框；选中 `12mm` 材质后灰字默认即时提示 `12` 并按 `12mm` 试算，手填任意值（如 `5`）则绝对优先覆盖自动推断。
  - **后端兜底优先顺序 (`calc_engine.py`)**：在 `_resolve_row_configs()` 补全 `side_t_mm` / `back_t_mm` / `drawer_side_t_mm` / `drawer_bottom_t_mm` / `door_t_mm` / `door_panel_t_mm` 显式覆写字段并严格保持「手填厚度 > 材质名称自动推断 > 全局默认值」优先级。
- **回归测试与实测 (`test_excel_parity.py`)**：
  - 扩展 `test_32_unit_matching_thickness_sync_and_bom_export` 覆盖手填 `door_panel_t_mm=5.0`、`door_t_mm=22.0`、`side_t_mm=18.0`、`back_t_mm=9.0` 优先级覆写；`node --check` 与全量 **38/38** 单元测试通过；`http://127.0.0.1:8792/` 实测 `W2418` 切 `12mm双贴红橡木皮MDF` 默认 `12mm`、手改 `5mm` 即时联动 `341.2×189.3×5 ×2`，0 错误。

## [v1.3.4] - 2026-11-23

### 实时回显勾选框、SKU 批量删除与平方/立方单位一致性闭环
- **「半成品尺寸链实时回显」升级为复选框 (`index.html`)**：
  - 将步骤 `1.结构` → `半成品尺寸链实时回显` 中 7 个区块（`前框半成品`、`门板半成品`、`抽面半成品`、`抽盒半成品`、`柜体半成品`、`五金配件`、`纸箱包装`）的包含切换由 `<select>` 下拉升级为紧凑复选框（`☑ 包含 / ☐ 不含`）；批量选中多柜设置不一时支持原生 `indeterminate` 半选状态并标记「混合」，取消勾选同步置灰划线并联动顶部向导步骤跳过标识（`is-skip`），保留「仅三件套 / 全含」快捷预设。
- **双视图 SKU 行多选与批量删除 (`index.html`)**：
  - **`① 导入与报价总表`（全 3 种报价模式均支持）**：表格首列新增多选复选框（含表头当前筛选行全选/反选与 `Shift` 连选），工具栏在选中 `>=1` 行时显现红色二次确认按钮「`删除已选 (N)` → `确认删除 N 行?`」，一键清理选中行并同步重算保存。
  - **`② 调参与联动透视` → `1. 勾选型号列表`**：复用已有的复选框集合新增「`选待补尺寸`」快捷勾选与红色二次确认按钮「`删除已选 (N)` → `确认删除 N 款?`」，删除时自动清理草稿并恢复一致索引。
- **平方(`m²`) / 立方(`m³`) 单位自动匹配、拆单透显与切换联动 (`template_extractor.py`, `calc_engine.py`, `excel_io.py`, `index.html`)**：
  - **模板提取单位自动识别 (`template_extractor.py`)**：`报价材料` 扫描新增 `_detect_mat_unit()` 覆盖 `立方 / m³ / m3 / CBM / 方` 与 `平方 / ㎡ / m2 / 张`（保留 `/1.22/2.44` 单片折算防误判阈值守卫），右侧 `E/F` 列不再硬编码 `m2`；并新增 `_detect_sheet_formula_unit()` 扫描 `前框`/`门抽`/`柜体`/`抽盒` 计算式中的 `/10^9` (`1000000000`) 与 `/10^6` (`1000000`) 分母交叉校验，自动同步修正 `m2`/`m3` 与 `board`/`wood` 分类。
  - **单柜材质覆写自动同步板厚 (`calc_engine.py`)**：在 `_calc_part_cost()` 与 `_calc_hardware()` 透出 `mat_unit_price` 与 `yield_rate`；`_resolve_row_configs()` 在单行显式覆写板材材质（如 `door_panel_mat_id = 12mm双贴红橡木皮MDF`）且未手填厚度覆写时，自动同步对应部位厚度 `T(mm)`。
  - **拆单明细 & Excel 导出单位对齐 + 单价库 `m²↔m³` 切换 (`index.html`, `excel_io.py`)**：`#bom-dialog` 将原「`净面积m²`」升级为「`计价用量 (单位)`」，实木件直接标注 `0.0011 m³ [立方]`、板材标注 `0.0579 m² [平方]` 并在用量与材料费单元格鼠标悬停展示完整公式（`长×宽×厚×件数÷10⁹ ÷ 利用率 × 单价`）；联动透视瀑布说明补充 `m²/m³`；`#materials-dialog` 板材/实木页签支持直接下拉切换 `m² (平方) ↔ m³ (立方)` 并实时联动 `大板张价` 输入框；`excel_io._write_bom_detail_sheet` 扩展至 19 列补齐「`计价单位`」「`净体积m³`」「`毛用量`」。
- **回归测试 (`test_excel_parity.py`)**：
  - 新增 `test_32_unit_matching_thickness_sync_and_bom_export`，覆盖提取器 `m²/m³` 识别与公式交叉校验、单位切换联动成本与 LG 整单采购（`m³ ↔ 张`）、`12mm` 芯板材质覆写自动同步厚度，以及 19 列 BOM 明细 Excel 导出。

### 校验与提交
- `node --check`（`index.html` 脚本）退出码 `0`；`python3 -m unittest discover -s . -p "test_*.py" -v` **38/38** 全量通过。
- 本地服务 `http://127.0.0.1:8792/`（`/` 与 `/eg`）浏览器端到端实测通过：临时行添加→勾选→二次确认批量删除还原 `33` 行、`半成品尺寸链实时回显` 复选框及 `5.柜体` 置灰联动、`选待补尺寸`、单价库 `m²↔m³` 切换以及 `/eg` `B12` 拆单明细 `m³ [立方]` / `m² [平方]` 悬停公式全数通过；0 控制台报错、0 页面报错、0 HTTP `>=400` 异常。

## [v1.3.3] - 2026-11-21

### 报价模块自由组合与「仅三件套」报价能力
- **「半成品尺寸链实时回显」内置包含开关与置灰联动 (`index.html`)**：
  - 在步骤 `1.结构` 底部的「半成品尺寸链实时回显」表格内扩展为 **7 大核算区块**（`前框半成品`、`门板半成品`、`抽面半成品`、`抽盒半成品`、`柜体半成品`、`五金配件`、`纸箱包装`），每行右侧直接提供「包含 / 不含」下拉开关（同时支持整单默认底盘全局开关与所选型号单款/批量独立覆写，未改项沿用灰字继承回显），并在卡片右上角提供「**仅三件套** / **全含**」快捷操作。
  - 任意模块切为「不含」后，该半成品行即时置灰划线提示「不含（已剔除）」，顶部 7 步向导对应页签（`2.前框`～`7.包装`）同步自动灰显标记（`is-skip`；`7.包装` 仍保留可进入以调人工/利润率）；报价表行内同步展示「仅三件套 / 仅门抽 / 仅柜体 / 不含XX」橙标，无额外繁琐卡片。
- **后端 6 大模块核算开关与五金/薄箱联动 (`calc_engine.py`, `test_excel_parity.py`)**：
  - 在 `_calc_front_kit_for_profile`、`_calc_carcass_and_drawers`、`_calc_hardware`、`_calc_accessory_sku`、`_calc_assembled_accessory_sku`、`_resolve_row_configs` 与 `calculate_project` 接入 `include_frame` / `include_door` / `include_drawer` / `include_carcass` / `include_hardware` / `include_packaging`。
  - 关掉对应木作模块时自动剔除配套五金（关门抽 → 扣铰链/拉手/防撞垫；关抽盒 → 扣滑轨；关柜体 → 扣连接件/层板托/角块/五金包；关总五金 → 全部五金归 0）；只含前件不含柜体抽盒且含包装时，自动切按前件三件套薄箱（`front_box_h_mm`，默认 `50mm`）计算纸箱与 CBM；关闭包装时纸箱费与体积归 `0.000 m³`；全部在 `eg_rough` 与 `lg_batch`（2D 大板排料与采购核算）全链路生效。
  - 新增单元测试 `test_31_module_inclusion_switches_and_front_kit_only`，验证 `B09FH` / `B24` / `3DB24` 的仅三件套模式、`lg_batch` 排料协同、五金半剔除、仅柜体、关包装归零以及 `preview_impact` 只读 diff。

### 校验与提交
- `node --check`（`index.html` 脚本）退出码 `0`；`python3 -m unittest discover -s . -p "test_*.py" -v` **37/37** 全量通过。
- 本地 `http://127.0.0.1:8792/`（`工程单` 项目 `B18` 切有框）实测通过：点选「仅三件套」后 `抽盒`/`柜体`/`五金` 行与顶部 `4.抽屉`/`5.柜体`/`6.五金` 页签同步置灰，五金归 `$0.00`、单柜报价 `$47.86` → `$10.15`、箱体切换为薄箱；关闭 `纸箱包装` 后 CBM 归 `0.000m³`、单价降至 `$7.30`；全局模式 7 行开关正常显示；0 控制台/页面报错、0 HTTP `>=400` 异常。

## [v1.3.2] - 2026-11-20

### 体验改进与前后端逻辑对齐
- **步骤 `3_door` 按柜型动态切换为「3.抽面」或自动跳过 (`index.html`)**：
  - 新增 `hasAnyDoorRows`、`hasAnyFrontFaceRows`、`getWizStepOverrides` 并在 `hasAnyDrawerRows` 补充计入 `drawers_t4`；扩展 `renderWizHeaderHtml` 与 `renderWizNavHtml` 支持按所选柜型动态覆写步骤徽章、阶层标签、标题与材料名称。
  - **纯抽屉无门板柜型（如 `3DB24`、`DB*`）**：当所选型号 `doors + upper_doors === 0` 且含抽屉/假抽时，第 3 步自动切换为 `3.抽面`（卡片标题 `3. 二 · 抽面造型、材质、涂装与封边（沿用门板体系）`，材料标签改为 `抽面整板材质` / `抽面边框 / 芯板材质`），并补充提示条说明左下方「门板半成品」显示为无的同时，本页造型/材质/涂装/封边修改直接作用于抽面。
  - **无门无抽辅料/层板（如 `悬浮层板`、`WF*`、`TK*`）**：非 `panel_door_mat` / `panel_struct` 且既无门扇又无抽面的选中行，`getWizSkipMap` 自动将 `3_door` 标为可跳过（`is-skip`），点击进入时显示黄色跳过提示条。
- **LG 套裁核算与多厂加价/分档利润口径对齐 (`calc_engine.py`, `test_excel_parity.py`)**：
  - 完善 `calculate_lg_batch_procurement()`：对齐 `profit_split_by_drawer`（支持全局配置、单行独立覆写及 `ss_framed` 结构下 `base_full_door` 归入地柜利润档）、`markup_scope == "assembled_wood_pkg"`（仅木作+包装+对应人工加利润、五金及五金人工平加）及 `discount_steps` 折让链。
  - 新增单元测试 `test_30_lg_batch_aligns_drawer_profit_split_and_assembled_scope`，分别验证 `framed_ss_unfinished_vn`（`B24`、`BFH24`、`SB24`、`W3030` 及行级 `profit_split_by_drawer="false"` 覆写）与 `assembled_engineering_cn` 下 `wood_only < assembled_wood_pkg < full_cost` 单价序关系。

### 校验与发布
- `node --check`（`index.html` 脚本）退出码 `0`；`python3 -m unittest discover -s . -p "test_*.py" -v` **36/36** 全量通过。
- 本地服务 `http://127.0.0.1:8792/` 浏览器实测 `3DB24`（`2.前框` 跳过、`3.抽面` 激活与改漆实时联动透视）、`W2418`（`3.门板` 激活、`4.抽屉` 跳过）、`悬浮层板`（`2.前框`/`3.门板`/`4.抽屉` 均标跳过）全部通过，0 控制台/页面报错、0 HTTP `>=400` 异常。

## [v1.3.1] - 2026-11-19

### 体验与参数结构优化 (`index.html`)
- **回归《美式橱柜报价流程思维导图》7 步层级骨架**：
  - 将「整单默认底盘」与「② 所选型号批量/单柜调参」统一重构为贴合业务思维导图的单行 7 步向导：`1.结构`（第一阶层基础配置）→ `2.前框`（第二阶层·一）→ `3.门板`（第二阶层·二）→ `4.抽屉`（第二阶层·三~六，聚合抽面高度、抽面工艺与抽盒尺寸/榫卯/涂装）→ `5.柜体`（第二阶层·七）→ `6.五金`（第二阶层·八）→ `7.包装`（第二阶层·九 · 纸箱/CBM/EPE 与汇率/人工/利税/辅料计价口径）。
  - 完整保留 `v1.3.0` 全部核价与导入能力（公式模板提取/模板库、`1.结构` 在用核心材料单价与出材率速调表、全部贡总/SS/White Shaker 工艺开关、未识别型号手工结构编辑与实时联动透视）。
- **继承默认值「灰字透显、黑字覆盖」(`getInheritedDefaultDisplay`)**：
  - 单柜/批量覆写表、`#bom-dialog`「单柜独立参数配置」及全局可空下拉框不再笼统显示「不改 / 保持原状 / 继承全局」，而是实时解析当前生效的全局数值或材质/规则名称（如 `0.1988 / 0.205`、`0.1935`、`165`、`14 / 12`、`全成本加成 (无框)`、`21寸工程托底阻尼滑轨-DTC` 等）并以浅灰色（`#94A3B8` / `.is-default-val`）展示；仅当多柜现存独立覆写不一时提示 `各柜不一`。
  - 任意字段手工输入数值或选择非默认选项后字体即时转为深色（`var(--ink)`），一眼区分「继承默认」与「手工覆写」。

### 校验与提交
- `node --check`（[index.html](index.html)）退出码 `0`；`python3 -m unittest discover -s . -p "test_*.py" -v` **35/35** 全量通过。
- `1440×900` 桌面端浏览器实测 `http://127.0.0.1:8792/` 全流程通过（7 步向导单行显示、全部页签灰字默认值、改参实时联动透视与一键撤销、模板库打开关闭，0 控制台错误 / 0 HTTP ≥400 错误）。

## [v1.3.0] - 2026-11-19

### 新增能力
- **通用内部核价公式模板提取引擎 (`template_extractor.py`) & 自定义模板库 (`quote_server.py`, `index.html`)**：
  - 支持直接上传带完整计算公式的内部核价 Excel（含 `报价材料` + `汇总` + 各算价页签），自动识别结构体系（有框/无框）、工厂/汇率口径、在用材料单价与出材率、封边/拉条/榫卯/涂装面数、五金配置与固定五金包、纸箱/CBM余量/EPE、辅料损耗系数以及各段人工/利润加成规则。
  - 同步在界面呈现 **9 页签提取摘要卡片** 与 **原表 `汇总` 实时对账校验条**（自动计算解析率、≤3%/≤5% 误差占比、中位绝对误差及抽样对比表）；针对无算价公式的纯数值报价单（如 `W-US QUOTATION(1).xlsx`）给出明确错误拦截提示。
  - SQLite 新增 `custom_templates` 持久化表及 `/api/templates`（`GET`/`POST`/`PUT`/`DELETE`、`/api/templates/extract-excel`）REST 接口，支持从核价表导入保存、将当前项目另存为模板、重命名/删除以及在「+ 新建」下拉与模板库弹窗一键按模板建单。
- **9 页签 Excel 骨架参数工作台 (`index.html`)**：
  - 将全局底盘与「② 分柜/批量调参」向导重组为贴合内部核价工作簿的 9 个标准页签：`1.报价材料` → `2.前框` → `3.门抽` → `4.柜体` → `5.抽盒` → `6.五金` → `7.纸箱` → `8.辅料` → `9.汇总`。
  - 在 `1.报价材料` 内嵌「在用核心材料单价与出材率速调表」，并全面暴露原本未暴露的工艺开关：`edge_band_mode`（前边/四边全封）、`frameless_back_stretchers`（无框背拉条）、`paint_sides`（0/1/2面计漆）、`drawer_joint`（平接/燕尾榫）、`fixed_hw_bag_cost`（固定每柜五金包）、`outer_vol_pad_mm`（外箱 CBM 余量）、`accessory_misc_factor`、`wall_36_shelves`、`base_split_drawer_w_in` 与 `profit_split_by_drawer`。
- **未识别型号内联手工结构编辑器 (`index.html`)**：
  - 主表「未识别柜型 · 点此定义」徽标及 `#bom-dialog` 开放大类（`category`）、结构原型（`archetype`）、`W/H/D` 尺寸与门抽层板数交互设定，无需改 Python 代码即可清零告警并按完整引擎算价。
- **贡总 PB 乐扣无框工程单全面兼容 (`sku_parser.py`, `presets.py`, `calc_engine.py`)**：
  - 支持 `-SC` / `-AF` / `REP396` / `BP*.*` / `BEP*`（`pack_share=5`）/ 分数尺寸 `D* x *` / `V4DB*` / `4DB*` / `BMO*` / `BOC*` / `BWB*` / `B*SP` / `B*FH` / `SBFH*` / `FS*` / `BLBFH*` / `BLB*/*` / `LSB*` / `W*UP` 等全部 261 个 SKU 全解析（0 未知）。
  - 补全 `pb_mel_15`、`pb_mel_9`、`hw_lift_support`、`pkg_carton_165`、`edge_pvc_gong` 与 `"frameless_pb_lockdowel_vn"` 工程预设，以及 `sink_farm` 门高、`wall_36_shelves`、`base_4dr`/`vanity_4dr` 100mm 抽盒高与 `fixed_hw_bag_cost` 计价链路。

### 测试与校验 (`test_excel_parity.py`, 浏览器实测)
- `python3 -m unittest discover -s . -p "test_*.py" -v`：**35/35 全部通过**（含新增 `V13TemplateAndGongzongTests` `test_26`~`test_29`，以及 4 套模板实测：`贡总` 中位绝对误差 `0.79%` / `199/242` ≤3%，`White Shaker` `0.02%` / `40/40` ≤3%，`SS` `1.31%` / `131/207` ≤3%，`W-US` 纯数值表正确拒绝）。
- 无头浏览器端到端验证（`http://127.0.0.1:8792/`）：9 页签切换与 `mat-quick-tbl` 零报错、上传 `贡总---PB板乐扣结构工程单.xlsx` 提取建单及手工定义 `CUSTOM-XYZ99` 算价全流程通过（0 控制台错误 / 0 HTTP 4xx/5xx）。

## [v1.2.0] - 2026-11-19

### 新增能力
- **新增两大美式有框工程核价预设与材料单价库 (`presets.py`, `index.html`)**：
  - `framed_white_shaker_vn`（White Shaker 橡胶木白漆工程单 · VND→USD ÷25600 / 3850 VND/RMB · BOKE五金 · 抽屉/无抽 15%/18% 利润分层 · 辅料 80% 出材率与 1.05 倍杂项系数）。
  - `framed_ss_unfinished_vn`（SS / W-US 美式有框桦木白身工程单 · RMB→USD ÷7.0 · 3500 VND/RMB · DTC五金+¥10配件包 · 支持 `paint_sides` 1面/2面清漆及 800 件 PO 的 2D 大板开料套裁）。
- **美式有框全系列 SKU 解析器与智能导表 (`sku_parser.py`, `excel_io.py`)**：
  - 覆盖盲角 `BB/BBC`、转角 `ER`、菱形吊柜 `CW/CWS`、玻璃门吊柜 `WS`、拉篮 `BPP`、`B09` 全高门、多抽多门浴室柜 `VSBDL/DVSB60/EVSB60/VSD`、延伸/护墙/功能板材 `TEP/BCE/RPNL/SHELF/BPLG/PSP/BBP/DWR3/CSF/SAMPLE` 等。
  - 支持 `US-` 客户前缀自动剥离、`ITEM` 双列优先取裸 SKU、`-1/-2` 门数后缀、`备注` 与 `Description` 自动校准、可见页签 4 级优选以及 `第一批` 分批 PO 数量列抓取。
- **防误报价护栏 (`sku_parser.py`, `excel_io.py`, `quote_server.py`, `calc_engine.py`, `index.html`)**：
  - 未识别型号即使表格带有 `W/H/D` 尺寸列，也严格保持 `parsed_ok=False` 与 `unknown_sku=True`，前端显示「未识别柜型」告警且不静默生成单价。

### 核价引擎扩展 (`calc_engine.py`)
- 新增 `_calc_part_cost(..., paint_sides=2)`、`_effective_drawers_t1`（支持 27"/30" 顶抽一分二及前框中柱/双导轨联动）、`ss_framed` 柜体/抽盒/五金/纸箱（吊柜深度贴边装箱）/辅料体系，以及 White Shaker 辅料与外箱体积累加 (`outer_vol_pad_mm`)。

### 测试与对标 (`test_excel_parity.py`)
- 新增 `UsFramedV12ParityTests`（`test_22`~`test_25`）：
  - `工程橱柜-White Shaker.xlsx`（40 SKU 剥离价格/体积 -> 导入 -> 复算 -> 导出）全员价格偏差 <= 0.14%、体积偏差 0.000 m³；
  - `SS.xlsx`（201 SKU）100% 解析，标准箱体 <= 3%（除源表 `DB36-2`/特殊酒格微波架）、转角/高柜/玻璃/板材辅料对标校验；
  - `W26-21-US`（78 SKU / 16 活跃 PO 800 件 + 2D 套裁 999 整板）、`W-US QUOTATION(1)`（78 SKU）、`GR报价`（171 SKU）全解析校验；
  - 31 项自动化回归与对标测试全部通过。

## [v1.1.0] - 2026-11-19

新增「智能导入 · 工程全型号解析 · 无框组装多层板双色工程口径（ASSEMBLED/SZ）」能力，并通过 `PROJ-01`、`PROJ-02` 与 `ASSEMBLED Quartz QUOTE 20260526-0728` 历史真实工程单全量对账校验（27/27 自动化测试通过）。

### 新增与改进
- **SKU 型号全谱系解析升级**（`sku_parser.py`）
  - 新增 `BFH<W>` / `BFH<W>-<D>`（全高门地柜）、`VA<W>` / `VA<W>-H`（工程洗漱柜）、`WK<W><H>-<D>`（无门开放吊柜）、`BLS<W>`（不含木转盘全高门转角地柜）、`KINSERT30/58/60`（悬浮水槽组件）、`BPC624`（装饰塞板盒）、`BF<W>`（三件式地柜塞板）、`DWP`、`REP<H>-<D>`、`QB<L>*<W>`（中岛背板含两侧回板）。
  - 完整支持工程后缀 `-ADA`、`-REM`、`-ADA-REM`、`-2-REM`、`-H`、平开门尾标 `B`（如 `B19B` / `W1942B`）与单门尾标 `-1`（`W2418-1`），以及小数与带连接符尺寸（`W12.375-42-6.25`、`W3624-30.5`、`VSB28.5-6.25`、`SB36.5-ADA`）。
- **智能 Excel 识别与多表聚合导入**（`excel_io.py`）
  - 自动跳过石英石台面明细等非橱柜 Sheet（如 `ASSEMBLED` 的 `Sheet1`），按 `户型整理 → 型号汇总 → 型号整理 → 报价单 → Sheet1` 优先级选表。
  - 支持读取「户型整理」的 `总数` 列并按 SKU 合并聚合去重（45 个唯一型号 / 7,062 件）；支持识别 `PROJ-01` `型号汇总` 右侧 `J~M` 毫米尺寸副表自动回填异形高/深（如 `VSB30-REM` H=25"、`SB24-ADA` D=25.787"）。
  - 客户报价导出 `export_quote_excel`（`Sheet1` 标准模板与 `ROUND/SUM` 公式）保持 100% 兼容不变。
- **ASSEMBLED / SZ 无框组装工程单口径与双色工艺**（`presets.py`, `calc_engine.py`, `index.html`）
  - 新增 `assembled_engineering_cn` 预设（「无框组装工程单 · 多层板+PET/三胺」）与 17 项国内 RMB 材料库条目，按 `1 USD = 7.00 RMB` 核算，含吊柜 `18mm PET HDF` 与地柜 `18mm 双贴三胺 HDF` 双色独立配置。
  - 新增 `pack_mode="assembled"`（按整柜三维 +20mm 内箱与 +(25,20,15)mm 外箱计费体积）、`assembled_frameless` 柜体/前部可拆卸（`-REM`）拆单、乐扣+木榫+5元五金包口径及 `assembled_wood_pkg` 加成体系（木作+纸箱+对应人工加利润，五金平加）。
  - 在向导第 3 步（`3.门板`）暴露「吊柜独立门材（双色可选）」，在第 7 步（`7.包装`）暴露「出货包装模式（平板 RTA / 组装 ASSEMBLED/SZ）」与加成口径选项。
- **自由纹理 2D 排料规范化修复**（`nesting_engine.py`）
  - 修复 `grain_mode="free"` 下仅旋转可落板宽件（如 48" 地柜假抽面 1215.2mm 或 `TK8` 通长条）在不旋转试算分支触发 `AssertionError` 的边界缺陷，保证严格单调 `free <= locked`。

### 校验与历史单据对账
- 全量测试：`python3 -m unittest discover -s . -p "test_*.py" -v` → **27/27 通过**（含原有 EG/LG/工程单 24 项零回归 + 新增 `AssembledParityTests` 3 项）。
- 解析覆盖率：`PROJ-01` 90/90（5,599 件）、`PROJ-02` 48/48（7,064 件）、`ASSEMBLED 户型整理` 45/45（7,062 件）与 `ASSEMBLED 型号整理` 76/76 全部 `100%` 自动解析。
- 体积与金额对账（`ASSEMBLED 户型整理`，含两次 3% 阶梯降价）：系统计算总体积 **`1,129.999 m³`**（原表 `1,129.999 m³`，误差 `0.000`）；总金额 **`\$299,815.39`**（原表 `\$300,505.18`，误差 `-0.23%`，仅源自原表 `辅料` 列未乘封边单价 `0.8` 导致的 0.2~0.5 美元/件及个别异型单双门手工备注差异）。

---

## [v1.0.0] - 2026-11-19

基线里程碑版本：完成三套报价工艺核算体系、2D 电子锯套裁排板、Excel 风格列筛选、参数联动只读试算与三屏合一工作台及思维导图 7 层参数向导。

### 核心能力与模块
- **报价计算引擎与预设库**（`calc_engine.py`, `presets.py`, `sku_parser.py`, `excel_io.py`, `quote_server.py`）
  - 支持美式有框（EG）、无框三胺工程单（工程单）与 LG 成本核算三条业务线及 VN/CN/RMB 多币种切换。
  - 支持单柜与整单级别覆写（结构体系、门板一片/五片模式、分层抽面/抽盒尺寸、材质涂装封边、五金规则与纸箱包装口径）。
- **项目 1：2D 电子锯套裁排板引擎**（`nesting_engine.py`, Screen ③）
  - 实现 2D Guillotine 剪切优化器，区分顺时针木纹锁向（侧竖 `↑` / 盖横 `→` / 禁转 `90°`）与素色无纹自由混拼。
  - 在「③ 整单板材与备料」提供分材质张数统计、SVG 排板图与点击选板检查，支持导出 3-Sheet 切割排板清单 `.xlsx` 与可打印 SVG 排板图册。
- **项目 2：Excel 风格表头多选筛选与级联计数**（Screen ① & Screen ②）
  - 报价总表与选型表支持表头下拉菜单列出当前各列出现值及对应计数，支持多选、搜索与升/降序联动筛选。
- **项目 3：只读参数联动透视与三屏合一工作台**（`calc_engine.preview_impact`, `/api/projects/<id>/preview-impact`, Screen ②）
  - 后台只读试算引擎在不修改原报价库的前提下追踪「改参 → 板件尺寸/面积 → 油漆/封边 → 五金/包装/人工 → 单价/整单大板」因果链与逐部件 BOM Diff。
  - 合并原 3/4 屏至「② 调参与联动透视」，左侧支持在 `1. 勾选型号列表` 与 `2. 实时联动透视`（5 阶段流程图 + 成本瀑布 + BOM Diff）间一键切换，底部保留精简单行试算条；未勾款时展示快捷引导空态。
- **思维导图 7 层循序渐进参数向导**（`index.html`, `calc_engine._apply_row_overrides`, `quote_server._slim_calc_result`）
  - 按《美式橱柜报价流程思维导图》拆分为 7 步渐进向导（第一阶层 `1.结构` → 第二阶层 `2.前框` / `3.门板` / `4.抽屉` / `5.柜体` / `6.五金` / `7.包装`），统一支持「所选型号配置」与「整单默认底盘」。
  - `2.前框` 与 `4.抽屉` 支持按当前柜型/结构自动虚线跳过或条件解锁；五片门与三层抽面支持按需展开及一键同步。
  - 服务端补充轻量 `semi_digest` 摘要，使第 1 步在初始态及改参时即时回显「前框/门板/抽面/抽盒/柜体」半成品毫米尺寸链。
- **界面布局精修**
  - 首页「分材质备料」收口为严格单行，5 个板材摘要芯片支持一键直达对应材质的 2D 开料排板图。
  - 数值框补充 `min` 非负约束，移除独立冗余配置视图并消除底部留白与多行挤压。

---

## 版本提交规范（后续迭代约定）
- **Commit Prefix**：`feat:`（新功能）、`fix:`（缺陷修复）、`ui:`（界面与交互调整）、`refactor:`（重构）、`test:`（测试补充）、`docs:`（文档）。
- **记录原则**：每次功能更新均以原子 Commit 提交，并在本文件顶部追加对应条目（说明改动模块、影响范围与实测验证结果）。
