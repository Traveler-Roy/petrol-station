# 3.0.0-r3-test.30 — Win7预览日期与重试修复

用户Win7 SP1英文区域下，test.29预览因中文strftime格式串抛出UnicodeEncodeError；点击“重新读取”又把MouseEvent当成业务日期。现改为Unicode年月日拼接，按钮显式调用loadPreview()。

Windows Python 3.8 x86进程内分别检查英文1252和中文936：旧英文错误复现，新输出一致，中文输出与旧版本一致。实际新EXE在Win11完成隔离安装、导入、模拟503后的界面重试、原格修改、三表下载及重启。应收100、实收90、主表差额10，工作表数量2/1/1；样例未完成全部财务确认，不登记签认。

Win7虚拟机与客户实机复测仍待完成，未重跑全量或98项，也未做物理打印。未覆盖真实安装、未修改系统区域设置。schema17和pump-settlement-v2保持不变，无新迁移。已有test.29归档和标签保留，新候选仍待用户确认可用。回滚尚未演练；升级前完整备份程序和数据。

安装包、原始日志及客户资料本地留存，不上传GitHub。构建入口与Win7安装说明见tools/build_win7_installer.py和docs/delivery/Win7安装版说明.txt。
