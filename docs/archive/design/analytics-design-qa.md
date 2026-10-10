# Design QA — 经营分析紧凑事实看板

- Source visual truth: `docs/archive/design/materials/经营分析紧凑线框-2026-08-03.png`
- Implementation screenshot: `docs/archive/design/materials/qa/analytics-compact-1440x1024.png`
- Combined comparison: `docs/archive/design/materials/qa/analytics-source-vs-implementation.png`
- Focused customer evidence: `docs/archive/design/materials/qa/analytics-customer-table.png`
- Responsive evidence: `docs/archive/design/materials/qa/analytics-compact-1024x768.png`
- Source pixels: 1487 × 1058, normalized to 1440 × 1024 with Lanczos resampling
- Implementation pixels / CSS viewport: 1440 × 1024 at deviceScaleFactor 1
- State: 经营分析、实收金额趋势、2026-07-28 截止、7 个已确认业务日

**Findings**

- No actionable P0/P1/P2 mismatch remains.
- Typography: Microsoft YaHei / PingFang SC / Segoe UI fallback keeps the existing Windows product typography. Heading, KPI and body hierarchy match the source proportions without clipped text at 1440 or 1024 widths.
- Spacing and layout: scope strip, one compact KPI band, one dominant trend, right-side data status, and the beginning of the business-structure section all fit in the 1440 × 1024 first viewport. The responsive 1024 layout keeps all KPI values visible and stacks the attention panel below the trend.
- Colors and tokens: the implementation preserves the existing deep-green station shell and uses the source's white, pale-green, gray, green and amber hierarchy. State color is never the only cue.
- Image and icon fidelity: no raster imagery is required. Decorative KPI icons from the visual concept were intentionally omitted because the existing product has no matching icon library; the labels remain explicit and the omission does not alter hierarchy or task comprehension.
- Copy and content: all visible values name their scope and unit. The interface contains facts only; it does not assert that business is good/bad or invent a cause.
- Data visualization: the final trend has a visible unit, y-axis values, daily average reference line, highest/lowest labels, precise hover/focus Tooltip and keyboard-focusable business-day bars.
- Customer list: the former vertical customer cards are replaced with a dense table, fixed columns, filters, sorting and pagination. New/returning lifecycle copy is separated from overlapping value/activity traits.

**Comparison History**

1. First browser pass found the daily-average label colliding with the highest marker and the 1024px KPI value truncating.
   - Fix: moved average text out of the plot line; reduced responsive KPI padding and type size.
   - Evidence: `docs/archive/design/materials/qa/analytics-compact-1024x768.png` shows all four values without truncation.
2. Second pass found highest/lowest marker elements consuming flex height, making the marked bar visually shorter than its numeric value.
   - Fix: moved markers inside the bar as absolutely positioned labels and reserved plot headroom.
   - Evidence: `docs/archive/design/materials/qa/analytics-compact-1440x1024.png` shows proportional bars and non-overlapping markers.
3. Third pass found the implementation lacked the source visual's explicit y-axis scale.
   - Fix: added five numeric y-axis ticks and shifted bars/reference lines to preserve plot alignment.
   - Evidence: `docs/archive/design/materials/qa/analytics-source-vs-implementation.png` shows the normalized final comparison.

**Primary Interactions Tested**

- Switch 实收金额 / 销量 / 订单 trend: passed.
- Hover/focus precise value Tooltip: passed.
- Expand and load customer table: passed.
- Customer table receives paginated rows: passed.
- Browser console errors: none.

**Implementation Checklist**

- [x] Scope and cutoff are explicit.
- [x] Current-day KPIs share one compact band.
- [x] Three repeated charts are merged into one switchable chart.
- [x] Data status is visible beside the trend.
- [x] Oil and payment use comparable ranked bars.
- [x] Customer definitions and table are compact and scoped.
- [x] 1440 and 1024 layouts are browser-verified.

**Follow-up Polish**

- P3: if a matching local icon library is introduced later, restrained decorative KPI icons may be added without changing the layout.

final result: passed
