---
version: alpha
name: Cabinetry Smart Quoting Workbench
description: >-
  Swiss industrial quoting ledger and Teable-grade high-density cabinetry BOM
  parameterization & costing workbench. Monochrome Zinc surface hierarchy with
  a single restrained cobalt accent and tabular monospace numerals.
colors:
  canvas: "#F4F4F5"
  surface: "#FFFFFF"
  surface-subtle: "#FAFAFA"
  hairline: "#E4E4E7"
  hairline-strong: "#D4D4D8"
  ink: "#18181B"
  ink-secondary: "#52525B"
  ink-muted: "#71717A"
  accent: "#1D4ED8"
  accent-tint: "#EFF6FF"
  warn: "#B45309"
  warn-tint: "#FEF3C7"
  danger: "#B91C1C"
  danger-tint: "#FEE2E2"
  ok: "#047857"
  ok-tint: "#ECFDF5"
typography:
  ui:
    fontFamily: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif'
    fontSize: "13px"
    lineHeight: 1.45
  mono:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
    fontSize: "12px"
    lineHeight: 1.4
rounded:
  none: "0px"
  sm: "4px"
  md: "6px"
---

# Design System: Cabinetry Smart Quoting Workbench (`quote-system`)

## 1. Visual Theme & Atmosphere

A crisp, high-density **Swiss industrial quoting ledger & BOM workbench** (`density: 8/10`, `variance: 2/10`, `motion: 2/10`). Modeled after Teable, Linear, and precision manufacturing cost sheets—built for rapid customer SKU import, live Tier-1/Tier-2 structural parameterization, real-time factory/currency switching, and one-click engineering quotation export.

## 2. Color Palette & Restraint Rules

- **Zinc Surface Hierarchy**: `#FAFAFA` chrome/sidebar, `#FFFFFF` active grid, `#F4F4F5` header cells and canvas, bounded by `1px solid #E4E4E7` hairlines rather than drop shadows.
- **Zinc-900 Ink (`#18181B`)**: Replaces pure `#000000`.
- **Single Primary Accent (`#1D4ED8`)**: Reserved exclusively for active tab/mode indicators, clickable SKU BOM links, and primary export/save actions.
- **Semantic Alert Restraint**:
  - `仅看单价` (blank quantity) rows remain crisp monochrome/muted—never flagged as errors.
  - `待补尺寸` (unparsed SKU dimensions) show restrained amber (`#B45309` on `#FEF3C7`).
  - Verified/calibrated values use `#047857`; errors use `#B91C1C`.

## 3. Anti-AI-Slop & Native Platform Standards

- No `linear-gradient` anywhere (buttons, brand marks, headers, or dividers).
- No floating drop-shadow KPI card walls—use a `1px` hairline structural ledger summary bar.
- No rainbow pill stacks inside data rows.
- No emojis anywhere in UI labels, buttons, headings, or badges.
- Full-viewport containment uses `height: 100dvh` (never `100vh`).
- All dimensions (`W/H/D`), quantities, volumes (`m³`), exchange rates, and prices use `ui-monospace` with `font-variant-numeric: tabular-nums`.
- All modals/drawers (BOM inspector, SKU importer, material price library) use native `<dialog closedby="any">` via `showModal()` with CSS `overscroll-behavior: contain`.
- High-density data grid uses semantic `<table>` inside `<div tabindex="0" role="region" aria-label="...">` with `position: sticky; top: 0` `<thead>`.
