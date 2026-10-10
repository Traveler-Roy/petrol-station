# Windows 7 x86 通用版打包设计

日期：2026-07-23

## 目标

为加油站表单智能整理系统提供一个独立 EXE，覆盖以下环境：

- Windows 7 SP1 32 位
- Windows 7 SP1 64 位（通过系统自带 WOW64 运行 x86 程序）

该版本同时应能在常见的 Windows 10/11 x64 环境运行，但这些系统不是本次兼容验收的主要目标。

## 已确认问题

现有 `deliverable/PetrolStationApp.exe` 是 PE32+ x86-64 程序，内嵌 Python 3.11.15，并由 PyInstaller 6.11.1 构建。Python 3.11 不支持 Windows 7，因此不能通过 Windows“兼容模式”解决。

## 方案

只发布一个 32 位兼容包：

- 文件名：`PetrolStationApp-Win7-x86.exe`
- Python：3.8.10 x86
- PyInstaller：5.13.2
- pandas：2.0.3
- NumPy：1.24.4
- 打包模式：`--onefile --noconsole`
- 应用业务代码、静态页面和数据目录规则保持不变

选择 x86 是因为 32 位程序可同时运行在 Win7 x86 和 Win7 x64；项目处理的单站 Excel 文件规模不需要超过 32 位进程的可用内存。

## 构建设计

新增一套独立的 Win7 锁定依赖与构建入口，避免影响当前开发环境：

1. 用 Python 3.8.10 32 位创建专用虚拟环境。
2. 从锁定文件安装兼容版本，不复用当前 Python 3.11 环境。
3. 构建脚本启动时校验：
   - Python 必须是 3.8；
   - 指针宽度必须是 32 位；
   - PyInstaller 必须是 5.13.2。
4. 收集 Python、SQLite、SSL、加密库、ffi、压缩库、可再分发的 x86 Universal CRT/VC Runtime 及项目静态资源。
5. 输出文件使用 `Win7-x86` 后缀，避免覆盖现有 64 位交付物。
6. 对输出 PE 文件进行静态检查，必须为 `PE32 executable Intel 80386`，不能是 `PE32+ x86-64`。

PyInstaller 不能跨平台生成 Windows 包，最终 EXE 必须在 Windows x86 Python 环境中构建。优先在 Windows 7 SP1 x86 虚拟机内构建并测试；如工具链安装受限，可在较新的 Windows 中用 Python 3.8 x86 构建，但仍必须回到两台 Win7 虚拟机验收。

## 运行与错误处理

应用继续在本机启动 FastAPI/uvicorn，并自动打开默认浏览器。运行数据继续保存在桌面的 `PetrolStationApp` 文件夹。

为便于处理客户机器问题：

- 保留窗口模式日志重定向；
- 启动失败时将信息写入 `runtime/desktop.log`；
- 验收时检查端口占用回退、中文路径、无管理员权限启动；
- 将允许再分发的 x86 Universal CRT/VC Runtime 采用 app-local 方式打入 EXE，并在未预装这些运行库的干净 Win7 SP1 虚拟机中验证，避免要求客户另行下载安装。

## 测试矩阵

必须通过以下环境：

| 环境 | 必测内容 |
| --- | --- |
| Win7 SP1 x86 | 启动、导入 xls/xlsx、数据保存、报表导出、重启后数据仍在 |
| Win7 SP1 x64 | 同上，并确认 WOW64 下运行正常 |
| Win10/11 x64 | 启动与核心导入导出冒烟测试 |

每个 Win7 环境还要覆盖：

- 普通用户权限运行；
- 中文用户名或中文桌面路径；
- 无预装 Python；
- 无网络连接；
- 连续启动两次；
- 默认端口被占用；
- EXE 所在目录只读时仍能把数据写入桌面数据目录。

## 交付物

- `deliverable/PetrolStationApp-Win7-x86.exe`
- `deliverable/Windows7使用说明.txt`
- Win7 x86、Win7 x64 测试结果记录
- 可重复执行的兼容构建脚本和锁定依赖文件

## 限制

Python 3.8 和 Windows 7 均已停止安全维护。该包仅作为离线、本机、回环地址服务使用，不应开放到局域网或互联网。未来新系统用户应逐步迁移到维护中的 64 位运行时；Win7 x86 包只承担遗留系统兼容。
