# Report editing test.20

Incomplete saved data can generate reference reports and populate the dashboard without granting confirmation. Empty table cells stay blank. Ordinary table saves use an automatic audit description. Save failures and revision conflicts still block generation.

Customer-confirmed presentation: per-oil cumulative opening tons are editable; today's tons are added without rounding the stored total. Recharge presentation includes principal plus gift; cash-flow metrics keep them separate. Recharge and store receivables are editable; fuel receivable and totals remain calculated. Handover bank, third-party and member amount columns are restored.

11 focused Python checks, 15 existing report/refund/multi-product checks, 4 Vue checks, and isolated UI editing/save-failure/generation/download comparison passed. Complete regression, physical printing, Win7 and customer acceptance remain pending. No customer originals, screenshots, database or installer uploaded.
