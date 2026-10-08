"""Audit five original customer days in a disposable home, preserving missing facts.

This is source/model acceptance, never EXE acceptance or customer confirmation.
The staged historical batch uses the production service and must reject incomplete
financial evidence. Such days still receive clearly marked reference XLSX files.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import xlrd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

OILS = {'92#', '95#', '0#'}
DAYS = [f'2026-06-{day:02d}' for day in range(25, 30)]
CATEGORIES = {'软件缺陷', '输入缺失', '新口径差异', '原表错误'}


def number(value):
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) and math.isfinite(value)


def source_number(value):
    """A blank stays missing. Excel binary noise is handled only at comparison."""
    return format(Decimal(str(value)), 'f') if number(value) else None


def displayed(value, places=2):
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def cell_equal(expected, actual, places=2):
    if number(expected) and number(actual):
        return displayed(expected, places) == displayed(actual, places)
    return expected == actual


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def classification_rows(sheet):
    inside = False
    rows = []
    for row in range(sheet.nrows):
        values = sheet.row_values(row)
        if values[0] == '品种' and values[1] == '走字数':
            inside = True
            continue
        if inside and values[0] == '罐号':
            break
        if inside and values[0] in OILS:
            rows.append((row, values))
    return rows


def reference_inputs(payment, handover, shift_report, channels):
    """Produce staged facts exclusively from identified source fields.

    Customer classified prices are discounted payment prices, NOT listed prices.
    Single-price pump evidence requires the machine price and every active gun
    price to agree. Empty return/channel/gift values never become inferred zeros.
    """
    classifications = classification_rows(handover)
    pumps, tiers, evidence = [], [], []
    for oil in sorted(OILS):
        guns = [g for g in shift_report.guns if g['oil'] == oil]
        gross = sum((Decimal(str(g['volume'])) for g in guns), Decimal(0)) if guns else None
        returns = [source_number(v[2]) for _, v in classifications if v[0] == oil]
        returned = sum((Decimal(v) for v in returns), Decimal(0)) if returns and all(v is not None for v in returns) else None
        net = gross - returned if gross is not None and returned is not None else None
        prices = {Decimal(str(g['price'])) for g in guns if Decimal(str(g['volume'])) > 0 and g.get('price') is not None}
        oil_row = next((r for r in shift_report.oils if r['oil'] == oil), None)
        listed = Decimal(str(oil_row['machine_price'])) if oil_row and oil_row.get('machine_price') is not None else None
        price = listed if listed is not None and prices == {listed} else None
        pumps.append({'oil': oil, 'gross_liters': source_number(gross), 'returned_liters': source_number(returned)})
        tiers.append({'oil': oil, 'unit_price': source_number(price), 'net_liters': source_number(net)})
        evidence.append({'oil': oil, 'gross_source': '班报逐枪volume求和', 'return_source': '原交接表分类回罐列，任何空格保留缺失',
                         'listed_price_source': '班报machine_price与全部有销量枪price一致', 'gross_liters': source_number(gross),
                         'returned_liters': source_number(returned), 'listed_price': source_number(price)})
    categories = {payment.cell_value(row, 0): payment.row_values(row) for row in range(payment.nrows)
                  if payment.cell_value(row, 0) in {'油品销售', '会员充值', '非油品销售'}}
    if set(categories) != {'油品销售', '会员充值', '非油品销售'}:
        raise ValueError('收款原表缺少必须的三类来源行。')
    fuel, recharge, store = (categories[k] for k in ('油品销售', '会员充值', '非油品销售'))
    source_columns = {3: '现金', 4: '本站会员卡消费', 5: '富友收款', 6: '易宝收款', 8: '电汇',
                      10: '北国', 11: '滴滴', 12: '团油', 13: '抖音', 14: '交行'}
    by_label = {r['label']: r['channel_id'] for r in channels}
    settlements = []
    for column, label in source_columns.items():
        if label not in by_label:
            raise ValueError('原收款渠道未登记：' + label)
        settlements.append({'channel_id': by_label[label], 'fuel_sales': source_number(fuel[column]),
                            'non_oil_sales': source_number(store[column]), 'recharge_principal': source_number(recharge[column]),
                            'recharge_bonus': None})
    facts = {'source': '隔离验收：原始班报泵码/挂牌价＋原交接表回罐＋原收款表渠道；非现场新确认',
             'confirmed': True, 'pumps': pumps, 'price_tiers': tiers, 'settlements': settlements,
             'discount_amount': None, 'discount_source': '',
             'recharge_bonus_total':source_number(recharge[7]),
             'recharge_bonus_source':'客户原收款表会员充值行“充值返利”合计，不分摊到资金渠道' if source_number(recharge[7]) is not None else ''}
    return {'facts': facts, 'evidence': evidence,
            'unassigned_bonus': source_number(recharge[7]),
            'classification_prices_policy': '仅优惠后分类参考；不得用于优惠前挂牌价应收',
            'discount_policy': '原表应收－实收余额不视为明确优惠凭证',
            'missing_policy': '所有源空格保持缺失；未由合计残差反推零值或单价',
            'return_total_source': next((source_number(handover.cell_value(r, 2)) for r in range(handover.nrows)
                                        if handover.cell_value(r, 0) == '合计'), None)}


def first_row(sheet, label, start=1):
    return next((r for r in range(start, sheet.max_row + 1) if sheet.cell(r, 1).value == label), None)


def make_mapping(kind, source, generated):
    """Only explicit semantic mappings; unspecified numeric fields cannot pass."""
    mapping = {}
    def bind(sr, sc, sheet, tr, tc, policy='same_fact', places=2):
        if tr is not None:
            mapping[sr, sc] = (sheet, tr, tc, policy, places)
    if kind == 'sales_daily' and source.name.strip() == '销售快报':
        target = generated['销售快报']
        for row in range(source.nrows):
            label = source.cell_value(row, 0)
            if label in OILS | {'合计'}:
                tr = first_row(target, label, 5)
                for col, tc in {0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6, 6: 7}.items():
                    bind(row, col, target, tr, tc, 'baseline_missing' if col in (3, 4, 6) else 'order_count' if col == 5 else 'same_fact',
                         4 if col in (2, 6) else 0 if col == 5 else 2)
            if label == '油充值金额':
                target = generated['确认财务汇总']
                bind(row, 1, target, first_row(target, '充值本金'), 2)
    elif kind == 'payment_detail':
        target = generated['客户收款对照']
        headers = {}
        for c in range(1,target.max_column+1):
            headers.setdefault(str(target.cell(4,c).value),c)
        channel_names = {3:'现金', 4:'本站会员卡消费', 5:'富友收款', 6:'易宝收款', 7:'充值返利', 8:'电汇',
                         9:'充值卡退款（扣值）', 10:'北国', 11:'滴滴', 12:'团油', 13:'抖音', 14:'交行',
                         15:'实收金额', 16:'差额（优惠及待核对）', 17:'回罐油', 18:'交班表现金'}
        for row in range(source.nrows):
            label = source.cell_value(row, 0)
            if label not in {'油品销售', '会员充值', '非油品销售', '合计'}:
                continue
            tr = first_row(target, label, 5)
            for col in (0, 1, 2):
                bind(row, col, target, tr, col+1, 'new_receivable' if col == 2 else 'same_fact')
            for col, label in channel_names.items():
                if label in headers:
                    bind(row, col, target, tr, headers[label], 'new_sales_total' if row == 7 or col == 16 else 'same_fact')
    elif kind == 'shift_handover':
        target = generated['油枪走字']
        gun_positions = {int(target.cell(r, 2).value): r for r in range(5, target.max_row+1)
                         if number(target.cell(r, 2).value)}
        for row in range(source.nrows):
            v = source.row_values(row)
            if v[0] == '品种' and v[1] == '走字数':
                break
            for start in (0, 5):
                if v[start] in OILS and number(v[start+1]):
                    tr = gun_positions.get(int(v[start+1]))
                    for offset, tc in {0:1, 1:2, 2:4, 3:5, 4:6}.items():
                        bind(row, start+offset, target, tr, tc)
    return mapping


def inventory(day, kind, reference, generated):
    ledger = []
    for sheet in reference.sheets():
        mapping = make_mapping(kind, sheet, generated)
        for row in range(sheet.nrows):
            for col in range(sheet.ncols):
                value = sheet.cell_value(row, col)
                if value == '':
                    continue
                location = f'{sheet.name}!{get_column_letter(col+1)}{row+1}'
                target = mapping.get((row, col))
                category = ''
                if target:
                    ws, tr, tc, policy, places = target
                    actual = ws.cell(tr, tc).value
                    status = 'match' if cell_equal(value, actual, places) else 'difference'
                    output = f'{ws.title}!{get_column_letter(tc)}{tr}'
                    if status == 'match':
                        reason = '明确来源对应字段，按显示精度严格相等'
                    elif actual is None or (policy == 'baseline_missing' and not number(actual)):
                        category, reason = '输入缺失', '必须来源/历史起点未补齐；不能补零或复制原表计算结果'
                    elif policy == 'order_count':
                        category, reason = '新口径差异', '有效订单数来自原消费事实；退款保留原消费。原表车流量需核对，不能把车辆数和订单数等同'
                    elif policy in ('new_receivable', 'new_sales_total'):
                        category, reason = '新口径差异', '挂牌价优惠前应收／销售结算排除充值本金与赠金，须按新口径签收'
                    else:
                        category, reason = '软件缺陷', '同一来源字段存在差异，需进一步核对解析、模型及导出，不判通过'
                else:
                    actual, output = None, ''
                    if number(value) and sheet.cell_type(row, col) != xlrd.XL_CELL_DATE:
                        status = 'unmapped_numeric'
                        category = '输入缺失'
                        reason = '缺少可验证的字段/实体罐身份/人工快报确认映射；保留原值，未算通过'
                    else:
                        status, reason = 'layout_or_note', '原日期、文本、签字及版式保留，另由客户验收'
                delta = format(Decimal(str(actual))-Decimal(str(value)), 'f') if number(value) and number(actual) else None
                ledger.append([day, kind, location, output, status, category, value, actual, delta, reason])
    return ledger


def source_arithmetic_issues(day, books):
    """Prove original internal arithmetic errors; never label unexplained deltas."""
    issues = []
    payment = books['payment_detail'].sheet_by_index(0)
    for r in range(payment.nrows):
        v = payment.row_values(r)
        if v[0] not in {'油品销售', '会员充值', '非油品销售', '合计'}:
            continue
        if all(number(v[c]) for c in (2, 15, 16)):
            expected = Decimal(str(v[2]))-Decimal(str(v[15]))
            if displayed(expected) != displayed(v[16]):
                issues.append({'business_date':day,'category':'原表错误','cell':f'Sheet1!Q{r+1}',
                               'reason':'原表差额不等于同一行应收减实收','expected':format(expected,'f'),'actual':v[16]})
    # Customer quick report summary sums each oil's unrounded tons.
    for s in books['sales_daily'].sheets():
        if s.name.strip() != '销售快报':
            continue
        rows = [s.row_values(r) for r in range(s.nrows) if s.cell_value(r,0) in OILS]
        tr = next((r for r in range(s.nrows) if s.cell_value(r,0)=='合计'),None)
        if tr is not None:
            for c in (1,2,3,4,5,6):
                if rows and all(number(v[c]) for v in rows) and number(s.cell_value(tr,c)):
                    expected = sum((Decimal(str(v[c])) for v in rows),Decimal(0))
                    if not cell_equal(expected,s.cell_value(tr,c),4 if c in (2,6) else 2):
                        issues.append({'business_date':day,'category':'原表错误','cell':f'{s.name}!{get_column_letter(c+1)}{tr+1}',
                                       'reason':'原表合计与同列油品明细求和不一致','expected':format(expected,'f'),'actual':s.cell_value(tr,c)})
    handover = books['shift_handover'].sheet_by_index(0)
    gun_total = Decimal(0)
    inside = False
    for r in range(handover.nrows):
        v = handover.row_values(r)
        if v[0] == '品种' and v[1] == '走字数':
            inside = True
            break
        if not inside:
            for start in (0,5):
                if v[start] in OILS and number(v[start+1]) and number(v[start+4]):
                    gun_total += Decimal(str(v[start+4]))
    total_row = next((r for r in range(handover.nrows) if handover.cell_value(r,0)=='合计'),None)
    if total_row is not None and number(handover.cell_value(total_row,1)):
        original = handover.cell_value(total_row,1)
        if not cell_equal(gun_total,original):
            issues.append({'business_date':day,'category':'原表错误','cell':f'Sheet1!B{total_row+1}',
                           'reason':'原交接表分类毛走字合计不等于同表逐枪毛走字求和；不是软件生成差额',
                           'expected':format(gun_total,'f'),'actual':original})
    return issues


def discover_orders(root, extra_root):
    from petrol_station_app.business_days import infer_order_workbook_business_date
    from petrol_station_app.parser import inspect_order_workbook
    candidates = {day:[] for day in DAYS}
    for path in sorted(set(root.rglob('*.xlsx')) | (set(extra_root.rglob('*.xlsx')) if extra_root else set())):
        validation, workbook = inspect_order_workbook(path)
        if not validation.ok or workbook is None:
            continue
        try:
            inference = infer_order_workbook_business_date(workbook,'08:00')
        except ValueError:
            continue
        if inference.business_date in candidates:
            candidates[inference.business_date].append((len(workbook.fuel)+len(workbook.recharge)+len(workbook.store), path, workbook))
    selected = {}
    for day, rows in candidates.items():
        if not rows:
            raise ValueError('缺少订单原始资料：'+day)
        # Deterministic isolated audit choice, visible in the evidence manifest.
        selected[day] = max(rows,key=lambda item:(item[0],item[1].name,str(item[1])))
    return selected,candidates


def staged_batch(station, day, paths, facts):
    from petrol_station_app.smart_import_workflow_service import SmartImportUpload, SmartImportWorkflowService, SmartImportWorkflowError
    service = SmartImportWorkflowService()
    with tempfile.TemporaryDirectory(prefix='audit-staged-') as staging:
        uploads=[]
        for index,path in enumerate(paths):
            staged=Path(staging)/f'{index}{path.suffix}'
            shutil.copyfile(path,staged)
            uploads.append(SmartImportUpload(path.name,staged,sha256(staged),staged.stat().st_size))
        preview=service.preview(station,day,uploads)
    selected=[{'file_id':item['id'],'selected':True,'confirm_handover_hints':True,
               'order_business_date':day,'confirm_exclude_invalid_rows':False}
              for item in preview['files'] if item['kind'] in ('order','shift_report')]
    request={'preview_id':preview['preview_id'],'selections':selected,'confirm_date_mismatch':True,
             'confirm_expected_date_mismatch':True,'expected_revisions':preview['expected_revisions'],
             'shift_report_revisions':preview['shift_report_revisions'],
             'financial_facts':[{'business_date':day,'data':facts,'expected_revision':0,'reason':'隔离原始资料逐格验证，缺失不补零'}]}
    try:
        result=service.commit(request,station)
        return {'status':'committed','result':result}
    except SmartImportWorkflowError as exc:
        return {'status':'blocked','status_code':exc.status_code,'detail':exc.detail}


def run(output, order_root, shift_root, extra_order_root=None):
    if os.environ.get('PETROL_CUSTOMER_AUDIT_ISOLATED') != '1' or not os.environ.get('PETROL_STATION_HOME'):
        raise ValueError('验收 worker 必须由父进程分配隔离运行目录，不得连接真实业务资料。')
    from dataclasses import asdict
    from petrol_station_app.station_settings_service import StationSettingsService
    from petrol_station_app.financial_fact_service import FinancialFactService
    from petrol_station_app.settlement_calculator import canonical_facts, calculate_settlement
    from petrol_station_app.shift import default_shift_input
    from petrol_station_app.shift_report_parser import load_shift_report
    from petrol_station_app.reports import generate_reports
    from petrol_station_app.business_day_query_service import BusinessDayQueryService
    station='五日源码隔离验收站'
    config=StationSettingsService()
    settings=config.get()
    settings.update(stations=[station],active_station=station,business_day_boundary='08:00')
    # Explicitly bind the customer-documented boundary to the isolated history.
    config.save(settings,effective_at='2026-06-01 00:00:00')
    channels=FinancialFactService().channels(station)['channels']
    orders,candidates=discover_orders(order_root,extra_order_root)
    ledger,days,files,arithmetic,import_defects=[],[],{},[],[]
    for day in DAYS:
        folder=order_root/f'2026.6.{int(day[-2:])}'
        references={kind:next(folder.glob(pattern)) for kind,pattern in {
            'sales_daily':'*销售日报.xls','payment_detail':'*收款明细*.xls','shift_handover':'*交接班*.xls'}.items()}
        books={kind:xlrd.open_workbook(path,formatting_info=True) for kind,path in references.items()}
        shift_path=shift_root/f'2026.6.{int(day[-2:])}.xlsx'
        report=load_shift_report(shift_path)
        if report.shift_date!=day:
            raise ValueError('班报来源日期不符：'+day)
        inputs=reference_inputs(books['payment_detail'].sheet_by_index(0),books['shift_handover'].sheet_by_index(0),report,channels)
        facts=canonical_facts(inputs['facts'])
        _,order_path,workbook=orders[day]
        staged=staged_batch(station,day,[order_path,shift_path],facts)
        calculation=calculate_settlement(facts,[],{c['channel_id']:c for c in channels},order_count=len(workbook.fuel))
        block_code=staged.get('detail',{}).get('code') if isinstance(staged.get('detail'),dict) else None
        if staged['status']=='blocked' and block_code!='historical_batch_incomplete':
            import_defects.append({'business_date':day,'category':'软件缺陷','code':block_code,
                'reason':'整批导入在财务检查之前被拒绝；需核对真实拒绝原因，不能把所有blocked算作财务缺项检查通过',
                'details_file':day+'/evidence.json'})
        if not calculation['can_generate'] and staged['status']!='blocked':
            raise AssertionError('不完整历史批次被发布，拒绝验收。')
        if staged['status']=='blocked' and BusinessDayQueryService().analytics_days(station,cutoff=day):
            raise AssertionError('失败的历史批次留下了业务资料，拒绝验收。')
        view={'station_name':station,'business_date':day,'data':facts,'revision':0,'source_revision':0,
              'channels':channels,'refunds':[],'settlement':calculation}
        shift=default_shift_input(settings)
        shift.update(business_date=day,station_name=station,shift_report=asdict(report),confirmed_financial=view,
                     confirmed_sales_history={'previous_by_oil':{},'cumulative_tons_by_oil':{}},
                     price_detail_rows=[],sales_history={'history_incomplete':True},
                     gun_rows=[{'oil':g['oil'],'gun_no':g['gun_no'],'start_meter':g['start_volume'],
                                'end_meter':g['end_volume'],'returned_liters':None} for g in report.guns])
        target=output/day
        target.mkdir()
        generated=generate_reports(workbook,shift,target)
        counts=Counter()
        for kind,path in generated.items():
            book=load_workbook(path,data_only=True)
            rows=inventory(day,kind,books[kind],book)
            ledger.extend(rows)
            counts.update(row[4] for row in rows)
            files[f'{day}/{kind}']={'reference_sha256':sha256(references[kind]),'generated_sha256':sha256(path),
                                   'generated_file':path.name,'reference_only':True}
            book.close()
        # Known gross pump facts must remain visible even when net volume is
        # missing. This checks model output against an independent source sum.
        handover_book=load_workbook(generated['shift_handover'],data_only=True)
        pump_sheet=handover_book['油交接班表']
        for pump in facts['pumps']:
            row=first_row(pump_sheet,pump['oil'],5)
            if row is not None and pump['gross_liters'] is not None:
                actual=pump_sheet.cell(row,2).value
                expected=Decimal(pump['gross_liters'])
                matched=cell_equal(expected,actual)
                ledger.append([day,'shift_handover','班报逐枪毛走字求和/'+pump['oil'],
                    f'油交接班表!B{row}','match' if matched else 'difference','' if matched else '软件缺陷',
                    expected,actual,None,'已知确认毛走字应独立显示；回罐缺失仅阻断净量，不应隐藏毛量'])
                counts.update(['match' if matched else 'difference'])
        handover_book.close()
        arithmetic.extend(source_arithmetic_issues(day,books))
        evidence={'source_inputs':inputs,'readiness':calculation,'historical_batch':staged,
                  'order_source':{'filename':order_path.name,'sha256':sha256(order_path),
                                  'selection_policy':'整份订单表按08:00主业务日，候选最多行；相同数量按文件名确定，仅隔离对照'},
                  'order_candidates':[{'filename':p.name,'rows':n,'sha256':sha256(p)} for n,p,_ in candidates[day]],
                  'shift_source':{'filename':shift_path.name,'sha256':sha256(shift_path)}}
        (target/'evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8')
        days.append({'business_date':day,'counts':dict(counts),'historical_commit':staged['status'],
                     'historical_block_code':block_code,'financial_rejection_verified':block_code=='historical_batch_incomplete',
                     'financial_inputs_complete':calculation['can_generate'],
                     'missing_codes':sorted({r['code'] for r in calculation['missing_items']})})
    book=Workbook()
    sheet=book.active
    sheet.title='逐格差异清单'
    sheet.append(['业务日','报表','原单元格','生成单元格','状态','差异分类','原值','生成值','差额','核对依据'])
    for row in ledger:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value,str):cell.data_type='s'
    sheet.freeze_panes='A2'
    sheet.auto_filter.ref=sheet.dimensions
    issues=book.create_sheet('原表算术核验')
    issues.append(['业务日','分类','原单元格','应有值','原值','依据'])
    for issue in arithmetic:
        issues.append([issue[k] for k in ('business_date','category','cell','expected','actual','reason')])
    book.save(output/'cell-ledger.xlsx')
    counts=Counter(row[4] for row in ledger)
    result={'schema_version':2,'status':'needs_business_review','measured_at':datetime.now(timezone.utc).isoformat(),
            'source_version':subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,text=True,check=True).stdout.strip(),
            'audit_tool_sha256':sha256(Path(__file__)),
            'source_dirty':bool(subprocess.run(['git','status','--porcelain'],cwd=ROOT,capture_output=True,text=True,check=True).stdout),
            'scope':'源码服务：五日整批历史补录拒绝检查＋三表参考导出；不是正式报表或成品通过',
            'days':days,'counts':dict(counts),'difference_categories':dict(Counter(row[5] for row in ledger if row[5])),
            'original_arithmetic_issues':arithmetic,'import_defects':import_defects,'files':files,
            'limitations':['空渠道、回罐分项及赠金渠道缺失未补零，因此不能正式生成。',
                           '6月25日前历史及累计起点未提供；缺日未补零。',
                           '原分类价为优惠后价，不能替代挂牌价；无法解释的差额未自动当优惠。',
                           '现场实体罐身份、纸张实际分页、签字空位需人工验收。',
                           '源码参考导出不代表Windows或Win7安装包通过，客户签收未完成。']}
    (output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--orders-root',type=Path,default=ROOT/'prd ＆information')
    parser.add_argument('--extra-order-root',type=Path)
    parser.add_argument('--shift-root',type=Path,required=True)
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    args.output_dir=args.output_dir.resolve()
    if args.worker:
        result=run(args.output_dir,args.orders_root,args.shift_root,args.extra_order_root)
        print(json.dumps({'status':result['status'],'counts':result['counts'],'output':str(args.output_dir)},ensure_ascii=False))
        return 2 if result['status']=='needs_business_review' else 0
    if args.output_dir.exists():parser.error('输出目录必须新建；不覆盖已有客户验收资料。')
    args.output_dir.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='petrol-cell-audit-') as home:
        command=[sys.executable,str(Path(__file__).resolve()),'--worker','--output-dir',str(args.output_dir),
                 '--orders-root',str(args.orders_root.resolve()),'--shift-root',str(args.shift_root.resolve())]
        if args.extra_order_root:command += ['--extra-order-root',str(args.extra_order_root.resolve())]
        result=subprocess.run(command,env=dict(os.environ,PETROL_STATION_HOME=home,PETROL_CUSTOMER_AUDIT_ISOLATED='1'),timeout=900)
    return result.returncode


if __name__=='__main__':
    raise SystemExit(main())
