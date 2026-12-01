"""缺少 opencv 时跳过依赖它的回放测试，让 collection 不至于整片失败。

背景：`agent/tests` 下有一批真帧回放用例在模块顶层 `import cv2`，`test_support/device_evidence.py`
也是；还有更多测试是**间接**依赖——它们 import 了别的测试模块或测试支撑模块，而那个模块才
import cv2。CI 的 `agent_test` 只装 `requirements-dev.txt`（= `requirements.txt` + pytest），没有
opencv，于是整个收集阶段成片报 `ModuleNotFoundError: No module named 'cv2'`。

做法：没有 cv2 时，先把 `agent/` 下的 Python 文件扫一遍，按 import 关系算传递闭包——凡是直接或
间接 import cv2 的文件都不收集，收尾打印被跳过的文件数。本机有 opencv 的环境完全不受影响
（`pytest_ignore_collect` 直接返回 None）。

设 `MAA_TESTS_FORCE_NO_CV2=1` 可以本地复现 CI 这种「没有 cv2」的情形；要在真没有 cv2 的进程里
复现，还需要让 `import cv2` 本身失败（例如往 sys.meta_path 塞一个会抛 ImportError 的 finder）。
"""
import ast
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))

CV2_IMPORT = re.compile(r"^\s*(?:import\s+cv2\b|from\s+cv2(?:\.\w+)?\s+import)", re.M)


def _has_cv2():
    if os.environ.get("MAA_TESTS_FORCE_NO_CV2") == "1":
        return False
    try:
        return importlib.util.find_spec("cv2") is not None
    except ImportError:
        return False


HAS_CV2 = _has_cv2()


def _scan_modules():
    """返回 {绝对路径: 该文件 import 的本地模块名集合}。"""
    files = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".pytest_cache"}]
        for name in filenames:
            if name.endswith(".py"):
                files[os.path.join(dirpath, name)] = None
    return files


def _local_imports(path):
    try:
        source = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return set(), False
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set(), bool(CV2_IMPORT.search(source))
    names = set()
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
    return names, bool(CV2_IMPORT.search(source))


def _build_ignore_set():
    files = _scan_modules()
    parsed = {}
    for path in files:
        parsed[path] = _local_imports(path)

    # agent/ 下的导入名是「相对于某个 sys.path 根」的：`from test_x import ...` 解析到
    # tests/test_x.py，`from test_support.device_evidence import ...` 解析到
    # test_support/device_evidence.py。所以按相对路径的后缀建索引，而不是只看 agent/ 根。
    index = {}
    for path in files:
        rel = os.path.relpath(path, ROOT)[:-3].replace(os.sep, ".")
        parts = rel.split(".")
        for i in range(len(parts)):
            index.setdefault(".".join(parts[i:]), set()).add(path)

    def resolve(name):
        return index.get(name, set())

    required = {p for p, (_names, is_cv2) in parsed.items() if is_cv2}
    if not required:
        return set()

    changed = True
    while changed:
        changed = False
        for path, (names, _is_cv2) in parsed.items():
            if path in required:
                continue
            for name in names:
                if resolve(name) & required:
                    required.add(path)
                    changed = True
                    break
    return required


_IGNORED = sorted(_build_ignore_set()) if not HAS_CV2 else []
_IGNORED_SET = set(_IGNORED)


def pytest_ignore_collect(collection_path, config):
    if HAS_CV2 or collection_path.suffix != ".py":
        return None
    try:
        resolved = os.path.abspath(str(collection_path))
    except OSError:
        return None
    return True if resolved in _IGNORED_SET else None


def pytest_report_header(config):
    if HAS_CV2:
        return None
    return ("cv2 未安装：直接或间接依赖 opencv 的回放测试模块本次不收集"
            "（装 opencv-python-headless 可全跑，或用 MAA_TESTS_FORCE_NO_CV2=1 复现本情形）")


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if HAS_CV2 or not _IGNORED:
        return
    names = sorted({os.path.relpath(p, ROOT) for p in _IGNORED})
    terminalreporter.write_sep("-", "cv2 未安装")
    terminalreporter.write_line(
        f"跳过 {len(names)} 个直接或间接 import cv2 的文件（含测试支撑模块），"
        "本机装 opencv-python-headless 后这些用例会照常运行"
    )
    for name in names:
        terminalreporter.write_line(f"  - {name}")
