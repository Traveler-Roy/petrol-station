// Screen layouts reference workbook cells directly so edits and change markers keep their addresses.
const heading = (label, colspan = 1, rowspan = 1) => ({ label, colspan, rowspan });
const headers = labels => [labels.map(label => heading(label))];
const at = (row, column) => row.cells.find(cell => cell.column === column);
const ordered = (row, columns) => columns.map(column => at(row, column)).filter(Boolean);

function salesSummary(sheet) {
  const recharge = sheet.rows.find(row => at(row, 1)?.value === '油充值金额');
  const base = sheet.rows.find(row => at(row, 1)?.value === '累计基数补录');
  if (!recharge || !base) return null;
  const summary = sheet.rows.filter(row => row.number > 2 && row.number < recharge.number);
  return [
    { key: 'summary', columns: 7, headers: headers(['品名','销量（升）','销量（吨）','前日销量','增减情况','车流量（辆）','累计数量']),
      rows: summary.map(row => ({ ...row, total: at(row, 1)?.value === '合计' })) },
    { key: 'recharge', columns: 4, rows: [{ ...recharge, cells: ordered(recharge, [1,2,4,5]) }] },
    { key: 'bases', label: '累计基数补录', columns: 4, headers: headers(['品名','截至前日累计吨数','今日吨数','截至今日累计吨数']),
      rows: sheet.rows.filter(row => row.number > base.number).map(row => ({ ...row, cells: ordered(row, [1,2,3,4]) })) },
  ];
}

function salesDetail(sheet) {
  const groups = new Map();
  const total = sheet.rows[sheet.rows.length - 1];
  for (const row of sheet.rows.filter(row => row.number > 2 && row !== total)) {
    const oil = at(row, 1)?.value || '待填油品';
    if (!groups.has(oil)) groups.set(oil, []);
    groups.get(oil).push(row);
  }
  const rows = [];
  for (const [oil, tiers] of groups) {
    const first = rows.length === 0;
    const traffic = at(tiers[0], 7);
    rows.push({ key: 'group-' + oil, groupHeader: oil, first, cells: traffic ? [traffic] : [] });
    tiers.forEach((row, index) => rows.push({ ...row, oil, index, first, cells: ordered(row, [1,2,3,4,5,6,8]) }));
    if (tiers.length > 5) rows.push({ key: 'more-' + oil, more: oil, first, cells: [] });
  }
  // The count in G belongs to the entire group; its total stays beside the detail totals.
  rows.push({ ...total, total: true, cells: ordered(total,[1,7,3,4,5,6,8]) });
  return [{ key: 'details', columns: 7, controls: true, headers: headers(['油品','单价（元/升）','今日销量（升）','吨数（吨）','前日销量（升）','较前日增减','累计吨数']), rows }];
}

function handover(sheet) {
  const sections = [];
  for (const part of sheet.screen_sections || []) {
    const source = sheet.rows.filter(row => row.number >= part.start && (part.end == null || row.number <= part.end));
    if (part.key === 'guns') {
      const guns = [];
      for (const start of [1, 6]) {
        for (const row of source.slice(3)) {
          if (at(row, start + 1)?.value == null) continue;
          guns.push({ ...row, key: 'gun-' + at(row, start + 1).address, index: guns.length,
            cells: ordered(row, [start+1,start,start+2,start+3,start+4]) });
        }
      }
      sections.push({ ...part, columns: 5, headers: headers(['枪号','品种','接班字码','交班字码','走字数（升）']), rows: guns });
    } else if (part.key === 'prices') {
      const fixed = ['品种','单价（元/升）','走字数（升）','回罐（升）','净销量（升）'];
      sections.push({ ...part, controls: true, headers: [
        [...fixed.map(label => heading(label,1,2)), heading('渠道分配（升）',4), heading('收款金额（元）',4)],
        ['现金','IC卡','银行卡','第三方','现金','银行卡','第三方','IC卡'].map(label => heading(label)),
      ], rows: source.slice(2).map(row => ({ ...row, total: at(row,1)?.value === '合计', cells: ordered(row,[1,9,2,3,4,5,6,7,8,10,11,12,13]) })) });
    } else if (part.key === 'tanks') {
      const signature = source.find(row => row.cells.some(cell => cell.descriptor.fact_target?.field?.startsWith('signature.')));
      sections.push({ ...part, label: '', headers: [
        [heading('罐号',1,2),heading('品种',1,2),heading('接班读数',3),heading('班内变动',2),heading('交班读数',2),heading('本班出油升数',1,2)],
        ['油水总高','水高','净油升数','原发进油升数','站内移库','油水总高','净油升数'].map(label => heading(label)),
      ], rows: source.slice(1).filter(row => row !== signature).map(row => ({ ...row, cells: row.cells.filter(cell => cell.column <= part.columns) })) });
      if (signature) sections.push({ key: 'signatures', label: '交接签字', columns: 4, rows: [{ ...signature, cells: signature.cells.filter(cell => cell.descriptor.fact_target?.field?.startsWith('signature.')) }] });
    } else return null;
  }
  return sections.length ? sections : null;
}

export function reportReviewSections(sheet) {
  if (sheet.name === '销售快报') return salesSummary(sheet);
  if (sheet.name === '快报明细') return salesDetail(sheet);
  return handover(sheet);
}
