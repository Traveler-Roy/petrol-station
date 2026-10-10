# 加油站表单智能整理系统

> GitHub 托管基线：**3.0.0-r3-test.11**。历史候选见 `v3.0.0-r3-test.1` 至 `v3.0.0-r3-test.11` 标签；此前开发提交保留在 `archive/committed-main-20261010` 分支及其他开发分支。
>
> 本仓库保存代码历史。客户原始 Excel、业务截图、原始运行证据和安装包保留在本地，不随代码上传；依赖这些资料的测试需要在本地配置相应夹具，不能认为云端克隆后所有测试可直接运行。版本标签是排除资料后的源码镜像，原始冻结提交与云端提交对应关系见 [GitHub 历史清单](docs/releases/github-history.json)。正在进行的表内编辑调整尚未作为本次基线发布。
>
> 后续发布须遵守 [项目规则](AGENTS.md) 和 [版本与回滚规程](docs/交付验收操作规程.md)。避免从含原始客户资料的旧本地历史直接推送；在经过资料排除的工作副本继续提交或重复执行有记录的安全导出。


Windows 本地运行的经营数据整理工具：订单/综合班报导入、业务核对与补录、三表预览编辑和 Excel 归档、经营及客户分析。

## 从这里开始

- [现行规则与验收基线](docs/现行规则与验收基线.md)：业务日、销量、快报、隐私、正式出报的唯一现行入口。
- [发布与验收索引](docs/发布与验收索引.md)：已打包成品身份、验证证据、后续源码与未完成验收。
- [交付验收操作规程](docs/交付验收操作规程.md)：隔离测试、安装版客体验收、五日逐格差异清单。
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

现有 `.venv-check` 是开发验证环境，不是 Windows 构建环境；交付构建必须在 Windows 主机执行。历史 Win7 线的依赖单独固定在 `requirements-win7-x86.txt`，不能直接替换为通用依赖。前端资源只有修改源码时才执行 `npm run build:preview`；源码测试通过不表示交付包已更新。

## 交付构建

现行交付物有两类：Windows x64 安装程序（Inno Setup，要求 Windows 10 及以上）和 Win7 x86 解压包（在 Windows 主机用 Python 3.8 x86 构建）。构建必须在 Windows 上执行，输出目录由环境变量 `PETROL_DELIVERY_DIR` 控制，缺省为项目内 `deliverable/`：

```powershell
# PowerShell 示例：把输出直接放到 Windows 桌面
$env:PETROL_DELIVERY_DIR = "$env:USERPROFILE\Desktop\petrol-delivery"
python build_exe.py                            # x64 onedir 文件夹 + PetrolStationApp.zip
powershell -File tools\build_inno_installer.ps1   # Inno Setup 6 → PetrolStationApp-Setup-<版本>.exe
python tools\build_win7_local_output.py        # Win7 x86 版（UNC 工作区方式）
```

成品身份与验收状态以 [发布与验收索引](docs/发布与验收索引.md) 登记为准；两条交付线分别构建、分别登记。

客户运行目录、原始资料、临时环境、构建物不纳入 Git。当前 Windows x64 成品已打包为 3.0.0-test.4；身份和验证记录见[发布与验收索引](docs/发布与验收索引.md)。后续维护改动不自动重新打包。
