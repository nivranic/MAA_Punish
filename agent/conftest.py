"""缺少可选依赖时跳过依赖它们的回放测试，让 collection 不至于整片失败。

背景：`agent/tests` 下有一批真帧回放用例在模块顶层 import opencv（`cv2`）或 Pillow（`PIL`），
`test_support/device_evidence.py` 也是；还有更多测试是**间接**依赖——它们 import 了别的测试模块
或测试支撑模块，而那个模块才 import 可选库。CI 的 `agent_test` 只装 `requirements-dev.txt`
（= `requirements.txt` + pytest），两个库都没有，于是整个收集阶段成片报
`ModuleNotFoundError: No module named 'cv2'` / `'PIL'`。

做法：把缺的可选库逐个算 import 传递闭包——凡是直接或间接 import 缺库的文件都不收集，收尾打印
被跳过的文件数。本机装了这些库时完全不受影响（`pytest_ignore_collect` 直接返回 None）。

本机想复现 CI 这种「没有可选库」的情形，设 `MAA_TESTS_FORCE_MISSING=cv2,PIL`（老变量
`MAA_TESTS_FORCE_NO_CV2=1` 仍然认）；要让 `import cv2` 本身失败，还得往 sys.meta_path 塞一个会抛
ImportError 的 finder。
"""
import ast
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))

# 运行期可选、CI 不装的依赖；断言顺序稳定，报告里按这个顺序写。
OPTIONAL = ("cv2", "PIL")


def _importable(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _missing_optional():
    forced = os.environ.get("MAA_TESTS_FORCE_MISSING", "")
    forced_names = {part.strip() for part in forced.split(",") if part.strip()}
    if os.environ.get("MAA_TESTS_FORCE_NO_CV2") == "1":
        forced_names.add("cv2")
    return [name for name in OPTIONAL if name in forced_names or not _importable(name)]


MISSING = _missing_optional()


def _import_patterns(missing):
    return {
        name: re.compile(rf"^\s*(?:import\s+{re.escape(name)}\b|from\s+{re.escape(name)}(?:\.\w+)*\s+import)", re.M)
        for name in missing
    }


def _local_imports(path):
    try:
        source = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return set(), set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None
    names = set()
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    names.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    continue
                if node.module:
                    names.add(node.module)
                    for alias in node.names:
                        names.add(f"{node.module}.{alias.name}")
    hits = {name for name, pattern in _import_patterns(MISSING).items() if pattern.search(source)}
    return names, hits


def _build_ignore_set():
    files = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".pytest_cache"}]
        files.extend(os.path.join(dirpath, name) for name in filenames if name.endswith(".py"))
    if not files or not MISSING:
        return set()

    parsed = {path: _local_imports(path) for path in files}

    # agent/ 下的导入名是「相对于某个 sys.path 根」的：`from test_x import ...` 解析到
    # tests/test_x.py，`from test_support.device_evidence import ...` 解析到
    # test_support/device_evidence.py。按相对路径的后缀建索引，而不是只看 agent/ 根。
    index = {}
    for path in files:
        rel = os.path.relpath(path, ROOT)[:-3].replace(os.sep, ".")
        parts = rel.split(".")
        for i in range(len(parts)):
            index.setdefault(".".join(parts[i:]), set()).add(path)

    def resolve(name):
        return index.get(name, set())

    required = {path for path, (_names, hits) in parsed.items() if hits}
    changed = bool(required)
    while changed:
        changed = False
        for path, (names, _hits) in parsed.items():
            if path in required:
                continue
            for name in names:
                if resolve(name) & required:
                    required.add(path)
                    changed = True
                    break
    return required


_IGNORED = sorted(_build_ignore_set())
_IGNORED_SET = set(_IGNORED)
_MISSING_TEXT = "、".join(MISSING)


def pytest_ignore_collect(collection_path, config):
    if not MISSING or collection_path.suffix != ".py":
        return None
    try:
        resolved = os.path.abspath(str(collection_path))
    except OSError:
        return None
    return True if resolved in _IGNORED_SET else None


def pytest_report_header(config):
    if not MISSING:
        return None
    return (f"{_MISSING_TEXT} 未安装：直接或间接依赖它们的回放测试模块本次不收集"
            "（装 opencv-python-headless / Pillow 可全跑，或用 MAA_TESTS_FORCE_MISSING 复现本情形）")


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if not MISSING or not _IGNORED:
        return
    names = sorted({os.path.relpath(p, ROOT) for p in _IGNORED})
    terminalreporter.write_sep("-", f"{_MISSING_TEXT} 未安装")
    terminalreporter.write_line(
        f"跳过 {len(names)} 个直接或间接 import {_MISSING_TEXT} 的文件（含测试支撑模块），"
        "本机装齐可选依赖后这些用例会照常运行"
    )
    for name in names:
        terminalreporter.write_line(f"  - {name}")
