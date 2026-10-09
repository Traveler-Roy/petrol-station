from __future__ import annotations

from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
INFO = ROOT / "prd ＆information"
OUT = ROOT / "runtime" / "reconciliation.md"

ORDER_FILE = INFO / "石家庄建北加油站-订单明细-2026-06-26_09-28-37-258.xlsx"
SALES_FILE = INFO / "盈曦石家庄站6月25日销售日报.xls"
PAYMENT_FILE = INFO / "2026.6.25日收款明细 -石家庄.xls"
SHIFT_FILE = INFO / "油交接班表 6.25.xls"


def n(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0)


def money(value: float) -> str:
    return f"{float(value):,.2f}"


def oil_name(value: object) -> str:
    text = str(value)
    if "92#" in text:
        return "92#"
    if "95#" in text:
        return "95#"
    if "0#" in text or "柴油" in text:
        return "0#"
    return text


def read_manual_sales() -> dict[str, dict[str, float]]:
    df = pd.read_excel(SALES_FILE, sheet_name="销售快报 ", header=None).fillna("")
    result: dict[str, dict[str, float]] = {}
    for _, row in df.iterrows():
        label = str(row.iloc[0]).strip()
        if label in {"92#", "95#", "0#", "合计"}:
            result[label] = {
                "volume": float(row.iloc[1]),
                "tons": float(row.iloc[2]),
                "traffic": float(row.iloc[5]),
            }
    return result


def read_manual_payment() -> dict[str, dict[str, float]]:
    df = pd.read_excel(PAYMENT_FILE, header=None).fillna("")
    result: dict[str, dict[str, float]] = {}
    for _, row in df.iterrows():
        label = str(row.iloc[0]).strip()
        if label in {"油品销售", "会员充值", "非油品销售", "合计"}:
            result[label] = {
                "volume": float(row.iloc[1]) if row.iloc[1] != "" else 0,
                "receivable": float(row.iloc[2]) if row.iloc[2] != "" else 0,
                "cash": float(row.iloc[3]) if row.iloc[3] != "" else 0,
                "member": float(row.iloc[4]) if row.iloc[4] != "" else 0,
                "fuyou": float(row.iloc[5]) if row.iloc[5] != "" else 0,
                "yibao": float(row.iloc[6]) if row.iloc[6] != "" else 0,
                "rebate": float(row.iloc[7]) if row.iloc[7] != "" else 0,
                "wire": float(row.iloc[8]) if row.iloc[8] != "" else 0,
                "refund": float(row.iloc[9]) if row.iloc[9] != "" else 0,
                "beiguo": float(row.iloc[10]) if row.iloc[10] != "" else 0,
                "didi": float(row.iloc[11]) if row.iloc[11] != "" else 0,
                "tuanyou": float(row.iloc[12]) if row.iloc[12] != "" else 0,
                "douyin": float(row.iloc[13]) if row.iloc[13] != "" else 0,
                "boc": float(row.iloc[14]) if row.iloc[14] != "" else 0,
                "paid": float(row.iloc[15]) if row.iloc[15] != "" else 0,
                "diff": float(row.iloc[16]) if row.iloc[16] != "" else 0,
                "returned": float(row.iloc[17]) if row.iloc[17] != "" else 0,
                "shift_cash": float(row.iloc[18]) if row.iloc[18] != "" else 0,
            }
    return result


def read_manual_shift_total() -> dict[str, float]:
    df = pd.read_excel(SHIFT_FILE, header=None).fillna("")
    for _, row in df.iterrows():
        if str(row.iloc[0]).strip() == "合计":
            return {
                "walk": float(row.iloc[1]),
                "returned": float(row.iloc[2]),
                "sold": float(row.iloc[3]),
                "cash_liters": float(row.iloc[4]),
                "ic_liters": float(row.iloc[5]),
                "bank_liters": float(row.iloc[6]),
                "third_liters": float(row.iloc[7]),
                "cash_amount": float(row.iloc[9]),
                "ic_amount": float(row.iloc[10]),
                "bank_amount": float(row.iloc[11]),
                "third_amount": float(row.iloc[12]),
            }
    return {}


def order_stats() -> dict[str, object]:
    fuel = pd.read_excel(ORDER_FILE, sheet_name="油品").fillna("")
    recharge = pd.read_excel(ORDER_FILE, sheet_name="加油卡充值").fillna("")
    store = pd.read_excel(ORDER_FILE, sheet_name="便利店").fillna("")
    fuel["oil_simple"] = fuel["油号"].map(oil_name)
    fuel["pay_time"] = pd.to_datetime(fuel["支付时间"], errors="coerce")
    start = pd.Timestamp("2026-06-25 08:00:00")
    end = pd.Timestamp("2026-06-26 08:00:00")
    in_shift = fuel[(fuel["pay_time"] >= start) & (fuel["pay_time"] <= end)]
    effective = in_shift[(in_shift["订单状态"] == "已支付") & (in_shift["消单状态"] == "已消单")]
    rows = {}
    for label, frame in {"全部油品订单": fuel, "交接班时间内油品订单": in_shift, "有效油品订单": effective}.items():
        rows[label] = {
            "count": len(frame),
            "volume": float(n(frame["油量(升)"]).sum()),
            "receivable": float(n(frame["应付金额"]).sum()),
            "paid": float(n(frame["实付金额"]).sum()),
            "discount": float(n(frame["优惠金额"]).sum()),
        }
    oil_rows = {}
    for oil, frame in effective.groupby("oil_simple"):
        oil_rows[oil] = {
            "count": len(frame),
            "volume": float(n(frame["油量(升)"]).sum()),
            "receivable": float(n(frame["应付金额"]).sum()),
            "paid": float(n(frame["实付金额"]).sum()),
        }
    return {
        "fuel": fuel,
        "recharge": recharge,
        "store": store,
        "rows": rows,
        "oil_rows": oil_rows,
        "statuses": fuel["订单状态"].value_counts(dropna=False).to_dict(),
        "cancel_statuses": fuel["消单状态"].value_counts(dropna=False).to_dict() if "消单状态" in fuel else {},
        "payment_paid": fuel.groupby("支付方式")["实付金额"].sum().sort_values(ascending=False).to_dict(),
        "recharge_paid": recharge.groupby("支付方式")["实付金额"].sum().sort_values(ascending=False).to_dict(),
    }


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    manual_sales = read_manual_sales()
    manual_payment = read_manual_payment()
    manual_shift = read_manual_shift_total()
    orders = order_stats()

    lines: list[str] = []
    lines.append("# 对账诊断\n")
    lines.append("## 订单明细直接统计\n")
    for label, row in orders["rows"].items():
        lines.append(
            f"- {label}: 订单 {row['count']} 条，销量 {money(row['volume'])} L，应收 {money(row['receivable'])}，实付 {money(row['paid'])}，优惠 {money(row['discount'])}"
        )
    lines.append("\n## 销售日报：人工表 vs 订单明细交接班时间内\n")
    for oil in ["92#", "95#", "0#", "合计"]:
        manual = manual_sales.get(oil, {})
        raw = orders["oil_rows"].get(oil, {})
        raw_volume = raw.get("volume", sum(v["volume"] for v in orders["oil_rows"].values())) if oil == "合计" else raw.get("volume", 0)
        lines.append(
            f"- {oil}: 人工销量 {money(manual.get('volume', 0))} L；订单销量 {money(raw_volume)} L；差异 {money(raw_volume - manual.get('volume', 0))} L"
        )
    lines.append("\n## 收款明细：人工表关键数\n")
    for label in ["油品销售", "会员充值", "非油品销售", "合计"]:
        row = manual_payment.get(label, {})
        lines.append(
            f"- {label}: 销售数量 {money(row.get('volume', 0))}，应收 {money(row.get('receivable', 0))}，实收 {money(row.get('paid', 0))}，差额 {money(row.get('diff', 0))}，回罐油 {money(row.get('returned', 0))}"
        )
    lines.append("\n## 交接班表人工合计\n")
    lines.append(
        f"- 走字数 {money(manual_shift.get('walk', 0))}，回罐 {money(manual_shift.get('returned', 0))}，实际销量 {money(manual_shift.get('sold', 0))}"
    )
    lines.append(
        f"- 现金金额 {money(manual_shift.get('cash_amount', 0))}，IC卡金额 {money(manual_shift.get('ic_amount', 0))}，银行卡金额 {money(manual_shift.get('bank_amount', 0))}，第三方金额 {money(manual_shift.get('third_amount', 0))}"
    )
    lines.append("\n## 订单状态分布\n")
    lines.append(f"- 订单状态: {orders['statuses']}")
    lines.append(f"- 消单状态: {orders['cancel_statuses']}")
    lines.append("\n## 油品订单支付方式实付金额\n")
    for key, value in orders["payment_paid"].items():
        lines.append(f"- {key}: {money(value)}")
    lines.append("\n## 充值订单支付方式实付金额\n")
    for key, value in orders["recharge_paid"].items():
        lines.append(f"- {key}: {money(value)}")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
