
export const PetrolWorkflow = (function attachWorkflow(root) {
  function reconciliationIssues(payload) {
    var rows = payload && payload.reconciliation ? payload.reconciliation : [];
    return rows.filter(function isBlocking(row) {
      return row && row.key === "shift_net_volume" && row.status === "difference";
    });
  }

  function shouldShowLiveDashboard(payload) {
    return Boolean(payload && payload.summary);
  }

  function derive(payload) {
    if (!payload || !payload.summary) {
      return { mode: "workflow", currentStep: 1, complete: false, attentionCount: 0 };
    }
    const orderOnly = !payload.shift_report && payload.shift_report_mode === "skipped";
    if (!payload.shift_report && !orderOnly) {
      return { mode: "workflow", currentStep: 2, complete: false, attentionCount: 0 };
    }
    if (!payload.supplements?.sales_workbench && !payload.supplements?.daily_prices) {
      return { mode: "workflow", currentStep: 3, complete: false, attentionCount: 0, orderOnly };
    }
    if (!payload.daily_return_review?.confirmed) {
      return { mode: "workflow", currentStep: 4, complete: false, attentionCount: 0, orderOnly };
    }
    if (orderOnly) {
      const complete = Boolean(payload.latest_report?.formal_generated && !payload.latest_report.needs_regeneration);
      return { mode: complete ? "dashboard" : "workflow", currentStep: complete ? 7 : 5, complete, attentionCount: 0, orderOnly: true };
    }

    var issues = reconciliationIssues(payload);
    if (issues.length && payload.business_day_status !== "confirmed") {
      return { mode: "workflow", currentStep: 5, complete: false, attentionCount: issues.length };
    }
    if (payload.business_day_status !== "confirmed") {
      return { mode: "workflow", currentStep: 5, complete: false, attentionCount: 0 };
    }
    if (!payload.latest_report || !payload.latest_report.formal_generated || payload.latest_report.needs_regeneration) {
      return { mode: "workflow", currentStep: 7, complete: false, attentionCount: issues.length };
    }
    return { mode: "dashboard", currentStep: 7, complete: true, attentionCount: issues.length };
  }

  return {
    derive: derive,
    reconciliationIssues: reconciliationIssues,
    shouldShowLiveDashboard: shouldShowLiveDashboard,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
