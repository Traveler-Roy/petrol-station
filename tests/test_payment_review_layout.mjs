import assert from 'node:assert/strict';
import test from 'node:test';
import { paymentDisplay, paymentReviewRows } from '../frontend/payment-review-layout.js';

const cell = (column, value, rowspan = 1) => ({ column, value, rowspan, descriptor: {} });

test('review header keeps appended channels, notes and the final cash difference aligned', () => {
  const top = { number: 2, cells: [cell(1, '类别', 2), cell(2, '销售数量', 2), cell(3, '应收金额', 2), cell(4, null), cell(9, '现金差额', 2)] };
  const labels = { number: 3, cells: ['现金', '富友收款', '实收金额', '备注', '自定义渠道'].map((label, i) => cell(i + 4, label)) };
  const fuel = { number: 4, cells: [cell(1, '油品销售')] };
  const bonus = { number: 7, cells: [cell(1, null)] };
  const sheet = { rows: [top, labels, fuel, bonus, { number: 8, cells: [] }, { number: 9, cells: [] }] };
  const [header, channels, body] = paymentReviewRows(sheet);
  assert.deepEqual(header.cells.map(c => c.value), ['类别', '销售数量', '应收金额', '收款渠道', '实收金额', '备注', '自定义渠道', '现金差额']);
  assert.equal(header.cells[3].colspan, 2);
  assert.deepEqual(channels.cells.map(c => c.value), ['现金', '富友收款']);
  assert.equal(body, fuel);
  assert.deepEqual(paymentReviewRows(sheet).map(r => r.number), [2, 3, 4, 8]);
  bonus.cells[0].value = '返利分项（已有）';
  assert.equal(paymentReviewRows(sheet)[3], bonus);
  assert.equal(labels.cells[2].rowspan, 1);
});

test('formatting groups the integer part and preserves original precision and blanks', () => {
  assert.equal(paymentDisplay('', 'money'), '');
  assert.equal(paymentDisplay('0', 'money'), '0.00');
  assert.equal(paymentDisplay('-12345678901.123456789', 'money'), '-12,345,678,901.123456789');
  assert.equal(paymentDisplay('16774.01', 'volume'), '16,774.01');
});
