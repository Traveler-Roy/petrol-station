import os

# 交付构建的 BUILD_ID 由构建入口注入（build_exe.py / build_win7_x86.py 按线设置
# PETROL_BUILD_ID，x64 线为 win-x64-...，Win7 线为 win7-x86-...）；
# 源码直接运行（开发、回归）使用 dev-source-run，避免共享源码被手工改成某一条线的标识。
BUILD_ID = os.environ.get("PETROL_BUILD_ID", "dev-source-run")
