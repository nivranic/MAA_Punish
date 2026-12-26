"""Check D14's selected shelf, bounded search, and exact card target."""

import json

import numpy as np
import pytest
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_daily_activity_native import ROOT, MemoryController, native_resource, predicate
from test_support.native_lifecycle import stop_and_wait_idle


@pytest.mark.parametrize(
    "selected, visible, revealed, swipes, click",
    [
        (True, True, False, 0, True),
        (True, False, True, 1, True),
        (True, False, False, 6, False),
        (False, False, False, 0, False),
    ],
    ids=["visible", "clipped", "unavailable", "other-tab"],
)
def test_d14_searches_selected_dispatch_shelf_with_bounded_swipes(
    tmp_path, selected, visible, revealed, swipes, click,
):
    class Shelf(MemoryController):
        def __init__(self):
            super().__init__()
            self.swipes = []
            self.clicks = []

        def screencap(self):
            image = np.zeros((720, 1280, 3), dtype=np.uint8)
            # The selected tab samples dark blue. Another tab leaves the Rare
            # Item Exchange label present against a much lighter background.
            image[533:559, 238:264] = (100, 73, 50) if selected else (203, 181, 170)
            return image

        def swipe(self, x1, y1, x2, y2, duration):
            self.swipes.append((x1, y1, x2, y2, duration))
            return True

        def click(self, x, y):
            self.clicks.append((x, y))
            return True

    controller = Shelf()

    class ShelfText(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "D14稀有道具兑换文字":
                return (80, 535, 124, 22)
            if visible or (revealed and controller.swipes):
                return (865, 347, 131, 25)
            return None

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("D14ShelfText", ShelfText())
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    definition = json.loads((ROOT / "tasks/购买物品.json").read_text(encoding="utf-8"))
    option = definition["option"]["选择物品"]["cases"][2]["pipeline_override"]
    fast = {"pre_delay": 0, "post_delay": 0, "timeout": 500, "rate_limit": 10}
    # Keep the real option's candidate table and actions. The test ends when
    # the card opens, before the purchase dialog sends any input.
    fixtures = {
        "日常断点_购买物品_宿舍": {**fast, "recognition": "DirectHit"},
        "遣测商店内部": {**fast, "recognition": "DirectHit"},
        "D14稀有道具兑换页": fast,
        "D14稀有道具兑换文字": predicate("D14ShelfText"),
        "D14武器涂装设计图商品名": predicate("D14ShelfText"),
        "D14打开武器涂装设计图": fast,
        "D14滑动遣测商品": fast,
        "推荐物品": {"enabled": False},
        "意外点击_商店物品": {"enabled": False},
        "错误购买": {"enabled": False},
        "购买_宿舍": {**fast, "recognition": "DirectHit", "action": "DoNothing", "next": []},
        "返回主菜单": {**fast, "recognition": "DirectHit", "action": "DoNothing", "next": []},
    }
    try:
        job = tasker.post_task("日常断点_购买物品_宿舍", [option, fixtures]).wait()
        assert job.succeeded, job.get()
        assert controller.swipes == [(1150, 488, 330, 488, 800)] * swipes
        assert len(controller.clicks) == int(click)
        if click:
            x, y = controller.clicks[0]
            assert 865 <= x < 996 and 422 <= y < 435, (x, y)
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize("correct_title", [True, False], ids=["target-title", "changed-title"])
def test_d14_rechecks_the_title_on_the_submission_frame(tmp_path, correct_title):
    class Confirmation(MemoryController):
        def __init__(self):
            super().__init__()
            self.clicks = []

        def click(self, x, y):
            self.clicks.append((x, y))
            return True

    class ReceiptText(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "识别宿舍购买按钮":
                return (715, 640, 56, 28)
            if correct_title:
                return (525, 176, 230, 38)
            return None

    controller = Confirmation()
    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("D14ReceiptText", ReceiptText())
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    definition = json.loads((ROOT / "tasks/购买物品.json").read_text(encoding="utf-8"))
    option = definition["option"]["选择物品"]["cases"][2]["pipeline_override"]
    fast = {"pre_delay": 0, "post_delay": 0, "timeout": 400, "rate_limit": 10}
    fixtures = {
        "购买_宿舍": {**fast, "recognition": "DirectHit", "action": "DoNothing"},
        "错误购买": {"enabled": False},
        "点击购买_宿舍": {**fast, "action": "Click", "next": []},
        "识别D14购买意图": {"recognition": "DirectHit"},
        "识别宿舍购买按钮": predicate("D14ReceiptText"),
        "购买_宿舍_武器涂装设计图": predicate("D14ReceiptText"),
    }
    try:
        job = tasker.post_task("购买_宿舍", [option, fixtures]).wait()
        if correct_title:
            assert job.succeeded
            assert len(controller.clicks) == 1
            x, y = controller.clicks[0]
            assert 715 <= x < 771 and 640 <= y < 668
        else:
            assert controller.clicks == []
    finally:
        stop_and_wait_idle(tasker)
