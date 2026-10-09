# 五日三表源码对照规程

`tools/audit_customer_reports.py` 在临时 `PETROL_STATION_HOME` 中运行。输入目录含 `2026.6.25` 至 `2026.6.29` 的三份原 XLS，班报目录含同日期 XLSX；可另外传入订单目录。工具使用生产 SmartImportWorkflowService 预览及整批确认接口，明确携带修订号及交班提示确认。真实资料、含订单号的拒绝细节与导出文件只写到用户指定的新目录，不提交 Git。

```bash
PYTHONPATH=src .venv-check/bin/python tools/audit_customer_reports.py \
  --output-dir test-results/petrol-five-day-audit-new \
  --orders-root '/path/to/original-reports' \
  --extra-order-root '/path/to/order-workbooks' \
  --shift-root '/path/to/shift-workbooks'
```

返回码 2 表示需要业务核对，不能视为通过。已有输出目录拒绝覆盖。重复运行应使用新的输出目录，目录含 15 份三表参考文件、逐格差异 Excel、每日本地证据及带源码版本/来源 SHA256 的汇总 JSON。

- 源空值保持缺失；真实零值使用十进制零。比较使用业务显示精度的 Decimal HALF_UP，未增加误差容忍度。
- 原交接表分类价格是优惠后价格。挂牌价只采用班报 machine_price 与所有有销量枪价格一致的证据；多挂牌价不使用平均价。
- 赠金原表整日合计没有渠道身份时保留“未分配”，不能随意塞入现金或本金。原表应收减实收的余额不自动当优惠凭证。
- 首次历史资料财务不完整必须整批回滚。导入冲突等提前拒绝单列登记，不能把任意 blocked 状态都说成正式出报条件测试通过。
- 参考导出不登记为当前正式有效报表。6 月 25 日前历史和累计起点不复制原表计算结果，也不补零。
- 四类差异分别记录软件缺陷、输入缺失、新口径差异、原表错误。原表错误须有同表算术证据；未映射数值保持未验收状态，不计通过。

## R3当前审计记录（2026-10-09）

干净源码 `6012a8b4189110dab5e012446194f306276e8512`：692匹配、258差异、1680未映射数值、622版式/说明；五日均以 `historical_batch_incomplete` 因缺挂牌价分配/价档数量核对、泵码或回罐、实收分项拒绝历史整批，15份导出仅参考。状态为待业务核对。[去敏摘要](../releases/evidence/2026-10-09/r3-five-day-audit-summary-6012a8b.json)可审阅计数/编号/哈希；真实原表与原值仅本机Git忽略目录 `test-results/r3-five-day-audit-clean-6012a8b/`，不提交Git。

6月29日原交接表分类毛量合计与同表逐枪毛量相差4.23L，已按独立算术证据归原表错误。用户尚未确认空回罐和支付栏为0，持续按缺失阻断。该源码参考审计不能代替最终成品正式财务验收、目标Windows运行、纸张分页或客户签收。
