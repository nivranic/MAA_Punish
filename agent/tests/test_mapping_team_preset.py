"""历战映射开打前切队伍预设：管线结构、任务选项、文案与真实引擎链路。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from maa.custom_action import CustomAction
from maa.tasker import Tasker

from action.basics.RoleSelection import PresetTeamRoster
from action.combat.core.team import publish_team_roster
from test_daily_activity_native import MemoryController, native_resource
from test_support.native_lifecycle import stop_and_wait_idle

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource" / "base" / "pipeline"
LANGUAGES = ("zh_cn", "zh_tw", "en_us", "ja_jp")
SWITCH = "历战映射_切换预设队"
KEEP = "历战映射_成员淘汰_沿用小队"
FAST = {"pre_delay": 0, "post_delay": 0, "post_wait_freezes": {"time": 0}}
HIT = {"recognition": "DirectHit"}


def mapping():
    import jsonc

    return jsonc.loads((PIPELINE / "HighRankMapping.jsonc").read_text(encoding="utf-8"))


def task():
    return json.loads((ROOT / "tasks" / "历战映射.json").read_text(encoding="utf-8"))


def test_switch_runs_once_between_weekly_cap_check_and_first_challenge():
    branches = mapping()["日常断点_历战映射"]["next"]
    # 周分数已满先收尾，不进整备页；切换排在「开始挑战」前面，每次任务只命中一次。
    assert branches.index("识别历战分数") < branches.index(f"[JumpBack]{SWITCH}")
    assert branches.index(f"[JumpBack]{SWITCH}") < branches.index("[JumpBack]开始挑战")


def test_eliminated_member_keeps_the_round_squad_and_goes_straight_to_the_challenge():
    branches = mapping()["日常断点_历战映射"]["next"]
    # 12-08 22:41 真机：一轮进行到 6/15、两名成员「淘汰」时再起任务，点小队区进不了整备页，任务优雅退出。
    # 认到「淘汰」的分支排在切预设前面，直接把入口页交给「开始挑战」。
    assert branches.index(f"[JumpBack]{KEEP}") < branches.index(f"[JumpBack]{SWITCH}")
    assert branches.count(f"[JumpBack]{KEEP}") == 1
    node = mapping()[KEEP]
    assert node["max_hit"] == 1
    assert node["action"] == {"type": "DoNothing"}
    assert node["next"] == ["开始挑战"]
    assert node["recognition"]["type"] == "And"
    entry, eliminated = node["recognition"]["param"]["all_of"]
    # 与切预设节点同框同字：只有站在入口页上，头像上的「淘汰」才作数。
    assert entry["recognition"]["param"] == mapping()[SWITCH]["recognition"]["param"]
    assert eliminated == "历战映射_淘汰文字"


@pytest.mark.parametrize(
    "observed_box",
    [
        # 12-08 22:59 真帧：一轮进行中的入口页，第二、三张头像上的「淘汰」字样。
        (854, 460, 48, 26),
        (1005, 459, 51, 28),
    ],
)
def test_eliminated_label_roi_contains_observed_labels(observed_box):
    x, y, width, height = mapping()["历战映射_淘汰文字"]["recognition"]["param"]["roi"]
    bx, by, bw, bh = observed_box
    assert x <= bx and y <= by
    assert x + width >= bx + bw and y + height >= by + bh
    # 只盖头像的下半圈，不碰上面的关卡词缀和下面的「开始挑战」。
    assert y >= 430 and y + height <= 500


def test_switch_enters_preparation_page_and_hands_over_to_the_shared_preset_chain():
    node = mapping()[SWITCH]
    assert node["max_hit"] == 1
    # 「开始挑战」是入口页上读得最稳的字；「战斗小队」小字压在场景上，读数不稳。
    assert node["recognition"]["param"]["roi"] == [976, 564, 256, 143]
    assert node["recognition"]["param"]["expected"] == "开始挑战"
    # 入口页「战斗小队」三张头像中间那张。
    assert node["action"] == {"type": "Click", "param": {"target": [900, 490]}}
    # 不带 JumpBack：点完「使用」后由映射自己的收尾节点弹回调度表。
    assert node["next"] == ["切换预设"]


def test_back_node_only_fires_on_the_preparation_page_and_has_no_next():
    back = mapping()["历战映射_小队返回"]
    # 左上「返回」在预设页也有，所以要同时认到右上的「队伍预设」按钮。
    assert back["recognition"]["param"]["all_of"] == ["历战映射_小队返回文字", "切换预设"]
    assert back["recognition"]["param"]["box_index"] == 0
    # 落点左移到箭头与「返回」文字之间。
    assert back["action"] == {"type": "Click", "param": {"target_offset": [-34, 0, 0, 0]}}
    assert "next" not in back
    again = mapping()["历战映射_重按使用"]
    assert again["max_hit"] == 2
    assert again["recognition"]["param"]["roi"] == [976, 614, 297, 106]
    assert again["recognition"]["param"]["expected"] == "使用"
    assert "next" not in again


@pytest.mark.parametrize(
    ("node_name", "observed_box"),
    [
        # 12-08 真帧：整备页左上「返回」文字框、右上「队伍预设」两行。
        ("历战映射_小队返回文字", (130, 22, 50, 30)),
    ],
)
def test_mapping_back_label_roi_contains_observed_complete_label(node_name, observed_box):
    x, y, width, height = mapping()[node_name]["recognition"]["param"]["roi"]
    bx, by, bw, bh = observed_box
    assert x <= bx and y <= by
    assert x + width >= bx + bw and y + height >= by + bh


def test_shared_preset_button_is_seen_on_preparation_page_but_not_on_preset_page():
    # 「切换预设」被「历战映射_小队返回」当作整备页的证据：预设页左上的标题不在它的 roi 里。
    import jsonc

    roles = jsonc.loads((PIPELINE / "Role_Selection.jsonc").read_text(encoding="utf-8"))
    x, _, width, _ = roles["切换预设"]["recognition"]["param"]["roi"]
    assert x >= 1100 and x + width <= 1280


def test_task_offers_team_choice_and_routes_use_back_to_the_entry_page():
    data = task()
    entry = data["task"][0]
    assert entry["option"] == ["刷取次数_历战映射", "作战队伍_历战映射"]
    assert entry["pipeline_override"]["使用预设"]["next"] == [
        "历战映射_小队返回", "[JumpBack]历战映射_重按使用",
    ]
    team = data["option"]["作战队伍_历战映射"]
    assert team["type"] == "select"
    assert team["default_case"] == "选择编队"
    keep, preset = team["cases"]
    # 沿用当前队伍＝这一步永不执行（显式 max_hit 0）。
    assert keep["name"] == "沿用当前队伍"
    assert keep["pipeline_override"] == {SWITCH: {"max_hit": 0}}
    assert preset["name"] == "选择编队"
    assert preset["option"] == ["选择编队_历战映射"]
    named = data["option"]["选择编队_历战映射"]
    assert named["inputs"][0]["name"] == "编队名"
    assert named["inputs"][0]["default"] == "冰power"
    assert named["pipeline_override"]["选择预设"]["recognition"]["param"]["expected"] == "{编队名}"


def test_mapping_texts_exist_in_every_language():
    text = (ROOT / "tasks" / "历战映射.json").read_text(encoding="utf-8")
    keys = set(re.findall(r"\$([\w.]+)", text))
    assert "case.作战队伍_历战映射.沿用当前队伍" in keys
    for language in LANGUAGES:
        strings = json.loads((ROOT / "i18n" / f"{language}.json").read_text(encoding="utf-8"))
        missing = sorted(key for key in keys if key not in strings)
        assert not missing, (language, missing)


def merge(base, extra):
    out = dict(base)
    for key, value in extra.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _engine(tmp_path, clicks, published, *, with_task_placeholder=True, **extra):
    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Record(CustomAction):
        def run(self, context, argv):
            published.append((context.get_node_data("战斗队伍色位") or {}).get("attach"))
            return CustomAction.RunResult(success=True)

    class Publish(CustomAction):
        def run(self, context, argv):
            publish_team_roster(context, {"B": "InverseCrown", "R": "GeneralFight", "Y": "Spectre"},
                                role_names={"B": "露西亚·逆冕", "R": "万事·明晰梦", "Y": "布偶熊·骇影"})
            return CustomAction.RunResult(success=True)

    resource = native_resource(tmp_path)
    assert resource.register_custom_action("PresetTeamRoster", PresetTeamRoster())
    assert resource.register_custom_action("MappingTestRecord", Record())
    assert resource.register_custom_action("MappingTestPublish", Publish())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    use_next = task()["task"][0]["pipeline_override"]["使用预设"]["next"]

    def tap(x, y):
        # DirectHit has no box; a bare Click would fail to find its target rect.
        return {"action": {"type": "Click", "param": {"target": [x, y]}}}

    override = {
        "日常断点_历战映射": {**HIT, "timeout": 300, **FAST},
        SWITCH: {**HIT, **FAST},
        "切换预设": {**HIT, **FAST, **tap(1140, 40)},
        "选择预设": {**HIT, **FAST, **tap(150, 200)},
        "写入预设队伍色位": dict(FAST),
        "使用预设": {**HIT, **FAST, **tap(1000, 650), "next": use_next},
        # 节点自带的 target_offset [-34, 0, 0, 0] 仍会叠加，落点记作 (118, 37)。
        "历战映射_小队返回": {**HIT, **FAST, **tap(152, 37)},
        "历战映射_重按使用": {**HIT, **FAST, **tap(1000, 650)},
        # 「开始挑战」只记录名单、不往下走；弹回调度表后无可命中项，按它的 on_error 收尾。
        "开始挑战": {**HIT, **FAST, "max_hit": 1, "timeout": 300, "next": [],
                     "action": {"type": "Custom", "param": {"custom_action": "MappingTestRecord"}}},
        "作战启动_终止": {"action": "DoNothing", "next": [], "on_error": [], "timeout": 300, **FAST},
    }
    override.update(extra)
    if with_task_placeholder:
        # 任务自带的静态覆盖（三个色位一律通用脚本等）和这里的回放覆写一起交给引擎，同生产。
        override = merge(task()["task"][0]["pipeline_override"], override)
    try:
        job = tasker.post_task("日常断点_历战映射", override).wait()
        names = [tasker.get_node_detail(i).name for i in job.get().node_id_list]
        return [name for name in names if name]
    finally:
        stop_and_wait_idle(tasker)


def test_real_engine_switches_once_then_returns_to_the_dispatcher(tmp_path):
    clicks, published = [], []
    names = _engine(tmp_path, clicks, published)
    assert names == ["日常断点_历战映射", SWITCH, "切换预设", "选择预设", "写入预设队伍色位",
                     "使用预设", "历战映射_小队返回", "开始挑战", "作战启动_终止"]
    # 小队区、队伍预设、预设行、使用、返回；「开始挑战」这里只记录不点。
    assert clicks == [(900, 490), (1140, 40), (150, 200), (1000, 650), (118, 37)]
    # 空白帧上没有成员卡：发布的是通用占位，不声明首发（名单里原本就没有 current 键）。
    assert published == [{"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight",
                          "role_names": {"R": "", "B": "", "Y": ""}}]


def test_real_engine_skips_the_whole_step_when_max_hit_is_zero(tmp_path):
    clicks, published = [], []
    names = _engine(tmp_path, clicks, published, **{SWITCH: {**HIT, **FAST, "max_hit": 0}})
    assert names == ["日常断点_历战映射", "开始挑战", "作战启动_终止"]
    assert clicks == []
    # 没切预设就没人发布名单：「开始挑战」看到的是任务自带的静态占位，没有实名。
    assert published == [{"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight"}]


def test_real_engine_keeps_the_round_squad_when_a_member_is_eliminated(tmp_path):
    clicks, published = [], []
    names = _engine(tmp_path, clicks, published, **{
        KEEP: {**HIT, **FAST},
        # 生产里「开始挑战」后面是整条战斗链，走到任务结束才回到调度表；回放里让它直接收尾。
        "开始挑战": {**HIT, **FAST, "max_hit": 1, "timeout": 300, "next": ["作战启动_终止"],
                     "action": {"type": "Custom", "param": {"custom_action": "MappingTestRecord"}}},
    })
    assert names[:4] == ["日常断点_历战映射", KEEP, "开始挑战", "作战启动_终止"]
    # 切预设没有插在前面：它要等「开始挑战」收尾、控制权回到调度表之后才轮得到
    # （生产里那一刻已是另一轮，比如上一轮结算后从入口页重新开打）。
    assert SWITCH in names and names.index(SWITCH) > names.index("开始挑战")
    # 没点小队区就开打了（小队区只由切预设节点点，它排在后面）：「开始挑战」看到的是任务自带的静态占位。
    assert published == [{"R": "GeneralFight", "B": "GeneralFight", "Y": "GeneralFight"}]


def test_published_roster_replaces_the_task_placeholder(tmp_path):
    clicks, published = [], []
    # 空白帧上没有成员卡，读出来只会是占位；在动作所在的位置按 冰power 的读数发布一次。
    names = _engine(tmp_path, clicks, published, **{
        "写入预设队伍色位": {"action": {"type": "Custom", "param": {"custom_action": "MappingTestPublish"}}, **FAST},
    })
    assert "开始挑战" in names
    # 任务把 R/B/Y 钉成 GeneralFight；开打时看到的是运行时发布的名单（12-08 真引擎回放）。
    assert published == [{"R": "GeneralFight", "B": "InverseCrown", "Y": "Spectre",
                          "role_names": {"R": "万事·明晰梦", "B": "露西亚·逆冕", "Y": "布偶熊·骇影"}}]
