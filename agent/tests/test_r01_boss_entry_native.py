"""R01 剧幕高潮卡片必须进入 BOSS 战，而不是点左上角「返回」在节点页和场次面板之间打转。"""

import jsonc
from pathlib import Path

import pytest
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_r01_zero_refresh_native import ROOT, Controller, load_resource
from test_support.native_lifecycle import stop_and_wait_idle


IN_RUN = "宣叙妄响内部"
BOSS = "boss_宣叙妄响"
CONFIRM = "战斗冲突处理_宣叙妄响"
FORMATION = "确认进入战斗冲突"
START = "作战开始"
PROBE = "R01BossLaunched"

# 2026-12-30 截图 385/386：节点选择页上「剧幕高潮」卡片范围（x 502-780, y 140-620），
# 「确认选择」按钮（x 598-750, y 512-546），左上角「返回」（约 110,30）。
CARD = (502, 140, 278, 480)
BACK_BUTTON = (110, 30)


def nodes():
    path = ROOT / "resource/base/pipeline/Roguelike_1/Roguelike_1.jsonc"
    return jsonc.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("language", ["base", "en_US", "zh_TW", "ja_JP"])
def test_boss_card_enters_the_battle_instead_of_backing_out(tmp_path, language):
    state = {"page": "map"}
    clicks = []

    class Capture(Controller):
        def click(self, x, y):
            page = state["page"]
            clicks.append((page, x, y))
            if page == "map":
                if abs(x - BACK_BUTTON[0]) <= 40 and abs(y - BACK_BUTTON[1]) <= 20:
                    state["page"] = "backed_out"
                else:
                    assert CARD[0] <= x <= CARD[0] + CARD[2]
                    assert CARD[1] <= y <= CARD[1] + CARD[3]
                    state["page"] = "selected"
            elif page == "selected":
                assert 598 <= x <= 750 and 512 <= y <= 546, "must tap 确认选择"
                state["page"] = "formation"
            elif page == "formation":
                assert 980 <= x <= 1215 and 640 <= y <= 695, "must tap 作战开始"
                state["page"] = "launched"
            else:
                raise AssertionError((page, x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            name, page = argv.node_name, state["page"]
            if page in {"map", "selected"}:
                if name == "宣叙妄响内部_文字":
                    return (930, 630, 300, 80)
                if name == BOSS:
                    return (540, 300, 115, 28)
                if page == "selected" and name == "底部确定_文字":
                    return (600, 515, 150, 32)
            if page == "formation":
                if name == FORMATION:
                    return (1108, 505, 110, 53)
                if name == START:
                    return (985, 645, 230, 45)
            return None

    graph = nodes()
    candidates = set()
    for source in (IN_RUN, BOSS, CONFIRM, FORMATION):
        candidates.update(item.removeprefix("[JumpBack]") for item in graph[source].get("next", []))
    candidates.update(["底部确定_文字", START, "宣叙妄响内部_文字"])
    speed = {"pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0,
             "timeout": 1000, "rate_limit": 1, "on_error": []}
    overrides = {
        name: {
            "recognition": {"type": "Custom", "param": {"custom_recognition": "R01BossPage"}},
            **speed,
        }
        for name in candidates if name not in {IN_RUN, CONFIRM}
    }
    overrides[CONFIRM] = dict(speed)
    # 入战链只验到「作战开始」被点下为止，不替换真实战斗实现。
    overrides[START].update(action={"type": "Click"}, next=[PROBE])
    overrides[PROBE] = {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "StopTask"}, "next": [], "on_error": [],
    }
    resource = load_resource(tmp_path, language)
    assert resource.register_custom_recognition("R01BossPage", Page())
    controller, tasker = Capture(), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task(IN_RUN, overrides).wait()
        assert job.succeeded, (state, clicks)
        assert state["page"] == "launched"
        assert [page for page, _, _ in clicks] == ["map", "selected", "formation"]
    finally:
        stop_and_wait_idle(tasker)


def test_boss_node_targets_the_card_and_confirms_through_the_shared_chain():
    graph = nodes()
    boss = graph[BOSS]
    assert "target" not in boss["action"].get("param", {}), "must not click the fixed 返回 point"
    assert boss["next"][0] == CONFIRM, "selected boss card is confirmed by 战斗冲突处理"
    assert CONFIRM in boss["next"]
    assert START in graph[FORMATION]["next"] or f"[JumpBack]{START}" in graph[FORMATION]["next"]
    inner = graph[IN_RUN]["next"]
    names = [item.removeprefix("[JumpBack]") for item in inner]
    assert names.count(CONFIRM) == 1
    assert f"[JumpBack]{CONFIRM}" in inner, "confirm branch must return to the main loop after the run"
    # 2027-01-01 run 24：boss 链（战斗冲突处理 → 确认进入战斗冲突 → … → 内部_reco）走完若没有
    # [JumpBack] 压栈，弹栈即空 → 任务在 boss 战后提前 Succeeded。boss 必须与 CONFIRM 同样带前缀。
    assert names.count(BOSS) == 1
    assert f"[JumpBack]{BOSS}" in inner, "boss chain must return to the main loop after the run"
    # 增益页「请选择一个增益效果」含「选择」会命中 底部确定_文字；确认分支必须排在增益/剧情之后。
    for earlier in ("剧情节点_宣叙妄响", "战斗冲突_宣叙妄响",
                    "选择增益_宣叙妄响", "选择增益替换_宣叙妄响"):
        assert names.index(earlier) < names.index(CONFIRM), earlier
    assert CONFIRM in graph["战斗冲突_宣叙妄响"]["next"], "regular battles keep the same confirm node"
