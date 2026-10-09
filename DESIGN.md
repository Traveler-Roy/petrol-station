# Design System

> Status (2026-09-09): historical visual foundation, not the current business contract. See [current rules](docs/现行规则与验收基线.md). The implemented shell uses a collapsed floating navigation drawer, not the permanent 224px sidebar below. The report workbench uses Vue 3 + Tabulator and local esbuild assets. Generation gates, draft persistence and privacy follow the current rules, not old mockups. Existing production styles are preserved in this documentation update.

## Product Character
可靠、清晰、克制。界面服务于每日任务，不使用装饰制造专业感。

## Visual Theme
普通明亮办公环境中的本地经营工具。真实白色主表面、浅中性灰背景、深绿色品牌侧栏；主色只用于当前步骤、主要动作和成功状态。

## Color Palette
- Brand deep green: `#004B36`
- Primary action green: `#0A7D3A`
- Primary hover: `#086B33`
- Page background: `#F4F6F5`
- Surface: `#FFFFFF`
- Ink: `#101614`
- Muted ink: `#56635E`
- Border: `#DCE4E0`
- Warning: `#A66300`
- Warning surface: `#FFF4DD`
- Error: `#C9362B`
- Error surface: `#FDECEA`
- Info: `#1D6FC4`

## Typography
系统中文无衬线字体栈：`"Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif`。
正文 15–16px，数据表格 13–14px；标题比例克制；控件显式定义字号、字重和行高。

## Layout
- Desktop sidebar: 224px.
- Main content max width: none; use 28–32px page gutters.
- Component radii: 8–12px.
- Panels use 1px borders and minimal shadow.
- Avoid nested cards; prefer open rows, bands, lists, tables, and chart canvases.

## Components
- Navigation: selected state uses filled green surface plus text label.
- Workflow stepper: complete/current/waiting use shape and text, never color alone.
- Primary action: one per screen.
- Report band: report list plus “下载全部”; “重新生成报表” is a text action.
- KPI strip: open divided row, not four floating promotional cards.
- Settings save bar: appears only when dirty; contains status, discard, save.
- Drawers: 340–380px desktop; responsive modal below 900px.

## Motion
150–220ms state transitions; no decorative page-load sequence; reduced-motion disables nonessential transitions.

## Compatibility
Firefox 115 ESR and Windows 7 are required. Production CSS uses hex/RGB colors. Required behavior does not depend on `backdrop-filter`, Popover API, container queries, or untranspiled modern JavaScript syntax.
