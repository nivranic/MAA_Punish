"""Exercise Cage's production sweep and layer-routing nodes without a device."""

from copy import deepcopy
from pathlib import Path
import re

import jsonc
import numpy as np
import pytest
from maa.controller import CustomController
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.resource import Resource
from maa.tasker import Tasker

from action.basics.daily_progress import ADMIT_NODE, GUARD_POINTER
from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
CAGE = ROOT / "resource/base/pipeline/Phantom_Pain_Cage.jsonc"
NODES = jsonc.loads(CAGE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("zone", "ABC")
def test_each_room_sweeps_or_skips_lower_layers_before_the_hell_battle(zone):
    branches = NODES[f"执行{zone}区"]["next"]
    expected = [
        f"[JumpBack]囚笼_{zone}区从骑士检查",
        "[JumpBack]囚笼_骑士完成切混沌",
        "[JumpBack]囚笼_混沌完成切地狱",
        "[JumpBack]囚笼_自动作战",
        "[JumpBack]囚笼_骑士无扫荡跳过",
        "[JumpBack]囚笼_混沌无扫荡跳过",
    ]
    assert branches[:6] == expected
    # 骑士/混沌只扫荡：没有扫荡也不再进入手动作战，实战只留给地狱档。
    assert "[JumpBack]没打满" not in branches
    assert NODES["没打满"]["recognition"]["param"]["all_of"] == ["是最终难度但是没有分数", "作战准备"]
    assert "需要进行作战" not in NODES and "囚笼_扫荡转手动作战" not in NODES
    attempts = [f"[JumpBack]囚笼_{zone}区地狱_第{index}次" for index in (1, 2, 3)]
    assert branches[-4:-1] == attempts
    assert all(NODES[name.replace("[JumpBack]", "")]["max_hit"] == 1 for name in attempts)
    # 三次都没打出来后由它收尾；不带 [JumpBack]，否则 A 区的表留在栈里，走完 B、C 还会被弹回来。
    assert branches[-1] == f"囚笼_{zone}区地狱_失败停止"
    assert "max_hit" not in NODES[f"囚笼_{zone}区地狱_失败停止"]
    assert NODES[expected[0].replace("[JumpBack]", "")]["max_hit"] == 1
    assert NODES["囚笼_自动作战"]["max_hit"] == 6
    assert NODES["囚笼_确认扫荡"]["max_hit"] == 6
    # 准入后，原囚笼工作链仍由专属守卫拥有。
    entry = NODES["幻痛囚笼"]
    assert entry["next"] == [ADMIT_NODE]
    entry_next = NODES[entry["attach"][GUARD_POINTER]]["next"]
    assert entry_next.index("挑战次数不足") < entry_next.index("检查A区")


@pytest.mark.parametrize(
    ("text", "knight", "chaos", "zero"),
    [
        ("讨伐值0/93000", False, False, True),
        ("讨伐值0/186000", False, False, True),
        ("讨伐值20728/93000", True, False, False),
        ("讨伐值20000/93000", True, False, False),
        ("讨伐值21838/186000", False, True, False),
        ("讨伐值0/372000", False, False, False),
        ("讨伐值346568/372000", False, False, False),
    ],
)
def test_selected_layer_scores_exclude_hell_and_positive_numbers_ending_in_zero(text, knight, chaos, zero):
    for name, expected in [
        ("囚笼_骑士已有分数", knight),
        ("囚笼_混沌已有分数", chaos),
        ("囚笼_低层无分数", zero),
    ]:
        pattern = NODES[name]["recognition"]["param"]["expected"]
        assert bool(re.search(pattern, text)) is expected


@pytest.mark.parametrize(
    ("text", "knight", "chaos"),
    [
        ("讨伐值0/93000", True, False),
        ("讨伐值0/186000", False, True),
        ("讨伐值20728/93000", False, False),
        ("讨伐值21838/186000", False, False),
        ("讨伐值10/186000", False, False),
        ("讨伐值0/372000", False, False),
    ],
)
def test_zero_score_names_only_the_selected_lower_layer(text, knight, chaos):
    for name, expected in [("囚笼_骑士无分数", knight), ("囚笼_混沌无分数", chaos)]:
        pattern = NODES[name]["recognition"]["param"]["expected"]
        assert bool(re.search(pattern, text)) is expected


@pytest.mark.parametrize("text,expected", [("6/6", True), ("1/6", True), ("0/6", False), ("16/6", False), ("", False)])
def test_sweep_quota_requires_a_positive_count(text, expected):
    for name in ("囚笼_扫荡可用次数", "囚笼_扫荡确认次数"):
        assert bool(re.search(NODES[name]["recognition"]["param"]["expected"], text)) is expected


def test_sweep_dialog_fallback_closes_instead_of_starting_a_manual_battle():
    fallback = NODES["囚笼_扫荡不可用关闭"]
    assert fallback["recognition"]["param"]["all_of"] == ["囚笼_自动战斗标题", "囚笼_手动作战文字"]
    assert fallback["action"] == {"type": "Click", "param": {"target": [1200, 73]}}
    assert fallback["next"] == ["囚笼_骑士无扫荡跳过", "囚笼_混沌无扫荡跳过"]
    assert fallback["on_error"] == ["任务失败优雅退出"]
    for name in ("囚笼_自动作战", "囚笼_确认扫荡"):
        assert "囚笼_扫荡不可用关闭" in NODES[name]["next"]
        assert "没打满" not in NODES[name]["next"]


@pytest.mark.parametrize(
    ("name", "zero_score", "next_layer_entry"),
    [("囚笼_骑士无扫荡跳过", "囚笼_骑士无分数", "囚笼_混沌层入口"), ("囚笼_混沌无扫荡跳过", "囚笼_混沌无分数", "囚笼_地狱层入口")],
)
def test_skip_node_switches_to_the_next_layer_and_leaves_a_focus_trace(name, zero_score, next_layer_entry):
    node = NODES[name]
    assert node["recognition"]["param"]["all_of"] == ["作战准备", zero_score, next_layer_entry]
    assert node["recognition"]["param"]["box_index"] == 2
    assert node["action"] == {"type": "Click"}
    # 节点名即留痕：跳过哪一档要从日志里能直接读出来。
    assert node["focus"]["Node.Recognition.Succeeded"] == f"$focus.{name}"


@pytest.mark.parametrize("zone,next_zone", [("A", "B"), ("B", "C")])
def test_failed_hell_room_hands_over_like_a_completed_room(zone, next_zone):
    stop = NODES[f"囚笼_{zone}区地狱_失败停止"]
    assert stop["next"] == NODES[f"{zone}区退出"]["next"]
    assert stop["next"][0] == f"检查{next_zone}区"
    assert stop["focus"]["Node.Recognition.Succeeded"] == f"$focus.囚笼_{zone}区地狱_失败停止"


def test_failed_hell_room_in_the_last_zone_claims_rewards_and_returns():
    stop = NODES["囚笼_C区地狱_失败停止"]
    assert stop["next"] == NODES["C区退出"]["next"]
    assert stop["focus"]["Node.Recognition.Succeeded"] == "$focus.囚笼_C区地狱_失败停止"


@pytest.mark.parametrize("language", ["zh_TW", "ja_JP", "en_US"])
def test_sweep_labels_have_localized_overrides(language):
    localized = jsonc.loads((ROOT / "resource" / language / "pipeline/Phantom_Pain_Cage.jsonc").read_text(encoding="utf-8"))
    for name in (
        "囚笼_骑士层入口", "囚笼_混沌层入口", "囚笼_地狱层入口",
        "囚笼_自动作战文字", "囚笼_自动战斗标题", "囚笼_执行扫荡文字", "囚笼_手动作战文字",
    ):
        assert localized[name]["recognition"]["param"]["expected"]


class MemoryController(CustomController):
    def connect(self): return True
    def request_uuid(self): return "cage-sweep-native"
    def get_features(self): return 0
    def screencap(self): return np.zeros((720, 1280, 3), np.uint8)
    def deny(self, *args): raise AssertionError("Synthetic Cage tests must not send input")
    click = swipe = touch_down = touch_move = touch_up = click_key = input_text = key_down = key_up = start_app = stop_app = deny


@pytest.mark.parametrize("zone", "ABC")
@pytest.mark.parametrize(
    # history=扫荡弹窗带历史分数；quota=自动作战剩余次数。
    # 骑士/混沌：有扫荡就扫，没有就跳过（skips 记被跳过的层）；地狱实战，scores 是离区时的三层分数。
    ("history", "quota", "initial_scores", "expected_sweeps", "expected_manual", "expected_scores", "expected_skips"),
    [
        (True, 6, (0, 0, 0), 2, [2], (100, 100, 100), []),
        (False, 6, (0, 0, 0), 0, [2], (0, 0, 100), [0, 1]),
        (True, 0, (0, 0, 0), 0, [2], (0, 0, 100), [0, 1]),
        (True, 1, (0, 0, 0), 1, [2], (100, 0, 100), [1]),
        (True, 6, (100, 0, 0), 1, [2], (100, 100, 100), []),
        (True, 6, (100, 100, 100), 0, [], (100, 100, 100), []),
        (True, 6, (0, 0, 100), 2, [], (100, 100, 100), []),
    ],
)
def test_native_room_sweeps_or_skips_lower_layers_and_fights_hell_only(
    tmp_path, zone, history, quota, initial_scores, expected_sweeps, expected_manual, expected_scores, expected_skips
):
    run_native_rooms(
        tmp_path, zone, history, quota, initial_scores, expected_sweeps, expected_manual,
        expected_exit_scores=[expected_scores], expected_skips=expected_skips,
    )


@pytest.mark.parametrize(
    ("quota", "expected_sweeps", "expected_manual", "expected_exit_scores", "expected_skips"),
    [
        (6, 6, [2, 2, 2], [(100, 100, 100)] * 3, []),
        (1, 1, [2, 2, 2], [(100, 0, 100), (0, 0, 100), (0, 0, 100)], [1, 0, 1, 0, 1]),
    ],
)
def test_native_three_rooms_share_the_sweep_budget(tmp_path, quota, expected_sweeps, expected_manual, expected_exit_scores, expected_skips):
    run_native_rooms(tmp_path, "ABC", True, quota, (0, 0, 0), expected_sweeps, expected_manual,
                     expected_exit_scores=expected_exit_scores, expected_skips=expected_skips)


@pytest.mark.parametrize(
    # hell_fails=地狱档先输几场再赢；输满三场就停止该关，不再有第四场。
    ("hell_fails", "expected_manual", "expected_exits", "expected_exit_scores"),
    [
        (0, [2], ["A区退出"], [(100, 100, 100)]),
        (1, [2, 2], ["A区退出"], [(100, 100, 100)]),
        (2, [2, 2, 2], ["A区退出"], [(100, 100, 100)]),
        (3, [2, 2, 2], ["囚笼_A区地狱_失败停止"], [(100, 100, 0)]),
    ],
)
def test_native_hell_battle_retries_at_most_twice_then_stops_the_room(
    tmp_path, hell_fails, expected_manual, expected_exits, expected_exit_scores
):
    run_native_rooms(tmp_path, "A", True, 6, (0, 0, 0), 2, expected_manual,
                     expected_exit_scores=expected_exit_scores, expected_exits=expected_exits, hell_fails=hell_fails)


def test_native_losing_every_hell_room_stops_each_room_after_three_attempts(tmp_path):
    run_native_rooms(tmp_path, "ABC", True, 6, (0, 0, 0), 6, [2] * 9,
                     expected_exit_scores=[(100, 100, 0)] * 3,
                     expected_exits=[f"囚笼_{zone}区地狱_失败停止" for zone in "ABC"], hell_fails=3)


def run_native_rooms(
    tmp_path, zones, history, quota, initial_scores, expected_sweeps, expected_manual,
    *, expected_exit_scores, expected_exits=None, expected_skips=(), hell_fails=0,
):
    expected_exits = expected_exits or [f"{zone}区退出" for zone in zones]
    state = {"page": "room", "layer": 2, "scores": list(initial_scores), "quota": quota, "room_index": 0, "fights": 0}
    actions, manual_layers, skips, exit_scores, errors = [], [], [], [], []
    attempts = {f"囚笼_{zone}区地狱_第{index}次": 0 for zone in zones for index in (1, 2, 3)}

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            room = state["page"] == "room"
            modal = state["page"] == "modal"
            layer = state["layer"]
            matched = {
                "作战准备": room,
                "不是最终难度": room and layer < 2,
                "检查是否是最终难度": room and layer == 2,
                "检查是否存在分数": room and layer == 2 and state["scores"][2] > 0,
                "没有分数": room and layer == 2 and state["scores"][2] == 0,
                "囚笼_骑士层入口": room,
                "囚笼_混沌层入口": room,
                "囚笼_地狱层入口": room,
                "囚笼_骑士已有分数": room and layer == 0 and state["scores"][0] > 0,
                "囚笼_混沌已有分数": room and layer == 1 and state["scores"][1] > 0,
                "囚笼_低层无分数": room and layer < 2 and state["scores"][layer] == 0,
                "囚笼_骑士无分数": room and layer == 0 and state["scores"][0] == 0,
                "囚笼_混沌无分数": room and layer == 1 and state["scores"][1] == 0,
                "囚笼_自动作战文字": room and layer < 2,
                "囚笼_扫荡可用次数": room and state["quota"] > 0,
                "囚笼_自动战斗标题": modal,
                "囚笼_执行扫荡文字": modal and history,
                "囚笼_扫荡历史分数": modal and history,
                "囚笼_扫荡确认次数": modal and state["quota"] > 0,
                "囚笼_手动作战文字": modal,
                "囚笼作战程序": state["page"] == "manual",
            }
            return (10, 10, 20, 20) if matched.get(argv.node_name, False) else None

    class Act(CustomAction):
        def run(self, context, argv):
            try:
                name = argv.node_name
                actions.append(name)
                zone = zones[state["room_index"]]
                if name == f"囚笼_{zone}区从骑士检查":
                    state["layer"] = 0
                elif name == "囚笼_骑士完成切混沌":
                    state["layer"] = 1
                elif name == "囚笼_混沌完成切地狱":
                    state["layer"] = 2
                elif name == "囚笼_自动作战":
                    state["page"] = "modal"
                elif name == "囚笼_确认扫荡":
                    assert state["layer"] < 2 and state["quota"] > 0 and history
                    state["quota"] -= 1
                    state["scores"][state["layer"]] = 100
                    state["page"] = "room"
                elif name == "囚笼_扫荡不可用关闭":
                    assert state["page"] == "modal"
                    state["page"] = "room"
                elif name == "囚笼_骑士无扫荡跳过":
                    assert state["layer"] == 0 and state["scores"][0] == 0
                    skips.append(0)
                    state["layer"] = 1
                elif name == "囚笼_混沌无扫荡跳过":
                    assert state["layer"] == 1 and state["scores"][1] == 0
                    skips.append(1)
                    state["layer"] = 2
                elif name in attempts:
                    attempts[name] += 1
                    assert state["layer"] == 2 and state["scores"][2] == 0
                elif name == "没打满":
                    assert state["layer"] == 2 and state["scores"][2] == 0
                    state["page"] = "manual"
                elif name == "囚笼作战程序":
                    assert state["layer"] == 2, "骑士/混沌不得实战"
                    manual_layers.append(state["layer"])
                    state["fights"] += 1
                    if state["fights"] > hell_fails:
                        state["scores"][2] = 100
                    state["page"] = "room"
                elif name in {f"{zone}区退出", f"囚笼_{zone}区地狱_失败停止"}:
                    assert state["layer"] == 2
                    if name == f"{zone}区退出":
                        assert state["scores"][2] > 0
                    else:
                        assert state["scores"][2] == 0 and state["fights"] == 3
                    exit_scores.append(tuple(state["scores"]))
                    if state["room_index"] < len(zones) - 1:
                        state["room_index"] += 1
                        state["scores"] = list(initial_scores)
                        state["layer"] = 2
                        state["fights"] = 0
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
    assert resource.register_custom_recognition("CageSweepPage", Page())
    assert resource.register_custom_action("CageSweepAct", Act())
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    override = deepcopy(NODES)
    # 叶子识别换成内存页状态；没打满 / 无扫荡跳过 / 地狱按次 / 失败停止仍是生产 And 节点的真实组合。
    leaves = [
        "作战准备", "不是最终难度", "检查是否是最终难度", "检查是否存在分数", "没有分数",
        "囚笼_骑士层入口", "囚笼_混沌层入口", "囚笼_地狱层入口",
        "囚笼_骑士已有分数", "囚笼_混沌已有分数", "囚笼_低层无分数",
        "囚笼_骑士无分数", "囚笼_混沌无分数",
        "囚笼_自动作战文字", "囚笼_扫荡可用次数", "囚笼_自动战斗标题",
        "囚笼_执行扫荡文字", "囚笼_扫荡历史分数", "囚笼_扫荡确认次数",
        "囚笼_手动作战文字", "囚笼作战程序",
        "检查主界面2", "关闭难度说明", "战斗结束", "意外处理_进入作战界面", "挑战次数不足_弹窗",
    ]
    for name in leaves:
        override.setdefault(name, {})["recognition"] = {
            "type": "Custom", "param": {"custom_recognition": "CageSweepPage"}
        }
    for name, node in override.items():
        node.update({
            "pre_delay": 0, "post_delay": 0, "timeout": 200, "rate_limit": 0,
            "pre_wait_freezes": 0, "post_wait_freezes": 0,
        })
    for name in [
        "囚笼_骑士完成切混沌", "囚笼_混沌完成切地狱",
        "囚笼_自动作战", "囚笼_确认扫荡", "囚笼_扫荡不可用关闭",
        "囚笼_骑士无扫荡跳过", "囚笼_混沌无扫荡跳过",
        *attempts, "没打满", "囚笼作战程序",
    ]:
        override[name]["action"] = {"type": "Custom", "param": {"custom_action": "CageSweepAct"}}
    for index, zone in enumerate(zones):
        hand_over = [f"执行{zones[index + 1]}区"] if index + 1 < len(zones) else []
        for name in (f"囚笼_{zone}区从骑士检查", f"{zone}区退出", f"囚笼_{zone}区地狱_失败停止"):
            override[name]["action"] = {"type": "Custom", "param": {"custom_action": "CageSweepAct"}}
        override[f"执行{zone}区"]["action"] = "DoNothing"
        override[f"{zone}区退出"]["next"] = hand_over
        override[f"囚笼_{zone}区地狱_失败停止"]["next"] = hand_over
    override["囚笼作战程序"]["next"] = []
    try:
        job = tasker.post_task(f"执行{zones[0]}区", override).wait()
        assert errors == []
        assert job.succeeded
        assert actions.count("囚笼_确认扫荡") == expected_sweeps
        assert manual_layers == expected_manual
        assert skips == list(expected_skips)
        assert exit_scores == [tuple(scores) for scores in expected_exit_scores]
        assert state["layer"] == 2
        names = [tasker.get_node_detail(node_id).name for node_id in job.get().node_id_list]
        assert names[-1] == expected_exits[-1]
        for zone, exit_node in zip(zones, expected_exits):
            fights = sum(attempts[f"囚笼_{zone}区地狱_第{index}次"] for index in (1, 2, 3))
            assert fights == len(expected_manual) // len(zones)
            for index in (1, 2, 3):
                assert (f"囚笼_{zone}区地狱_第{index}次" in names) is (index <= fights)
            assert exit_node in names
            assert (f"囚笼_{zone}区地狱_失败停止" in names) is (exit_node != f"{zone}区退出")
        assert names.count("囚笼_骑士无扫荡跳过") == list(expected_skips).count(0)
        assert names.count("囚笼_混沌无扫荡跳过") == list(expected_skips).count(1)
        assert "任务失败优雅退出" not in names
    finally:
        stop_and_wait_idle(tasker)
