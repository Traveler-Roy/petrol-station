# test.5 双架构构建交接

必须先完成最终源码和静态产物提交。以下只说明准备流程；不能用未提交的工作树登记交付。

## 1. 在 Linux 生成来源清单

在最终 Git 工作树运行：

```sh
python tools/release_source.py --output /tmp/petrol-test5-source.json
```

记录输出的完整 `PETROL_SOURCE_COMMIT`。Windows 构建时将 `PETROL_SOURCE_MANIFEST` 设为该文件的 Windows 可读路径，例如 `\\wsl.localhost\Ubuntu-24.04\tmp\petrol-test5-source.json`。Windows Git 无法读取 Linux worktree 的 `.git` 指针时，显式完整 SHA 和来源清单缺一不可。清单验证源码及已提交静态文件的 SHA-256，并拒绝未登记的生产目录文件。

如果需要复制到 Windows 本地源码目录，改用 `--export-dir` 导出到一个空目录，再完整复制该目录。导出只包含 Git 快照和 `build-source-manifest.json`，不复制 `.git`、旧构建目录及未提交文件；Windows 显式设置的完整 SHA 必须与清单一致。

## 2. Windows 分架构构建

在 Windows PowerShell 设置当前来源和已确认静态构建：

```powershell
$env:PETROL_SOURCE_COMMIT = '<完整40位小写Git SHA>'
$env:PETROL_SOURCE_MANIFEST = '<Windows可读的来源清单完整路径>'
$env:PETROL_SKIP_FRONTEND_BUILD = '1'
```

每个架构分别设置 `PETROL_BUILD_ID`，格式为 `win-x64-YYYYMMDD-<SHA前7位>` 或 `win7-x86-YYYYMMDD-<SHA前7位>`。另一架构的 ID 不会自动沿用；不设置时由脚本按该架构和本机日期生成。

使用现有 x64 Python 3.12 环境执行 `tools\build_win7_local_output.py --arch win-x64`；使用现有 Win7 x86 Python 3.8 环境执行 `tools\build_win7_local_output.py --arch win7-x86`。需要创建或核验 Win7 环境时可用 `tools\build_win7_x86.ps1`，其最终构建也走同一隔离输出入口。

默认输出位于：

```text
%LOCALAPPDATA%\PetrolStationBuild\3.0.0-test.5\<架构>\<完整SHA>\
  dist\                 程序目录和原始压缩包
  pyinstaller-work\     当前架构工作文件
  delivery\             交付压缩包副本
```

脚本不会使用旧的共享 `PetrolStationBuild\dist`。只有显式指定 `PETROL_DELIVERY_DIR` 时才复制压缩包到其他交付目录。清理范围限定当前构建的程序目录、工作目录及同名压缩包；旧版本及另一架构保留。源码在 PyInstaller 执行前后均核验；后续发现变更时拒绝生成交付压缩包。

## 3. x64 安装程序与最终核验

`tools\build_inno_installer.ps1 -PackageDir <当前x64程序目录> -DeliveryDir <本次交付目录>` 支持隔离输入和输出。也可通过 `PETROL_PACKAGE_DIR` 与 `PETROL_DELIVERY_DIR` 指定。脚本要求包内唯一的 `_source_commit`、`_build_id` 与显式来源 SHA 和 x64 架构一致；版本为 `3.0.0-test.5`，Windows `VersionInfoVersion` 为 `3.0.0.5`。

新交付 manifest 使用 x64 schema 3／Win7 x86 schema 2，登记完整 `source_snapshot_commit`、对应 `line` 和 `build_id`，并明确设置 `bundled_source_commit: true` 与 `bundled_build_id: true`。分别登记各压缩包、EXE、安装程序的真实哈希和字节数，不复用旧 manifest。

在 Linux Git 工作树执行：

```sh
python tools/verify_release.py --manifest <本次架构清单.json> --package <本次压缩包.zip>
```

核验包内完整 SHA、BUILD_ID、架构、静态资源与登记的 Git 快照一致。历史 manifest 可继续查询旧成品；新交付必须登记完整来源和两个包内身份文件。实际 Windows 构建、成品运行／导入／出报／下载／重启／离线验证，以及用户目标机器安装和打印验收仍需逐项执行。
