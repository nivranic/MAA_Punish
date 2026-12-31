"""战斗胜利后的「获得奖励」菱形弹窗必须被关闭，节点页才能继续。

2026-12-30 22:43 真机取证（R01 通俗第七轮，on_error 帧 426b）：战斗胜利后出现
「获得奖励 / OBTAIN REWARDS / 玛格 ×150」白色弹窗（x 300-1000, y 170-550），
不自动消失。共享 关闭奖励 的 ColorMatch 只认另一种奖励弹窗的配色（蓝字 RGB
[13,111,188] 0 像素命中），而节点页 OCR 会从半透明弹窗背后误读「战斗冲突」→
点卡片无效 → 20s 超时 → 默认 on_error 任务失败优雅退出。
"""

import jsonc
from pathlib import Path

import pytest
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_r01_zero_refresh_native import ROOT, Controller, load_resource
from test_support.native_lifecycle import stop_and_wait_idle


POPUP = "获得奖励弹窗_宣叙妄响"
LEVELUP = "全队等级提升"
RECO = "宣叙妄响内部_reco"
CONFIRM = "确认进入战斗冲突"
# 426b：弹窗范围与蓝色标题「获得奖励」文字位置；点弹窗内空白 (500,250) 关闭（点图标会开物品详情）。
POPUP_RECT = (300, 170, 700, 380)
POPUP_BLANK = (500, 250)
TITLE_BOX = (580, 230, 120, 40)
LEVELUP_BOX = (545, 171, 197, 64)


def nodes():
    path = ROOT / "resource/base/pipeline/Roguelike_1/Roguelike_1.jsonc"
    return jsonc.loads(path.read_text(encoding="utf-8"))


def test_reward_popup_node_closes_blank_area_and_is_wired_into_battle_lists():
    graph = nodes()
    popup = graph[POPUP]
    assert popup["recognition"]["type"] == "OCR"
    assert popup["recognition"]["param"]["expected"] == "获得奖励"
    assert popup["action"]["type"] == "Click"
    assert tuple(popup["action"]["param"]["target"]) == POPUP_BLANK
    # 空白点必须落在弹窗内，且不压到标题/图标/×150。
    assert POPUP_RECT[0] <= POPUP_BLANK[0] <= POPUP_RECT[0] + POPUP_RECT[2]
    assert POPUP_RECT[1] <= POPUP_BLANK[1] <= POPUP_RECT[1] + POPUP_RECT[3]

    entry = f"[JumpBack]{POPUP}"
    # 战斗结束返回的父列表（确认进入战斗冲突 / 意外步骤 / 战斗冲突）必须最先接住弹窗，
    # 否则节点页 OCR 从弹窗背后读到的「战斗冲突」会被先匹配。
    for source in (CONFIRM, "意外步骤_战斗界面", "战斗冲突_宣叙妄响"):
        assert graph[source]["next"][0] == entry, source
    assert graph[CONFIRM]["next"].index(entry) < graph[CONFIRM]["next"].index(RECO)
    # 内部轮询层与主轮询层同样要接住：任务重载/续玩落在弹窗上时由它们兜底。
    inner = graph["宣叙妄响内部"]["next"]
    assert inner[0] == entry
    inner_names = [item.removeprefix("[JumpBack]") for item in inner]
    assert inner_names.index(POPUP) < inner_names.index("战斗冲突_宣叙妄响")
    router = graph["宣叙妄响"]["next"]
    assert entry in router
    assert router.index(entry) < router.index("宣叙妄响内部")


@pytest.mark.parametrize("language", ["base", "en_US", "zh_TW", "ja_JP"])
def test_reward_popup_closes_then_levelup_overlay_returns_to_node_page(tmp_path, language):
    state = {"page": "popup"}
    clicks = []

    class Capture(Controller):
        def click(self, x, y):
            page = state["page"]
            clicks.append((page, x, y))
            if page == "popup":
                assert abs(x - POPUP_BLANK[0]) <= 5 and abs(y - POPUP_BLANK[1]) <= 5, "must tap popup blank area"
                state["page"] = "levelup"
            elif page == "levelup":
                assert x < 300 and y < 300, "levelup overlay is dismissed by tapping outside"
                state["page"] = "map"
            else:
                raise AssertionError((page, x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            name, page = argv.node_name, state["page"]
            if name == CONFIRM:
                # 起点：战斗结束后的父列表（真实识别为编队页「动画设置」，这里直接模拟其入链）。
                return (1022, 495, 258, 102) if page == "popup" else None
            if name == POPUP:
                return TITLE_BOX if page == "popup" else None
            if name == LEVELUP:
                return LEVELUP_BOX if page == "levelup" else None
            if name == RECO:
                return (930, 630, 300, 80) if page == "map" else None
            return None

    graph = nodes()
    candidates = set()
    for source in (CONFIRM, "意外步骤_战斗界面", "战斗冲突_宣叙妄响", "宣叙妄响内部", "宣叙妄响"):
        candidates.update(item.removeprefix("[JumpBack]") for item in graph[source].get("next", []))
    candidates.discard(POPUP)
    candidates.discard(LEVELUP)
    candidates.discard(RECO)
    speed = {"pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0,
             "timeout": 1000, "rate_limit": 1, "on_error": []}
    custom = {"type": "Custom", "param": {"custom_recognition": "R01RewardPage"}}
    overrides = {
        name: {
            "recognition": custom,
            **speed,
        }
        for name in candidates
    }
    overrides[CONFIRM] = {"recognition": custom, **speed}
    # 弹窗与等级提升节点保留真实 action（Click target），只替换识别并去掉等待冻结。
    for name in (POPUP, LEVELUP):
        overrides[name] = {
            "recognition": custom,
            "pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0, "rate_limit": 1,
        }
    overrides[RECO] = {
        "recognition": custom,
        "action": {"type": "StopTask"}, "next": [], "on_error": [],
        "pre_delay": 0, "post_delay": 0, "timeout": 1000,
    }
    resource = load_resource(tmp_path, language)
    assert resource.register_custom_recognition("R01RewardPage", Page())
    controller, tasker = Capture(), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task(CONFIRM, overrides).wait()
        assert job.succeeded, (state, clicks)
        assert state["page"] == "map"
        assert [page for page, _, _ in clicks] == ["popup", "levelup"]
        detail = tasker.get_task_detail(job.job_id)
        visited = [tasker.get_node_detail(n).name for n in detail.node_id_list]
        assert POPUP in visited
        assert LEVELUP in visited
        assert RECO in visited
    finally:
        stop_and_wait_idle(tasker)
