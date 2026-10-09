# Design QA — 报表预览工作台（第一期：班结收款明细）

- Source visual truth: `docs/archive/design/materials/report-preview-workbench/workbench-wireframe-v2.html`
- Baseline wide screenshot: `docs/archive/design/materials/report-preview-workbench/qa/workbench-base-1440.png`
- Baseline narrow screenshot: `docs/archive/design/materials/report-preview-workbench/qa/workbench-base-1024.png`
- Draft state screenshot: `docs/archive/design/materials/report-preview-workbench/qa/workbench-draft-1440.png`
- Pending state screenshot: `docs/archive/design/materials/report-preview-workbench/qa/workbench-pending-1440.png`
- Evidence data: real 2026-08-14 customer order details + shift report, station `预览E2E站`
- Viewports: 1440 × 1024 and 1024 × 768 at deviceScaleFactor 1

**Findings**

- 骨架与线框 v2 一致：主导航默认收起为独立全屏工作台，顶栏保留 ☰ / 业务日 / 站点 / 数据状态；三表页签先开放「班结收款明细」，其余两表显式标为后续开放。
- 表格区块贴近 Excel 版式：摘要卡、订单收款汇总、支付方式拆分、非油品明细、待补录区按模型渲染；合计行橙色、可编辑格黄底虚线、待录入格斜体占位。
- 修改即时反馈闭环成立：真实 8-14 数据中把油品现金 1,029.23 改为 1,097、富友 707.45 改为 640.37 后，实收合计从 218,978.25 立即变为 218,978.94，差额从 0 变为 -0.69；右侧竖条计数 +2，侧栏展示两条可撤销修改。
- 待录入态成立：交班表现金从「待录入」输入 1,090.87 后进入草稿清单；该格没有“恢复系统值”动作，避免把人工现金伪装成系统派生值。
- 响应式：1024 × 768 下摘要卡两列折行、表格横向滚动、右侧操作区可展开为浮层，不出现控制台错误。

**Primary Interactions Tested**

- ☰ 打开/收起浮层导航：passed.
- 业务日切换触发预览刷新：passed.
- 黄底可编辑格输入非负金额：passed.
- 派生实收/差额/摘要卡即时联动：passed.
- 修改清单、单项恢复系统值、待录入人工值保留：passed.
- 保存修改写回补录并刷新模型：passed.
- 下载预览版与正式报表入口门槛：passed（正式按钮在 missing requirements 存在时禁用）。
- Browser console errors: none.

**Known Limitations**

- 第一期只渲染「班结收款明细」；销售日报、油交接班表页签仍是后续开放占位。
- 预览中的手工草稿直接参与页面重算；最终导出的 Excel 仍以服务端模型和补录记录为准，避免草稿绕过正式报表校验。
- 右侧侧栏当前以固定宽度展开；极小屏下由浮层覆盖，已通过 CSS 断点验证。

final result: passed
