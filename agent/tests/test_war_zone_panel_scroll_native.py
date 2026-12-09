"""战区任务面板：上面的行先认领，再滑一下、认一遍、再滑，最多三滑（真引擎回放，设备验收另算）。

2026-12-09 真机：点「任务」之后半秒内滑的那一下面板不收（14:01:41 那次三滑，第一滑之后画面还停在顶部、
第二滑才到底；21:09:50 那次只滑一下，3 秒后认到的按钮坐标与滑前相同）。只滑一次的写法里，折叠线以下的行
从来没被看过。这里用一块合成面板回放整条链：滑完先认领，没领的才再滑，第三滑之后轮到「战区奖励已领取」。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_daily_activity_native import MemoryController, native_resource
from test_support.native_lifecycle import stop_and_wait_idle

ROOT = Path(__file__).resolve().parents[2]
ENTRY = "首通已完成"
SCROLL = "战区任务面板_下滑"
CLAIM = "领取战区奖励"
DONE = "战区奖励已领取"
MARK = "日常完成_纷争战区"
EXIT = "作战启动_终止"
FAST = {"pre_delay": 0, "post_delay": 0, "pre_wait_freezes": 0, "post_wait_freezes": 0}
ROWS = 7
VISIBLE = 4


class Panel:
    """面板模型：7 行、一屏 4 行。每滑一次向下走 3 行，到底为止；swallow_first 时第一下滑面板不收。"""

    def __init__(self, claimable, *, swallow_first):
        self.claimable = set(claimable)
        self.claimed = []
        self.swallow_first = swallow_first
        self.top = 0
        self.swipes = 0
        self.armed = None

    def swipe(self):
        self.swipes += 1
        if not (self.swallow_first and self.swipes == 1):
            self.top = min(self.top + VISIBLE - 1, ROWS - VISIBLE)

    def unclaimed(self):
        return [row for row in range(self.top, self.top + VISIBLE)
                if row in self.claimable and row not in self.claimed]


def _run(tmp_path, claimable, *, swallow_first):
    panel = Panel(claimable, swallow_first=swallow_first)
    marks, clicks, swipes = [], [], []

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            name = argv.node_name
            if name == CLAIM:
                rows = panel.unclaimed()
                if rows:
                    panel.armed = rows[0]
                    return (1034, 132 + 140 * (rows[0] - panel.top), 68, 26)
            if name == DONE:
                return (1000, 159, 230, 81) if not panel.unclaimed() else None
            # 关闭奖励、破纪录：回放里没有弹窗。
            return None

    class Mark(CustomAction):
        def run(self, context, argv):
            marks.append(argv.node_name)
            return True

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            if panel.armed is not None:
                panel.claimed.append(panel.armed)
                panel.armed = None
            return True

        def swipe(self, x1, y1, x2, y2, duration):
            swipes.append((x1, y1, x2, y2))
            panel.swipe()
            return True

        def deny(self, *args):
            raise AssertionError("合成面板上的回放不该发触摸事件")

        touch_down = touch_move = touch_up = deny

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("ZonePanel", Page())
    assert resource.register_custom_action("ZonePanelMark", Mark())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    seen = {"type": "Custom", "param": {"custom_recognition": "ZonePanel"}}
    recorded = {"type": "Custom", "param": {"custom_action": "ZonePanelMark"}}
    override = {
        # 入口在真机上是认右上的「任务」再点认到的框；这里恒命中，落点用 12-09 21:09:49 真机的那一下。
        ENTRY: {"recognition": "DirectHit",
                "action": {"type": "Click", "param": {"target": [1149, 519]}}, **FAST},
        # 滑动节点保留文件里的动作、max_hit 与 next，只把等待去掉。
        SCROLL: dict(FAST),
        CLAIM: {"recognition": seen, **FAST},
        "关闭奖励": {"recognition": seen, **FAST},
        DONE: {"recognition": seen, **FAST},
        "破纪录": {"recognition": seen, **FAST},
        MARK: {"action": recorded, "next": [EXIT], **FAST},
        EXIT: {"action": "DoNothing", "next": [], "on_error": [], "timeout": 300, **FAST},
    }
    try:
        job = tasker.post_task(ENTRY, override)
        deadline = time.monotonic() + 30
        while not job.done:
            if time.monotonic() > deadline:
                raise AssertionError("认领表没有走到收尾，任务没有结束")
            time.sleep(0.05)
        assert job.succeeded
        names = [name for name in (tasker.get_node_detail(i).name for i in job.get().node_id_list) if name]
    finally:
        stop_and_wait_idle(tasker)
    return names, panel, swipes, clicks


def test_nothing_to_claim_swipes_three_times_then_ends(tmp_path):
    names, panel, swipes, clicks = _run(tmp_path, claimable=[], swallow_first=True)
    assert names == [ENTRY, SCROLL, SCROLL, SCROLL, DONE, MARK, EXIT]
    assert len(swipes) == 3
    # 只有入口那一下点击：没有「领取」可点。
    assert len(clicks) == 1


def test_rows_under_the_fold_are_claimed_even_when_the_first_swipe_is_swallowed(tmp_path):
    names, panel, swipes, _ = _run(tmp_path, claimable=[4, 5], swallow_first=True)
    assert names == [ENTRY, SCROLL, SCROLL, CLAIM, CLAIM, SCROLL, DONE, MARK, EXIT]
    assert panel.claimed == [4, 5]
    assert panel.swipes == 3


def test_rows_under_the_fold_are_claimed_when_the_first_swipe_scrolls(tmp_path):
    names, panel, _, _ = _run(tmp_path, claimable=[4, 5], swallow_first=False)
    assert names == [ENTRY, SCROLL, CLAIM, CLAIM, SCROLL, SCROLL, DONE, MARK, EXIT]
    assert panel.claimed == [4, 5]


def test_top_rows_are_claimed_before_any_swipe(tmp_path):
    # 第一滑就生效的时候，上面几行会被卷出画面：入口的表先认领，与上游一致。
    names, panel, _, _ = _run(tmp_path, claimable=range(ROWS), swallow_first=False)
    assert names == [ENTRY, CLAIM, CLAIM, CLAIM, CLAIM, SCROLL, CLAIM, CLAIM, CLAIM, SCROLL, SCROLL, DONE, MARK, EXIT]
    assert panel.claimed == list(range(ROWS))


def test_every_row_is_claimed_whether_or_not_the_first_swipe_is_swallowed(tmp_path):
    for swallow_first in (True, False):
        names, panel, _, _ = _run(tmp_path, claimable=range(ROWS), swallow_first=swallow_first)
        assert panel.claimed == list(range(ROWS))
        assert names[-3:] == [DONE, MARK, EXIT]
        assert names.count(SCROLL) == 3
