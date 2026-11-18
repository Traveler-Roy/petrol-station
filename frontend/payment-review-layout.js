// Keep the original cell objects for editing, change markers and report history.
export function paymentReviewRows(sheet) {
  const layout = sheet.review_layout;
  if (layout?.kind !== 'payment') return sheet.rows;
  const top = sheet.rows.find(row => row.review_role === 'heading');
  const labels = sheet.rows.find(row => row.review_role === 'channels');
  const anchor = top?.cells.find(cell => cell.column === layout.channel_start);
  if (!anchor || !labels) return sheet.rows;

  const inGroup = cell => cell.column >= layout.channel_start && cell.column <= layout.channel_end;
  const group = { ...anchor, value: '收款渠道', display: '收款渠道', channelHeading: true,
    colspan: layout.channel_end - layout.channel_start + 1, rowspan: 1 };
  const trailing = [...labels.cells, ...top.cells.filter(cell => cell.rowspan === 2)]
    .filter(cell => cell.column > layout.channel_end && cell.value != null)
    .sort((a, b) => a.column - b.column);
  return [
    { ...top, cells: [...top.cells.filter(cell => cell.column < layout.channel_start), group, ...trailing.map(cell => ({ ...cell, rowspan: 2 }))] },
    { ...labels, cells: labels.cells.filter(inGroup) },
    ...sheet.rows.filter(row => ['receipts','bonus','total'].includes(row.review_role)),
  ];
}

export function paymentDisplay(text, format) {
  if (!/^-?\d+(?:\.\d+)?$/.test(text)) return text;
  const [integer, fraction] = String(text).split('.');
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  if (format === 'money' || format === 'volume') return grouped + '.' + (fraction || '').padEnd(2, '0');
  return fraction === undefined ? grouped : grouped + '.' + fraction;
}
