"""Weekly real battles stop after the first attempt plus two retries.

War Zone first-clears count passes into `首通未完成`; Mapping counts war-defeat restarts through
`历战映射_重新开始`. Both run the production nodes on the real engine over an in-memory page.
"""
from copy import deepcopy
from pathlib import Path

import jsonc
import numpy as np
import pytest
from maa.controller import CustomController
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.resource import Resource
from maa.tasker import Tasker

from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource/base/pipeline"
WAR = jsonc.loads((PIPELINE / "War_Zone.jsonc").read_text(encoding="utf-8"))
MAPPING = jsonc.loads((PIPELINE / "HighRankMapping.jsonc").read_text(encoding="utf-8"))


def test_war_zone_opens_three_first_clear_attempts_then_stops_before_claiming_rewards():
    branches = WAR["纷争战区内部"]["next"]
    attempts = [f"[JumpBack]战区实战_第{index}次" for index in (1, 2, 3)]
    assert branches[3:6] == attempts
    for name in attempts:
        node = WAR[name.replace("[JumpBack]", "")]
        assert node["max_hit"] == 1
        assert node["recognition"]["param"]["all_of"] == ["首通未完成"]
        assert node["next"] == ["首通未完成"]
    # 三次用完仍有「未挑战」：先停任务，不能落到「首通已完成」去领奖、写完成键。
    # 两个重打节点默认 max_hit 0，只有任务开关打开时才各放行一次（见 test_war_zone_refight）。
    assert branches[6:] == [
        "战区实战_失败停止", "[JumpBack]战区重打_第1次", "[JumpBack]战区重打_第2次", "首通已完成", "[JumpBack]战斗结束",
    ]
    assert "[JumpBack]首通未完成" not in branches
    stop = WAR["战区实战_失败停止"]
    assert stop["recognition"]["param"]["all_of"] == ["首通未完成"]
    assert stop["next"] == ["任务失败优雅退出"]
    assert stop["focus"]["Node.Recognition.Succeeded"] == "$focus.战区实战_失败停止"


def test_mapping_restarts_twice_after_a_defeat_then_stops():
    restart = MAPPING["历战映射_重新开始"]
    assert restart["max_hit"] == 2
    assert MAPPING["开始挑战"]["next"][-2:] == ["[JumpBack]历战映射_重新开始", "历战映射_重试耗尽"]
    stop = MAPPING["历战映射_重试耗尽"]
    assert stop["recognition"]["param"]["all_of"] == ["历战映射_重新开始"]
    assert stop["next"] == ["作战启动_终止"]
    assert stop["focus"]["Node.Recognition.Succeeded"] == "$focus.历战映射_重试耗尽"
    # 异常收尾里的战败识别保持原节点，不被重试上限牵连。
    assert "[JumpBack]战斗失败_历战" in MAPPING["历战映射_异常收尾"]["next"]
    assert "next" not in MAPPING["战斗失败_历战"]


class MemoryController(CustomController):
    def connect(self): return True
    def request_uuid(self): return "weekly-retry-cap-native"
    def get_features(self): return 0
    def screencap(self): return np.zeros((720, 1280, 3), np.uint8)
    def deny(self, *args): raise AssertionError("Synthetic retry-cap tests must not send input")
    click = swipe = touch_down = touch_move = touch_up = click_key = input_text = key_down = key_up = start_app = stop_app = deny


def run_native(tmp_path, entry, nodes, matched, act, *, leaves, actions, next_lists):
    errors = []

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            return (10, 10, 20, 20) if matched(argv.node_name) else None

    class Act(CustomAction):
        def run(self, context, argv):
            try:
                act(argv.node_name)
                return True
            except Exception as error:
                errors.append(repr(error))
                return False

    Tasker.set_log_dir(tmp_path / "native")
    Tasker.set_debug_mode(False)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource, controller, tasker = Resource(), MemoryController(), Tasker()
    assert resource.set_cpu()
    assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    assert resource.register_custom_recognition("RetryCapPage", Page())
    assert resource.register_custom_action("RetryCapAct", Act())
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    override = deepcopy(nodes)
    for name in leaves:
        override.setdefault(name, {})["recognition"] = {
            "type": "Custom", "param": {"custom_recognition": "RetryCapPage"}
        }
    for name in actions:
        override.setdefault(name, {})["action"] = {"type": "Custom", "param": {"custom_action": "RetryCapAct"}}
    for name, following in next_lists.items():
        override.setdefault(name, {})["next"] = following
    for node in override.values():
        node.update({
            "pre_delay": 0, "post_delay": 0, "timeout": 200, "rate_limit": 0,
            "pre_wait_freezes": 0, "post_wait_freezes": 0,
        })
    try:
        job = tasker.post_task(entry, override).wait()
        assert errors == []
        assert job.succeeded
        return [tasker.get_node_detail(node_id).name for node_id in job.get().node_id_list]
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize(
    # outcomes=每次开打的胜负；首通成功后「未挑战」减一。
    ("outcomes", "unchallenged", "last_node"),
    [
        (["W", "W"], 2, "首通已完成"),
        (["L", "W", "W"], 2, "首通已完成"),
        (["W", "L", "W"], 2, "首通已完成"),
        (["L", "L", "W"], 2, "战区实战_失败停止"),
        (["L", "L", "L"], 2, "战区实战_失败停止"),
        (["L", "L", "L"], 1, "战区实战_失败停止"),
    ],
)
def test_native_war_zone_stops_after_three_attempts_without_a_first_clear(tmp_path, outcomes, unchallenged, last_node):
    state = {"unchallenged": unchallenged}
    script, attempts = list(outcomes), []

    def matched(name):
        return {"纷争战区内部": True, "首通未完成": state["unchallenged"] > 0,
                "首通已完成": state["unchallenged"] == 0}.get(name, False)

    def act(name):
        if name == "首通未完成":
            attempts.append(script.pop(0))
            if attempts[-1] == "W":
                state["unchallenged"] -= 1

    names = run_native(
        tmp_path, "纷争战区内部", WAR, matched, act,
        leaves=["纷争战区内部", "首通未完成", "首通已完成", "关闭战区玩家详情", "意外点击_玩家详情", "破纪录", "战斗结束"],
        actions=["首通未完成", "首通已完成", "战区实战_失败停止"],
        next_lists={"首通未完成": [], "首通已完成": [], "任务失败优雅退出": []},
    )
    assert attempts == outcomes[:3]
    if last_node == "战区实战_失败停止":
        assert names[-2:] == ["战区实战_失败停止", "任务失败优雅退出"]
    else:
        assert names[-1] == last_node
    opened = [name for name in names if name.startswith("战区实战_第")]
    assert opened == [f"战区实战_第{index}次" for index in range(1, len(attempts) + 1)]
    # 每个通行节点只放行一次；用完后不再有第四场。
    assert len(set(opened)) == len(opened)
    assert ("战区实战_失败停止" in names) is (last_node == "战区实战_失败停止")
    assert ("首通已完成" in names) is (last_node == "首通已完成")


@pytest.mark.parametrize(
    # fights=每一场的胜负页；战败后经入口页重开，重开次数任务内累计、打赢不清零。
    ("fights", "expected_restarts", "expected_stops"),
    [
        (["W"], [], False),
        (["L", "W"], [1], False),
        (["L", "L", "W"], [1, 2], False),
        (["L", "L", "L"], [1, 2], True),
        (["L", "W", "L", "W"], [1, 2], False),
        (["L", "W", "L", "L"], [1, 2], True),
        # 计数任务内累计：两次重开用过之后，哪怕换了新关卡的第一场败仗也不再重开。
        (["L", "W", "L", "W", "L"], [1, 2], True),
    ],
)
def test_native_mapping_restarts_at_most_twice_then_stops_the_task(tmp_path, fights, expected_restarts, expected_stops):
    state = {"page": None}
    script, restarts = list(fights), []

    def matched(name):
        return {"开始挑战": bool(script), "战斗失败_历战": state["page"] == "L",
                "历战映射_重新开始": state["page"] == "entry",
                "历战映射_地图本轮结算准入": state["page"] == "W",
                "RetryCapDone": not script}.get(name, False)

    def act(name):
        if name in {"开始挑战", "历战映射_重新开始"}:
            if name == "历战映射_重新开始":
                restarts.append(len(restarts) + 1)
            state["page"] = script.pop(0)
        elif name == "战斗失败_历战":
            assert state["page"] == "L"
            state["page"] = "entry"

    names = run_native(
        tmp_path, "开始挑战", {**MAPPING, "RetryCapDone": {}}, matched, act,
        leaves=[
            "RetryCapDone", "开始挑战", "战斗中", "确定", "历战映射_地图本轮结算准入", "继续挑战", "载入中",
            "通用处理-未下载弹窗-角色皮肤没下载-检测层", "点击空白处关闭", "作战开始", "意外点击_物品详情",
            "历战映射_重新开始", "战斗失败_历战",
        ],
        actions=["开始挑战", "历战映射_重新开始", "战斗失败_历战", "历战映射_地图本轮结算准入",
                 "历战映射_重试耗尽", "作战启动_终止"],
        # 打赢后回到入口再开下一场，模拟真机「结算 → 返回 → 主界面 → 开始挑战」；没有下一场就收块。
        next_lists={"历战映射_地图本轮结算准入": ["RetryCapDone", "开始挑战"], "作战启动_终止": []},
    )
    assert restarts == expected_restarts
    assert ("历战映射_重试耗尽" in names) is expected_stops
    assert ("作战启动_终止" in names) is expected_stops
    if expected_stops:
        assert names[-2:] == ["历战映射_重试耗尽", "作战启动_终止"]
    assert names.count("历战映射_重新开始") == len(expected_restarts)
    if not expected_stops:
        assert names[-1] == "RetryCapDone"
