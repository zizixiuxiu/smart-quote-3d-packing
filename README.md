# 橱柜智能报价、2D 排板与 3D 装柜工作台 · Smart Quote & 3D Packing

[中文](#中文) · [English](#english)

## 中文

面向定制橱柜工厂与外贸核算的智能算料、2D 排版开料与 3D 纸箱装柜一体化工作台（Python 原生标准库服务 + 自研精确 AABB 3D 透视渲染前端）。

### 核心特性
- **双口径与多币种算料内核**：支持「单柜定额快报」与「整单 2D 排板细算」切换，支持 VND / USD / RMB 多币种即时换算。
- **5 策略 3D 平板装箱与自研 AABB 渲染**：支持珍珠棉/空腔装箱与承重分层，前端无需 Three.js，通过精确 AABB 拓扑排序与半空间消隐实现 60fps 交互。
- **多数据库持久化 + HTTP 409 乐观并发锁**：统一支持 SQLite / PostgreSQL / MySQL，防止跨地区多人同时编辑静默覆盖。

### 快速启动与测试

```bash
python3 -m unittest test_quote_system.py -v
python3 quote_server.py
```

---

## English

An integrated smart quoting, 2D sheet nesting, and 3D carton packing workbench for custom cabinetry manufacturing.

### Highlights
- **Dual-Mode Multi-Currency Engine**: Instant switching between per-cabinet pricing and full-order 2D nesting (VND / USD / RMB).
- **5-Strategy 3D Carton Packer + Zero-Three.js Exact AABB 3D Viewer**: Smooth 60fps perspective rendering with topological occlusion sorting.
- **Multi-Backend Persistence & Optimistic Locking**: Unified SQLite / PostgreSQL / MySQL store with HTTP `409` concurrency guards.

```bash
python3 -m unittest test_quote_system.py -v
python3 quote_server.py
```
