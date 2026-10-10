from __future__ import annotations

import os

from .paths import bundled_resource_dir


def _bundled_build_id() -> str | None:
    """交付构建把 BUILD_ID 固化为包内静态资源；源码运行返回 None。"""
    try:
        value = (bundled_resource_dir("static") / "_build_id").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


# 优先级：包内固化的 BUILD_ID（构建时写入 _build_id 资源）> PETROL_BUILD_ID 环境变量 >
# 源码直接运行默认值。环境变量在构建期设置不会被 PyInstaller 固化，不能作为打包标识。
BUILD_ID = _bundled_build_id() or os.environ.get("PETROL_BUILD_ID", "dev-source-run")
