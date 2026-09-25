# 加油站表单智能整理系统

Windows 本地运行的经营数据整理工具：订单/综合班报导入、业务核对与补录、三表预览编辑和 Excel 归档、经营及客户分析。

## 从这里开始

- [现行规则与验收基线](docs/现行规则与验收基线.md)：业务日、销量、快报、隐私、正式出报的唯一现行入口。
- [发布与验收索引](docs/发布与验收索引.md)：已打包交付压缩包的身份、验证证据、后续源码与未完成验收。
- [交付验收操作规程](docs/交付验收操作规程.md)：隔离测试、Win7 客体脚本、五日逐格差异清单。
- [性能与容量验收](docs/性能与容量验收.md)：冷/热缓存、分页、容量与未承诺指标。
- [架构边界与渐进拆分](docs/架构边界与渐进拆分.md)：本轮服务抽取和后续小步拆分顺序。
- [文档索引](docs/README.md)：现行文档、发布验收证据和历史档案的统一入口。
- [主 PRD](PRD-加油站表单智能整理系统.md)、[历史开发日志](docs/archive/project-records/开发变更日志.md)：产品背景和历史演进，冲突时服从现行规则。

## 开发与回归

后端为 FastAPI + SQLite + pandas/openpyxl/xlrd；主界面为原生 JavaScript，报表工作台使用 Vue 3 + Tabulator，由 esbuild 生成本地资源。

```bash
.venv-check/bin/python -m pytest -q -p no:cacheprovider
node --test tests/test_workflow_state_ui.mjs tests/test_smart_import_ui.mjs tests/test_chart_detail_ui.mjs tests/test_analytics_ui.mjs tests/test_report_preview_audit.mjs
```

现有 `.venv-check` 是开发验证环境，不是 Win7 构建环境；Windows 7 依赖单独固定在 `requirements-win7-x86.txt`，不能直接替换为通用依赖。前端资源只有修改源码时才执行 `npm run build:preview`；源码测试通过不表示交付包已更新。

## 交付构建

交付物是压缩包（onedir 程序文件夹 + 内置启动 EXE），构建必须在 Windows 上执行。输出目录由环境变量 `PETROL_DELIVERY_DIR` 控制，缺省为项目内 `deliverable/`：

```powershell
# PowerShell 示例：把 zip 直接输出到 Windows 桌面
$env:PETROL_DELIVERY_DIR = "$env:USERPROFILE\Desktop\petrol-delivery"
python build_exe.py                 # x64 通用版
python tools\build_win7_local_output.py   # Win7 x86 版（UNC 工作区方式）
```

客户运行目录、原始资料、临时环境、构建物不纳入 Git。当前成品已打包，本轮维护不重新打包。
