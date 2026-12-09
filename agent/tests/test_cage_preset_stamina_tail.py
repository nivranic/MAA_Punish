"""囚笼预设队模式：预设队耐力用完时收尾，不去换人。"""

from __future__ import annotations

import time
from pathlib import Path

import json

import jsonc
import pytest
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_daily_activity_native import MemoryController, native_resource
from test_support.native_lifecycle import stop_and_wait_idle

ROOT = Path(__file__).resolve().parents[2]
CAGE = jsonc.loads((ROOT / "resource" / "base" / "pipeline" / "Phantom_Pain_Cage.jsonc").read_text(encoding="utf-8"))
OPTIONS = json.loads((ROOT / "tasks" / "幻痛囚笼.json").read_text(encoding="utf-8"))["option"]
PRESET = {f"选择{zone}区编队_囚笼" for zone in "ABC"}
EXIT = "作战启动_终止"
FAST = {"pre_delay": 0, "post_delay": 0, "pre_wait_freezes": 0, "post_wait_freezes": 0}


def test_preset_zone_options_hand_stamina_exhaustion_to_the_daily_tail():
    # 2026-12-09 13:58 真机：预设队三人耐力 0/3，重试轮再按「作战开始」后「耐力值不足」命中，上游的下一步
    # 是清队换人，按属性挑了四轮别的角色，二十次认不到页面才优雅退出。预设队模式不许换队，直接收尾。
    for name in sorted(PRESET):
        override = OPTIONS[name]["pipeline_override"]
        assert override["耐力值不足"] == {"next": ["日常完成_幻痛囚笼_3"]}
        # 预设覆盖与它同在一条覆盖里，选了编队名就一起生效。
        zone = name[len("选择"):len("选择") + 1]
        assert f"检查{zone}区" in override


def test_other_team_modes_keep_the_upstream_route():
    cases = {case["name"]: case for case in OPTIONS["自行选择编队_囚笼_终级区"]["cases"]}
    assert set(cases) == {"自动选择", "选择编队", "选择人物"}
    assert cases["选择编队"]["option"] == sorted(PRESET, key=lambda name: name[len("选择")])
    for name in ("自动选择", "选择人物"):
        assert "耐力值不足" not in cases[name]["pipeline_override"]
        for sub in cases[name].get("option", []):
            assert "耐力值不足" not in OPTIONS[sub].get("pipeline_override", {})


def test_tail_node_marks_the_cage_day_claims_and_leaves():
    tail = CAGE["日常完成_幻痛囚笼_3"]
    assert tail["action"] == {"type": "Custom", "param": {"custom_action": "DailyProgressMark"}}
    assert tail["attach"] == {"daily_progress_key": "幻痛囚笼"}
    assert tail["next"][0] == "一键领取_囚笼"
    assert tail["next"][-1] == "返回主菜单"
    # 上游在这个节点后面是清队换人，预设队模式的覆盖改的就是这一条。
    assert CAGE["耐力值不足"]["next"] == ["清除队伍"]


def merge(base, extra):
    out = dict(base)
    for key, value in extra.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _run(tmp_path, marks, *, preset):
    state = {"on_page": True}

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            # 收尾节点一跑，画面就离开作战准备页，耐力 0/3 的字样跟着消失。
            shown = argv.node_name == "耐力值不足" and state["on_page"]
            return (374, 268, 529, 177) if shown else None

    class Mark(CustomAction):
        def run(self, context, argv):
            marks.append(argv.node_name)
            state["on_page"] = False
            return True

    class Controller(MemoryController):
        def deny(self, *args):
            raise AssertionError("合成页面上的回放不该发输入")

        click = swipe = touch_down = touch_move = touch_up = deny

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("CageStaminaPage", Page())
    assert resource.register_custom_action("CageStaminaMark", Mark())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    seen = {"type": "Custom", "param": {"custom_recognition": "CageStaminaPage"}}
    recorded = {"type": "Custom", "param": {"custom_action": "CageStaminaMark"}}
    override = {
        # 作战准备页上「作战开始」还在，耐力 0/3 的字样也还在；其余候选都不命中。
        # 收尾链走完会弹回本表；那一步按真机的默认兜底收尾，回放里直接交给出口。
        "囚笼作战程序": {"recognition": "DirectHit", "action": "DoNothing", "on_error": [EXIT],
                     "timeout": 300, **FAST},
        "耐力值不足": {"recognition": seen, "timeout": 300, **FAST},
        "日常完成_幻痛囚笼_3": {"action": recorded, "next": [EXIT], "timeout": 300, **FAST},
        "清除队伍": {"recognition": "DirectHit", "action": recorded, "next": [EXIT], "timeout": 300, **FAST},
        EXIT: {"action": "DoNothing", "next": [], "on_error": [], "timeout": 300, **FAST},
    }
    for name in ("战斗中", "载入中", "通用处理-未下载弹窗-角色皮肤没下载-检测层", "战斗结束", "挑战次数不足_弹窗"):
        override[name] = {"recognition": seen}
    if preset:
        # 与 App 相同：任务选项自带的覆盖和这一份一起交给引擎。
        override = merge(OPTIONS["选择A区编队_囚笼"]["pipeline_override"], override)
    try:
        job = tasker.post_task("囚笼作战程序", override)
        deadline = time.monotonic() + 30
        while not job.done:
            if time.monotonic() > deadline:
                raise AssertionError("收尾链走完以后任务没有结束")
            time.sleep(0.05)
        assert job.succeeded
        return [name for name in (tasker.get_node_detail(i).name for i in job.get().node_id_list) if name]
    finally:
        stop_and_wait_idle(tasker)


def test_real_engine_preset_team_out_of_stamina_marks_the_day_without_touching_the_team(tmp_path):
    marks = []
    names = _run(tmp_path, marks, preset=True)
    assert names[:4] == ["囚笼作战程序", "耐力值不足", "日常完成_幻痛囚笼_3", EXIT]
    assert "清除队伍" not in names
    assert marks == ["日常完成_幻痛囚笼_3"]


def test_real_engine_other_modes_still_hand_stamina_exhaustion_to_the_team_reset(tmp_path):
    marks = []
    names = _run(tmp_path, marks, preset=False)
    assert names[:4] == ["囚笼作战程序", "耐力值不足", "清除队伍", EXIT]
    assert "日常完成_幻痛囚笼_3" not in names
    assert marks == ["清除队伍"]
