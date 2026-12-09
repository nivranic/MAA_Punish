"""右上「队伍预设」按钮一次访问只点一下：管线结构与真实引擎。"""

from __future__ import annotations

import time
from pathlib import Path

import jsonc
from maa.tasker import Tasker

from test_daily_activity_native import MemoryController, native_resource
from test_support.native_lifecycle import stop_and_wait_idle

ROOT = Path(__file__).resolve().parents[2]
BUTTON = "切换预设"
EXIT = "作战启动_终止"
FAST = {"pre_delay": 0, "post_delay": 0}


def roles():
    return jsonc.loads((ROOT / "resource" / "base" / "pipeline" / "Role_Selection.jsonc").read_text(encoding="utf-8"))


def test_button_is_not_listed_again_in_its_own_next():
    branches = roles()[BUTTON]["next"]
    # 2026-12-09 13:44:57 真机：点完按钮后那一帧截图还停在作战准备页，本节点再命中一次，按旧图点到
    # 预设页同一位置的删除键，弹出「是否删除当前编队」。本表里留自己＝每张过期截图都会再点一次。
    assert BUTTON not in branches
    # 预设行和列表滑动照旧；删除确认的处理留在表尾。
    assert branches == ["选择预设", "[JumpBack]滑动预设", "[JumpBack]意外点击_删除编队"]


def _run(tmp_path, clicks):
    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

        def swipe(self, x1, y1, x2, y2, duration):
            raise AssertionError("空白帧上没有「队伍预设」标题，不该滑动")

    resource = native_resource(tmp_path)
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    override = {
        # 每一帧都「看得见」按钮，相当于点完以后截图一直没更新的那种情况。
        # 落点取 2026-12-09 真机第二次命中的框 [1145, 44, 51, 31] 的中心。
        BUTTON: {"recognition": "DirectHit", "timeout": 500, **FAST,
                 "action": {"type": "Click", "param": {"target": [1170, 59]}},
                 "on_error": [EXIT]},
        EXIT: {"action": "DoNothing", "next": [], "on_error": [], "timeout": 300, **FAST},
    }
    try:
        job = tasker.post_task(BUTTON, override)
        deadline = time.monotonic() + 20
        while not job.done:
            if time.monotonic() > deadline:
                raise AssertionError("按钮一直被命中，任务始终走不到 on_error")
            time.sleep(0.05)
        # 超时转 on_error 的那一项没有节点名。
        return [name for name in (tasker.get_node_detail(i).name for i in job.get().node_id_list) if name]
    finally:
        stop_and_wait_idle(tasker)


def test_real_engine_taps_once_however_long_the_button_stays_on_screen(tmp_path):
    clicks = []
    names = _run(tmp_path, clicks)
    # 点一下，其余候选在空白帧上都不命中，等到超时按 on_error 收尾。
    assert names == [BUTTON, EXIT]
    assert clicks == [(1170, 59)]
