import { displayUnitPrice } from './report-number.js';

// Keep decimal input as text: number inputs allow exponent notation and can
// silently clear pasted text. Never strip letters and turn a bad paste into money.
export function numericCell(descriptor = {}) {
  return ['money', 'price', 'volume', 'tons', 'count'].includes(descriptor.format);
}

export function cellEditValue(value, descriptor = {}) {
  const raw = String(value ?? '');
  if (descriptor.display_price_to_cents) return displayUnitPrice(raw);
  // Old integer facts may be stored as "2.0". Normalize only their input
  // buffer; opening/closing a cell must not rewrite saved facts or history.
  return descriptor.format === 'count' && /^\d+\.0+$/.test(raw) ? raw.split('.')[0] : raw;
}

export function validNumericDraft(value, descriptor = {}) {
  const pattern = descriptor.format === 'count' ? /^\d*$/
    : descriptor.allow_negative ? /^-?\d*(?:\.\d{0,12})?$/ : /^\d*(?:\.\d{0,12})?$/;
  return pattern.test(value) && value.replace(/^-/, '').split('.')[0].replace(/^0+/, '').length <= 13;
}

export function numericValue(value, descriptor = {}) {
  const raw = String(value ?? '').trim();
  if (!validNumericDraft(raw, descriptor) || !/\d/.test(raw) && raw !== '') return null;
  return raw.replace(/^(-?)\./, (_, sign) => sign + '0.').replace(/\.$/, '');
}

export function parseAmount(value, allowNegative = false) {
  // 预览表格可能回传带千分位的金额。
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(String(value).replace(/,/g, ""));
  return Number.isFinite(parsed) && (allowNegative || parsed >= 0) ? parsed : null;
}
