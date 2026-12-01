import { parseAmount } from './report-cell-input.js';

const supplementCategories = {
  sales: ['price_detail'],
  payment: ['payment_review', 'non_oil', 'return_oil'],
  handover: ['report_signatures', 'classified_sales', 'return_oil'],
};

function formChanged(draft, field) {
  return draft.baseline && JSON.stringify(draft.form[field]) !== JSON.stringify(draft.baseline[field]);
}

function salesOperations(draft, addSupplement) {
  if (formChanged(draft, 'price')) {
    const rows = draft.normalizedPriceDetailRows();
    if (!rows.length) throw new Error('请至少填写一条快报明细。');
    addSupplement('price_detail', { rows });
  }
  if (!draft.keys.some(key => key.startsWith('price.'))) return;
  const rows = (draft.payload.sales?.price_block?.rows || []).map(row => ({
    oil: row[0]?.value,
    unit_price: Number(row[1]?.value),
    today_volume: Number(row[2]?.value),
    previous_volume: Number(row[4]?.value),
    traffic_count: Number(row[6]?.value),
  }));
  if (rows.some(({ oil, ...numbers }) => !oil || !Object.values(numbers).every(Number.isFinite))) {
    throw new Error('快报明细存在未完成的字段。');
  }
  addSupplement('price_detail', { rows });
}

// The payment summary and the handover form both edit parts of return_oil.
function returnOilOperation(draft, addSupplement) {
  const patch = {};
  if (formChanged(draft, 'person')) patch.handover_person = draft.form.person.trim();
  if (formChanged(draft, 'returnOil')) {
    patch.rows = draft.form.returnOil.map(row => ({ oil: row.oil, liters: parseAmount(row.liters) }));
    if (patch.rows.some(row => row.liters === null)) throw new Error('回罐升数需为非负数字。');
  }
  if (formChanged(draft, 'cash')) {
    patch.cash_actual = draft.form.cash === '' ? null : parseAmount(draft.form.cash);
    if (patch.cash_actual === null && draft.form.cash !== '') throw new Error('交班表现金金额无效。');
  }
  if (draft.keys.includes('shift_cash')) {
    patch.cash_actual = draft.editableValues(['shift_cash']).shift_cash ?? null;
  }
  if (Object.keys(patch).length) addSupplement('return_oil', patch, true);
}

const reviewFields = {
  fuel_cash: 'split.油品销售.现金',
  fuel_fuyou: 'split.油品销售.富友收款',
  recharge_cash: 'split.会员充值.现金',
  recharge_fuyou: 'split.会员充值.富友收款',
  recharge_refund: 'split.会员充值.充值退款',
};

function paymentOperations(draft, addSupplement, options) {
  returnOilOperation(draft, addSupplement);
  const reviewChanged = Object.values(reviewFields).some(key => draft.keys.includes(key));
  const nonOilChanged = Boolean(options.nonOilAmounts) || draft.keys.some(key => key.startsWith('split.非油品销售.'));
  if (!reviewChanged && !nonOilChanged) return;
  const split = draft.editableValues(['split.']);
  if (reviewChanged) {
    const data = { confirmed_without_changes: false };
    for (const [field, key] of Object.entries(reviewFields)) data[field] = split[key];
    addSupplement('payment_review', data);
  }
  if (nonOilChanged) {
    const amounts = options.nonOilAmounts || {};
    if (!options.nonOilAmounts) {
      for (const channel of draft.nonOilChannels) {
        const value = split[channel.splitKey];
        if (value !== undefined && value !== '' && Number.isFinite(Number(value))) amounts[channel.key] = Number(value);
      }
    }
    const values = Object.values(amounts);
    addSupplement('non_oil', {
      amounts, cash_amount: values.reduce((sum, value) => sum + value, 0), payment_method: '分项',
      manual_confirmed: options.confirmNonOil === true || values.some(value => value !== 0),
    });
  }
}

function classifiedFormChanged(draft) {
  return ['classifiedImbalanceNote', 'classifiedNote', 'classifiedRevisionReason'].some(field => formChanged(draft, field));
}

function handoverOperations(draft, addSupplement, operations) {
  const tankChanged = draft.keys.some(key => key.startsWith('tank.'));
  const gunChanged = draft.keys.some(key => key.startsWith('gun.'));
  const shift = {};
  if (tankChanged) {
    shift.tank_rows = draft.validatedTankRows();
    shift.fixed_tank_report = true;
  }
  if (gunChanged) {
    shift.gun_rows = (draft.payload.handover?.gun_block?.rows || []).map(row => ({
      gun_no: row[1]?.value, oil: row[0]?.value,
      start_meter: parseAmount(row[3]?.value), end_meter: parseAmount(row[4]?.value),
    })).filter(row => row.gun_no != null && (row.start_meter != null || row.end_meter != null
      || draft.keys.some(key => key.startsWith(`gun.${row.gun_no}.`))));
  }
  returnOilOperation(draft, addSupplement);
  const signaturePatch = {};
  for (const key of draft.keys.filter(key => key.startsWith('signature.'))) {
    const field = key.slice('signature.'.length);
    signaturePatch[field] = draft.signatures[field];
  }
  if (Object.keys(signaturePatch).length) addSupplement('report_signatures', signaturePatch, true);
  if (tankChanged || gunChanged) {
    operations.push({ kind: 'shift', body: {
      payload: shift, expected_revision: draft.revisionContext?.shiftRevision ?? draft.shiftRevision, reason: draft.shiftReason(),
    } });
  }
  if (draft.keys.some(key => key.startsWith('classified.')) || classifiedFormChanged(draft)) {
    addSupplement('classified_sales', draft.classifiedSaveData(false));
  }
}

// Build and validate the whole batch before the coordinator sends any request.
export function buildReportSaveOperations(report, draft, options = {}) {
  const operations = [];
  const allowed = supplementCategories[report];
  if (!Array.isArray(allowed)) throw new Error('报表保存范围无效。');
  // A refresh follows a successful save. Reject misplaced edits beforehand so
  // a stale tab or legacy form cannot quietly lose a draft during that refresh.
  const foreignSales = report !== 'sales' && (draft.keys.some(key => key.startsWith('price.')) || formChanged(draft, 'price'));
  const foreignPayments = report !== 'payment' && (draft.keys.some(key => key.startsWith('split.')) || options.nonOilAmounts);
  const foreignHandover = report !== 'handover' && (draft.keys.some(key => /^(tank|gun|signature|classified)\./.test(key))
    || classifiedFormChanged(draft));
  const foreignReturnOil = report === 'sales' && (draft.keys.includes('shift_cash')
    || ['cash', 'person', 'returnOil'].some(field => formChanged(draft, field)));
  if (foreignSales || foreignPayments || foreignHandover || foreignReturnOil) {
    throw new Error('草稿含有其他报表的修改，请核对当前报表。本次修改仍保留在页面中。');
  }
  const { payload, editor } = draft;
  const revisions = draft.revisionContext;
  const reason = editor?.reason?.trim() || '报表原格保存';
  function addSupplement(category, patch, keepSavedFields = false) {
    if (!allowed.includes(category)) throw new Error('保存内容不属于当前报表。');
    const existing = payload.supplements?.[category];
    const previous = operations.find(op => op.kind === 'supplement' && op.category === category);
    if (previous) {
      Object.assign(previous.body.data, patch);
      return;
    }
    operations.push({ kind: 'supplement', category, body: {
      data: { ...(keepSavedFields ? existing?.data : {}), ...patch },
      recorded_by: '报表预览', reason,
      expected_revision: Number(revisions
        ? revisions.supplements?.[category]?.revision ?? revisions.supplementRevisions?.[category] ?? 0
        : existing?.revision ?? payload.supplement_revisions?.[category] ?? 0),
    } });
  }
  if (report === 'sales') salesOperations(draft, addSupplement);
  if (report === 'payment') paymentOperations(draft, addSupplement, options);
  if (report === 'handover') handoverOperations(draft, addSupplement, operations);
  for (const item of options.supplements || []) addSupplement(item.category, item.data, true);
  if (editor?.dirty) {
    // The service merges the loaded document under report_scope, including legacy references.
    operations.push({ kind: 'financial', body: {
      data: { ...editor.document, source: editor.document.source?.trim() || '报表手工补录' },
      expected_revision: revisions?.financialRevision ?? editor.revision,
      expected_report_token: revisions ? revisions.reportToken : editor.reportTokens?.[report], reason,
      ...(draft.resetMissingFields ? { reset_missing_fields: true } : {}),
    } });
  }
  return operations;
}

// Rebase open drafts only when this receipt replaces their exact saved version.
export function applyFinancialSaveResult(editor, parkedDrafts, result, previousTokens) {
  const tokens = result.report_tokens || {};
  for (const [report, draft] of parkedDrafts) {
    const previous = draft.context.reportToken;
    if (previous && previous === previousTokens?.[report] && tokens[report]) {
      draft.context.reportToken = tokens[report];
      draft.context.financialRevision = result.revision;
    }
  }
  editor.revision = result.revision;
  editor.reportTokens = tokens;
  editor.baseline = JSON.stringify(editor.document);
  editor.reason = '';
}
