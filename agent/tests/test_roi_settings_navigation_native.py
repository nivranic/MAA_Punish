"""Exercise layout navigation with native recognition and recorded input positions."""

import cv2
import numpy as np
import pytest
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from action.basics.ClickAnchor import ClickAnchor
from test_daily_activity_native import ROOT, MemoryController, native_resource, predicate
from test_support.native_lifecycle import stop_and_wait_idle


FAST = {"pre_delay": 0, "post_delay": 0, "timeout": 500, "rate_limit": 5, "on_error": []}


def paint_settings_gear(image, x, y):
    template_path = ROOT / "resource/base/image/界面/设置.png"
    template = cv2.imdecode(np.fromfile(template_path, dtype=np.uint8), cv2.IMREAD_COLOR)
    height, width = template.shape[:2]
    image[y:y + height, x:x + width] = template


# 7.0.0 主界面右下角是圆环，点开进系统菜单；设置入口改成「主界面_战斗节点 命中
# 就点圆环固定坐标 [1192,470]」。旧的「按识别到的齿轮/快捷栏按钮点」三套等价入口
# 已随 7.0.0 一起删掉（设置齿轮、布局设置入口、界面快捷栏时间/按钮等死节点），
# 这里只保留「在主界面才点、点哪、不在主界面不点」这条新契约。
@pytest.mark.parametrize(
    "home, target",
    [(True, (1192, 470)), (False, None)],
    ids=["home", "outside-home"],
)
def test_settings_entry_clicks_the_ring_only_on_home(tmp_path, home, target):
    clicks = []

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Labels(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "主界面_战斗节点" and home:
                return (990, 258, 126, 96)
            return None

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("LayoutLabels", Labels())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    overrides = {"主界面_战斗节点": predicate("LayoutLabels")}
    overrides["打开界面设置"] = {**FAST, "next": []}
    try:
        job = tasker.post_task("打开界面设置", overrides).wait()
        assert job.succeeded is (target is not None)
        assert clicks == ([target] if target is not None else [])
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize(
    "page, home_after, panel_gear, pink_ring, expected",
    [
        ("settings", 1, False, False, [(253, 35)]),
        ("already-home", 0, False, False, []),
        ("unconfirmed", None, False, False, []),
        ("settings", None, False, False, [(253, 35)]),
        ("settings", 2, True, True, [(253, 35), (1136, 652)]),
        ("settings", None, True, True, [(253, 35), (1136, 652)]),
        ("settings", None, True, False, [(253, 35)]),
        ("settings", None, False, True, [(253, 35)]),
        ("settings", 1, True, True, [(253, 35)]),
    ],
    ids=["settings", "already-home", "unconfirmed", "no-home-after-click", "close-panel", "stuck-panel",
         "missing-pink-ring", "missing-gear", "prefer-home-recognition"],
)
def test_editor_exit_checks_home_before_completing(tmp_path, page, home_after, panel_gear, pink_ring, expected):
    clicks = []
    panel = np.zeros((720, 1280, 3), dtype=np.uint8)
    if panel_gear:
        paint_settings_gear(panel, 950, 603)
    if pink_ring:
        cv2.circle(panel, (1136, 652), 13, (190, 128, 181), 6)

    class Controller(MemoryController):
        def screencap(self):
            return panel.copy() if clicks else super().screencap()

        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Labels(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "返回_文字" and page == "settings" and not clicks:
                return (118, 22, 57, 26)
            if argv.node_name == "返回主菜单_文字" and page != "already-home" and not clicks:
                return (287, 21, 69, 29)
            if argv.node_name == "主界面_战斗节点" and home_after is not None and len(clicks) >= home_after:
                return (990, 258, 126, 96)
            return None

    resource = native_resource(tmp_path)
    assert resource.register_custom_action("ClickAnchor", ClickAnchor())
    assert resource.register_custom_recognition("LayoutLabels", Labels())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    overrides = {name: predicate("LayoutLabels")
                 for name in ("返回_文字", "返回主菜单_文字", "主界面_战斗节点")}
    # Start where the editor has sent its exit action. Keep its real candidates.
    overrides["退出布局菜单"] = {**FAST, "recognition": "DirectHit", "action": "DoNothing"}
    overrides["布局设置返回主界面"] = FAST
    overrides["布局设置已返回主界面"] = FAST
    overrides["关闭布局快捷面板"] = FAST
    try:
        job = tasker.post_task("退出布局菜单", overrides).wait()
        expect_home = home_after is not None
        assert job.succeeded is expect_home
        assert clicks == expected
        nodes = [tasker.get_node_detail(node_id).name for node_id in job.get().node_id_list]
        assert ("布局设置已返回主界面" in nodes) is expect_home
    finally:
        stop_and_wait_idle(tasker)
