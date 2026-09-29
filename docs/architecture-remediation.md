# 架构整改记录

本轮按已确认的顺序完成请求隔离、写入一致性、前端整合与报表边界整改。
验证使用临时数据库；本轮不生成 Windows 安装包。

## 原有 10 项问题的处理

| 项目 | 当前实现 |
| --- | --- |
| Vue 3 统一入口 | `frontend/main.js` 启动唯一 Vue 应用，`frontend/pages/` 下七个页面直接组合 Vue 组件，使用同一运行时和构建产物。原 `static/app.js` 控制逻辑迁入按页面划分的模块。 |
| 共享应用外壳 | `shell.html`、`global-navigation.js`、`navigation.js`、`notifications.js` 统一布局、导航、站点/业务日选择与提示；hash 导航经过草稿守卫。 |
| 拆分 app.py | 保留既有 6 个领域 Router，52 行 `app.py` 仅负责组装、生命周期、中间件和静态文件。 |
| 拆分 storage.py | 既有领域 Repository/查询服务继续承担持久化；旧 `storage.py` 已退出。新事务保护不向 Router 引入 SQL。 |
| Service 边界 | HTTP 参数和错误适配在 Router，站点/导入/业务日/客户业务在 Service，事务由 Service 管理。 |
| 报表公开计算接口 | `report_service.py` 不再跨模块引用 `reports.py` 私有方法；销售汇总、价档使用共享模型，分类选择/渠道合计/枪码合计使用公开计算函数。Excel 保留原列序与版式。 |
| 统一 API 访问 | 所有 fetch 位于 `api.js`；集中处理 X-Station、错误详情、取消、超时、下载。常规请求默认 30 秒，导入/生成/备份等长请求 300 秒；超时不宣称写入失败。 |
| 状态归属 | 跨页上下文仅暴露站点、业务日和导航/草稿守卫契约；今日工作、历史、配置、分析/客户状态由页面控制器或组件持有，无 window.Petrol* 全局注册。 |
| 配置正规化 | 保留 migration 8 的站点与生效版本模型及 migration 9 的报表版本绑定；migration 10 增加配置 revision 和变更触发器，空库创建真实默认站点。配置、站点目录、默认站点分别写入。 |
| 旧实现退出 | 移除独立 Vue runtime、旧页面 JS bundles 和旧报表 CSS；静态入口仅引用 app.js、app.css、styles.css。删除重复步骤/客户页头/配置表单占位 DOM 和旧单页构建命令。 |

### 本次架构收尾

- 删除 `createWidget`、Teleport 容器适配和独立组件挂载入口；`component-host.js` 是唯一 `createApp` 调用位置。七个页面拥有自己的模板和组件注册。
- 页面控制器只协调请求和状态；列表、表单、提示、图表、对话框、班报表格均由 Vue 模板渲染。普通页面控制器不再直接写 `innerHTML`、`textContent` 或 `hidden`。
- 点击、输入和选择事件在模板中显式绑定，取消 document 级点击/输入/变更分发。`ui-actions.js` 管理操作回调与忙碌状态。
- 今日工作、导入、历史、配置、分析/客户分别持有局部响应式状态。确认人草稿在切日时清空，切站同时清空确认人缓存；同日刷新保留输入。
- 客户详情组件树统一管理加载、空结果、详情和跟进；预览组件增加 Vue 错误边界与卸载清理，补录编辑器取消自动挂载。
- 原生 DOM 仅用于 Tabulator 表格适配、文件选择、焦点/尺寸及下载等浏览器能力；这些不构成第二套页面实现。
- 架构测试约束单 Vue 根、单脚本入口、统一 API、无旧挂载适配和页面控制器 DOM 渲染，防止后续回退。

## 一致性与安全修复

- 重新分析只使用请求站点，其他标签页改变默认站点不会改变本次请求归属。
- 归档日期要求精确 `YYYY-MM-DD` 且为有效日历日期；归档路径在写入前验证位于上传根目录内，拒绝 symlink 越界。
- 删除站点的数据检查与删除位于同一个 `BEGIN IMMEDIATE` 事务；HTTP 导入、交接班、补录、跟进首次写入在同一写锁内确认站点仍存在。跟进记录也计入站点数据保护。
- 配置写入要求 `If-Match`：缺失返回 428，过期返回 409，检查、更新与审计原子提交。冲突不覆盖前端草稿。
- 切站先以目标站点头预加载业务日，再以 revision 更新默认站点，最后提交本标签页上下文；预加载失败保留原站点与业务日。
- 上传文件分块落盘，解析/入库移至线程池；数据库初始化缓存使用文件身份和 schema 版本，普通数据写入不会重复跑初始化。
- 大规模回归额外发现 RFM 对每个客户重复扫描所有客户；已改为预计算并列排名，复杂度从平方级降为 `O(n + u log u)`（u 为不同取值数），并以原算法对照并列与随机样本结果。

## API 变更

| 操作 | 接口 | 请求 |
| --- | --- | --- |
| 读取请求站点配置 | GET `/api/settings/station` | X-Station；返回 settings + revision |
| 保存业务配置 | PUT `/api/settings/station` | X-Station、If-Match、`{settings}` |
| 添加站点 | POST `/api/settings/stations` | If-Match、`{name}` |
| 设置默认站点 | PUT `/api/settings/active-station` | If-Match、`{name}`；不会改变其他标签页上下文 |
| 删除站点 | DELETE `/api/settings/stations/{name}` | If-Match；拒绝当前站点、最后站点及有业务数据的站点 |

旧 HTTP 客户端需要先读取 revision，再使用独立目录/默认站点接口；导入不再隐式创建站点。
受控恢复数据库应在停止请求后调用 `invalidate_database_initialization` 或重启进程。

## 验证

- 前端构建、内容哈希校验、ES2017 语法解析和单入口/单 Vue 根约束。
- Node 控制器行为回归；补录编辑器真实 Vue DOM 的加载、切日、保存、冲突与切站回归。
- Playwright：临时服务 `127.0.0.1:18998`，1440×1000 与 390×844；所有主页面导航、实际订单报表、客户查询、双标签隔离、预加载失败恢复、409 后保留草稿；无 pageerror。另行通过实际文件选择/预览/提交、历史详情五分区、分析键盘与指标切换、客户查询/详情/跟进保存，无页面异常或控制台警告。Browser plugin 不可用，因此使用 Playwright。
- Python 3.8 语法检查通过 70 个源文件；实际执行环境为 Python 3.12。尚未在 Windows 7 或其内嵌浏览器上运行本轮产物。
- 完整 Python 回归（含 50 万订单）：835 passed、1 skipped；跳过项是仅 Windows 可执行的真实运行时 DLL 收集检查。此前缺失的“客户8-14”文件现已找到，其证据测试通过。另有一条 Starlette/AnyIO 弃用警告。
- 确认人隔离修正后重新构建，静态产物/UI/客户证据补充回归：152 passed、1 skipped（同一 Windows DLL 检查）；内容哈希检查通过。
- Node 回归：17 个测试文件全部通过；另行执行的补录编辑器真实浏览器回归通过。
- 完整回归在最终构建完成后重新执行，避免测试收集期间读取旧 HTML、执行期间读取新 bundle 导致缓存键检查失配。

复现命令：

```sh
npm run build:frontend
node scripts/stamp-static-assets.mjs --check
node --test tests/*.mjs
PETROL_CHROMIUM=/path/to/chrome PETROL_REQUIRE_BROWSER_TEST=1 node --test tests/test_supplement_editor_runtime.mjs
.venv-check/bin/python -m pytest -q -m ''
```

普通 Node 命令在未设置浏览器路径时跳过独立浏览器测试；本轮另行显式执行该测试。

## 最终逐项核对与交付边界

原有 10 项代码整改均已落地；额外的请求隔离、配置并发写入、站点删除/首次写入事务、上传边界、日期/路径校验和 RFM 性能修复已进入回归测试。本轮架构收尾的构建、Node、Python 与 Linux Chromium 验收已完成。

**尚未完成：本轮代码对应产物在 Windows 7 实机及内嵌浏览器上的验收。** 当前环境不能替代该结果，旧安装包验收记录也不覆盖本轮代码。本轮未生成新 Windows 安装包。

`tools/accept_win7.ps1` 已补齐显式 `X-Station` 请求/上传/下载上下文，并有静态测试；脚本要求 Windows 7、临时数据目录、独立端口及产物哈希记录。取得目标环境并生成对应产物后，还需执行该脚本及人工内嵌浏览器交互核对。Linux 跳过的真实 Windows DLL 收集测试亦须在 Windows 构建环境执行。
