# 两日报表对比修复验证（beta.18源码阶段）

本记录是源码验证，不表示安装包已构建、客户已验收或已更新真实安装。Win11 x64为交付目标，Win7未更新；可用基准仍待定。父候选为beta.17。

## 变更

参见[方案与规则](../plans/2026-11-07-report-comparison-gaps.md)。快报新增只读前日专有价档，恢复完整前日对比；充值增加同站紧邻前日本金与增减；未保存新业务日沿用实际实体罐布局；收款表新增只读现金差额，保持原备注及收入合计含义。没有新增SQL字段、迁移或财务确认，规则登记为`report-comparison-gaps-v2`；原财务规则、schema与来源冲突保护不变。

## 自动验证

- 114项相关后台检查通过，包含27项本次缺口和边界用例。覆盖前日专有价档、同价多行、人工0/清空、只读不落库、分表保存；已保存和原始资料充值参考、赠金排除、缺日与冲突；五个实体罐、同号不同油、新配置、先存油枪、今日快照优先；现金差额正负0/未填及Excel一致性。
- 12项浏览器检查通过，覆盖本次综合场景，以及保存/撤销/恢复、刷新滚动和实体罐出油计算回归。新现金差额在实点现金和油品现金编辑后立即计算；保存后撤销、再保存、恢复、重新打开均正确；前日专有行无编辑或增删入口；五罐布局和备注保留。
- 从只读数据库快照克隆两日私有副本，复核预览、新导出Excel和新日期承接，业务读取不产生财务保存记录；显式输入客户提供的人工事实后现金差额和五罐承接正确。原输入文件与快照哈希保持一致，真实安装未改动。私有工作簿、截图和逐格原值只留在本地，不进入GitHub。
- `tools/sync_version.py --check`通过，软件3.1.0-beta.18、Windows数字版本3.1.0.18一致。前端源码及编译静态文件与beta.17相同；浏览器使用当前后台返回的表格元数据。

后台命令覆盖：`test_report_comparison_gaps`、`test_cross_day_report_fixes`、`test_sales_recharge_amount`、`test_sales_quick_sheet`、`test_payment_original_layout`、`test_report_isolation`、`test_previous_day_import_reference`、`test_report_import_reference`、`test_printable_report_sheets`、`test_payment_running_totals`、`test_sales_display_precision`。

浏览器命令覆盖：`test_report_comparison_browser`、`test_saved_report_undo_browser`、`test_report_vertical_scroll_browser`、`test_tank_outflow_browser`。

完整JUnit、环境与私有副本证据在本地源码归档的`validation`及`private-validation`。初次验证的测试夹具表名、动态行坐标和数字类型断言已纠正；浏览器长临时路径导致的启动失败单独留存，改用短路径后12项全部通过。早期发现的前日行排序错误已修复后重跑通过，旧实体罐测试按实际布局承接规则调整并保留显式新配置不串油的检查。

## 待验及兼容

未执行beta.18成品构建、安装、客户验收、全套回归、物理打印或真实降级演练。以后的成品需单独核对UI/API/内嵌资源/安装器身份。旧程序对历史参考角色的兼容限制、既有辅助表和分析缓存断言差异继续保留，不登记为本轮通过。没有获准的可用回退目标；即使SQL schema不变，也不能宣称旧程序写入新数据安全。

现有当日已保存罐表不会自动重排；缺失人工收款、非油品、退卡和历史基数继续留空或要求确认。订单量与人工/泵码量的已知微差不被自动分摊。既有历史记录和修订保留，旧导出文件不覆盖，需重新生成后核对。
