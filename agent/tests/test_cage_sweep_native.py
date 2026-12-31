"""Exercise Cage's production three-pass routing without a device.

扫荡轮（三区低层有扫荡就扫）→ 首打轮（三区地狱各打一场）→ 重试轮（没过线的区重置后再打，最多两次）。
地狱档 28 万是及格线（用户 2026-12-11）：过了线的区不重置、也不再打；有分数没过线的区先
「重置挑战 → 重置本关」（返还该关耐力、记录清零）再打一场；没分数的区直接打。
"""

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
from action.basics.Post_Stop import PostStop
from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
CAGE = ROOT / "resource/base/pipeline/Phantom_Pain_Cage.jsonc"
NODES = jsonc.loads(CAGE.read_text(encoding="utf-8"))
ZONES = "ABC"
NAV = ["[JumpBack]打开幻痛囚笼", "[JumpBack]打开挑战_幻痛囚笼", "[JumpBack]打开战斗", "[JumpBack]返回"]
REWARDS = ["一键领取_囚笼", "关闭囚笼奖励界面", "[JumpBack]领取囚笼奖励", "[JumpBack]返回"]
HELL_TARGET = 372000
HELL_BAR = 280000
RESET_EXIT = {
    "A": ("A区退出", "囚笼_A区地狱_重试轮离区"),
    "B": ("B区退出", "囚笼_B区地狱_重试轮离区"),
    "C": ("C区退出", "囚笼_C区地狱_重试轮离区"),
}
HAND_OVER = {
    "囚笼_A区扫荡完毕": "检查B区",
    "囚笼_B区扫荡完毕": "检查C区",
    "囚笼_C区扫荡完毕": "检查A区_首打",
    "A区退出": "检查B区_首打",
    "B区退出": "检查C区_首打",
    "C区退出": "检查A区_重试",
    "囚笼_A区地狱_重试轮离区": "检查B区_重试",
    "囚笼_B区地狱_重试轮离区": "检查C区_重试",
}
SWEEP_EXITS = tuple(f"囚笼_{zone}区扫荡完毕" for zone in ZONES)
FIRST_EXITS = tuple(f"{zone}区退出" for zone in ZONES)
RETRY_EXITS = tuple(f"囚笼_{zone}区地狱_重试轮离区" for zone in ZONES)
ATTEMPTS = tuple(f"囚笼_{zone}区地狱_第{index}次" for zone in ZONES for index in (1, 2, 3))
STOPS = tuple(f"囚笼_{zone}区地狱_失败停止" for zone in ZONES)
RESETS = tuple(f"囚笼_{zone}区地狱_重置_第{index}次" for zone in ZONES for index in (1, 2))


@pytest.mark.parametrize("zone", ZONES)
def test_sweep_pass_only_sweeps_or_skips_lower_layers(zone):
    branches = NODES[f"执行{zone}区"]["next"]
    assert branches == [
        f"[JumpBack]囚笼_{zone}区从骑士检查",
        "[JumpBack]囚笼_骑士完成切混沌",
        "[JumpBack]囚笼_混沌完成切地狱",
        "[JumpBack]囚笼_自动作战",
        "[JumpBack]囚笼_骑士无扫荡跳过",
        "[JumpBack]囚笼_混沌无扫荡跳过",
        f"囚笼_{zone}区扫荡完毕",
        "检查主界面2",
        "[JumpBack]关闭难度说明",
        "[JumpBack]意外处理_进入作战界面",
        "挑战次数不足_弹窗",
    ]
    # 骑士/混沌只扫荡：没有扫荡也不再进入手动作战，实战只留给地狱档。
    assert "[JumpBack]没打满" not in branches
    assert "需要进行作战" not in NODES and "囚笼_扫荡转手动作战" not in NODES
    assert NODES[branches[0].replace("[JumpBack]", "")]["max_hit"] == 1
    assert NODES["囚笼_自动作战"]["max_hit"] == 6
    assert NODES["囚笼_确认扫荡"]["max_hit"] == 6


@pytest.mark.parametrize("zone", ZONES)
def test_first_fight_pass_leaves_a_passed_room_and_gives_a_failed_one_at_most_two_fights(zone):
    branches = NODES[f"执行{zone}区_首打"]["next"]
    assert branches[:6] == NODES[f"执行{zone}区"]["next"][1:6] + ["[JumpBack]战斗结束"]
    assert branches[-4:] == [
        f"[JumpBack]囚笼_{zone}区地狱_重置_第1次", f"[JumpBack]囚笼_{zone}区地狱_第1次",
        f"{zone}区退出", "挑战次数不足_弹窗",
    ]
    # 首打轮每区最多两场：没分数先打一场，打完还没过线（或开场就带着没过线的记录）重置后再打一场。
    assert f"[JumpBack]囚笼_{zone}区地狱_第2次" not in branches
    assert f"[JumpBack]囚笼_{zone}区地狱_重置_第2次" not in branches
    assert f"囚笼_{zone}区地狱_失败停止" not in branches
    assert "[JumpBack]战斗结束" not in NODES[f"执行{zone}区"]["next"]


@pytest.mark.parametrize("zone", ZONES)
def test_retry_pass_resets_at_most_once_more_then_leaves_the_room(zone):
    branches = NODES[f"执行{zone}区_重试"]["next"]
    assert branches[-6:] == [
        f"[JumpBack]囚笼_{zone}区地狱_重置_第2次",
        f"[JumpBack]囚笼_{zone}区地狱_第2次",
        f"[JumpBack]囚笼_{zone}区地狱_第3次",
        f"囚笼_{zone}区地狱_失败停止",
        f"囚笼_{zone}区地狱_重试轮离区",
        "挑战次数不足_弹窗",
    ]
    assert f"[JumpBack]囚笼_{zone}区地狱_第1次" not in branches
    assert f"[JumpBack]囚笼_{zone}区地狱_重置_第1次" not in branches
    attempts = [f"囚笼_{zone}区地狱_第{index}次" for index in (2, 3)]
    assert all(NODES[name.replace("[JumpBack]", "")]["max_hit"] == 1 for name in attempts)
    stop = NODES[f"囚笼_{zone}区地狱_失败停止"]
    # 三次都没打满后由它收尾；不带 [JumpBack]，否则本表留在栈里，走完后面的区还会被弹回来。
    assert "max_hit" not in stop
    assert stop["next"] == [f"囚笼_{zone}区地狱_重试轮离区"]
    assert stop["focus"]["Node.Recognition.Succeeded"] == f"$focus.囚笼_{zone}区地狱_失败停止"


@pytest.mark.parametrize(("name", "entry"), list(HAND_OVER.items()))
def test_each_pass_exit_hands_over_to_the_next_pass_entry(name, entry):
    node = NODES[name]
    # 离区只认「停在地狱页」：页眉「地狱」＋作战准备，有没有分数都算这一轮走完。
    # 囚笼_地狱层入口 是地狱入口标签，停在地狱页时那块 ROI 是详情文字（2026-12-08 02:04 真机 A 区失败）。
    assert node["recognition"]["param"]["all_of"] == ["作战准备", "检查是否是最终难度"]
    assert node["next"][0] == entry
    assert node["next"][1:] == NAV
    assert "action" not in node


def test_last_retry_exit_marks_the_day_claims_rewards_and_returns_to_the_main_menu():
    node = NODES["囚笼_C区地狱_重试轮离区"]
    assert node["recognition"]["param"]["all_of"] == ["作战准备", "检查是否是最终难度"]
    # 三区都处理完是任务的正常收尾：落账、领奖、回主菜单。旧流程几乎总以耐力不足收尾，落账在那条路上；
    # 过线的关不再开打之后自然收尾成了常态，不落账的话同一个游戏日会再跑一遍、每区又多两次重置。
    assert node["next"] == ["日常完成_幻痛囚笼_3"]


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("suffix", ["_首打", "_重试"])
def test_pass_entries_share_the_area_card_and_the_click_of_the_sweep_pass(zone, suffix):
    check = NODES[f"检查{zone}区{suffix}"]
    assert check["recognition"] == {"type": "And", "param": {"all_of": [f"检查{zone}区"]}}
    assert check["post_delay"] == NODES[f"检查{zone}区"]["post_delay"]
    assert check["next"] == [f"执行{zone}区{suffix}"]
    owner = NODES[f"执行{zone}区{suffix}"]
    assert owner["action"] == NODES[f"执行{zone}区"]["action"]
    assert owner["on_error"] == [f"执行{zone}区{suffix}", "任务失败优雅退出"]
    # 返回总览后紧跟的那次点卡片偶发被吞（12-04 C 区、12-08 02:15 B 区），要容得下一次重试。
    assert owner["max_hit"] == 3 and owner["timeout"] == 5000 and owner["post_delay"] == 2000


@pytest.mark.parametrize("name", ATTEMPTS + STOPS + ("没打满",))
def test_hell_attempt_opens_only_on_a_zero_hell_score(name):
    param = NODES[name]["recognition"]["param"]
    assert param["all_of"] == ["作战准备", "囚笼_地狱待打"] and param["box_index"] == 0
    # 有分数的区（打输留下的部分分也算）不再直接开打：那要耐力，0/3 时整条任务会停在第一区，
    # 后面的区轮不到（2026-12-10 真机 c12）。它走重置分支，耐力返还后再打。
    # 零分有两种画面：没有分数字段，或重置后的「讨伐值0/372000」。
    # 12-18 起外面再套一层「检查是否是最终难度」：原 Or 的零分那一支没有地狱页签校验，
    # 7.0.0 上检查最终难度的 ROI 又读不到「地狱」，等于只剩无校验的分支，可能在骑士／
    # 混沌页上开战。现在宁可停住也不打错层（4acff6b0）。
    assert NODES["囚笼_地狱待打"]["recognition"] == {
        "type": "And",
        "param": {"all_of": ["检查是否是最终难度", "囚笼_地狱待打_无分数"]},
    }
    assert NODES["囚笼_地狱待打_无分数"]["recognition"] == {
        "type": "Or", "param": {"any_of": ["没有分数", "囚笼_地狱零分"]}
    }


def test_composite_lists_only_reference_nodes_by_name():
    # 内联对象本可求值，但 recognition 多包一层不报错、退化成恒命中的 DirectHit（12-08 引擎回放实测）；
    # 上设备会反复开打消耗挑战次数。囚笼的组合条件一律建具名节点再引用。
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ("all_of", "any_of", "next", "on_error") and isinstance(item, list):
                    for name in item:
                        assert isinstance(name, str) and name, name
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(NODES)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("讨伐值85366/372000", True),
        ("讨伐值276814/372000", True),
        ("讨伐值280000/372000", True),
        ("讨伐值 280000 / 372000", True),
        ("讨伐值41345/212500", True),
        ("讨伐值280001/372000", False),
        ("讨伐值283626/372000", False),
        ("讨伐值306139/372000", False),
        ("讨伐值372000/372000", False),
        ("讨伐值212500/212500", False),
        ("讨伐值0/372000", False),
        ("讨伐值0/186000", False),
        ("讨伐值67404/93000", False),
        ("讨伐值0/3720000", False),
        ("讨伐值1283626/372000", False),
    ],
)
def test_hell_score_below_the_bar_means_a_positive_record_up_to_280000(text, expected):
    assert bool(re.search(NODES["囚笼_地狱未过线"]["recognition"]["param"]["expected"], text)) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("讨伐值0/372000", True),
        ("讨伐值 0 / 372000", True),
        ("讨伐值0/212500", True),
        ("讨伐值10/372000", False),
        ("讨伐值0/186000", False),
        ("讨伐值0/3720000", False),
    ],
)
def test_zero_hell_score_names_the_cleared_record(text, expected):
    assert bool(re.search(NODES["囚笼_地狱零分"]["recognition"]["param"]["expected"], text)) is expected


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("index", (1, 2))
def test_reset_gate_needs_a_failed_record_and_a_readable_reset_button(zone, index):
    name = f"囚笼_{zone}区地狱_重置_第{index}次"
    node = NODES[name]
    assert node["recognition"]["param"]["all_of"] == [
        "作战准备", "检查是否是最终难度", "囚笼_地狱未过线", "囚笼_重置挑战",
    ]
    # 每轮一次，整条任务每区最多两次。按钮文字同时在闸门里，并且按整行匹配：冷却中按钮变灰、OCR 照样读得到
    # 「重置挑战 00:59」（2026-12-11 真帧），子串匹配会在冷却里命中、点不动、超时后把任务收掉；
    # 繁中／日／英界面读不到这几个字同理。闸门不成立就落到后面的离区节点。
    assert node["max_hit"] == 1 and node["next"] == ["囚笼_重置挑战"]
    assert node["on_error"] == [RESET_EXIT[zone][index - 1]]
    assert node["focus"]["Node.Recognition.Succeeded"] == f"$focus.{name}"


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("囚笼_重置挑战", "重置挑战", True),
        ("囚笼_重置挑战", "重置挑战 00:59", False),
        ("囚笼_重置挑战", "重置挑战 00:56", False),
        ("囚笼_重置挑战_重试", "重置挑战 00:59", False),
        ("囚笼_重置本关", "重置本关", True),
        ("囚笼_重置本关", "重置本关 00:59", False),
    ],
)
def test_reset_buttons_match_the_whole_line_so_a_cooling_button_is_left_alone(name, text, expected):
    assert bool(re.search(NODES[name]["recognition"]["param"]["expected"], text)) is expected


def test_reset_buttons_are_read_before_they_are_clicked():
    first, retry, confirm = (NODES[name] for name in ("囚笼_重置挑战", "囚笼_重置挑战_重试", "囚笼_重置本关"))
    for node in (first, retry, confirm):
        assert node["recognition"]["type"] == "OCR"
        assert node["recognition"]["param"]["expected"].startswith("^") and node["action"] == {"type": "Click"}
    assert retry["recognition"] == first["recognition"]
    assert first["next"] == retry["next"] == ["囚笼_重置本关"]
    # 面板没弹出来（点击被吞）时回到关卡页再点一次；再不行就按次数不足的路线收尾，不原地循环。
    assert first["on_error"] == ["囚笼_重置挑战_重试"]
    assert retry["on_error"] == ["日常完成_幻痛囚笼_3"]
    # 「重置本关」没有二次确认：点下去记录清零、耐力返还，接着按零分的路线开打。
    assert confirm["next"] == ["没打满"]
    for zone in ZONES:
        # 三区的重置闸门只挂在首打轮与重试轮，各一次；扫荡轮不碰地狱档的记录。
        sweep = NODES[f"执行{zone}区"]["next"]
        assert not any("地狱_重置" in name for name in sweep)
        assert NODES[f"执行{zone}区_首打"]["next"].count(f"[JumpBack]囚笼_{zone}区地狱_重置_第1次") == 1
        assert NODES[f"执行{zone}区_重试"]["next"].count(f"[JumpBack]囚笼_{zone}区地狱_重置_第2次") == 1


def test_exhausted_count_popup_finishes_the_task_without_stopping_the_chain():
    assert NODES["挑战次数不足_弹窗"]["next"] == ["日常完成_幻痛囚笼_3"]
    done = NODES["日常完成_幻痛囚笼_3"]
    assert done["action"]["param"]["custom_action"] == "DailyProgressMark"
    assert done["attach"]["daily_progress_key"] == "幻痛囚笼"
    assert done["next"] == [*REWARDS, "返回主菜单"]
    # 次数为 0 时作战准备点了没反应，没打满 不能原地无限自循环；一场一击，留出三区各三场的余量。
    assert NODES["没打满"]["max_hit"] == 12
    for name in ("囚笼_骑士完成切混沌", "囚笼_混沌完成切地狱"):
        assert NODES[name]["max_hit"] == 5
    assert NODES["查看终极区Boss"]["max_hit"] == 10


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


def test_root_reads_the_count_before_the_first_room():
    # 准入后，原囚笼工作链仍由专属守卫拥有。
    entry = NODES["幻痛囚笼"]
    assert entry["next"] == [ADMIT_NODE]
    entry_next = NODES[entry["attach"][GUARD_POINTER]]["next"]
    assert entry_next.index("挑战次数不足") < entry_next.index("检查A区")
    assert NODES["挑战次数不足"]["next"] == ["日常完成_幻痛囚笼_2"]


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
    def request_uuid(self): return "cage-three-pass-native"
    def get_features(self): return 0
    def screencap(self): return np.zeros((720, 1280, 3), np.uint8)
    def deny(self, *args): raise AssertionError("Synthetic Cage tests must not send input")
    click = swipe = touch_down = touch_move = touch_up = click_key = input_text = key_down = key_up = start_app = stop_app = deny


ALL_LOW = tuple((zone, layer) for zone in ZONES for layer in (0, 1))
FULL_PASSES = (*SWEEP_EXITS, *FIRST_EXITS, *RETRY_EXITS)


def test_native_three_passes_sweep_everywhere_first_then_fight_reset_and_retry_below_the_bar(tmp_path):
    run_native_cage(
        tmp_path, sweepable=ALL_LOW, quota=6, counts=9,
        results={"A": [True], "B": [False, True], "C": [False, False, True]},
        expect_sweeps=[(zone, layer) for zone in ZONES for layer in (0, 1)],
        expect_fights=["A", "B", "B", "C", "C", "C"],
        expect_resets=[("B", 1), ("C", 1), ("C", 2)],
        expect_exits=FULL_PASSES,
        expect_scores={zone: (100, 100, HELL_TARGET) for zone in ZONES},
    )


WON = {zone: [True] for zone in ZONES}


def test_native_without_sweep_history_lower_layers_are_skipped_and_never_fought(tmp_path):
    run_native_cage(
        tmp_path, counts=3, results=WON,
        expect_skips=list(ALL_LOW), expect_fights=["A", "B", "C"], expect_exits=FULL_PASSES,
        expect_scores={zone: (0, 0, HELL_TARGET) for zone in ZONES},
    )


def test_native_three_rooms_share_the_sweep_quota(tmp_path):
    run_native_cage(
        tmp_path, sweepable=ALL_LOW, quota=1, counts=3, results=WON,
        expect_sweeps=[("A", 0)], expect_skips=[("A", 1), ("B", 0), ("B", 1), ("C", 0), ("C", 1)],
        expect_fights=["A", "B", "C"], expect_exits=FULL_PASSES,
        expect_scores={"A": (100, 0, HELL_TARGET), "B": (0, 0, HELL_TARGET), "C": (0, 0, HELL_TARGET)},
    )


def test_native_a_room_that_never_passes_the_bar_is_reset_twice_and_the_others_still_get_their_turns(tmp_path):
    run_native_cage(
        tmp_path, counts=9,
        results={"A": [False, False, False], "B": [False, True], "C": [True]},
        expect_skips=list(ALL_LOW), expect_fights=["A", "A", "B", "B", "C", "A"],
        expect_resets=[("A", 1), ("B", 1), ("A", 2)],
        expect_exits=FULL_PASSES,
        expect_scores={"A": (0, 0, 41345), "B": (0, 0, HELL_TARGET), "C": (0, 0, HELL_TARGET)},
    )


def test_native_count_running_out_ends_with_the_popup_and_the_reward_claim(tmp_path):
    # 重置返还的是耐力，不是这里的「挑战次数」：B 区重置完开打被弹窗拒绝，照旧领奖收尾。
    # 记录在重置那一步已经清零，被拒的那一场补不回来——所以入口处的 0/3 守卫要先于任何重置。
    run_native_cage(
        tmp_path, counts=3, results={zone: [False] for zone in ZONES},
        expect_skips=list(ALL_LOW), expect_fights=["A", "A", "B"], expect_resets=[("A", 1), ("B", 1)],
        expect_exits=(*SWEEP_EXITS, FIRST_EXITS[0]),
        expect_marked=True, expect_refused=[("fight", "B")],
        expect_scores={"A": (0, 0, 41345), "B": (0, 0, 0), "C": (0, 0, 0)},
    )


def test_native_sweep_refused_without_count_ends_before_any_fight(tmp_path):
    run_native_cage(
        tmp_path, sweepable=ALL_LOW, counts=0,
        expect_sweeps=[], expect_exits=[], expect_skips=[], expect_marked=True, expect_refused=[("sweep", "A")],
        expect_knight_checks=["A"],
        expect_scores={zone: (0, 0, 0) for zone in ZONES},
    )


def test_native_rooms_remember_the_hell_page_but_the_sweep_pass_still_starts_from_knight(tmp_path):
    # 上次运行停在地狱页：扫荡轮从骑士档查起（从骑士检查），首打轮直接落在地狱页开打。
    run_native_cage(
        tmp_path, entry0=2, counts=3, results=WON, expect_skips=list(ALL_LOW), expect_fights=["A", "B", "C"],
        expect_exits=FULL_PASSES, expect_scores={zone: (0, 0, HELL_TARGET) for zone in ZONES},
    )


# 2026-12-11 真机开局：三关地狱档 283626／306139／276814，队伍耐力 0/3。只有没过线的 C 区该动。
RECORDS_1211 = {"A": 283626, "B": 306139, "C": 276814}


def test_native_passed_rooms_are_left_alone_and_the_failed_one_is_reset_before_each_fight(tmp_path):
    run_native_cage(
        tmp_path, scores0=RECORDS_1211, stamina=0, results={"C": [False, False]},
        expect_skips=list(ALL_LOW), expect_fights=["C", "C"], expect_resets=[("C", 1), ("C", 2)],
        expect_exits=FULL_PASSES,
        expect_scores={"A": (0, 0, 283626), "B": (0, 0, 306139), "C": (0, 0, 41345)},
    )


def test_native_one_reset_can_pass_the_bar_and_the_room_is_then_left_alone(tmp_path):
    run_native_cage(
        tmp_path, scores0=RECORDS_1211, stamina=0, results={"C": [True]},
        expect_skips=list(ALL_LOW), expect_fights=["C"], expect_resets=[("C", 1)],
        expect_exits=FULL_PASSES,
        expect_scores={"A": (0, 0, 283626), "B": (0, 0, 306139), "C": (0, 0, HELL_TARGET)},
    )


def test_native_a_room_without_a_record_is_never_reset_even_with_no_stamina(tmp_path):
    run_native_cage(
        tmp_path, stamina=0,
        expect_skips=list(ALL_LOW), expect_fights=[], expect_resets=[], expect_exits=SWEEP_EXITS,
        expect_refused=[("fight", "A")], expect_marked=True,
        expect_scores={zone: (0, 0, 0) for zone in ZONES},
    )


LEAVES = (
    "作战准备", "不是最终难度", "检查是否是最终难度", "检查是否存在分数", "没有分数",
    "囚笼_骑士层入口", "囚笼_混沌层入口", "囚笼_地狱层入口",
    "囚笼_骑士已有分数", "囚笼_混沌已有分数", "囚笼_低层无分数",
    "囚笼_骑士无分数", "囚笼_混沌无分数", "囚笼_地狱未过线", "囚笼_地狱零分",
    "囚笼_重置挑战", "囚笼_重置挑战_重试", "囚笼_重置本关",
    "囚笼_自动作战文字", "囚笼_扫荡可用次数", "囚笼_自动战斗标题",
    "囚笼_执行扫荡文字", "囚笼_扫荡历史分数", "囚笼_扫荡确认次数", "囚笼_手动作战文字",
    "囚笼作战程序", "检查主界面2", "战斗结束", "挑战次数不足_弹窗",
    "返回", "返回主菜单", "一键领取_囚笼", "关闭囚笼奖励界面", "领取囚笼奖励",
    *(f"检查{zone}区" for zone in ZONES),
)
NEVER = (
    "打开幻痛囚笼", "打开挑战_幻痛囚笼", "打开战斗", "切换主界面状态", "关闭点击空白弹窗",
    "关闭奖励_矩阵循生", "转场_矩阵循生", "启动_从矩阵编队返回", "启动_从矩阵难度返回", "启动_从矩阵地图返回",
    "关闭奖励", "确定", "返回主菜单_reco", "囚笼_扫荡不可用关闭", "意外处理_进入作战界面", "关闭难度说明",
)
ACTED = (
    "囚笼_骑士完成切混沌", "囚笼_混沌完成切地狱", "囚笼_自动作战", "囚笼_确认扫荡",
    "囚笼_骑士无扫荡跳过", "囚笼_混沌无扫荡跳过", *ATTEMPTS, *RESETS, "没打满", "囚笼作战程序",
    "囚笼_重置挑战", "囚笼_重置本关",
    *(f"囚笼_{zone}区从骑士检查" for zone in ZONES),
    *(f"执行{zone}区{suffix}" for zone in ZONES for suffix in ("", "_首打", "_重试")),
    *FULL_PASSES, *STOPS, "战斗结束", "挑战次数不足_弹窗", "日常完成_幻痛囚笼_3",
    "返回", "一键领取_囚笼", "关闭囚笼奖励界面", "领取囚笼奖励", "返回主菜单",
)


def run_native_cage(
    tmp_path, *,
    sweepable=(), quota=6, counts=3, entry0=2, results=None, scores0=None, stamina=None,
    expect_sweeps=(), expect_fights=(), expect_skips=(), expect_exits=(), expect_stops=(), expect_resets=(),
    expect_scores=None, expect_marked=True, expect_refused=(), expect_knight_checks=ZONES,
):
    """内存页状态机：总览页 ↔ 区内三层页，外加扫荡弹窗、编队页、结算页、次数不足弹窗与领奖面板。

    sweepable=哪些 (区, 层) 有「自动作战」；quota=自动作战剩余；counts=挑战次数，实打每场扣 1，
    为 0 时开打与扫荡都被弹窗拒绝；results=各区逐场结果，True=打满、False=留下部分分。
    scores0=开局时各区地狱档的记录；stamina=队伍耐力（给了才管）：实打每场扣 1，重置本关返还 1，
    为 0 时开打同样被拒（真机上是编队页的「耐力：0/3」，与次数不足弹窗走同一条收尾）。
    """
    sweepable = frozenset(sweepable)
    results = {zone: list(rows) for zone, rows in (results or {}).items()}
    state = {
        "page": "overview", "zone": None, "layer": None, "claimable": True,
        "memory": {zone: entry0 for zone in ZONES},
        "scores": {zone: [0, 0, (scores0 or {}).get(zone, 0)] for zone in ZONES},
        "quota": quota, "counts": counts, "stamina": stamina, "pending": None, "polls": 0,
    }
    log = []   # (动作节点, 区, 层) 按发生顺序
    sweeps, fights, skips, exits, stops, resets, refused, knight_checks, errors = [], [], [], [], [], [], [], [], []

    def set_layer(layer):
        state["layer"] = layer
        state["memory"][state["zone"]] = layer

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            try:
                state["polls"] += 1
                if state["polls"] > 20000:
                    raise AssertionError("the cage flow does not converge")
                if argv.node_name in NEVER:
                    return None
                page = state["page"]
                room = page == "room"
                layer = state["layer"]
                score = state["scores"][state["zone"]] if state["zone"] else [0, 0, 0]
                zone = state["zone"]
                matched = {
                    "作战准备": room,
                    "不是最终难度": room and layer < 2,
                    "检查是否是最终难度": room and layer == 2,
                    "检查是否存在分数": room and layer == 2 and score[2] > 0,
                    "没有分数": room and layer == 2 and score[2] == 0,
                    # 骑士/混沌两档的标签停在哪一页都读得到（选中时是页眉）；地狱入口只在没停在地狱页时露出来。
                    "囚笼_骑士层入口": room,
                    "囚笼_混沌层入口": room,
                    "囚笼_地狱层入口": room and layer != 2,
                    "囚笼_骑士已有分数": room and layer == 0 and score[0] > 0,
                    "囚笼_混沌已有分数": room and layer == 1 and score[1] > 0,
                    "囚笼_低层无分数": room and layer < 2 and score[layer] == 0,
                    "囚笼_骑士无分数": room and layer == 0 and score[0] == 0,
                    "囚笼_混沌无分数": room and layer == 1 and score[1] == 0,
                    "囚笼_地狱未过线": room and layer == 2 and 0 < score[2] <= HELL_BAR,
                    "囚笼_地狱零分": room and layer == 2 and score[2] == 0,
                    # 「重置挑战」只在关卡页的地狱档读得到；重置后面板还开着时关卡页的按钮不算。
                    "囚笼_重置挑战": page == "room" and layer == 2 and 0 < score[2] <= HELL_BAR,
                    "囚笼_重置挑战_重试": page == "room" and layer == 2 and 0 < score[2] <= HELL_BAR,
                    "囚笼_重置本关": page == "reset",
                    "囚笼_自动作战文字": room and layer < 2 and (zone, layer) in sweepable,
                    "囚笼_扫荡可用次数": room and state["quota"] > 0,
                    "囚笼_自动战斗标题": page == "modal",
                    "囚笼_执行扫荡文字": page == "modal",
                    "囚笼_扫荡历史分数": page == "modal",
                    "囚笼_扫荡确认次数": page == "modal" and state["quota"] > 0,
                    "囚笼_手动作战文字": False,
                    "囚笼作战程序": page == "team",
                    "检查主界面2": page == "main",
                    "战斗结束": page == "result",
                    "挑战次数不足_弹窗": page == "popup",
                    "返回": room,
                    "返回主菜单": page in ("overview", "reward"),
                    "一键领取_囚笼": page == "overview" and state["claimable"],
                    "关闭囚笼奖励界面": page == "reward",
                    "领取囚笼奖励": page == "overview" and not state["claimable"],
                }
                for name in ZONES:
                    matched[f"检查{name}区"] = page == "overview"
                return (10, 10, 20, 20) if matched.get(argv.node_name, False) else None
            except Exception as error:
                errors.append(repr(error))
                return None

    class Act(CustomAction):
        def run(self, context, argv):
            try:
                name = argv.node_name
                zone, layer, page = state["zone"], state["layer"], state["page"]
                score = state["scores"].get(zone) or [0, 0, 0]
                log.append((name, zone, layer))
                if name in NEVER:
                    raise AssertionError(f"{name} must not be reached")
                elif name.startswith("执行"):
                    assert page == "overview", (name, page)
                    zone = name[2]
                    state.update(page="room", zone=zone, layer=state["memory"][zone])
                elif name == f"囚笼_{zone}区从骑士检查":
                    assert page == "room"
                    knight_checks.append(zone)
                    set_layer(0)
                elif name == "囚笼_骑士完成切混沌":
                    assert page == "room" and layer == 0 and score[0] > 0
                    set_layer(1)
                elif name == "囚笼_混沌完成切地狱":
                    assert page == "room" and layer == 1 and score[1] > 0
                    set_layer(2)
                elif name in ("囚笼_骑士无扫荡跳过", "囚笼_混沌无扫荡跳过"):
                    low = name == "囚笼_骑士无扫荡跳过"
                    assert page == "room" and layer == (0 if low else 1) and score[layer] == 0
                    assert (zone, layer) not in sweepable or state["quota"] == 0, "有扫荡却不扫"
                    skips.append((zone, layer))
                    set_layer(layer + 1)
                elif name == "囚笼_自动作战":
                    assert page == "room" and layer < 2 and (zone, layer) in sweepable and state["quota"] > 0
                    state["page"] = "modal"
                elif name == "囚笼_确认扫荡":
                    assert page == "modal"
                    if state["counts"] <= 0:
                        state["page"] = "popup"
                        refused.append(("sweep", zone))
                    else:
                        state["quota"] -= 1
                        state["scores"][zone][layer] = 100
                        sweeps.append((zone, layer))
                        state["page"] = "room"
                elif name in ATTEMPTS:
                    assert page == "room" and layer == 2 and score[2] == 0, (name, score)
                elif name == "没打满":
                    assert page == "room" and layer == 2 and score[2] == 0, (name, page, score)
                    state["page"] = "team"
                elif name in RESETS:
                    assert page == "room" and layer == 2 and 0 < score[2] <= HELL_BAR, (name, page, score)
                    state["pending"] = name
                elif name == "囚笼_重置挑战":
                    assert page == "room" and layer == 2 and state["pending"], (name, page)
                    state["page"] = "reset"
                elif name == "囚笼_重置本关":
                    assert page == "reset" and state["pending"], (name, page)
                    resets.append((zone, int(state["pending"][-2])))
                    state["scores"][zone][2] = 0
                    if state["stamina"] is not None:
                        state["stamina"] += 1
                    state.update(pending=None, page="room")
                elif name == "囚笼作战程序":
                    assert page == "team" and layer == 2
                    if state["counts"] <= 0 or (state["stamina"] is not None and state["stamina"] <= 0):
                        state["page"] = "popup"
                        refused.append(("fight", zone))
                    else:
                        state["counts"] -= 1
                        if state["stamina"] is not None:
                            state["stamina"] -= 1
                        fights.append(zone)
                        rows = results.get(zone) or []
                        outcome = rows.pop(0) if rows else False
                        state["scores"][zone][2] = HELL_TARGET if outcome is True else 41345
                        state["page"] = "result"
                elif name == "战斗结束":
                    assert page == "result"
                    state["page"] = "room"
                elif name == "挑战次数不足_弹窗":
                    assert page == "popup"
                    state["page"] = "room"
                elif name == "日常完成_幻痛囚笼_3":
                    # 落账只在地狱页：次数不足弹窗之后，或三区都处理完的最后一个离区节点。
                    assert page == "room", (name, page)
                elif name == "返回":
                    assert page == "room"
                    state["page"] = "overview"
                elif name in ("一键领取_囚笼", "领取囚笼奖励"):
                    assert page == "overview", (name, page)
                    state["page"] = "reward"
                elif name == "关闭囚笼奖励界面":
                    assert page == "reward"
                    state["page"] = "overview"
                    state["claimable"] = False
                elif name == "返回主菜单":
                    assert page in ("overview", "reward"), (name, page)
                    state["page"] = "main"
                elif name in FULL_PASSES + STOPS:
                    assert page == "room" and layer == 2, (name, page, layer)
                    if name in STOPS:
                        assert score[2] == 0, (name, score)
                        stops.append(name)
                    else:
                        exits.append(name)
                else:
                    raise AssertionError(f"unexpected action node {name}")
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
    assert resource.register_custom_recognition("CageThreePassPage", Page())
    assert resource.register_custom_action("PostStop", PostStop())
    assert resource.register_custom_action("CageThreePassAct", Act())
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    override = deepcopy(NODES)
    # 叶子识别换成内存页状态；切档 / 无扫荡跳过 / 地狱按次 / 失败停止 / 离区仍是生产 And/Or 节点的真实组合。
    for name in (*LEAVES, *NEVER):
        override.setdefault(name, {})["recognition"] = {
            "type": "Custom", "param": {"custom_recognition": "CageThreePassPage"}
        }
    for name, node in override.items():
        node.update({
            "pre_delay": 0, "post_delay": 0, "timeout": 200, "rate_limit": 0,
            "pre_wait_freezes": 0, "post_wait_freezes": 0,
        })
    for name in ACTED:
        override.setdefault(name, {})["action"] = {"type": "Custom", "param": {"custom_action": "CageThreePassAct"}}
    # 编队页之后的配队与整场战斗由 囚笼作战程序 一步模拟；次数不足弹窗由 没打满 那张表接。
    # 候选表留空：非空却超时未命中按 MaaFw 语义算节点失败，会触发它的 boss识别错误。
    override["囚笼作战程序"]["next"] = []
    # 停止任务 保留真实的停任务动作：流程若误入优雅退出，测试立刻失败而不是原地循环。
    try:
        job = tasker.post_task("检查A区", override).wait()
        assert errors == [], errors
        assert job.succeeded
        names = [tasker.get_node_detail(node_id).name for node_id in job.get().node_id_list]
        assert sweeps == list(expect_sweeps), names
        assert fights == list(expect_fights), names
        assert skips == list(expect_skips), names
        assert exits == list(expect_exits), names
        assert stops == list(expect_stops), names
        assert resets == list(expect_resets), names
        assert refused == list(expect_refused), names
        assert knight_checks == list(expect_knight_checks), names
        assert state["scores"] == {zone: list(rows) for zone, rows in (expect_scores or {zone: (0, 0, 0) for zone in ZONES}).items()}
        assert names[-1] == "空任务"
        assert ("日常完成_幻痛囚笼_3" in names) is expect_marked
        for name in ("任务失败优雅退出", "停止任务"):
            assert name not in names
        for zone in ZONES:
            # 每场（含被弹窗拒绝的那次）要么由零分的「第 N 次」开，要么由重置闸门开；两种通行节点各按次序用到。
            opened = fights.count(zone) + refused.count(("fight", zone))
            fought = [index for index in (1, 2, 3) if f"囚笼_{zone}区地狱_第{index}次" in names]
            reset = [index for index in (1, 2) if f"囚笼_{zone}区地狱_重置_第{index}次" in names]
            assert opened == len(fought) + len(reset), zone
            assert reset == list(range(1, len(reset) + 1)), zone
        # 扫荡全部排在第一场之前；哪个区的重试都排在三区首打之后。
        order = {name: index for index, name in enumerate(names)}
        if sweeps and fights:
            assert max(key for key, name in enumerate(names) if name == "囚笼_确认扫荡") < order["囚笼作战程序"]
        if "C区退出" in order:
            for zone in ZONES:
                for retry in (f"囚笼_{zone}区地狱_第2次", f"囚笼_{zone}区地狱_重置_第2次"):
                    if retry in order:
                        assert order[retry] > order["C区退出"], zone
        return names
    finally:
        stop_and_wait_idle(tasker)
