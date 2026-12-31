"""R01 演员招募：点候选卡片的「招募」后先确认弹窗，再进入剩余次数判断。

真机 2026-12-30 02:xx 复现：点击三号位候选的「招募」会弹出角色详情，底部有第二个
「招募」按钮；弹窗期间背景被压暗，底部右侧「剩余招募次数」的 ColorMatch 失效，
旧 next（开始招募_倒叙 / 招募完成）20 秒全 miss → 任务失败优雅退出 → 返回触发
「是否确定暂时离开冒险」。修复后三个候选位与三个零刷新补位先走 点击招募/确认招募。
"""

from pathlib import Path

import numpy as np
import pytest
from maa.controller import CustomController
from maa.custom_recognition import CustomRecognition
from maa.resource import Resource
from maa.tasker import Tasker

from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = "三号位_宣叙妄响"
CARD_BUTTON = (978, 362)
DIALOG_BUTTON = (638, 632)
SELECT_BUTTON = (1100, 650)
CONFIRM_NODES = ("点击招募_宣叙妄响", "确认招募_宣叙妄响")
SLOTS = ("一号位_宣叙妄响", "二号位_宣叙妄响", "三号位_宣叙妄响")
ZERO_SLOTS = ("零刷新补位一号_宣叙妄响", "零刷新补位二号_宣叙妄响", "零刷新补位三号_宣叙妄响")


def load_resource(tmp_path):
    Tasker.set_log_dir(tmp_path / "native")
    Tasker.set_debug_mode(False)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.set_cpu()
    assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    return resource


class Controller(CustomController):
    def connect(self): return True
    def request_uuid(self): return "r01-recruit-confirm-regression"
    def get_features(self): return 0
    def screencap(self): return np.zeros((720, 1280, 3), np.uint8)


def test_candidate_slots_try_the_confirm_dialog_before_the_counter():
    import jsonc

    graph = jsonc.loads(
        (ROOT / "resource/base/pipeline/Roguelike_1/Roguelike_1.jsonc").read_text(encoding="utf-8")
    )
    for name in (*SLOTS, *ZERO_SLOTS):
        plain = [item.removeprefix("[JumpBack]") for item in graph[name]["next"]]
        assert plain[0] == "点击招募_宣叙妄响", name
        assert plain[1] == "确认招募_宣叙妄响", name
        assert "招募完成_宣叙妄响" in plain, name
        assert any(item in plain for item in ("开始招募_宣叙妄响", "开始招募_倒序_宣叙妄响")), name


def test_dialog_confirm_is_clicked_and_then_the_remaining_counter_is_read(tmp_path):
    state = {"page": "list"}
    clicks = []

    class Capture(Controller):
        def click(self, x, y):
            clicks.append((x, y))
            if state["page"] == "list" and abs(x - CARD_BUTTON[0]) <= 2 and abs(y - CARD_BUTTON[1]) <= 2:
                state["page"] = "dialog"
            elif state["page"] == "dialog" and 500 <= x < 800 and 590 <= y < 670:
                state["page"] = "recruited"
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            name, page = argv.node_name, state["page"]
            if name == "选择人物_宣叙妄响" and page in ("list", "dialog"):
                return (0, 60, 325, 112)
            if name == "三号位_名字_宣叙妄响" and page in ("list", "dialog"):
                return (895, 410, 240, 50)
            if name == "三号位_招募按钮_宣叙妄响" and page in ("list", "dialog"):
                return (935, 335, 80, 60)
            if name in CONFIRM_NODES and page == "dialog":
                return (500, 590, 300, 80)
            if name == "招募完成_宣叙妄响" and page == "recruited":
                return (1066, 568, 155, 31)
            if name == "选定演员_宣叙妄响" and page == "recruited":
                return (960, 600, 290, 100)
            return None

    resource = load_resource(tmp_path)
    assert resource.register_custom_recognition("R01RecruitConfirmPage", Page())
    # 候选位名字/按钮是 And 的叶子；招募完成/选定演员整节点替换为自定义页识别。
    overrides = {
        "选择人物_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
        "三号位_名字_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
        "三号位_招募按钮_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
        "点击招募_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
        "确认招募_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
        "招募完成_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
        "选定演员_宣叙妄响": {"recognition": {"type": "Custom", "param": {"custom_recognition": "R01RecruitConfirmPage"}}},
    }
    for name in overrides:
        overrides[name].update({"pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0, "timeout": 300, "on_error": []})
    controller, tasker = Capture(), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task(CANDIDATE, overrides).wait()
        assert job.succeeded, "候选位 → 确认弹窗 → 剩余次数 0 → 选定演员 应完整走通"
        assert state["page"] == "recruited"
        assert len(clicks) == 3, clicks
        assert clicks[0] == CARD_BUTTON
        assert 500 <= clicks[1][0] < 800 and 590 <= clicks[1][1] < 670
        assert 960 <= clicks[2][0] < 1250 and 600 <= clicks[2][1] < 700
        detail = tasker.get_task_detail(job.job_id)
        visited = [tasker.get_node_detail(n).name for n in detail.node_id_list]
        assert "点击招募_宣叙妄响" in visited
        assert "任务失败优雅退出" not in visited
    finally:
        stop_and_wait_idle(tasker)
