"""历战映射层间结算：有人阵亡就重挑本层，重挑用完就离开这一页并停下报告（用户 2026-12-09）。

2026-12-08 真机：层间结算页点了「继续挑战」之后，这一层有人阵亡时游戏才弹「当前队伍中有角色阵亡…是否重新挑战本关卡」，
左键「重新挑战」、右键「继续挑战」。在那之前管线固定点「继续挑战」，万事与骇影在第 3、5 层阵亡后被带着往下打。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_daily_activity_native import MemoryController, native_resource
from test_support.native_lifecycle import stop_and_wait_idle

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource" / "base" / "pipeline"
START = "开始挑战"
RETRY = "历战映射_阵亡弹窗重挑"
PASS = "历战映射_阵亡弹窗放行"
ROOT = "MappingLayerReplayRoot"
FAST = {"pre_delay": 0, "post_delay": 0, "post_wait_freezes": {"time": 0}}

# 2026-12-08 21:59 真帧与日志 OCR：结算页底部两键、弹窗两键。
RESULT_RETRY = (737, 628, 225, 48)
RESULT_GO = (980, 628, 225, 48)
POPUP_RETRY = (535, 492, 166, 46)
POPUP_GO = (735, 492, 166, 46)


def _in_box(box: tuple[int, int, int, int], point: tuple[int, int]) -> bool:
    """MaaFramework 的 Click{target:true} 落在识别框内的随机点，只能核「落在哪个框」。"""
    x, y, width, height = box
    return x <= point[0] < x + width and y <= point[1] < y + height


def _assert_clicks(clicks, expected) -> None:
    assert len(clicks) == len(expected), clicks
    for (page, x, y), (want_page, box) in zip(clicks, expected):
        assert page == want_page, (page, want_page)
        assert _in_box(box, (x, y)), ((x, y), box)


def mapping():
    import jsonc

    return jsonc.loads((PIPELINE / "HighRankMapping.jsonc").read_text(encoding="utf-8"))


def test_death_popup_is_handled_before_the_plain_continue():
    branches = mapping()[START]["next"]
    assert branches.index("[JumpBack]战斗失败_历战") < branches.index(f"[JumpBack]{RETRY}")
    assert branches.index(f"[JumpBack]{RETRY}") < branches.index(f"[JumpBack]{PASS}")
    assert branches.index(f"[JumpBack]{PASS}") < branches.index("[JumpBack]继续挑战")
    assert branches.count(f"[JumpBack]{RETRY}") == 1 and branches.count(f"[JumpBack]{PASS}") == 1


def test_death_popup_nodes_retry_twice_then_leave_and_stop():
    nodes = mapping()
    retry, leave = nodes[RETRY], nodes[PASS]
    # 预算内点左键「重新挑战」；没有 next，点完回到「开始挑战」表头等载入和战斗。
    assert retry["max_hit"] == 2
    assert retry["recognition"]["param"] == {
        "all_of": ["历战映射_阵亡文字", "历战映射_弹窗重新挑战文字"], "box_index": 1,
    }
    assert retry["action"] == {"type": "Click"} and "next" not in retry
    # 用完后点右键「继续挑战」离开这一页，接着停下报告。
    assert leave["recognition"]["param"] == {
        "all_of": ["历战映射_阵亡文字", "历战映射_弹窗继续挑战文字"], "box_index": 1,
    }
    assert leave["action"] == {"type": "Click"}
    assert leave["next"] == ["作战启动_终止"]


@pytest.mark.parametrize(
    ("node_name", "observed_box"),
    [
        # 2026-12-08 21:59 日志 OCR：弹窗正文三行与右键文字框。
        ("历战映射_阵亡文字", (351, 278, 415, 35)),
        ("历战映射_阵亡文字", (350, 316, 416, 35)),
        ("历战映射_阵亡文字", (351, 354, 208, 33)),
        ("历战映射_弹窗继续挑战文字", (748, 499, 92, 29)),
    ],
)
def test_death_popup_label_roi_contains_the_observed_label(node_name, observed_box):
    x, y, width, height = mapping()[node_name]["recognition"]["param"]["roi"]
    bx, by, bw, bh = observed_box
    assert x <= bx and y <= by
    assert x + width >= bx + bw and y + height >= by + bh


def test_popup_button_rois_tell_left_from_right_and_ignore_the_result_page():
    nodes = mapping()
    left = nodes["历战映射_弹窗重新挑战文字"]["recognition"]["param"]["roi"]
    right = nodes["历战映射_弹窗继续挑战文字"]["recognition"]["param"]["roi"]
    assert left[0] <= POPUP_RETRY[0] and left[0] + left[2] >= POPUP_RETRY[0] + POPUP_RETRY[2]
    assert right[0] <= POPUP_GO[0] and right[0] + right[2] >= POPUP_GO[0] + POPUP_GO[2]
    assert left[0] + left[2] <= right[0]  # 两框不重叠，各盖各的键
    # 结算页底部的「重新挑战／继续挑战」在 y≈635，弹窗两框的底边在它上面。
    assert left[1] + left[3] < RESULT_RETRY[1] and right[1] + right[3] < RESULT_GO[1]


def _page(page: str, box: tuple[int, int, int, int]) -> dict:
    return {"type": "Custom", "param": {
        "custom_recognition": "MappingPage",
        "custom_recognition_param": {"page": page, "box": list(box)},
    }}


def _replay(tmp_path, deaths):
    """真引擎回放：每次尝试按 deaths 依次决定这一层有没有人阵亡。

    返回（节点名、点击记录 (页面, x, y)、是否带着淘汰成员往下走）。空白帧上所有 OCR 都认不到，
    页面状态由回放控制器维护，只有被换成状态识别的那几个节点会命中。
    """
    state = {"page": "fight", "deaths": list(deaths), "died": False, "clicks": [], "carried": False}

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            raw = argv.custom_recognition_param
            param = json.loads(raw) if isinstance(raw, str) else raw
            if state["page"] != param["page"]:
                return None
            return self.AnalyzeResult(box=tuple(param["box"]), detail={})

    class FightOver(CustomAction):
        def run(self, context, argv):
            state["page"] = "result"
            state["died"] = bool(state["deaths"]) and state["deaths"].pop(0)
            return CustomAction.RunResult(success=True)

    class Stopped(CustomAction):
        def run(self, context, argv):
            state["page"] = "done"
            return CustomAction.RunResult(success=True)

    class Controller(MemoryController):
        def click(self, x, y):
            page = state["page"]
            state["clicks"].append((page, x, y))
            if page == "result":
                # 这一层只认弹窗，结算页上点的只会是「继续挑战」。
                assert _in_box(RESULT_GO, (x, y)), (x, y)
                state["page"] = "popup" if state["died"] else "fight"
                if not state["died"] and not state["deaths"]:
                    state["page"] = "done"
            elif page == "popup":
                if _in_box(POPUP_RETRY, (x, y)):  # 重新挑战本层
                    state["page"] = "fight"
                else:  # 继续挑战：这名成员本轮淘汰，后面的层带着残缺小队打
                    assert _in_box(POPUP_GO, (x, y)), (x, y)
                    state["carried"] = True
                    state["page"] = "done"
            return True

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("MappingPage", Page())
    assert resource.register_custom_action("MappingFightOver", FightOver())
    assert resource.register_custom_action("MappingStopped", Stopped())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    # 同生产：挑战链挂在一张调度表下；链收尾后弹回调度表，没有可命中的项就按它的 on_error 结束任务。
    override = {
        ROOT: {"recognition": "DirectHit", "action": "DoNothing", **FAST, "timeout": 300,
               "next": [f"[JumpBack]{START}"], "on_error": ["作战启动_终止"]},
        START: {"recognition": "DirectHit", "action": "DoNothing", **FAST, "timeout": 1000, "max_hit": 1},
        "战斗中": {"recognition": _page("fight", (1145, 26, 58, 49)),
                 "action": {"type": "Custom", "param": {"custom_action": "MappingFightOver"}}, **FAST},
        "历战映射_阵亡文字": {"recognition": _page("popup", (351, 278, 415, 109))},
        "历战映射_弹窗重新挑战文字": {"recognition": _page("popup", POPUP_RETRY)},
        "历战映射_弹窗继续挑战文字": {"recognition": _page("popup", POPUP_GO)},
        "继续挑战": {"recognition": _page("result", RESULT_GO), **FAST},
        "作战启动_终止": {"action": {"type": "Custom", "param": {"custom_action": "MappingStopped"}},
                       "next": [], "on_error": [], **FAST},
    }
    try:
        job = tasker.post_task(ROOT, override).wait()
        names = [tasker.get_node_detail(i).name for i in job.get().node_id_list]
        return [name for name in names if name], state["clicks"], state["carried"]
    finally:
        stop_and_wait_idle(tasker)


def test_no_death_keeps_pressing_continue(tmp_path):
    names, clicks, carried = _replay(tmp_path, deaths=[False, False])
    _assert_clicks(clicks, [("result", RESULT_GO), ("result", RESULT_GO)])
    assert not carried and RETRY not in names and PASS not in names


def test_a_death_retries_the_layer_on_the_popup(tmp_path):
    names, clicks, carried = _replay(tmp_path, deaths=[True])
    # 结算页「继续挑战」→ 弹窗「重新挑战」→ 重打这一层（这次没人阵亡）→ 结算页「继续挑战」。
    _assert_clicks(clicks, [
        ("result", RESULT_GO), ("popup", POPUP_RETRY), ("result", RESULT_GO),
    ])
    assert not carried
    assert RETRY in names and PASS not in names


def test_two_retries_then_leave_and_stop(tmp_path):
    names, clicks, carried = _replay(tmp_path, deaths=[True, True, True])
    # 三次尝试都有人阵亡：重挑两次，第三次点弹窗的「继续挑战」离开，随后停下，不再进第四场。
    _assert_clicks(clicks, [
        ("result", RESULT_GO), ("popup", POPUP_RETRY),
        ("result", RESULT_GO), ("popup", POPUP_RETRY),
        ("result", RESULT_GO), ("popup", POPUP_GO),
    ])
    assert carried
    assert PASS in names and names.index(PASS) < names.index("作战启动_终止")
