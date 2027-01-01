"""任务重载/续玩落在「选择增益」页时，主轮询层必须能选卡并确认，而不是空点「确定」。

2026-12-30 22:51 真机取证（427 截图 + maafw.log 22:51:26-22:54）：任务在战斗胜利后的
增益选择页（浪漫流派，三张卡 替换/增幅/升级 + 底部「确认选择」）重启。主轮询 宣叙妄响
的 next 缺少 选择增益/增益奖励事件/全队等级提升/关闭奖励 等页面处理器，节点页文字识别
（队伍/全员等级/平均战力）也不在增益页，于是落到 [JumpBack]确定：确定_文字 ^确认 命中
底部「确认选择」，点 35 次无任何效果（未选卡时确认无效）。
"""

import jsonc
from pathlib import Path

import pytest
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_r01_zero_refresh_native import ROOT, Controller, load_resource
from test_support.native_lifecycle import stop_and_wait_idle


ROUTER = "宣叙妄响"
BUFF = "选择增益_宣叙妄响"
BUFF_CONFIRM = "选择增益处理_宣叙妄响"
INNER = "宣叙妄响内部"
# 427 截图：增益页卡片标签 替换/增幅/升级 在 x 495-545, y 105-480（选择增益 ROI [395,66,148,469]）。
LABEL_BOX = (495, 105, 60, 30)
# 427：底部「确认选择」按钮 x 890-1090, y 610-670（确定_文字 ROI [685,443,595,277]）。
CONFIRM_BOX = (970, 625, 120, 40)


def nodes():
    path = ROOT / "resource/base/pipeline/Roguelike_1/Roguelike_1.jsonc"
    return jsonc.loads(path.read_text(encoding="utf-8"))


def test_router_handles_buff_pages_before_generic_confirm():
    graph = nodes()
    router = graph[ROUTER]["next"]
    for name in ("全队等级提升", "关闭奖励", "增益奖励事件_宣叙妄响", BUFF,
                 "选择增益替换_宣叙妄响", "幕间准备_宣叙妄响", "剧情节点_宣叙妄响",
                 "招募奖励事件_宣叙妄响", "战斗冲突_宣叙妄响"):
        entry = f"[JumpBack]{name}"
        assert entry in router, name
        assert router.index(entry) < router.index("[JumpBack]确定"), name
    # 节点页仍由 宣叙妄响内部 优先接（排在新增处理器之前）。
    assert router.index(INNER) < router.index(f"[JumpBack]{BUFF}")
    # 选择增益 必须先于 选择增益替换（427 增益页同时有 替换/增幅/升级 标签）。
    assert router.index(f"[JumpBack]{BUFF}") < router.index("[JumpBack]选择增益替换_宣叙妄响")


@pytest.mark.parametrize("language", ["base", "en_US", "zh_TW", "ja_JP"])
def test_restart_on_buff_page_selects_card_and_confirms(tmp_path, language):
    state = {"page": "buff"}
    clicks = []

    class Capture(Controller):
        def click(self, x, y):
            page = state["page"]
            clicks.append((page, x, y))
            if page == "buff":
                # 点击卡片标签 → 选中卡片。MAA Click target=true 在识别框内随机取点
                # （2026-12-31 实机 native 日志 point [548,109]/[552,115]）；LABEL_BOX 右缘
                # 495+60=555 略超真实 OCR ROI 右缘 543，断言须覆盖整个识别框。
                assert 395 <= x <= 555 and 66 <= y <= 535, (x, y)
                state["page"] = "selected"
            elif page == "selected":
                # 点击底部「确认选择」→ 生效回节点页
                assert 685 <= x <= 1280 and 443 <= y <= 720, (x, y)
                state["page"] = "map"
            else:
                raise AssertionError((page, x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            name, page = argv.node_name, state["page"]
            if name == BUFF:
                return LABEL_BOX if page == "buff" else None
            if name == BUFF_CONFIRM:
                return CONFIRM_BOX if page == "selected" else None
            if name == INNER:
                return (930, 630, 300, 80) if page == "map" else None
            return None

    graph = nodes()
    router = [item.removeprefix("[JumpBack]") for item in graph[ROUTER]["next"]]
    buff_next = [item.removeprefix("[JumpBack]") for item in graph[BUFF]["next"]]
    overrides = {}
    custom = {"type": "Custom", "param": {"custom_recognition": "R01RouterPage"}}
    for name in set(router) | set(buff_next):
        if name in {ROUTER, BUFF, BUFF_CONFIRM, INNER}:
            continue
        overrides[name] = {
            "recognition": custom,
            "pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0,
            "timeout": 1000, "rate_limit": 1, "on_error": [],
        }
    for name in (BUFF, BUFF_CONFIRM):
        # 保留真实 action（Click 识别框中心）与真实 next，只替换识别、去掉等待冻结。
        overrides[name] = {
            "recognition": custom,
            "pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0, "rate_limit": 1,
        }
    overrides[INNER] = {
        "recognition": custom,
        "action": {"type": "StopTask"}, "next": [], "on_error": [],
        "pre_delay": 0, "post_delay": 0, "timeout": 1000,
    }
    resource = load_resource(tmp_path, language)
    assert resource.register_custom_recognition("R01RouterPage", Page())
    controller, tasker = Capture(), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task(ROUTER, overrides).wait()
        assert job.succeeded, (state, clicks)
        assert state["page"] == "map"
        assert [page for page, _, _ in clicks] == ["buff", "selected"]
        detail = tasker.get_task_detail(job.job_id)
        visited = [tasker.get_node_detail(n).name for n in detail.node_id_list]
        assert BUFF in visited
        assert BUFF_CONFIRM in visited
        assert "确定" not in visited, "must not fall through to generic 确定 on the buff page"
    finally:
        stop_and_wait_idle(tasker)


def test_event_choices_include_the_free_blacksmith_option():
    """2027-01-01 run 24 第四场 铁匠 剧情：带答谢品图标的「点头承认」与免费的
    「表示自己只是帮了点微不足道的忙」两选项，事件处理原列表都不认 → 下一步 每 1.2s 空点
    288 次不动。免费项必须在事件处理 expected 里，且事件处理排在 下一步_厄愿潮声剧情 之前。"""
    graph = nodes()
    expected = graph["事件处理_宣叙妄响"]["recognition"]["param"]["expected"]
    assert "表示自己只是帮了点微不足道的忙" in expected
    assert "点头承认" not in expected, "带答谢品消耗的选项不自动点（当前答谢品不足）"
    story_next = graph["剧情节点处理_宣叙妄响"]["next"]
    assert "[JumpBack]事件处理_宣叙妄响" in story_next
    assert story_next.index("[JumpBack]事件处理_宣叙妄响") < story_next.index("[JumpBack]下一步_厄愿潮声剧情")


def test_story_button_handles_prepare_for_battle_and_continue_variants():
    """2027-01-01 run 24 第六场 露台剧情（on_error 帧 637）：右下按钮「准备战斗」不是「下一步」，
    原剧情节点处理表认不出 → 20s 超时 → 任务失败优雅退出退到主界面。剧情按钮必须认
    准备战斗/面对她/继续，且后续页面（作战开始/载入中/战斗中/内部_reco）在它自己的 next 里承接。"""
    graph = nodes()
    btn = graph["剧情按钮_宣叙妄响"]
    expected = btn["recognition"]["param"]["expected"]
    assert "准备战斗" in expected
    for name in ("剧情按钮_宣叙妄响", "[JumpBack]作战开始", "[JumpBack]载入中", "[JumpBack]战斗中",
                 "[JumpBack]获得奖励弹窗_宣叙妄响", "宣叙妄响内部_reco"):
        assert name in btn["next"], name
    assert "[JumpBack]剧情按钮_宣叙妄响" in graph["剧情节点处理_宣叙妄响"]["next"]
    assert "[JumpBack]剧情按钮_宣叙妄响" in graph[ROUTER]["next"]
    assert btn["recognition"]["param"]["roi"] == [932, 602, 205, 83]


def test_pause_menu_handler_closes_menu_and_keeps_battle_handlers():
    """2027-01-01 run 24 第六场 哈姆雷特 剧情战斗：过场让 战斗中 退出、SKIP 点击落到战斗暂停键 →
    暂停菜单打开 → 20s 全 miss → 任务失败优雅退出。暂停菜单节点必须认三件套并点左上返回，
    且 确认进入战斗冲突/内部/主轮询 都挂了它（排在 意外点击_队伍 前）。"""
    graph = nodes()
    pause = graph["暂停菜单_宣叙妄响"]
    assert pause["action"]["param"]["target"] == [100, 36]
    for sub in ("暂停菜单_状态总览_宣叙妄响", "暂停菜单_重新开始_宣叙妄响", "暂停菜单_撤退_宣叙妄响"):
        assert sub in pause["recognition"]["param"]["all_of"]
    assert "撤退" in graph["暂停菜单_撤退_宣叙妄响"]["recognition"]["param"]["expected"]
    for host in ("确认进入战斗冲突", "宣叙妄响内部", "宣叙妄响", "意外步骤_战斗界面", "意外识别_已经进入选人界面"):
        assert "[JumpBack]暂停菜单_宣叙妄响" in graph[host]["next"], host


def test_no_hud_battle_fallback_keeps_polling_until_hud_returns():
    """2027-01-01 run 24 第六场 哈姆雷特 第 7 次（combat_ui_lost 帧 673 / on_error 帧 670、671）：
    HUD 整块隐藏的演出期 40s+，战斗中 暂停键模板 miss → 确认进入战斗冲突 20s 超时 → 宣叙吞没 →
    内部 20s 全 miss → 任务失败优雅退出。必须有一个认左上「击败“哈姆雷特”」横幅（OCR 帧 box
    [63,101,142,31]）的 [JumpBack] 空转节点，紧跟 战斗中 挂在四条候选表里。"""
    graph = nodes()
    node = graph["战斗中_无HUD_宣叙妄响"]
    roi = node["recognition"]["param"]["roi"]
    assert node["recognition"]["type"] == "OCR"
    assert "击败" in node["recognition"]["param"]["expected"]
    # ROI 必须盖住真机 OCR 框 [63,101,142,31]
    assert roi[0] <= 63 and roi[1] <= 101 and roi[0] + roi[2] >= 63 + 142 and roi[1] + roi[3] >= 101 + 31
    assert node["action"]["type"] == "DoNothing"
    assert not node.get("next"), "JumpBack 空转节点不能自带 next，否则回不到父表头"
    for host in ("确认进入战斗冲突", "宣叙妄响内部", "宣叙妄响", "意外步骤_战斗界面"):
        nx = graph[host]["next"]
        assert nx.index("[JumpBack]战斗中_无HUD_宣叙妄响") == nx.index("[JumpBack]战斗中") + 1, host


def test_main_router_handles_full_screen_battle_defeat_page():
    """2027-01-01 10:05 重载落「作战失败 / 点击任意位置退出」全屏页：主轮询 宣叙妄响 只有
    失败2_宣叙妄响（要 战斗中 暂停键同时命中），没有 失败_宣叙妄响 → 120s 超时 → 任务失败优雅退出
    再返回×3 回主界面。失败_宣叙妄响 必须挂在主轮询里。"""
    graph = nodes()
    nx = graph[ROUTER]["next"]
    assert "失败_宣叙妄响" in nx
    assert nx.index("失败_宣叙妄响") < nx.index("失败2_宣叙妄响")
