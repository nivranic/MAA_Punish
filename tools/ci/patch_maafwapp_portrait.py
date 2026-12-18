#!/usr/bin/env python3
"""给 MaaFwApp 的 MainActivity 钉竖屏，可重复执行。

项目策略要求 MaaFw App 始终竖屏（游戏在后台跑）。上游 MaaFwApp 的 MainActivity
没有声明 screenOrientation，`configChanges` 又让 Activity 旋转时不重建，于是只要
屏幕被别人转到横的——全屏预览请求过 SENSOR_LANDSCAPE、预览期间进程被杀、vivo
锁屏画报强制横屏——整块界面就会一直横着。

`build-a26r9/maafwapp` 是被 `.gitignore` 的构建树，重新 clone 或更新 MaaFwApp
会把改动冲掉，所以这个补丁放进仓库，由出包脚本在编译前调用。幂等：已经打过的文件
直接跳过。

用法：
    python tools/ci/patch_maafwapp_portrait.py [--app-dir build-a26r9/maafwapp]
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

IMPORT_LINE = "import android.content.pm.ActivityInfo"
ANCHOR_LINE = "super.onCreate(savedInstanceState)"
PORTRAIT_LINE = "requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_PORTRAIT"
COMMENT_LINES = (
    "        // 主界面固定竖屏（项目策略：MaaFw App 必须竖屏，游戏在后台跑）。",
    "        // 不这么钉的话，只要屏幕被别人转到横的——全屏预览请求过 SENSOR_LANDSCAPE、",
    "        // 预览期间进程被杀、vivo 锁屏画报强制横屏——这里就会跟着横过来，而且因为",
    "        // configChanges 带 orientation，Activity 不会重建，要手动再转回来才恢复。",
    "        // 全屏预览自己会临时请求横屏，退出时恢复成这里设置的 PORTRAIT。",
)


class PatchError(RuntimeError):
    """目标文件的结构和预期不符，宁可失败也不写坏源码。"""


def activity_path(app_dir: Path) -> Path:
    return app_dir / "app/src/main/java/com/aliothmoon/maafw/MainActivity.kt"


def patch_text(source: str) -> tuple[str, bool]:
    """返回 (打补丁后的文本, 是否改动)。已打过补丁时原样返回。"""
    if PORTRAIT_LINE in source:
        return source, False
    lines = source.splitlines(keepends=True)
    anchor_index = next(
        (index for index, line in enumerate(lines) if ANCHOR_LINE in line),
        None,
    )
    if anchor_index is None:
        raise PatchError(f"MainActivity.kt 里找不到 {ANCHOR_LINE!r}，上游结构可能变了")
    if IMPORT_LINE not in source:
        package_index = next(
            (index for index, line in enumerate(lines) if line.startswith("package ")),
            None,
        )
        if package_index is None:
            raise PatchError("MainActivity.kt 里找不到 package 声明")
        # 放在 package 后空一行、紧挨其它 import，保持 Kotlin 常见排序不被破坏太多。
        insert_at = package_index + 2 if package_index + 1 < len(lines) and not lines[package_index + 1].strip() else package_index + 1
        lines.insert(insert_at, IMPORT_LINE + "\n")
        anchor_index = next(
            index for index, line in enumerate(lines) if ANCHOR_LINE in line
        )
    block = [line + "\n" for line in COMMENT_LINES] + ["\n        " + PORTRAIT_LINE + "\n"]
    # 锚点行后面可能是空行，插在空行之后，避免把已有空行挤成两行。
    insert_at = anchor_index + 1
    if insert_at < len(lines) and not lines[insert_at].strip():
        insert_at += 1
    lines[insert_at:insert_at] = block
    return "".join(lines), True


def patch_file(app_dir: Path) -> bool:
    path = activity_path(app_dir)
    if not path.is_file():
        print(f"skip: 找不到 {path}（还没有 MaaFwApp 构建树）")
        return False
    source = path.read_text(encoding="utf-8")
    patched, changed = patch_text(source)
    if not changed:
        print(f"skip: 已经打过竖屏补丁 {path}")
        return False
    if PORTRAIT_LINE not in patched or IMPORT_LINE not in patched:
        raise PatchError("补丁后自检失败，未写入文件")
    path.write_text(patched, encoding="utf-8", newline="\n")
    print(f"patched: {path}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="给 MaaFwApp MainActivity 钉竖屏（幂等）")
    parser.add_argument("--app-dir", type=Path, default=Path("build-a26r9/maafwapp"))
    args = parser.parse_args()
    try:
        patch_file(args.app_dir)
    except PatchError as error:
        print(f"patch_maafwapp_portrait: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
