"""纷争战区已挑战关卡的重打：管线结构、任务开关、文案与真实引擎链路。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path

import pytest

import test_weekly_retry_cap_native as cap

ROOT = Path(__file__).resolve().parents[2]
LANGUAGES = ("zh_cn", "zh_tw", "en_us", "ja_jp")
OPTION = "重打已挑战关卡_战区"
GATES = ("战区重打_第1次", "战区重打_第2次")
# 重打表的出口：点击被破纪录弹窗吞掉时点掉弹窗、交回主表。
EXIT = "战区重打_破纪录"
# 点开卡片后的路与首通相同；少了首通节点末尾的自己（每个重打节点只执行一次）。
CHAIN = ["[JumpBack]关闭战区玩家详情", "战斗准备", "[JumpBack]意外点击_玩家详情", "[JumpBack]战斗结束"]
# 12-09 01:15 真机一幕里重打框读到、其实不是卡片的两个框：弹窗正中的分数、右侧按钮旁的幻读。
NOT_A_CARD = ((600, 367, 93, 55), (1033, 521, 107, 50))


def task():
    return json.loads((ROOT / "tasks" / "纷争战区.json").read_text(encoding="utf-8"))


def test_refight_gates_follow_first_clears_and_precede_the_reward_branch():
    branches = cap.WAR["纷争战区内部"]["next"]
    assert branches[3:6] == [f"[JumpBack]战区实战_第{index}次" for index in (1, 2, 3)]
    assert branches[7:9] == [f"[JumpBack]{gate}" for gate in GATES]
    # 没有「未挑战」才轮得到重打；重打完照旧去领奖、写完成键。
    assert branches.index("战区实战_失败停止") < branches.index(f"[JumpBack]{GATES[0]}")
    assert branches.index(f"[JumpBack]{GATES[1]}") < branches.index("首通已完成")


@pytest.mark.parametrize(
    ("gate", "index", "observed_box"),
    [
        # 12-08 23:24 真帧上的真引擎读数：上面那张卡片的分数、下面那张的分数。
        ("战区重打_第1次", 0, (734, 353, 70, 26)),
        ("战区重打_第2次", 1, (899, 615, 81, 31)),
    ],
)
def test_refight_gate_reads_the_n_th_score_card(gate, index, observed_box):
    node = cap.WAR[gate]
    # 默认不执行，任务开关打开时各放行一次。
    assert node["max_hit"] == 0
    assert node["recognition"]["type"] == "OCR"
    param = node["recognition"]["param"]
    assert param["expected"] == r"^\d{4,7}$"
    assert param["order_by"] == "Vertical"
    assert param["index"] == index
    x, y, width, height = param["roi"]
    bx, by, bw, bh = observed_box
    assert x <= bx and y <= by
    assert x + width >= bx + bw and y + height >= by + bh
    # 只盖地图上的卡片：不碰顶栏的资源数字、左侧排行表里的分数，也不碰破纪录弹窗和右侧的按钮。
    assert y >= 120
    for nx, ny, nw, nh in NOT_A_CARD:
        overlaps = x < nx + nw and nx < x + width and y < ny + nh and ny < y + height
        assert not overlaps, (gate, (nx, ny, nw, nh))
    assert node["action"] == {"type": "Click"}
    assert node["next"] == [EXIT, *CHAIN]
    # 首通那条路原样未动。
    first = cap.WAR["首通未完成"]["next"]
    assert all(item in first for item in CHAIN)
    assert EXIT not in first


def test_record_popup_exit_matches_what_the_main_list_handles_and_hands_back():
    node = cap.WAR[EXIT]
    # 与主表里的「破纪录」同一个识别、同一个点击位置。
    for key in ("recognition", "action"):
        assert node[key] == cap.WAR["破纪录"][key]
    assert node["next"] == ["纷争战区内部"]
    assert cap.WAR["纷争战区内部"]["next"][2] == "[JumpBack]破纪录"


@pytest.mark.parametrize(
    "text",
    ["未挑战", "机械工厂", "镭射合金", "任务", "商店", "NEW", "80-120", "205/240", "123", "12345678"],
)
def test_score_pattern_ignores_unchallenged_labels_and_other_texts(text):
    for gate in GATES:
        assert not re.search(cap.WAR[gate]["recognition"]["param"]["expected"], text), (gate, text)


def test_task_offers_the_refight_as_an_off_by_default_switch():
    data = task()
    entry = data["task"][0]
    assert entry["option"] == ["自行选择编队_战区", "逆冕站场_战区", OPTION]
    option = data["option"][OPTION]
    assert option["type"] == "switch"
    assert option["default_case"] == "No"
    yes, no = option["cases"]
    assert yes["name"] == "Yes"
    assert yes["pipeline_override"] == {gate: {"max_hit": 1} for gate in GATES}
    assert no["name"] == "No"
    assert no["pipeline_override"] == {}


def test_refight_texts_exist_in_every_language():
    text = (ROOT / "tasks" / "纷争战区.json").read_text(encoding="utf-8")
    keys = {key for key in re.findall(r"\$([\w.]+)", text) if OPTION in key}
    assert keys == {f"option.{OPTION}.label", f"option.{OPTION}.description"}
    for language in LANGUAGES:
        strings = json.loads((ROOT / "i18n" / f"{language}.json").read_text(encoding="utf-8"))
        missing = sorted(key for key in keys if not strings.get(key))
        assert not missing, (language, missing)


def _run(tmp_path, *, unchallenged, scored, enabled, popup_after=(), swallowed=False, drop_exit=False):
    """Memory page with `unchallenged` cards showing 未挑战 and `scored` cards showing a score.

    A first-cleared card turns into a scored one. Returns the nodes that opened a fight, in order.
    `popup_after` names the fights after which the record popup covers the page. With `swallowed`, the next
    re-fight node is read off that popup while its NEW label is hidden (the hallucinated digits of 12-09), so the
    click is swallowed; `drop_exit` removes the popup exit from that node's list to show what it prevents.
    Returns the nodes that opened a fight, in order, and whether the task ended through the graceful exit.
    """
    state, fights = {"unchallenged": unchallenged, "phase": "page", "exit": False}, []
    total = unchallenged + scored

    def scored_now():
        return total - state["unchallenged"]

    def matched(name):
        if name == "任务失败优雅退出":
            # 设备上是 DirectHit。
            return True
        if state["phase"] == "popup":
            # 弹窗页上只有「破纪录」的识别命中。
            return name in ("破纪录", EXIT)
        if state["phase"] == "popup_hidden":
            # NEW 隐藏的相位里「破纪录」不命中，第二张卡片被幻读出来（第一张的命中已经用掉）。
            return name == GATES[1]
        if state["phase"] == "detail":
            # 点开卡片后的详情页。
            return name == "战斗准备"
        return {
            "纷争战区内部": True,
            "首通未完成": state["unchallenged"] > 0,
            "首通已完成": state["unchallenged"] == 0,
            GATES[0]: state["unchallenged"] == 0 and scored_now() >= 1,
            GATES[1]: state["unchallenged"] == 0 and scored_now() >= 2,
        }.get(name, False)

    def act(name):
        # 流程不收敛时让动作失败、任务当场结束，别让引擎空转。
        state["acts"] = state.get("acts", 0) + 1
        assert state["acts"] < 60, f"the flow does not converge: {name} x{state['acts']}"
        if name in ("破纪录", EXIT):
            state["phase"] = "page"
        elif name == "任务失败优雅退出":
            state["exit"] = True
        elif name == "首通未完成":
            state["unchallenged"] -= 1
            fights.append(name)
        elif name == "战斗准备":
            # 战斗本身不回放：打完回战区页，打出新纪录时页面上盖着弹窗。
            state["phase"] = "page"
            if GATES[1] in popup_after:
                state["phase"] = "popup_hidden" if swallowed else "popup"
        elif name in GATES:
            if state["phase"] == "popup_hidden":
                state["phase"] = "popup"
                return
            fights.append(name)
            if name == GATES[1]:
                state["phase"] = "detail"
            elif name in popup_after:
                state["phase"] = "popup_hidden" if swallowed else "popup"

    nodes = deepcopy(cap.WAR)
    if enabled:
        # 任务开关 Yes 下发的覆盖，同 App 合并选项的方式。
        for gate in GATES:
            nodes[gate]["max_hit"] = 1
    for name in (*GATES, EXIT):
        # 设备上由 resource/base/default_pipeline.json 给每个节点兜底：候选表超时就优雅退出。
        nodes[name]["on_error"] = ["任务失败优雅退出"]
    try:
        cap.run_native(
            tmp_path, "纷争战区内部", nodes, matched, act,
            leaves=[EXIT, "纷争战区内部", "首通未完成", "首通已完成", "关闭战区玩家详情", "意外点击_玩家详情", "破纪录", "战斗结束",
                    "战斗准备", "任务失败优雅退出", *GATES],
            actions=[EXIT, "破纪录", "首通未完成", "首通已完成", "战区实战_失败停止", "战斗准备", "任务失败优雅退出", *GATES],
            next_lists={
                "首通未完成": [], "首通已完成": [], "任务失败优雅退出": [], GATES[0]: [], "战斗准备": [],
                # 第二张点开后的候选表用真的：出口就在这张表的首位。
                GATES[1]: [item for item in cap.WAR[GATES[1]]["next"] if not (drop_exit and item == EXIT)],
            },
        )
    except AssertionError:
        # 对照组：优雅退出之后引擎报 error handling loop，任务以失败收场（设备上由「停止任务」收尾）。
        assert state["exit"], "the task failed before the graceful exit"
    return fights, state["exit"]


@pytest.mark.parametrize(
    ("unchallenged", "scored", "enabled", "expected"),
    [
        # (开局未挑战张数, 开局已有分数张数, 开关, 依次开打的节点)
        (0, 2, False, []),
        (0, 2, True, ["战区重打_第1次", "战区重打_第2次"]),
        (0, 1, True, ["战区重打_第1次"]),
        (0, 0, True, []),
        # 还有「未挑战」时先首通；两张都打过之后（含刚首通的）才各重打一次。
        (2, 0, True, ["首通未完成", "首通未完成", "战区重打_第1次", "战区重打_第2次"]),
        (1, 1, True, ["首通未完成", "战区重打_第1次", "战区重打_第2次"]),
        (2, 0, False, ["首通未完成", "首通未完成"]),
    ],
)
def test_real_engine_refights_each_scored_card_once_only_when_enabled(tmp_path, unchallenged, scored, enabled, expected):
    fights, exited = _run(tmp_path, unchallenged=unchallenged, scored=scored, enabled=enabled)
    assert fights == expected and not exited


def test_real_engine_record_popup_after_a_refight_is_dismissed_and_the_other_card_follows(tmp_path):
    # 第一场打出新纪录：主表的「破纪录」点掉弹窗，第二张照常重打。
    fights, exited = _run(tmp_path, unchallenged=0, scored=2, enabled=True, popup_after=GATES[:1])
    assert fights == list(GATES) and not exited


def test_real_engine_swallowed_click_on_the_popup_ends_in_the_reward_branch(tmp_path):
    # 12-09 01:15 的那一幕：第二张的点击被弹窗吞掉。出口点掉弹窗、交回主表，那一次命中已经用掉，
    # 所以只打了第一场；流程走到领奖，不再是超时后的优雅退出。
    fights, exited = _run(tmp_path, unchallenged=0, scored=2, enabled=True, popup_after=GATES[:1], swallowed=True)
    assert fights == [GATES[0]] and not exited


def test_real_engine_without_the_exit_the_swallowed_click_ends_in_the_graceful_exit(tmp_path):
    # 对照：候选表里没有出口时，重打表等到超时，走的是 12-09 真机上那条优雅退出。
    fights, exited = _run(tmp_path, unchallenged=0, scored=2, enabled=True, popup_after=GATES[:1], swallowed=True, drop_exit=True)
    assert fights == [GATES[0]] and exited
