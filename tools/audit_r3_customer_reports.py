"""Fresh R3 five-day evidence ledger. Customer files are read-only and never published.

Missing fields stay missing. Original reports are comparison evidence, never an
implicit confirmation of financial facts. Optional reviewed JSON facts may be
supplied explicitly; otherwise only reference workbooks and missing-input results
are produced. This tool does not enable a financial version or call generation API.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import xlrd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from petrol_station_app.business_days import infer_order_workbook_business_date
from petrol_station_app.parser import inspect_order_workbook
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.shift import default_shift_input
from petrol_station_app.reports import generate_reports
from petrol_station_app.settlement_calculator import canonical_facts, calculate_settlement
from petrol_station_app.order_status import effective_fuel_frame, REFUND_STATUSES
from petrol_station_app.analytics import normalize_oil_name
from petrol_station_app.financial_rules import GENERATED_FINANCIAL_RULE_VERSION

DAYS = [f'2026-06-{day:02d}' for day in range(25, 30)]
OILS = {'92#', '95#', '0#'}
CHANNELS = {3:'现金', 4:'本站会员卡消费', 5:'富友收款', 6:'易宝收款', 8:'电汇',
            10:'北国', 11:'滴滴', 12:'团油', 13:'抖音', 14:'交行'}


def decimal(value):
    if isinstance(value, bool) or value in (None, ''):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def number_text(value):
    number = decimal(value)
    return format(number, 'f') if number is not None else None


def exact_display_equal(first, second, places):
    a, b = decimal(first), decimal(second)
    if a is None or b is None:
        return first == second
    unit = Decimal(1).scaleb(-places)
    return a.quantize(unit, rounding=ROUND_HALF_UP) == b.quantize(unit, rounding=ROUND_HALF_UP)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def original_draft(shift, payment, handover):
    """Suggestions retain source identity and blanks, and are NOT confirmed."""
    rows = [handover.row_values(row) for row in range(handover.nrows)
            if handover.cell_value(row, 0) in OILS and decimal(handover.cell_value(row, 8)) is not None]
    pumps, prices = [], []
    for oil in sorted({gun['oil'] for gun in shift.guns} & OILS):
        guns = [gun for gun in shift.guns if gun['oil'] == oil]
        gross = sum((Decimal(str(gun['end_volume'])) - Decimal(str(gun['start_volume'])) for gun in guns), Decimal(0))
        returns = [decimal(row[2]) for row in rows if row[0] == oil]
        returned = sum(returns, Decimal(0)) if returns and all(value is not None for value in returns) else None
        pumps.append({'oil':oil, 'gross_liters':format(gross,'f'), 'returned_liters':number_text(returned)})
        listed = {number_text(gun.get('price')) for gun in guns}
        # Never use the discounted classification price or the order mean.
        prices.append({'oil':oil, 'unit_price':next(iter(listed)) if len(listed)==1 else None,
            'net_liters':format(gross-returned,'f') if returned is not None else None})
    categories = {payment.cell_value(row,0):payment.row_values(row) for row in range(payment.nrows)
                  if payment.cell_value(row,0) in {'油品销售','会员充值','非油品销售'}}
    channels, settlements = [], []
    for column, label in CHANNELS.items():
        identifier = f'original-column-{column}'
        channels.append({'channel_id':identifier,'label':label,'kind':'member' if column==4 else 'receipt',
            'active':True,'display_order':column,'revision':0,'keywords':[]})
        settlements.append({'channel_id':identifier,
            'fuel_sales':number_text(categories.get('油品销售',[None]*20)[column]),
            'non_oil_sales':number_text(categories.get('非油品销售',[None]*20)[column]),
            'recharge_principal':number_text(categories.get('会员充值',[None]*20)[column]),
            # Aggregate gift money does not prove its actual receipt channel.
            'recharge_bonus':None})
    return {'source':'隔离原资料建议值；须核对确认，原空格未补零', 'confirmed':False,
        'pumps':pumps,'price_tiers':prices,'settlements':settlements,
        'discount_amount':None,'discount_source':''}, channels


def find_row(sheet, label):
    return next((row for row in range(4,sheet.max_row+1) if sheet.cell(row,1).value==label),None)


def mapping(kind, original, generated):
    result = {}
    def add(row, col, sheet, target_row, target_col, reason, places=2):
        if target_row is not None:
            result[row,col] = sheet,target_row,target_col,reason,places
    if kind=='sales_daily' and original.name.strip()=='销售快报':
        target=generated['销售快报']
        for row in range(original.nrows):
            label=original.cell_value(row,0)
            if label in OILS|{'合计'}:
                target_row=find_row(target,label)
                for col,target_col in ((1,2),(2,3),(3,4),(4,5),(5,6),(6,7)):
                    reason = '原消费订单计数对照' if col==5 else '前日或累计历史基线未补造' if col in (3,4,6) else '确认泵码净量口径'
                    add(row,col,target,target_row,target_col,reason,4 if col in (2,6) else 0 if col==5 else 2)
    elif kind=='payment_detail':
        target=generated['收款明细'];headers={target.cell(3,col).value:col for col in range(1,target.max_column+1)}
        for row in range(original.nrows):
            label=original.cell_value(row,0)
            target_label={'会员充值':'会员充值本金','合计':'销售结算合计'}.get(label,label)
            target_row=find_row(target,target_label)
            if target_row is None:continue
            for col,target_col in ((1,2),(2,3),(15,headers.get('实收金额')),(16,headers.get('待核对差额'))):
                if target_col:add(row,col,target,target_row,target_col,'本金/赠金/资金退款与销售结算分列')
            for col,label in CHANNELS.items():
                if label in headers:add(row,col,target,target_row,headers[label],'确认稳定渠道；原空格不代表零')
    elif kind=='shift_handover':
        target=generated['油枪核对参考'];positions={}
        for row in range(4,target.max_row+1):
            gun=decimal(target.cell(row,2).value)
            if gun is not None:positions[int(gun)]=row
        for row in range(original.nrows):
            values=original.row_values(row)
            if values[:2]==['品种','走字数']:break
            for start in (0,5):
                if len(values)<=start+4 or values[start] not in OILS or decimal(values[start+1]) is None:continue
                target_row=positions.get(int(values[start+1]))
                for offset,target_col in ((1,2),(2,4),(3,5),(4,6)):
                    add(row,start+offset,target,target_row,target_col,'原班报逐枪读数独立核对')
    return result


def run(args):
    output=args.output_dir.resolve()
    if output.exists():raise ValueError('输出目录必须为新目录，禁止覆盖既有客户验收证据。')
    output.mkdir(parents=True)
    orders={};shifts={}
    for path in sorted(args.orders_root.glob('*.xlsx')):
        validation,workbook=inspect_order_workbook(path)
        if validation.ok and workbook:
            day=infer_order_workbook_business_date(workbook,args.boundary).business_date
            if day in DAYS:
                if day in orders:raise ValueError('同一业务日存在多个候选订单源，须人工选择，不能覆盖。')
                orders[day]=(path,workbook)
    for path in sorted(args.shift_root.glob('*.xlsx')):
        report=load_shift_report(path)
        if report.shift_date in DAYS:
            if report.shift_date in shifts:raise ValueError('同一业务日存在多个候选班报源。')
            shifts[report.shift_date]=(path,report)
    if set(orders)!=set(DAYS) or set(shifts)!=set(DAYS):raise ValueError('五日原订单或班报不全，不生成通过结果。')
    ledger=[];days=[];files={}
    for day in DAYS:
        folder=args.references_root/f'2026.6.{int(day[-2:])}'
        references={}
        for kind,pattern in {'sales_daily':'*销售日报.xls','payment_detail':'*收款明细*.xls','shift_handover':'*交接班*.xls'}.items():
            candidates=list(folder.glob(pattern))
            if len(candidates)!=1:raise ValueError('原客户三表须各有一个可靠候选。')
            references[kind]=candidates[0]
        books={kind:xlrd.open_workbook(path,formatting_info=True) for kind,path in references.items()}
        shift_path,shift=shifts[day];order_path,workbook=orders[day]
        # Prove the old count difference from actual source status, rather than
        # automatically classifying every discrepancy as a rule change.
        effective = effective_fuel_frame(workbook.fuel)
        old_counts = Counter(normalize_oil_name(row['油号']) for _, row in effective.iterrows()
            if str(row.get('订单状态','')).strip() not in REFUND_STATUSES)
        old_counts['合计'] = sum(old_counts.values())
        facts,channels=original_draft(shift,books['payment_detail'].sheet_by_index(0),books['shift_handover'].sheet_by_index(0))
        day_dir=output/day;day_dir.mkdir()
        (day_dir/'financial-draft.json').write_text(json.dumps({'data':facts,'channels':channels,
            'source_files':{'orders':digest(order_path),'shift':digest(shift_path),**{kind:digest(path) for kind,path in references.items()}},
            'limitations':['原分类交易单价不冒充挂牌价','空白回罐/渠道/赠金分配未填零','原累计起点和6月24日事实未补造',
                '汇总退款金额无实际事件时间/身份/渠道，未推造实际退款事件']},ensure_ascii=False,indent=2),encoding='utf-8')
        refunds=[]
        if args.confirmed_facts_root:
            reviewed=json.loads((args.confirmed_facts_root/f'{day}.json').read_text(encoding='utf-8'))
            facts=canonical_facts(reviewed['data']);channels=reviewed['channels'];refunds=reviewed['refunds']
            if not facts['confirmed']:raise ValueError('提供的核对资料尚未确认。')
        settlement=calculate_settlement(canonical_facts(facts),refunds,{c['channel_id']:c for c in channels},
            order_count=len(workbook.fuel)+len(workbook.recharge)+len(workbook.store))
        settlement['order_comparison']=[]
        view={'business_date':day,'station_name':'客户五日隔离复算','data':canonical_facts(facts),
            'revision':0,'source_revision':digest(shift_path),'channels':channels,'settlement':settlement}
        inputs={**default_shift_input(),'business_date':day,'station_name':view['station_name'],
            'confirmed_financial':view,'gun_rows':[{'gun_no':g['gun_no'],'oil':g['oil'],
                'start_meter':g.get('start_volume'),'end_meter':g.get('end_volume'),'returned_liters':None} for g in shift.guns]}
        generated=generate_reports(workbook,inputs,day_dir)
        counts=Counter()
        for kind,path in generated.items():
            wb=load_workbook(path,data_only=True)
            for original in books[kind].sheets():
                targets=mapping(kind,original,wb)
                for row in range(original.nrows):
                    for col in range(original.ncols):
                        expected=original.cell_value(row,col)
                        if expected=='':continue
                        location=f'{original.name}!{get_column_letter(col+1)}{row+1}'
                        actual=None;destination='';classification='';status='原表文本/版式';reason='文字、签字与版式仍需实际打印验收'
                        target=targets.get((row,col))
                        if target:
                            sheet,tr,tc,reason,places=target;actual=sheet.cell(tr,tc).value
                            destination=f'{sheet.title}!{get_column_letter(tc)}{tr}'
                            if actual is None:status='缺项';classification='输入缺失'
                            elif exact_display_equal(expected,actual,places):status='一致'
                            else:
                                status='差异';classification='新口径差异' if '口径' in reason or '分列' in reason or '基线' in reason else '软件缺陷'
                                if kind=='sales_daily' and original.name.strip()=='销售快报' and col==5 and expected==old_counts.get(original.cell_value(row,0)):
                                    classification='新口径差异'
                                    reason='原表车流排除已退款单；R3有原支付事实的消费仍保留，实际退款另按事件日核算；已按原单状态复核计数'
                        elif decimal(expected) is not None:
                            status='待核对';classification='新口径差异' if original.name.strip()=='快报明细' else '输入缺失'
                            reason='人工快报需明确保存确认，原交易价档不替代挂牌价档' if classification=='新口径差异' else '无确认事实或实体罐身份/历史起点，未猜测映射'
                        counts[classification or status]+=1
                        ledger.append([day,kind,location,destination,status,classification,expected,actual,reason])
            files[f'{day}/{kind}']={'original_sha256':digest(references[kind]),'generated_sha256':digest(path)}
            wb.close()
        days.append({'business_date':day,'financial_inputs_complete':settlement['can_generate'],
            'missing_items':settlement['missing_items'],'counts':dict(counts)})
    book=Workbook();sheet=book.active;sheet.title='R3逐格差异'
    sheet.append(['业务日','报表','客户原单元格','新版参考单元格','状态','四类归因','原值','新版值','依据/缺项'])
    for row in ledger:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value,str):cell.data_type='s'
    sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions;book.save(output/'cell-ledger.xlsx')
    counts=Counter(row[5] or row[4] for row in ledger)
    result={'schema':'r3-five-day-audit/1','status':'needs_input_or_review' if any(not d['financial_inputs_complete'] for d in days)
        or counts['软件缺陷'] or counts['待核对'] else 'mapped_cells_compared',
        'financial_rule':GENERATED_FINANCIAL_RULE_VERSION + ' (reference only; not formally published)', 'days':days,'counts':dict(counts),'files':files,
        'limitations':['未发布正式报表，未构建成品','原表缓存值按显示精度严格比较，无放宽误差',
            '未提供确认资料时只输出原资料建议草稿，空格保留缺失','公式错误仅经独立复算证实后登记为原表错误，不把差异自动判原表错']}
    (output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':result['status'],'counts':dict(counts),'days':len(days)},ensure_ascii=False))
    return 2 if result['status']=='needs_input_or_review' else 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('orders-root','shift-root','references-root','output-dir'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--confirmed-facts-root',type=Path)
    parser.add_argument('--boundary',default='08:00')
    return run(parser.parse_args())


if __name__=='__main__':raise SystemExit(main())
