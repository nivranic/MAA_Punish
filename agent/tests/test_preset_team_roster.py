"""Tests for PresetTeamRoster：预设页成员卡 → 实名战斗名单（与选人程序同在 RoleSelection.py）。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from maa.custom_action import CustomAction
from maa.define import Rect

from action.basics import RoleSelection as preset
from action.basics.RoleSelection import PresetCards, PresetTeamRoster
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource" / "base" / "pipeline"
BOX = (10, 10, 1, 1)
PLACEHOLDER = ({"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight"},
               {"R": "", "B": "", "Y": ""})


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(preset, "_preset_sleep", lambda seconds: None)


def ocr(*texts):
    boxes = [FakeBestResult(box=BOX, text=text) for text in texts]
    return FakeRecognitionResult(hit=bool(boxes), best_result=boxes[0] if boxes else None,
                                 filtered_results=boxes)


def cards(context, *, blue=(), red=(), yellow=(), starters=()):
    context.recognition_map.update({
        "预设成员_蓝位": ocr(*blue),
        "预设成员_红位": ocr(*red),
        "预设成员_黄位": ocr(*yellow),
    })
    for color, node in preset.PRESET_STARTER_NODES.items():
        context.recognition_map[node] = ocr("首发") if color in starters else ocr("设为首发")


def member_frame(*occupied):
    """白底帧；有成员的卡在名字位置放一块黑字。"""
    image = np.full((720, 1280, 3), 255, np.uint8)
    for color in occupied:
        x, y, _, _ = context_node(color)["recognition"]["param"]["roi"]
        image[y + 26:y + 48, x + 5:x + 65] = 0
    return image


_ROLES = None


def context_node(color):
    global _ROLES
    if _ROLES is None:
        import jsonc

        _ROLES = jsonc.loads((PIPELINE / "Role_Selection.jsonc").read_text(encoding="utf-8"))
    return _ROLES[preset.PRESET_NAME_NODES[color]]


def scene(*, blue=(), red=(), yellow=(), starters=(), occupied=("B", "R", "Y"), previous=None):
    context = FakeContext()
    cards(context, blue=blue, red=red, yellow=yellow, starters=starters)
    for color in preset.PRESET_NAME_NODES:
        context.node_data[preset.PRESET_NAME_NODES[color]] = context_node(color)
    context.tasker.controller.image = member_frame(*occupied)
    if previous is not None:
        context.node_data["战斗队伍色位"] = {"attach": previous}
    return context


def run(context):
    argv = CustomAction.RunArg(
        task_detail=None, node_name="写入预设队伍色位", custom_action_name="PresetTeamRoster",
        custom_action_param="", reco_detail=None, box=Rect(0, 0, 0, 0),
    )
    result = PresetTeamRoster().run(context, argv)
    assert result.success
    return context.node_data["战斗队伍色位"]["attach"]


ICE = dict(blue=("露西亚", "逆冕"), red=("万事", "明晰梦"), yellow=("布偶熊", "骇影"), starters=("R",))


def test_resolves_full_key_short_name_and_two_lines():
    assert preset.resolve_preset_member(["露西亚·逆冕"]) == "露西亚·逆冕"
    assert preset.resolve_preset_member(["逆冕"]) == "露西亚·逆冕"
    assert preset.resolve_preset_member(["露西亚", "逆冕"]) == "露西亚·逆冕"
    assert preset.resolve_preset_member(["Lucia"]) is None
    # 姓对应多个角色，单独出现不认。
    assert preset.resolve_preset_member(["丽芙"]) is None
    assert preset.resolve_preset_member(["", None, " "]) is None


def test_starter_button_text():
    # 卡底「– 首发 –」的横线会被读成 1 和 一。
    assert preset.is_preset_starter_button(["1", "首发", "一"])
    assert not preset.is_preset_starter_button(["设为首发"])
    assert not preset.is_preset_starter_button([])


def test_roster_binds_each_member_script():
    names = {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": "布偶熊·骇影"}
    roster, role_names = preset.preset_team_roster(PresetCards(dict(names), {"B", "R", "Y"}, {"R"}))
    # 7.0.0 合并后「万事·明晰梦」有专属脚本（LucidDreamer）；旧断言按通用占位，
    # 是 main 补上森息/破渊/明晰梦之前的快照。
    assert roster == {"B": "InverseCrown", "R": "LucidDreamer", "Y": "Spectre"}
    assert role_names == names


def test_empty_cards_leave_slots_empty():
    roster, role_names = preset.preset_team_roster(PresetCards({"R": "露西亚·逆冕"}, {"R"}, {"R"}))
    assert roster == {"B": "", "R": "InverseCrown", "Y": ""}
    assert role_names == {"B": "", "R": "露西亚·逆冕", "Y": ""}


def test_unread_member_keeps_generic_placeholder():
    names = {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": None}
    roster, role_names = preset.preset_team_roster(PresetCards(names, {"B", "R", "Y"}, {"R"}))
    assert roster == {"B": "InverseCrown", "R": "LucidDreamer", "Y": "GeneralFight"}
    assert role_names == {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": ""}


@pytest.mark.parametrize("occupied", [set(), {"B", "Y"}])
def test_no_member_or_empty_red_falls_back_to_placeholder(occupied):
    names = {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": "布偶熊·骇影"}
    assert preset.preset_team_roster(PresetCards(names, occupied, set())) == PLACEHOLDER


def test_off_red_starter_needs_attack_templates():
    names = {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": "布偶熊·骇影"}
    # 逆冕在蓝位首发：开场认得出，进战后由场上校验把当前色位改过去。
    starter = PresetCards(names, {"B", "R", "Y"}, {"B"})
    assert preset.preset_team_roster(starter)[0] == {
        "B": "InverseCrown", "R": "LucidDreamer", "Y": "Spectre",
    }
    # 蓝位首发换成没有专属脚本的通用角色：实名名单会把红位的脚本套在他身上，
    # 只能退回占位名单。7.0.0 合并后明晰梦已有专属脚本，不再适合当反例。
    generic = {"B": "亚里莎·回音", "R": "露西亚·逆冕", "Y": "布偶熊·骇影"}
    assert preset.preset_team_roster(PresetCards(generic, {"B", "R", "Y"}, {"B"})) == PLACEHOLDER
    # 反向对照：明晰梦现在能按专属脚本绑定（合并后新增能力）。
    swapped = {"B": "万事·明晰梦", "R": "露西亚·逆冕", "Y": "布偶熊·骇影"}
    assert preset.preset_team_roster(PresetCards(swapped, {"B", "R", "Y"}, {"B"}))[0] == {
        "B": "LucidDreamer", "R": "InverseCrown", "Y": "Spectre",
    }
    # 读不到首发按红位算。
    assert preset.preset_team_roster(PresetCards(names, {"B", "R", "Y"}, set()))[0]["B"] == "InverseCrown"


def test_read_uses_dark_text_to_tell_member_from_empty_card():
    context = scene(**ICE, occupied=("B", "R"))
    read = preset.read_preset_cards(context)
    assert read.occupied == {"B", "R"}
    assert read.names == {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": None}
    assert read.starters == {"R"}


def test_falls_back_to_text_when_roi_is_unavailable():
    context = scene(**ICE)
    del context.node_data["预设成员_蓝位"]
    # roi 读不到的卡按有没有文字判断；其余卡是白底，算空卡。
    assert preset.preset_name_roi(context, "预设成员_蓝位") is None
    context.tasker.controller.image = np.full((720, 1280, 3), 255, np.uint8)
    read = preset.read_preset_cards(context)
    assert read.occupied == {"B"}
    assert read.names == {"B": "露西亚·逆冕", "R": None, "Y": None}


def test_stable_read_needs_two_identical_reads(monkeypatch):
    sequence = iter([PresetCards({"R": "A"}, {"R"}, set()), PresetCards({"R": "A"}, {"R"}, set())])
    monkeypatch.setattr(preset, "read_preset_cards", lambda context: next(sequence))
    assert preset.read_stable_preset_cards(FakeContext()).names == {"R": "A"}


def test_changing_read_is_dropped_at_the_limit(monkeypatch):
    reads = [PresetCards({"R": str(index)}, {"R"}, set()) for index in range(preset.PRESET_MAX_READS)]
    monkeypatch.setattr(preset, "read_preset_cards", lambda context: reads.pop(0))
    assert preset.read_stable_preset_cards(FakeContext()) is None


def test_run_publishes_real_names_and_clears_declared_starter():
    previous = {"R": "InverseCrown", "B": "", "Y": "", "current": "R",
                "role_names": {"R": "露西亚·逆冕", "B": "", "Y": ""}}
    attach = run(scene(**ICE, previous=previous))
    assert attach == {"R": "LucidDreamer", "B": "InverseCrown", "Y": "Spectre", "current": "",
                      "role_names": {"R": "万事·明晰梦", "B": "露西亚·逆冕", "Y": "布偶熊·骇影"}}


def test_run_on_presetless_page_publishes_placeholder():
    attach = run(scene(previous={"R": "InverseCrown", "B": "", "Y": "", "current": "R", "role_names": {}}))
    assert attach == {"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight", "current": "",
                      "role_names": {"R": "", "B": "", "Y": ""}}


def test_run_survives_invalid_frame(monkeypatch):
    def broken(context):
        raise preset.CombatCaptureError("截图无效")

    monkeypatch.setattr(preset, "read_stable_preset_cards", broken)
    assert run(scene(**ICE)) == {"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight",
                                 "role_names": {"R": "", "B": "", "Y": ""}}


def test_run_survives_callback_exception(monkeypatch):
    def broken(context):
        raise RuntimeError("native recognition failed")

    monkeypatch.setattr(preset, "read_stable_preset_cards", broken)
    assert run(scene(**ICE)) == {"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight",
                                 "role_names": {"R": "", "B": "", "Y": ""}}


def test_run_publishes_placeholder_when_stopping(monkeypatch):
    monkeypatch.setattr(preset, "read_stable_preset_cards", lambda context: None)
    assert run(scene(**ICE)) == {"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight",
                                 "role_names": {"R": "", "B": "", "Y": ""}}


def test_describe_names_members_and_starter():
    roster = {"B": "InverseCrown", "R": "GeneralFight", "Y": ""}
    names = {"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": ""}
    line = preset.describe_preset_team_roster(roster, names, {"R"}, "截图无效（CombatCaptureError），保持通用占位")
    assert line == (
        "预设队伍: 蓝=露西亚·逆冕 红=万事·明晰梦 黄=空 首发=红位"
        "（截图无效（CombatCaptureError），保持通用占位）"
    )
    assert preset.describe_preset_team_roster(roster, names, set()).endswith("首发=未读到位")
