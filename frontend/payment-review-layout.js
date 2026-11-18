// Keep the original cell objects for editing, change markers and report history.
export function paymentReviewRows(sheet) {
  const rowByNumber = new Map(sheet.rows.map(row => [row.number, row]));
  const top = rowByNumber.get(2);
  const labels = rowByNumber.get(3);
  if (!top || !labels) return sheet.rows;

  const channelsEnd = labels.cells.find(cell => cell.value === '实收金额')?.column;
  let headers = [top, labels];
  if (channelsEnd > 4) {
    const group = { address: 'D2', column: 4,
      value: '收款渠道', display: '收款渠道', descriptor: {}, rowspan: 1, colspan: channelsEnd - 4 };
    const trailing = [...labels.cells, ...top.cells.filter(cell => cell.rowspan === 2)]
      .filter(cell => cell.column >= channelsEnd && cell.value != null)
      .sort((a, b) => a.column - b.column);
    headers = [
      { ...top, cells: [...top.cells.filter(cell => cell.column <= 3), group, ...trailing.map(cell => ({ ...cell, rowspan: 2 }))] },
      { ...labels, cells: labels.cells.filter(cell => cell.column >= 4 && cell.column < channelsEnd) },
    ];
  }
  return [...headers, ...sheet.rows.filter(row => row.number >= 4 && row.number <= 8 &&
    (row.number !== 7 || row.cells.some(cell => cell.value != null || cell.descriptor.fact_target)))];
}

export function paymentDisplay(text, format) {
  if (!/^-?\d+(?:\.\d+)?$/.test(text)) return text;
  const [integer, fraction] = String(text).split('.');
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  if (format === 'money' || format === 'volume') return grouped + '.' + (fraction || '').padEnd(2, '0');
  return fraction === undefined ? grouped : grouped + '.' + fraction;
}
