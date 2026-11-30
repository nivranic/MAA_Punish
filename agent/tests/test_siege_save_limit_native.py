"""Exercise the D04 count and re-entry graph with a synthetic game screen."""

import json
import re

import jsonc
import pytest
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_r01_zero_refresh_native import ROOT, Controller, load_resource
from test_support.native_lifecycle import stop_and_wait_idle


REGIONS = ("常序区", "特遣区", "BOSS区")
ENTRY = "拟真围剿内部"
REWARDS = "返回指挥局主界面"
BEGIN = "开始作战_拟真围剿"
START = "点击作战开始"
SAVE = "保存分数"
SAVE_REFUSED = "拟真围剿保存分数被拒"
SETTLEMENT = "拟真围剿积分计算_文字"
EXIT_BUTTON = "拟真围剿退出战斗_文字"
REFUSAL_CLEARED = "拟真围剿拒存提示已消失"
EXIT_AFTER_REFUSAL = "拟真围剿拒存后退出战斗"
OVERVIEW_AFTER_REFUSAL = "拟真围剿拒存后确认总览"
GRACEFUL_FAILURE = "任务失败优雅退出"
COUNTS = ("拟真围剿零次_文字", "拟真围剿一次_文字", "拟真围剿二次_文字")
MAX = "拟真围剿次数MAX_文字"
NOT_FULL = "拟真围剿次数未满_文字"


@pytest.mark.parametrize("language,separators", [("base", "/1"), ("zh_TW", "/1"), ("en_US", "/17")])
def test_save_count_patterns_split_zero_to_three(language, separators):
    base = ROOT / "resource/base/pipeline/Simulated_Siege.jsonc"
    overlay = ROOT / f"resource/{language}/pipeline/Simulated_Siege.jsonc"
    nodes = jsonc.loads(base.read_text(encoding="utf-8"))
    if overlay != base:
        nodes.update(jsonc.loads(overlay.read_text(encoding="utf-8")))
    label = "作戰數據保存次數" if language == "zh_TW" else "作战数据保存次数"
    for count in range(4):
        for delimiter in separators:
            text = f"{label}：n{count}{delimiter}3"
            expected = {MAX} if count == 3 else {NOT_FULL, COUNTS[count]}
            assert {name for name in (MAX, NOT_FULL, *COUNTS)
                    if matches(nodes, name, text)} == expected
    invalid = ("10/3", "2/30", "1/2", "4/3", "3", "")
    if language != "en_US":
        invalid += tuple(f"{count}73" for count in range(4))
    for text in invalid:
        assert not any(matches(nodes, name, text) for name in (MAX, NOT_FULL, *COUNTS))


def matches(nodes, name, text):
    expected = nodes[name]["recognition"]["param"]["expected"]
    return any(re.search(pattern, text) for pattern in
               (expected if isinstance(expected, list) else [expected]))


def test_traditional_refusal_keeps_the_original_result_and_exit_boxes(tmp_path):
    resource = load_resource(tmp_path)
    positive = {
        SAVE_REFUSED: "只有當積分高於本期歷史最高分時才可保存",
        SETTLEMENT: "積分計算",
        EXIT_BUTTON: "退出戰鬥",
    }
    rois = {name: resource.get_node_data(name)["recognition"]["param"]["roi"] for name in positive}
    assert resource.post_bundle(ROOT / "resource/zh_TW").wait().succeeded
    nodes = {name: resource.get_node_data(name) for name in positive}

    for name, text in positive.items():
        assert nodes[name]["recognition"]["param"]["roi"] == rois[name]
        assert matches(nodes, name, text)
        assert not matches(nodes, name, "本期歷史最高")

    exit_node = resource.get_node_data(EXIT_AFTER_REFUSAL)
    assert exit_node["recognition"]["param"]["all_of"] == [SETTLEMENT, EXIT_BUTTON]
    assert exit_node["recognition"]["param"]["box_index"] == 1
    assert nodes[SAVE_REFUSED]["next"][0]["name"] == REFUSAL_CLEARED


@pytest.mark.parametrize("counts,result,expected_battles,expected_visits,rewards", [
    ((0, 0, 0), "detail", (3, 3, 3), (1, 1, 1), True),
    ((0, 0, 0), "overview", (3, 3, 3), (4, 4, 4), True),
    ((1, 2, 3), "overview", (2, 1, 0), (3, 2, 1), True),
    ((3, 3, 3), "detail", (0, 0, 0), (1, 1, 1), True),
    ((1, 0, 0), "unchanged", (1, 0, 0), (1, 0, 0), False),
    ((1, 0, 0), "reopened_unchanged", (1, 0, 0), (2, 0, 0), False),
    ((0, 0, 0), "refused", (1, 0, 0), (1, 0, 0), False),
    ((1, 0, 0), "refused", (1, 0, 0), (1, 0, 0), False),
    ((3, 2, 0), "refused", (0, 1, 0), (1, 1, 0), False),
    ((1, 2, 0), "refused_overview", (1, 1, 1), (1, 1, 1), True),
    ((1, 2, 2), "refused_then_saved", (1, 1, 1), (1, 1, 1), True),
    ((1, 0, 0), "refused_incomplete_overview", (1, 0, 0), (1, 0, 0), False),
    ((1, 0, 0), "refused_no_title", (1, 0, 0), (1, 0, 0), False),
    ((2, 0, 0), "regressed", (1, 0, 0), (1, 0, 0), False),
    ((0, 0, 0), "unreadable", (1, 0, 0), (1, 0, 0), False),
    ((0, 0, 0), "no_settlement", (1, 0, 0), (1, 0, 0), False),
    ((0, 0, 0), "entry_stalled", (0, 0, 0), (1, 0, 0), False),
])
def test_d04_starts_again_only_after_higher_saved_count(
    tmp_path, counts, result, expected_battles, expected_visits, rewards,
):
    displayed = list(counts)
    boss_entry = "点击BOSS区_常态" if result == "detail" else "点击BOSS区_已击杀"
    entries = {"点击常序区": 0, "点击特遣区": 1, boss_entry: 2}
    visits = [0, 0, 0]
    entries_to_prepare = [0, 0, 0]
    battles = [0, 0, 0]
    saves = [0, 0, 0]
    exits = 0
    refusal_text_reads = 0
    refused = result.startswith("refused")
    continues = result in ("refused_overview", "refused_then_saved")
    region, scene = 0, "overview"
    open_zone, back, enter, start, save, leave = range(100, 700, 100)
    zone_backs = {f"{name}返回" for name in REGIONS}
    completed = {f"{name}作战完成" for name in REGIONS}
    prep_text = ("作战开始识别", "作战开始背景颜色识别", "作战界面")
    combat_overrides = json.loads((ROOT / "tasks/拟真围剿.json").read_text(encoding="utf-8"))
    patches = combat_overrides["task"][0]["pipeline_override"]

    class Screen(Controller):
        def click(self, x, y):
            nonlocal region, scene, exits, refusal_text_reads
            if open_zone <= x < open_zone + 3:
                assert scene == "overview" and region == x - open_zone
                visits[region] += 1
                scene = "detail"
            elif x == back:
                assert scene == "detail" and displayed[region] == 3
                region += 1
                scene = "overview"
            elif x == enter:
                assert scene == "detail" and displayed[region] in (0, 1, 2)
                entries_to_prepare[region] += 1
                if result != "entry_stalled":
                    scene = "prep"
            elif x == start:
                assert scene == "prep"
                battles[region] += 1
                scene = "battle"
            elif x == save:
                assert scene == "result"
                saves[region] += 1
                if refused and (result != "refused_then_saved" or region < 2):
                    scene = "refused"
                    refusal_text_reads = 0
                    return True
                if result == "regressed":
                    displayed[region] -= 1
                elif result == "unreadable":
                    displayed[region] = None
                elif result not in ("unchanged", "reopened_unchanged"):
                    displayed[region] += 1
                scene = "overview" if result in ("overview", "reopened_unchanged") else "detail"
            elif x == leave:
                assert scene == "refused" and result != "refused_no_title"
                assert refusal_text_reads >= 3, "退出战斗时拒存提示仍在"
                exits += 1
                if continues:
                    region += 1
                    scene = "overview"
                else:
                    scene = "incomplete_overview" if result == "refused_incomplete_overview" else "unknown"
            else:
                raise AssertionError(f"Unexpected click ({x}, {y}) on {scene}")
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            nonlocal refusal_text_reads
            name = argv.node_name
            count = displayed[region] if region < len(displayed) else None
            x = None
            if name == ENTRY:
                x = 1 if scene in ("overview", "incomplete_overview") else None
            elif name in completed or name in (REWARDS, "返回主菜单_文字"):
                x = 1 if scene == "overview" else None
            elif name == "返回_文字":
                x = 1 if scene in ("overview", "incomplete_overview") else None
            elif name in entries:
                x = open_zone + region if scene == "overview" and entries[name] == region else None
            elif name in zone_backs:
                x = back if scene == "detail" else None
            elif name == "拟真围剿次数显示_颜色":
                x = 1 if scene == "detail" else None
            elif name == MAX:
                x = 1 if scene == "detail" and count == 3 else None
            elif name == NOT_FULL:
                x = 1 if scene == "detail" and count in (0, 1, 2) else None
            elif name in COUNTS:
                x = 1 if scene == "detail" and count == COUNTS.index(name) else None
            elif name == BEGIN:
                x = enter if scene == "detail" else None
            elif name in prep_text:
                x = start if scene == "prep" else None
            elif name in ("战斗中", "作战启动_模式后继"):
                x = 1 if scene == "battle" else None
            elif name == SAVE:
                x = save if scene == "result" else None
            elif name == SAVE_REFUSED:
                if scene == "refused":
                    refusal_text_reads += 1
                    x = 1 if refusal_text_reads <= 2 else None
            elif name == SETTLEMENT:
                x = 1 if scene == "refused" and result != "refused_no_title" else None
            elif name == EXIT_BUTTON:
                x = leave if scene == "refused" else None
            return (x, 5, 1, 1) if x is not None else None

    class Combat(CustomAction):
        def run(self, context, argv):
            nonlocal scene
            scene = "prep" if result == "no_settlement" else "result"
            return True

    resource, control, tasker = load_resource(tmp_path), Screen(), Tasker()
    assert resource.register_custom_recognition("SiegeSyntheticPage", Page())
    assert resource.register_custom_action("SiegeSyntheticCombat", Combat())
    assert control.post_connection().wait().succeeded and tasker.bind(resource, control)

    vision = {"type": "Custom", "param": {"custom_recognition": "SiegeSyntheticPage"}}
    mocked = {ENTRY, REWARDS, BEGIN, SAVE, MAX, NOT_FULL, SAVE_REFUSED, SETTLEMENT, EXIT_BUTTON,
              *COUNTS, *prep_text, "返回_文字", "返回主菜单_文字",
              *zone_backs, *completed, *entries, "点击BOSS区_已击杀", "点击BOSS区_常态",
              "拟真围剿次数显示_颜色", "战斗中", "作战启动_模式后继",
              "作战启动_阻塞提示", "未选择队长", "载入中", "添加人物", "选择其他人物",
              "编入队伍", "坚持作战", "确定选择", "通用处理-未下载弹窗-角色皮肤没下载-检测层"}
    for name in mocked:
        patches.setdefault(name, {})["recognition"] = vision
    for name in ("作战开始", START, "作战启动_进入过渡", "作战启动_确认交接",
                 "拟真围剿本轮作战", "拟真围剿作战已交接", "拟真围剿复核已保存",
                 "拟真围剿保存后至少一次", "拟真围剿保存后至少二次", "拟真围剿保存后至少三次",
                 "拟真围剿保存后回到总览", "拟真围剿重开BOSS区", "拟真围剿收尾",
                 REFUSAL_CLEARED, EXIT_AFTER_REFUSAL, OVERVIEW_AFTER_REFUSAL,
                 "拟真围剿从零次开打", "拟真围剿从一次开打", "拟真围剿从二次开打",
                 *mocked, *(f"检查{zone}次数{state}" for zone in REGIONS for state in ("MAX", "未满"))):
        patches.setdefault(name, {}).update(
            timeout=150, rate_limit=1, pre_delay=0, post_delay=0, post_wait_freezes=0,
        )
        if name not in (SAVE_REFUSED, REFUSAL_CLEARED, EXIT_AFTER_REFUSAL):
            patches[name]["on_error"] = ["SiegeSyntheticAbort"]
    for name in {*zone_backs, *entries}:
        patches[name]["action"] = {"type": "Click", "param": {"target_offset": [0, 0, 0, 0]}}
    patches["战斗中"]["action"] = {"type": "Custom", "param": {"custom_action": "SiegeSyntheticCombat"}}
    patches[REWARDS]["action"] = "StopTask"
    patches[GRACEFUL_FAILURE] = {"action": "StopTask", "next": [], "pre_delay": 0, "post_delay": 0}
    patches["SiegeSyntheticAbort"] = {"action": "StopTask", "pre_delay": 0, "post_delay": 0}
    try:
        job = tasker.post_task(ENTRY, patches).wait()
        detail = tasker.get_task_detail(job.job_id)
        nodes = [tasker.get_node_detail(i).name for i in detail.node_id_list]
    finally:
        stop_and_wait_idle(tasker)

    assert tuple(battles) == expected_battles, " → ".join(nodes)
    assert tuple(visits) == expected_visits, nodes
    assert tuple(entries_to_prepare) == ((1, 0, 0) if result == "entry_stalled" else expected_battles), nodes
    assert tuple(saves) == ((0, 0, 0) if result == "no_settlement" else expected_battles), nodes
    assert (REWARDS in nodes) is rewards, nodes
    assert ("SiegeSyntheticAbort" in nodes) is (not rewards and not refused), nodes
    assert (SAVE_REFUSED in nodes) is refused, nodes
    assert (GRACEFUL_FAILURE in nodes) is (refused and not continues), nodes
    expected_exits = {"refused_overview": 3, "refused_then_saved": 2, "refused_no_title": 0}
    assert exits == expected_exits.get(result, int(refused)), nodes
    assert nodes.count(OVERVIEW_AFTER_REFUSAL) == (exits if continues else 0), nodes
    if refused and result != "refused_then_saved":
        assert displayed == list(counts), nodes
    elif result == "refused_then_saved":
        assert displayed == [1, 2, 3], nodes
    elif rewards:
        assert displayed == [3, 3, 3]
