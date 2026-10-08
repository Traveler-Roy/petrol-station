"""Application views and workflows for operational customer intelligence."""

from __future__ import annotations

from datetime import date, datetime

from .analytics_query_service import V2_SEGMENTS, V2_SORT_KEYS, AnalyticsQueryService
from .customer_followup_service import CustomerFollowupService
from .customer_metrics_service import CustomerMetricsService
from .customer_identity_service import CustomerIdentityService, CustomerIdentityError
from .customer_identity_repository import CustomerIdentityConflict
from .operating_analysis_service import OperatingAnalysisService
from .settlement_calculator import FinancialValidationError
from .revision_service import RevisionConflictError


class CustomerApplicationError(ValueError):
    def __init__(self, detail: str, status_code: int):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class CustomerApplicationService:
    def __init__(self, queries: AnalyticsQueryService | None = None):
        self.queries = queries or AnalyticsQueryService()

    def _cutoff(self, value: str | None) -> str | None:
        try:
            return self.queries.normalize_cutoff(value)
        except ValueError as exc:
            raise CustomerApplicationError(
                "cutoff 必须是 YYYY-MM-DD 格式的有效日期。", 422
            ) from exc

    @staticmethod
    def _overview_intelligence(result: dict) -> dict:
        return {
            "model": result["model"],
            "action_summary": result["action_summary"],
            "platform_account_count": result["model"]["platform_account_count"],
        }

    def overview(self, station_name: str, cutoff: str | None) -> dict:
        requested = self._cutoff(cutoff)
        result = self.queries.load_v2(station_name, requested)
        output = {key: value for key, value in result.items() if key != "_customers"}
        output["customer_intelligence"] = self._overview_intelligence(
            self.queries.load_customer_intelligence(station_name, requested)
        )
        output['order_reference'] = True
        output['order_reference_label'] = '原消费订单参考分析；确认泵码财务单独展示'
        try:
            effective_cutoff = min((result.get('data_quality') or {}).get('cutoff') or requested or date.today().isoformat(), date.today().isoformat())
            output['operating_analysis'] = OperatingAnalysisService().overview(station_name, effective_cutoff)
        except RevisionConflictError as exc:
            raise CustomerApplicationError(str(exc),409) from exc
        except FinancialValidationError as exc:
            raise CustomerApplicationError(str(exc),422) from exc
        return output

    def actions(self, station_name: str, action: str, cutoff: str | None) -> dict:
        requested = self._cutoff(cutoff)
        if action not in {"repurchase", "maintain", "churn"}:
            raise CustomerApplicationError(f"未知客户行动类型：{action}", 422)
        result = self.queries.load_customer_intelligence(station_name, requested)
        return {
            "action": action,
            "summary": result["action_summary"][action],
            "items": result["action_lists"][action],
            "model_summary": result["model"],
        }

    def search(self, station_name: str, query: str, cutoff: str | None) -> dict:
        requested = self._cutoff(cutoff)
        needle = query.strip().lower()
        if not needle:
            raise CustomerApplicationError("请输入客户编号、手机号、卡号或车牌。", 422)
        result = self.queries.load_customer_intelligence(station_name, requested)
        items = [
            customer
            for customer in result["customer_index"].values()
            if any(
                needle in str(customer.get(field, "")).lower()
                for field in ("customer_id", "phone", "card", "plate")
            )
        ]
        items.sort(
            key=lambda customer: (
                0 if customer["customer_id"].lower() == needle else 1,
                -customer["priority"],
                customer["customer_id"],
            )
        )
        return {
            "query": query.strip(),
            "items": items[:20],
            "total": len(items),
            "limit": 20,
        }

    def customers(
        self,
        station_name: str,
        *,
        cutoff: str | None,
        segment: str | None,
        tag: str | None,
        action: str | None,
        followup_state: str | None,
        account_type: str,
        search: str | None,
        sort_by: str,
        sort_order: str,
        page: int,
        page_size: int,
    ) -> dict:
        requested = self._cutoff(cutoff)
        if segment is not None and segment not in V2_SEGMENTS:
            raise CustomerApplicationError(f"未知客户分层：{segment}", 422)
        if account_type not in {"personal", "platform"}:
            raise CustomerApplicationError(
                "account_type 仅支持 personal/platform。", 422
            )
        if account_type == "platform" and segment is not None:
            raise CustomerApplicationError("疑似平台账户不参与 RFM 分层。", 422)
        if sort_by not in V2_SORT_KEYS:
            raise CustomerApplicationError(f"不支持的排序字段：{sort_by}", 422)
        if sort_order not in {"asc", "desc"}:
            raise CustomerApplicationError("sort_order 仅支持 asc/desc。", 422)
        result = self.queries.load_customer_intelligence(station_name, requested)
        if tag is not None and tag not in result["fact_tags"]:
            raise CustomerApplicationError(f"未知事实标签：{tag}", 422)
        if action is not None and action not in {"repurchase", "maintain", "churn"}:
            raise CustomerApplicationError(f"未知客户行动类型：{action}", 422)
        if followup_state is not None and followup_state not in {
            "untracked",
            "followup",
            "reminder",
            "postpone",
        }:
            raise CustomerApplicationError(f"未知跟进状态：{followup_state}", 422)
        if account_type == "platform":
            items = [dict(customer) for customer in result["platform_accounts"]]
        elif segment is not None:
            items = [
                dict(customer) for customer in result["customers"].get(segment, [])
            ]
        else:
            items = [dict(customer) for customer in result["customer_index"].values()]
        if tag:
            items = [
                customer for customer in items if tag in customer.get("fact_tags", [])
            ]
        if action:
            items = [
                customer for customer in items if customer.get("action_type") == action
            ]
        if search:
            needle = search.strip().lower()
            items = [
                customer
                for customer in items
                if any(
                    needle in str(customer.get(field, "")).lower()
                    for field in ("customer_id", "phone", "card", "plate")
                )
            ]
        states = CustomerFollowupService().latest_by_customer(station_name, requested)
        analysis_to = requested or result["model"].get("analysis_to") or ""
        ninety_day_from = None
        try:
            ninety_day_from = (
                datetime.fromisoformat(analysis_to).date().toordinal() - 89
            )
        except (TypeError, ValueError):
            pass
        metrics: dict[str, dict[str, float]] = {}
        if ninety_day_from is not None:
            for row in CustomerMetricsService().daily_metrics(
                station_name, analysis_to
            ):
                try:
                    if (
                        datetime.fromisoformat(str(row.get("business_date") or ""))
                        .date()
                        .toordinal()
                        < ninety_day_from
                    ):
                        continue
                except ValueError:
                    continue
                customer_id = str(row.get("customer_key") or row.get("customer_id") or "")
                aggregate = metrics.setdefault(
                    customer_id, {"orders": 0.0, "amount": 0.0}
                )
                aggregate["orders"] += float(row.get("order_count") or 0)
                aggregate["amount"] += float(row.get("paid_amount") or 0)
        for customer in items:
            latest = states.get(str(customer["customer_key"]))
            customer["followup_state"] = (
                latest.get("action_type") if latest else "untracked"
            )
            customer["followup_updated_at"] = (
                latest.get("created_at", "") if latest else ""
            )
            recent = metrics.get(str(customer["customer_key"]), {})
            customer["orders_90d"] = int(recent.get("orders", 0))
            customer["amount_90d"] = round(float(recent.get("amount", 0)), 2)
        if followup_state:
            items = [
                customer
                for customer in items
                if customer.get("followup_state") == followup_state
            ]
        getters = {
            "rfm_score": lambda customer: customer.get(
                "priority", customer.get("max_daily_orders", 0)
            ),
            "r": lambda customer: customer.get("rfm", {}).get("r", 0),
            "f": lambda customer: customer.get("rfm", {}).get("f", 0),
            "m": lambda customer: customer.get("rfm", {}).get("m", 0),
            "amount": lambda customer: customer["fuel_paid_amount"],
            "orders": lambda customer: customer["orders"],
            "active_days": lambda customer: customer["active_days"],
            "last_business_date": lambda customer: customer["last_business_date"],
            "average_ticket": lambda customer: (
                customer["fuel_paid_amount"] / max(customer["orders"], 1)
            ),
        }
        items = sorted(
            items,
            key=lambda customer: (getters[sort_by](customer), customer["customer_id"]),
            reverse=sort_order == "desc",
        )
        total = len(items)
        start = (page - 1) * page_size
        return {
            "items": items[start : start + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
            "cutoff": requested or result["model"]["analysis_to"],
            "account_type": account_type,
            "selected_segment": segment,
            "selected_tag": tag,
            "selected_action": action,
            "selected_followup_state": followup_state,
            "model_summary": result["model"],
            "segments": result["segments"],
            "fact_tags": result["fact_tags"],
            "platform_account_count": result["model"]["platform_account_count"],
        }

    def _identity_key(self, station_name, identifier, cutoff=None):
        try:
            CustomerMetricsService().daily_metrics(station_name, cutoff)
            identity = CustomerIdentityService().resolve(station_name, identifier, cutoff)
        except (CustomerIdentityConflict, CustomerIdentityError) as exc:
            raise CustomerApplicationError(exc.detail, exc.status_code) from exc
        if identity is None:
            raise CustomerApplicationError("没有找到该客户。", 404)
        return identity['customer_key']

    def detail(self, station_name: str, customer_id: str, cutoff: str | None) -> dict:
        requested = self._cutoff(cutoff)
        customer_id = self._identity_key(station_name, customer_id, requested)
        result = self.queries.load_v2(station_name, requested)
        intelligence = self.queries.load_customer_intelligence(station_name, requested)
        customers = result["_customers"]
        target = next(
            (
                customer
                for customer in customers
                if customer["business_id"] == customer_id
            ),
            None,
        )
        personal = intelligence["customer_index"].get(customer_id)
        platform = intelligence["platform_index"].get(customer_id)
        if target is None:
            raise CustomerApplicationError("没有找到该客户。", 404)
        links = []
        for other in customers:
            if other["business_id"] == target["business_id"]:
                continue
            signals = [
                name
                for name in ("phone", "card", "plate")
                if target[f"{name}s"] & other[f"{name}s"]
            ]
            if signals:
                links.append({"customer_id": other["business_id"], "signals": signals})

        def change(recent: float, previous: float) -> dict:
            return {
                "recent": recent,
                "previous": previous,
                "absolute_change": round(recent - previous, 2),
                "relative_change": None
                if previous == 0
                else round((recent - previous) / previous, 4),
            }

        profile = personal or platform or {}
        series = [
            {
                "business_date": str(row.get("business_date") or ""),
                "paid_amount": float(row.get("paid_amount") or 0),
                "order_count": int(row.get("order_count") or 0),
            }
            for row in CustomerMetricsService().daily_metrics(station_name, requested)
            if str(row.get("customer_key") or row.get("customer_id") or "") == customer_id
        ][-18:]
        return {
            "customer_id": profile.get("customer_id", ""),
            "customer_key": target["business_id"],
            "identity_status": "identified",
            "exclusion_reason": "",
            "account_type": "platform" if platform else "personal",
            "phone": target.get("latest_phone") or "",
            "card": target.get("latest_card") or "",
            "plate": target.get("latest_plate") or "",
            "active_days": target["active_days"],
            "orders": target["orders"],
            "fuel_paid_amount": target["fuel_paid_amount"],
            "volume_liters": target["volume_liters"],
            "average_ticket": target["average_ticket"],
            "average_volume_per_order": target["average_volume_per_order"],
            "first_business_date": target["first_business_date"],
            "last_business_date": target["last_business_date"],
            "favorite_oil": target["favorite_oil"],
            "favorite_payment": target["favorite_payment"],
            "common_time_range": target["common_time_range"],
            "discount_amount": target["discount_amount"],
            "discount_rate": target["discount_rate"],
            "recharge_signal": {
                "has_recharge": target["recharge_amount"] > 0,
                "recharge_amount": target["recharge_amount"],
            },
            "rfm_segment": profile.get("rfm_segment"),
            "rfm_segment_label": profile.get("rfm_segment_label", ""),
            "rfm": profile.get("rfm"),
            "rfm_reason": profile.get("rfm_reason", ""),
            "fact_tags": profile.get("fact_tags", []),
            "fact_tag_labels": profile.get("fact_tag_labels", []),
            "platform_signals": profile.get("signals", []),
            "action_type": profile.get("action_type", ""),
            "action_label": profile.get("action_label", ""),
            "action_reason": profile.get("action_reason", ""),
            "suggested_action": profile.get("suggested_action", ""),
            "customer_intelligence": profile,
            "recent_change": {
                "fuel_paid_amount": change(
                    target["recent_fuel_paid_amount"],
                    target["previous_fuel_paid_amount"],
                ),
                "orders": change(target["recent_orders"], target["previous_orders"]),
            },
            "data_completeness": {
                "has_phone": bool(target["phones"]),
                "has_card": bool(target["cards"]),
                "has_plate": bool(target["plates"]),
                "cutoff": result["data_quality"]["cutoff"],
                "identified_coverage_rate": result["data_quality"][
                    "identified_coverage_rate"
                ],
            },
            "possible_identity_links": links,
            "consumption_series": series,
            "followups": CustomerFollowupService().list_for_customer(
                station_name, customer_id, cutoff=requested
            ),
        }

    def record_followup(
        self,
        station_name: str,
        customer_id: str,
        action_type: str,
        note: str,
        reminder_at: str,
    ) -> dict:
        customer_id = self._identity_key(station_name, customer_id)
        intelligence = self.queries.load_customer_intelligence(station_name, None)
        if customer_id not in intelligence["customer_index"]:
            raise CustomerApplicationError("没有找到该客户。", 404)
        try:
            item = CustomerFollowupService(require_active_station=True).record(
                station_name, customer_id, action_type, note, reminder_at
            )
        except ValueError as exc:
            raise CustomerApplicationError(str(exc), 422) from exc
        return {
            "item": item,
            "items": CustomerFollowupService().list_for_customer(
                station_name, customer_id
            ),
        }
