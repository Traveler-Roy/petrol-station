# 3.0.0-r3-test.19 report-cell candidate

Payment cells now calculate explicitly labelled partial subtotals while incomplete inputs still block formal generation. Recharge gifts can be entered in the original cell; recharge refunds are edited as transaction-backed, audited rows inside the report. Refund and report edits commit atomically with independent revision checks. Cash/Fuyou imports expose source-based references without overwriting saved facts. Optional notes and documented return amounts have direct cell bindings.

Sales has two shared preview/export main worksheets, sales summary and quick detail. Prices and quantities share the current financial document with handover; computed net quantities remain read-only. Prior-day quantities and per-oil traffic counts support in-cell editing.

Targeted Python checks: 16 passed; existing refund regression: 1 passed; Vue template/inline checks passed. Isolated UI exercised cash totals/undo, gifts, refunds, quick-detail edits, save failure, save/reload and three downloads. No full regression, customer signoff, Win7 hardware, or physical printing claim. Customer originals and private evidence are kept locally, excluded from this repository. Existing installation remains test.18.

Frozen local source: 9b66276e188b57fd9e6e31ec9e640a24c9049a17. Content manifest: 16b1a0106b7a (full hash in local archive and source mapping). New report fields require rollback compatibility review; identical database schema alone does not establish semantic compatibility.
