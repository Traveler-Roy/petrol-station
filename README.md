# 加油站表单智能整理系统

把加油站每天的订单、综合班报和人工补录整理到一起，核对后生成销售日报、班结收款明细和油交接班表。希望让工作人员少做一些重复抄表、算账和对账的工作，也方便日后查找历史记录。

软件在 Windows 电脑上本地运行，通过浏览器操作。数据库、导入文件和生成的报表保存在本机，日常使用不需要连接云端服务。

## 可以做什么

- **每日对账**：导入 Excel 订单和综合班报，查看导入结果，核对泵码、销量及收款，补充缺少的数据。
- **生成报表**：预览三张报表，填写或修订允许编辑的内容，导出 Excel。修改记录和原因会留存，便于回查。
- **查看经营情况**：按站点和日期查看销量、收入、油品及收款渠道构成，比较一段时间内的变化。
- **客户跟进**：查询客户消费记录，记录沟通情况、提醒和暂缓安排。
- **历史纠错与备份**：查找历史业务日和来源文件，按规则纠正错误，创建包含数据库、来源文件及报表的完整备份。

日常操作从“今日工作”开始：选择站点和业务日，导入资料，完成核对与补录，再预览、生成报表。历史业务日、经营分析和客户运营有各自的入口。

## 当前版本

仓库保留了历史测试版本的源码和标签，具体版本见下方记录。**当前尚未确定可用基准版本。** 此前几版经试用被认定为不可用，保留代码是为了追溯开发过程，不作为安装或回退推荐。

等正在进行的修改完成并验证后，再以最新版作为后续开发和交付的基准，并记录对应的版本号、源码提交及安装包。目前不把 test.11 或尚未完成的修改登记为可用基准。

项目仍在客户试用和修订阶段。多商品订单的原始失败文件复验、客户资料与报表口径核对，以及实际安装、Excel 打印和客户签收仍有待完成。Win7 提供单独的候选包，实际 Win7 兼容性尚未验收。

安装包目前单独交付，未上传到本仓库。已安装的程序不会随仓库代码更新而自动升级。各版本的构建和验证情况见[发布与验收索引](docs/发布与验收索引.md)。

## 本地开发

后端使用 **Python、FastAPI 和 SQLite**，Excel 处理使用 pandas、openpyxl、xlrd。前端使用 **Vue 3**，报表表格使用 Tabulator，由 esbuild 打包。Windows 程序通过 PyInstaller 构建，x64 安装程序使用 Inno Setup。

以下以 Windows PowerShell 为例，需要先安装 Python 3.11、Node.js 和 npm：

```powershell
git clone https://github.com/Traveler-Roy/petrol-station.git
cd petrol-station

py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
npm run build:frontend

# 开发数据使用独立目录，端口与已安装的程序分开
$env:PETROL_STATION_HOME = Join-Path $PWD "runtime\dev-instance"
$env:PETROL_STATION_PORT = "18765"
.\.venv\Scripts\python.exe run_server.py
```

启动后打开 <http://127.0.0.1:18765>。关闭服务可在启动它的终端按 `Ctrl+C`。服务日志位于项目的 `runtime/server.out.log` 和 `runtime/server.err.log`。

Linux / WSL 也可以运行源码：使用 `python3 -m venv .venv` 创建环境，激活后安装同一份依赖；上述环境变量用 `export` 设置，再执行 `python run_server.py`。项目也提供 [Conda 环境文件](environment.yml)。Windows 成品需要在 Windows 上构建。

修改 `frontend/` 后，执行 `npm run build:frontend` 更新浏览器使用的静态资源。后端修改后需要重启开发服务。

### 测试

在项目根目录执行（PowerShell）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
$testFiles = (Get-ChildItem tests -Filter "test_*.mjs").FullName
node --test @testFiles
```

GitHub 仓库不包含客户原始 Excel、业务截图和数据库。依赖这些资料的测试需要另外准备本地测试副本；默认 Python 测试也不包含大规模专项。源码测试之外，交付前还需要用实际安装包检查界面操作、下载报表及重启后的数据。

### 目录

```text
frontend/                 Vue 页面、公共组件和前端状态
src/petrol_station_app/    后端接口、业务服务、数据存储和报表处理
tests/                    Python 和前端测试
tools/                    构建、校验及维护脚本
installer/                Windows 安装程序配置
docs/                     需求、开发说明、版本记录和验收资料
```

## 打包与版本回退

Windows x64 面向 Windows 10 及以上：先运行 `build_exe.py` 构建程序，再使用 `tools/build_inno_installer.ps1` 生成安装包。Win7 x86 使用独立的 Python 3.8 环境和 `requirements-win7-x86.txt`，构建入口见 `tools/build_win7_x86.ps1`。完整步骤及交付前检查见[交付验收操作规程](docs/交付验收操作规程.md)。

每次交付，包括测试包，都使用新的版本号，并保存对应的源码提交、Git 标签、安装包、文件校验值和变更记录。已经发出的版本不覆盖。

查找历史代码可以使用 [Git 标签](https://github.com/Traveler-Roy/petrol-station/tags)。可用基准确定后，后续版本的回退目标应选择已验证可用的版本，不能仅因某个旧版留有标签就推荐使用。

要把正在使用的软件退回旧版，还需要匹配的旧安装包和数据备份，并先检查旧程序是否能读取当前数据库。程序回退与数据恢复分开处理，不能直接用旧备份覆盖升级后新增的业务数据。

更早的材料见[历史版本盘点](docs/releases/version-history.json)。目前保存的记录不能证明覆盖了第一次开发以来的所有版本，也不代表每个旧版本都已完成回退演练。

## 项目文档

- [业务规则](docs/现行规则与验收基线.md)：业务日、销量、收款和正式出报的计算口径。
- [产品需求](PRD-加油站表单智能整理系统.md)：项目背景与需求说明。
- [架构说明](docs/archive/project-records/架构边界与渐进拆分.md)：前后端结构及模块职责。
- [完整文档目录](docs/README.md)：开发记录、验收资料和历史文档。
- [协作约定](AGENTS.md)：版本留存、数据保护和 GitHub 同步规则。

云端历史已排除客户资料，因此部分提交号与原始本地记录不同。需要核对时，查看[提交对应表](https://github.com/Traveler-Roy/petrol-station/blob/main/docs/releases/github-history.json)。
