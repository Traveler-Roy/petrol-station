# 3.0.0-r3-test.29 — Win7 安装候选

基于 test.27 功能源码增加独立 Windows 7 SP1 安装程序（32 位运行时，面向 32/64 位系统），保留表内编辑、三表预览与导出。原 test.27 x64 安装程序要求 Windows 10，不能用于 Win7。

内部 test.28 暴露了旧 SQLite 未启用 JSON1 时无法预览的问题。test.29 将退款及原充值订单的 JSON 读取移至 Python，保持站点、订单类型、精确身份和重复判断。数据库仍为 schema 17、财务规则 pump-settlement-v2，无新迁移。

锁定运行时：Python 3.8.10 x86、PyInstaller 5.13.2、Inno Setup 6.7.3。源码恢复校验、无 JSON1 退款检查、Win11 隔离安装、成品导入／表内修改／三表下载及重启均通过；Excel 2/1/1 张表，应收100、实收90、主表差额10。该样例缺完整确认资料，不声称完成财务签认。

真实 Win7 SP1、目标浏览器、现场安装、打印及客户签认仍待验；本轮未重跑全量与98项验收。候选尚未登记为用户认可的可用基准。没有覆盖真实安装或业务数据，也没有验证降级回滚。实际升级前完整备份程序和数据；旧程序读取新数据须隔离验证。

安装包与完整本地证据不上传仓库。构建入口：`tools/build_win7_installer.py --output-root <全新目录>`，使用 `requirements-win7-x86.txt` 的 Windows 32 位 Python 环境。安装器：`installer/PetrolStationApp-Win7.iss`。
