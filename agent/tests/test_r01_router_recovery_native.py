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
                # 点击卡片标签 → 选中卡片
                assert 395 <= x <= 543 and 66 <= y <= 535, (x, y)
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
