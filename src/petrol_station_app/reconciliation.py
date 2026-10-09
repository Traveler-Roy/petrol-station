from __future__ import annotations

from typing import Any


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _comparison(key: str, label: str, system_value: Any, reference_value: Any) -> dict[str, Any]:
    system = round(_number(system_value), 2)
    reference = round(_number(reference_value), 2)
    difference = round(system - reference, 2)
    return {
        "key": key,
        "label": label,
        "system_value": system,
        "reference_value": reference,
        "difference": difference,
        "status": "matched" if abs(difference) < 0.01 else "difference",
    }


def build_reconciliation(
    summary: dict[str, Any],
    references: dict[str, dict[str, Any]],
    shift: dict[str, Any] | None,
    supplements: dict[str, dict[str, Any]] | None = None,
    shift_report: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return auditable differences without overwriting either data source."""
    checks: list[dict[str, Any]] = []
    sales_reference = references.get("sales_daily", {}).get("summary")
    if sales_reference:
        checks.append(
            _comparison(
                "oil_volume",
                "订单油量 vs 客户销售日报",
                summary.get("total_volume_liters"),
                sales_reference.get("total_volume_liters"),
            )
        )
    else:
        checks.append({"key": "oil_volume", "label": "订单油量 vs 客户销售日报", "status": "missing_reference"})

    payment_reference = references.get("payment_detail", {}).get("summary")
    if payment_reference:
        checks.append(
            _comparison(
                "fuel_receivable",
                "油品应收 vs 客户收款明细",
                summary.get("fuel_receivable_amount"),
                payment_reference.get("fuel_receivable_amount"),
            )
        )
        non_oil = _number(payment_reference.get("non_oil_receivable_amount"))
        manual_non_oil = ((supplements or {}).get("non_oil") or {}).get("data") or {}
        has_manual_non_oil = "cash_amount" in manual_non_oil
        system_non_oil = (
            _number(manual_non_oil.get("cash_amount"))
            if has_manual_non_oil
            else _number(summary.get("store_amount"))
        )
        if non_oil and (has_manual_non_oil or system_non_oil):
            check = _comparison("non_oil", "非油品销售", system_non_oil, non_oil)
            check["source"] = "人工/POS补录" if has_manual_non_oil else "原始订单"
            checks.append(check)
        elif non_oil:
            checks.append(
                {
                    "key": "non_oil",
                    "label": "非油品销售",
                    "status": "missing_manual_source",
                    "reference_value": non_oil,
                    "message": "原始订单未提供可统计现金金额，需要 POS 或人工补录。",
                }
            )

    meter_gross = _number(((shift_report or {}).get("gun_total") or {}).get("volume"))
    if shift_report and meter_gross:
        # 有综合班报：订单油量 vs 油机毛走字自动比对，替代 pending_shift 待接班态
        check = _comparison("shift_net_volume", "订单油量 vs 油机毛走字", summary.get("total_volume_liters"), meter_gross)
        check["message"] = (
            "口径说明：油机走字为毛口径（未扣回罐补录）；油机金额为优惠前毛口径，"
            "与订单应付金额存在天然口径差异，入账仍以订单金额为准。"
        )
        checks.append(check)
    elif shift and shift.get("gun_rows"):
        confirmed = [row for row in shift["gun_rows"] if row.get("takeover_status") == "confirmed"]
        if confirmed:
            # 与 shift.calculate_gun_rows 口径一致：净走字 = (end_meter - start_meter) - returned_liters
            shift_volume = sum(
                _number(row.get("end_meter")) - _number(row.get("start_meter")) - _number(row.get("returned_liters"))
                for row in confirmed
            )
            checks.append(_comparison("shift_net_volume", "订单油量 vs 已确认净走字", summary.get("total_volume_liters"), shift_volume))
        else:
            checks.append({"key": "shift_net_volume", "label": "订单油量 vs 已确认净走字", "status": "pending_shift"})
    else:
        checks.append({"key": "shift_net_volume", "label": "订单油量 vs 已确认净走字", "status": "pending_shift"})
    return checks
