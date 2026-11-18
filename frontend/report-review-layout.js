// Screen layouts reference workbook cells directly so edits and change markers keep their addresses.
const heading = (label, colspan = 1, rowspan = 1) => ({ label, colspan, rowspan });
const headers = labels => [labels.map(label => heading(label))];
const at = (row, column) => row.cells.find(cell => cell.column === column);
const ordered = (row, columns) => columns.map(column => at(row, column)).filter(Boolean);

function salesSummary(sheet) {
  const { recharge_columns: amount, base_columns: bases } = sheet.review_layout;
  const recharge = sheet.rows.find(row => row.review_role === 'recharge');
  if (!recharge) return null;
  const summary = sheet.rows.filter(row => ['summary', 'total'].includes(row.review_role));
  return [
    { key: 'summary', columns: 7, headers: headers(['品名','销量（升）','销量（吨）','前日销量','增减情况','车流量（辆）','累计数量']),
      rows: summary.map(row => ({ ...row, total: row.review_role === 'total' })) },
    { key: 'recharge', columns: 4, amountLabels: { [amount.previous]: '前日金额', [amount.change]: '较前日增减' }, rows: [{ ...recharge, cells: ordered(recharge, [amount.label, amount.current, amount.previous, amount.change]) }] },
    { key: 'bases', label: '累计基数补录', columns: 4, headers: headers(['品名','截至前日累计吨数','今日吨数','截至今日累计吨数']),
      rows: sheet.rows.filter(row => row.review_role === 'base').map(row => ({ ...row, cells: ordered(row, bases) })) },
  ];
}

function salesDetail(sheet) {
  const groups = new Map();
  const cols = sheet.review_layout.columns;
  const detailColumns = [cols.oil, cols.unit_price, cols.net_liters, cols.tons, cols.previous_liters, cols.change, cols.cumulative_tons];
  const total = sheet.rows.find(row => row.review_role === 'total');
  if (!total) return null;
  for (const row of sheet.rows.filter(row => row.review_role === 'tier')) {
    const oil = at(row, cols.oil)?.value || '待填油品';
    if (!groups.has(oil)) groups.set(oil, []);
    groups.get(oil).push(row);
  }
  const rows = [];
  for (const [oil, tiers] of groups) {
    const first = rows.length === 0;
    const traffic = at(tiers[0], cols.traffic);
    rows.push({ key: 'group-' + oil, groupHeader: oil, first, cells: traffic ? [traffic] : [] });
    tiers.forEach((row, index) => rows.push({ ...row, oil, index, first, cells: ordered(row, detailColumns) }));
    if (tiers.length > 5) rows.push({ key: 'more-' + oil, more: oil, first, cells: [] });
  }
  // The traffic count belongs to the entire group; its total stays beside the detail totals.
  rows.push({ ...total, total: true, cells: ordered(total, [cols.oil, cols.traffic, ...detailColumns.slice(2)]) });
  return [{ key: 'details', trafficColumn: cols.traffic, columns: 7, controls: true, headers: headers(['油品','单价（元/升）','今日销量（升）','吨数（吨）','前日销量（升）','较前日增减','累计吨数']), rows }];
}

function handover(sheet) {
  const sections = [];
  for (const part of sheet.screen_sections || []) {
    const source = sheet.rows.filter(row => row.number >= part.start && (part.end == null || row.number <= part.end));
    if (part.key === 'guns') {
      const byNumber = new Map(source.map(row => [row.number, row]));
      const guns = sheet.review_layout.gun_rows.map(({row: number, columns}, index) => {
        const row = byNumber.get(number);
        const cells = ordered(row, columns);
        return { ...row, key: 'gun-' + cells[0].address, index, cells };
      });
      sections.push({ ...part, columns: 5, headers: headers(['枪号','品种','接班字码','交班字码','走字数（升）']), rows: guns });
    } else if (part.key === 'prices') {
      const fixed = ['品种','单价（元/升）','走字数（升）','回罐（升）','净销量（升）'];
      sections.push({ ...part, controls: true, headers: [
        [...fixed.map(label => heading(label,1,2)), heading('渠道分配（升）',4), heading('收款金额（元）',4)],
        ['现金','IC卡','银行卡','第三方','现金','银行卡','第三方','IC卡'].map(label => heading(label)),
      ], rows: source.filter(row => row.number >= part.data_start).map(row => ({ ...row, total: row.number === part.end, cells: ordered(row, part.display_columns) })) });
    } else if (part.key === 'tanks') {
      const signature = source.find(row => row.number === part.signature_row);
      sections.push({ ...part, label: '', headers: [
        [heading('罐号',1,2),heading('品种',1,2),heading('接班读数',3),heading('班内变动',2),heading('交班读数',2),heading('本班出油升数',1,2)],
        ['油水总高','水高','净油升数','原发进油升数','站内移库','油水总高','净油升数'].map(label => heading(label)),
      ], rows: source.filter(row => row.number >= part.data_start && row.number < part.signature_row).map(row => ({ ...row, cells: row.cells.filter(cell => cell.column <= part.columns) })) });
      if (signature) sections.push({ key: 'signatures', label: '交接签字', columns: 4, rows: [{ ...signature, cells: signature.cells.filter(cell => cell.descriptor.fact_target?.field?.startsWith('signature.')) }] });
    } else return null;
  }
  return sections.length ? sections : null;
}

export function reportReviewSections(sheet) {
  if (sheet.review_layout?.kind === 'sales_summary') return salesSummary(sheet);
  if (sheet.review_layout?.kind === 'sales_detail') return salesDetail(sheet);
  return sheet.review_layout?.kind === 'handover' ? handover(sheet) : null;
}
