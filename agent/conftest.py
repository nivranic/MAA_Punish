"""缺少 opencv 时跳过依赖它的回放测试，让 collection 不至于整片失败。

背景：`tests/test_*_native.py` 里有 51 个模块在**顶层** `import cv2`，`test_support/device_evidence.py`
也是。CI 的 `agent_test` 只装 `requirements-dev.txt`（= `requirements.txt` + pytest），没有 opencv，
于是整个收集阶段报 `ModuleNotFoundError: No module named 'cv2'`，工作流自 2026-11-28 起一直是红的。

这里在收集阶段按源码判断：没有 cv2 就把这些模块排除掉，收尾时打印一行说明；本机装了 opencv
的环境照常全跑。设 `MAA_TESTS_FORCE_NO_CV2=1` 可以本地复现 CI 这种「无 cv2」情形。
"""
import importlib.util
import os
import re

CV2_IMPORT = re.compile(r"^\s*(?:import\s+cv2\b|from\s+cv2(?:\.\w+)?\s+import)", re.M)

HAS_CV2 = importlib.util.find_spec("cv2") is not None
if os.environ.get("MAA_TESTS_FORCE_NO_CV2") == "1":
    HAS_CV2 = False

_IGNORED = []


def _imports_cv2(path):
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return bool(CV2_IMPORT.search(text))


def pytest_ignore_collect(collection_path, config):
    if HAS_CV2 or collection_path.suffix != ".py":
        return None
    if not _imports_cv2(collection_path):
        return None
    _IGNORED.append(collection_path.name)
    return True


def pytest_report_header(config):
    if HAS_CV2:
        return None
    return ("cv2 未安装：依赖 opencv 的回放测试模块本次不收集"
            "（装 opencv-python-headless 可全跑，或用 MAA_TESTS_FORCE_NO_CV2=1 复现本情形）")


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if HAS_CV2 or not _IGNORED:
        return
    terminalreporter.write_sep("-", "cv2 未安装")
    terminalreporter.write_line(
        f"跳过 {len(_IGNORED)} 个在模块顶层 import cv2 的回放测试文件，"
        "本机装 opencv-python-headless 后这些用例会照常运行"
    )
