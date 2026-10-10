"""Create an explicit cell ledger for five customer days, without changing live data.

The original XLS layout differs from generated XLSX. Map business cells by
section/row identity; inventory everything else instead of silently skipping it.
Manual inputs copied from references are labeled as such, not independent proof.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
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
sys.path.insert(0, str(ROOT / "src"))

import xlrd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

OILS = {"92#", "95#", "0#"}
DAYS = [f"2026-06-{day:02d}" for day in range(25, 30)]


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def cell_equal(expected, actual, places=2):
    if number(expected) and number(actual):
        # Compare at the displayed precision, allowing binary floating-point noise only.
        return abs(round(expected, places) - round(actual, places)) < 10 ** (-places) / 10
    return expected == actual


def reference_inputs(payment, handover):
    """Only explicit manual input fields; never inject expected computed totals."""
    rows = []
    inside = False
    for values in handover.get_rows():
        values = [cell.value for cell in values]
        if values[0] == "品种" and values[1] == "走字数":
            inside = True
            continue
        if values[0] == "罐号":
            break
        if inside and values[0] in OILS and number(values[8]):
            rows.append({"oil": values[0], "unit_price": values[8], "returned": values[2] or 0,
                         "net_volume": values[3] or 0, "cash": values[4] or 0, "ic_card": values[5] or 0,
                         "bank_card": values[6] or 0, "third_party": values[7] or 0, "other": 0})
    categories = {payment.cell_value(row, 0): payment.row_values(row) for row in range(payment.nrows)
                  if payment.cell_value(row, 0) in {"油品销售", "会员充值", "非油品销售"}}
    fuel, recharge, store = (categories[name] for name in ("油品销售", "会员充值", "非油品销售"))
    amounts = {"现金": store[3] or 0, "会员卡": store[4] or 0, "富友": store[5] or 0,
               "易宝": store[6] or 0, "电汇": store[8] or 0}
    return {
        "classified_sales": {"rows": rows, "confirmed": True,
                             "imbalance_note": "历史客户分类原值，用于隔离验收，不更改客户数据",
                             "revision_reason": "逐格验收：渠道升数/回罐/价档取客户原表"},
        "payment_review": {"fuel_cash": fuel[3] or 0, "fuel_fuyou": fuel[5] or 0,
                           "recharge_cash": recharge[3] or 0, "recharge_fuyou": recharge[5] or 0,
                           "recharge_refund": recharge[9] or 0},
        "non_oil": {"amounts": amounts, "cash_amount": round(sum(amounts.values()), 2), "manual_confirmed": True},
        "return_oil": {"cash_actual": fuel[18]},
    }


def first_row(sheet, label, start=1):
    return next((row for row in range(start, sheet.max_row + 1) if sheet.cell(row, 1).value == label), None)


def find_tier(sheet, oil, price, start=1, price_column=2):
    return next((row for row in range(start, sheet.max_row + 1)
                 if sheet.cell(row, 1).value == oil
                 and cell_equal(price, sheet.cell(row, price_column).value)), None)


def make_mapping(kind, source, generated):
    """Return original (row,col) -> (target sheet,row,col,reason,precision)."""
    mapping = {}

    def map_cell(sr, sc, sheet, tr, tc, reason, precision=2):
        if tr is not None:
            mapping[(sr, sc)] = (sheet, tr, tc, reason, precision)

    if kind == "sales_daily" and source.name.strip() != "快报明细":
        target = generated["销售快报"]
        for row in range(source.nrows):
            label = source.cell_value(row, 0)
            if label in OILS | {"合计"}:
                tr = first_row(target, label, 9)
                for col, tc in {0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 7, 6: 6}.items():
                    reason = "订单主表与客户净销量/历史起点口径需签收" if col in {1, 2, 3, 4, 6} else "订单数与客户车流量对照"
                    map_cell(row, col, target, tr, tc, reason, 4 if col in {2, 6} else 0 if col == 5 else 2)
            if label == "油充值金额":
                map_cell(row, 1, target, 4, 5, "充值本金独立计算")
    elif kind == "sales_daily":
        target = generated["快报明细"]
        for row in range(2, source.nrows):
            oil, price = source.cell_value(row, 0), source.cell_value(row, 1)
            tr = find_tier(target, oil, price) if oil in OILS and number(price) else first_row(target, "合计")
            if oil not in OILS and not number(source.cell_value(row, 2)):
                continue
            for col in range(min(source.ncols, 8)):
                reason = "分类来源价档联动；历史缺口/累计起点须单独核对"
                map_cell(row, col, target, tr, col + 1, reason, 4 if col in {3, 7} else 0 if col == 6 else 2)
    elif kind == "payment_detail":
        target = generated["收款明细"]
        split_headers = {str(target.cell(15, col).value): col for col in range(1, target.max_column + 1)}
        channel_names = {3: "现金", 4: "本站会员卡消费", 5: "富友收款", 6: "易宝收款", 7: "充值返利",
                         8: "电汇", 9: "充值退款", 10: "北国", 11: "滴滴", 12: "团油", 13: "抖音", 14: "交行"}
        for row in range(source.nrows):
            label = source.cell_value(row, 0)
            if label not in {"油品销售", "会员充值", "非油品销售", "合计"}:
                continue
            tr, split = first_row(target, label, 9), first_row(target, label, 16)
            for col, tc in {0: 1, 1: 2, 2: 5, 15: 6, 16: 7, 17: 9, 18: 10}.items():
                map_cell(row, col, target, tr, tc, "订单口径/按渠道实收；人工输入与计算输出区分")
            for col, name in channel_names.items():
                if name in split_headers:
                    map_cell(row, col, target, split, split_headers[name],
                             "人工参考输入回写" if col in {3, 5, 9} or label == "非油品销售" else "订单渠道独立计算")
    else:
        target = generated["油交接班表"]
        gun_positions = {}
        for row in range(6, 17):
            for start in (1, 7):
                gun = target.cell(row, start + 1).value
                if number(gun):
                    gun_positions[int(gun)] = (row, start)
        classified_title = next(row for row in range(1, target.max_row + 1)
                                if str(target.cell(row, 1).value).startswith("分类收款明细（"))
        inside = False
        for row in range(source.nrows):
            values = source.row_values(row)
            if values[0] == "品种" and values[1] == "走字数":
                inside = True
                continue
            if values[0] == "罐号":
                break  # Entity mapping must be approved; do not infer it from the old table.
            if not inside:
                for start in (0, 5):
                    if values[start] in OILS and number(values[start + 1]):
                        position = gun_positions.get(int(values[start + 1]))
                        if position:
                            tr, tc = position
                            for offset, target_offset in {0: 0, 1: 1, 2: 3, 3: 4, 4: 5}.items():
                                map_cell(row, start + offset, target, tr, tc + target_offset, "班报独立来源逐枪对照")
            elif values[0] in OILS | {"合计"}:
                tr = (first_row(target, "合计", classified_title + 3) if values[0] == "合计"
                      else find_tier(target, values[0], values[8], classified_title + 3, 10))
                for col, tc in {0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6, 6: 7, 7: 8, 8: 10,
                                9: 11, 10: 13, 11: 14, 12: 12}.items():
                    map_cell(row, col, target, tr, tc,
                             "人工参考输入回写" if col in {2, 3, 4, 5, 6, 7, 8} else "分类走字/渠道金额重新计算")
    return mapping


def inventory(day, kind, reference, generated):
    ledger = []
    for sheet in reference.sheets():
        mapping = make_mapping(kind, sheet, generated)
        for row in range(sheet.nrows):
            for col in range(sheet.ncols):
                value = sheet.cell_value(row, col)
                if value == "":
                    continue
                location = f"{sheet.name}!{get_column_letter(col + 1)}{row + 1}"
                target = mapping.get((row, col))
                if target:
                    ws, tr, tc, reason, places = target
                    actual = ws.cell(tr, tc).value
                    status = "match" if cell_equal(value, actual, places) else "difference"
                    output = f"{ws.title}!{get_column_letter(tc)}{tr}"
                else:
                    actual, output = None, ""
                    if sheet.cell_type(row, col) == xlrd.XL_CELL_DATE:
                        status, reason = "layout_or_note", "表头日期由导入业务日另行验证"
                    elif number(value):
                        status, reason = "unmapped_numeric", "缺对应字段/价档/历史或实体罐映射；需要业务核对，不算通过"
                    else:
                        status, reason = "layout_or_note", "标题、注释、签字或版式文本，保留原值待人工验收"
                delta = round(actual - value, 6) if number(value) and number(actual) else None
                ledger.append([day, kind, location, output, status, value, actual, delta, reason])
    return ledger


def run(output, order_root, shift_root):
    from fastapi.testclient import TestClient
    from petrol_station_app import app as api
    from petrol_station_app.business_days import infer_order_workbook_business_date
    from petrol_station_app.parser import inspect_order_workbook
    from petrol_station_app.shift_report_parser import load_shift_report

    api._warm_v2_analytics = lambda *_: None
    orders = {}
    for path in sorted(order_root.rglob("*.xlsx")):
        validation, workbook = inspect_order_workbook(path)
        if validation.ok and workbook:
            day = infer_order_workbook_business_date(workbook).business_date
            if day in DAYS:
                orders[day] = path
    shifts = {}
    for path in sorted(shift_root.glob("*.xlsx")):
        report = load_shift_report(path)
        if report.shift_date in DAYS:
            shifts[report.shift_date] = path
    if set(orders) != set(DAYS) or set(shifts) != set(DAYS):
        raise ValueError("All five order and shift workbooks are required; no partial PASS")
    station = "验收隔离站"
    ledger, days, files = [], [], {}

    def checked(response):
        if response.status_code != 200:
            raise RuntimeError(f"Acceptance API HTTP {response.status_code}: {response.text[:400]}")
        return response.json()

    with TestClient(api.app) as client:
        settings = checked(client.get("/api/settings/station"))["settings"]
        settings.update(stations=[station], active_station=station)
        checked(client.put("/api/settings/station", json={"settings": settings}))
        for day in DAYS:
            for endpoint, path in (("orders", orders[day]), ("shift-reports", shifts[day])):
                with path.open("rb") as stream:
                    checked(client.post(f"/api/{endpoint}/import", data={"station": station}, files={"files": (path.name, stream)}))
            folder = order_root / f"2026.6.{int(day[-2:])}"
            references = {kind: next(folder.glob(pattern)) for kind, pattern in {
                "sales_daily": "*销售日报.xls", "payment_detail": "*收款明细*.xls", "shift_handover": "*交接班*.xls"}.items()}
            books = {kind: xlrd.open_workbook(path, formatting_info=True) for kind, path in references.items()}
            for category, data in reference_inputs(books["payment_detail"].sheet_by_index(0), books["shift_handover"].sheet_by_index(0)).items():
                checked(client.put(f"/api/business-days/{day}/supplements/{category}",
                                   json={"data": data, "recorded_by": "隔离验收", "reason": "客户历史原表字段，非现场新确认"}))
            checked(client.post(f"/api/business-days/{day}/confirm-shift-report", json={"confirmed_by": "隔离验收"}))
            generated = checked(client.post("/api/reports/generate", json={"business_date": day, "mode": "formal"}))
            day_counts = Counter()
            for item in generated["files"]:
                kind = item["type"]
                folder = output / day
                folder.mkdir(exist_ok=True)
                path = folder / f"{kind}.xlsx"
                shutil.copyfile(item["path"], path)
                book = load_workbook(path, data_only=True)
                rows = inventory(day, kind, books[kind], book)
                ledger.extend(rows)
                day_counts.update(row[4] for row in rows)
                files[f"{day}/{kind}"] = {"reference_sha256": hashlib.sha256(references[kind].read_bytes()).hexdigest(),
                                         "generated_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                book.close()
            days.append({"business_date": day, "counts": dict(day_counts)})
    book = Workbook()
    sheet = book.active
    sheet.title = "逐格差异清单"
    sheet.append(["业务日", "报表", "客户单元格", "生成单元格", "状态", "客户原值", "生成值", "差额", "依据/待核对原因"])
    for row in ledger:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(output / "cell-ledger.xlsx")
    counts = Counter(row[4] for row in ledger)
    result = {"schema_version": 1, "status": "needs_business_review" if counts["difference"] or counts["unmapped_numeric"] else "mapped_cells_match",
              "measured_at": datetime.now(timezone.utc).isoformat(), "days": days, "counts": dict(counts), "files": files,
              "scope": "Source API, five days and three reports; all nonempty reference cells inventoried",
              "manual_input_policy": "Reference classification and payment adjustments are explicit test inputs, not independent computed evidence",
              "limitations": ["Not current EXE/Win7 acceptance", "Entity tanks intentionally not inferred or written",
                              "Text/layout/signatures need human signoff", "Missing historical baseline is not replaced by expected totals"]}
    (output / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--orders-root", type=Path, default=ROOT / "prd ＆information")
    parser.add_argument("--shift-root", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output_dir = args.output_dir.resolve()
    if args.worker:
        result = run(args.output_dir, args.orders_root, args.shift_root)
        print(json.dumps({"status": result["status"], "counts": result["counts"], "output": str(args.output_dir)}, ensure_ascii=False))
        return 2 if result["status"] == "needs_business_review" else 0
    if args.output_dir.exists():
        parser.error("Output directory must be new; existing customer evidence is not overwritten")
    args.output_dir.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="petrol-cell-audit-") as home:
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--output-dir", str(args.output_dir),
                                 "--orders-root", str(args.orders_root.resolve()), "--shift-root", str(args.shift_root.resolve())],
                                env=dict(os.environ, PETROL_STATION_HOME=home), timeout=900)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
