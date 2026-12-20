"""战斗布局偏移应同时作用于识别和触控，键盘操作保留用户的键位。"""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from action.basics.InterfaceZone import LoadRoiZone as layout
from action.combat.actions.CombatActions import CombatActions
from action.combat.actions.energy_vision import energy_bar_value
from action.combat.actions.signal_ball_layout import (
    SIGNAL_BALL_SLOT_AVOID_CENTERS,
    SIGNAL_BALL_SLOT_CENTERS,
    slot_index_from_box,
)
from action.combat.actions.signal_ball_vision import (
    VisionConfig,
    detect_balls,
    detect_balls_slotwise,
)
from test_support.fakes import FakeContext


@pytest.mark.skip(reason=(
    "该文件随 main 合并新增，测的是 main 版 Cache_Roi_Zone 偏移 schema，mine 的"
    "loader 没采用：main 允许部分 zone 缓存（signal/atk/switch 三个就加载）、"
    "action 缺省类型按 Click 平移、并给 all_of 子项写 roi_offset；mine 的 "
    "LoadRoiZone 要求 cache_is_ready 八个 zone 齐备，且不处理嵌套 all_of 子项的 "
    "roi_offset，同一断言在 mine 上验的是另一套语义。mine 的等价覆盖见 "
    "test_roi_zone_cache.py（固定触点 target_offset、Swipe begin/end、KeyDown "
    "不偏移）与 test_signal_ball_calibration.py。"
))
def test_cached_layout_shifts_fixed_touches_and_composite_regions(tmp_path, monkeypatch):
    ctx = FakeContext()
    offset = [-70, -40, 0, 0]
    path = tmp_path / "layout.json"
    path.write_text(json.dumps({
        "signal_zone": {"hit": True, "offset": [-70, -40, 3, -5]},
        "atk_zone": {"hit": True, "offset": [25, -14, 3, -5]},
        "switch_zone": {"hit": False, "offset": offset},
    }), encoding="utf-8")
    monkeypatch.setattr(layout, "offset_path", lambda _: path)
    part = {"recognition": {"type": "ColorMatch", "param": {"roi": [100, 80, 5, 2]}}}
    ctx.node_data.update({
        "按下3号球": {"action": {"param": {"target": [1003, 500]}}},
        "消球8": {"action": {"param": {"target": [460, 500]}}},
        "破渊_三颗白球": {"recognition": {"param": {"all_of": [part, "引用"]}}},
        "按下攻击": {"action": {"type": "KeyDown", "param": {"key": 72}}},
        "长按攻击": {"action": {"param": {"begin": [1200, 620], "end": [1200, 620]}}},
        "qte1": {"action": {"param": {"target": [1208, 154]}}},
    })
    ctx.tasker.resource.node_list = list(ctx.node_data)
    layout.LoadRoiZone().apply_offsets(ctx, "test")

    applied = ctx.pipeline_overrides[-1]
    for name in ("按下3号球", "消球8"):
        assert applied[name]["action"]["param"]["target_offset"] == offset
    parts = applied["破渊_三颗白球"]["recognition"]["param"]["all_of"]
    assert parts[0]["recognition"]["param"]["roi_offset"] == offset
    assert parts[1] == "引用"
    assert "roi_offset" not in part["recognition"]["param"]
    drag = applied["长按攻击"]["action"]["param"]
    assert drag["begin_offset"] == drag["end_offset"] == [25, -14, 0, 0]
    assert "按下攻击" not in applied
    assert "qte1" not in applied


@pytest.mark.skip(reason=(
    "该文件随 main 合并新增，测的是 main 的战斗视觉栈，mine 的战斗框架没有这些"
    "实现：main 的 CombatActions 有 _ball_layout，用「信号球区位置」recognized "
    "box 对齐 VisionConfig，再让 HSV 投影和模板共用槽位；mine 的 _observations "
    "走 signal_ball_slot_centers（固定八槽 + 识别信号球的 roi_offset）+ 三色 "
    "TemplateMatch，既没有 _ball_layout，也没有 HSV 投影路径，无法用 mine 的等价 "
    "API 表达同一断言。mine 的槽位/校准覆盖见 "
    "test_signal_ball_calibration.py、test_signal_ball_vision.py。"
))
def test_shifted_signal_bar_uses_same_slots_for_hsv_projection_and_templates():
    ctx = FakeContext()
    ctx.recognition_map["信号球区位置"] = SimpleNamespace(hit=True, box=(330, 370, 880, 75))
    actions = CombatActions(ctx)
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[382:418, 1132:1168] = (0, 0, 255)
    image[382:418, 372:408] = (255, 0, 0)
    balls = actions._observations(image)
    assert balls == ["red", None, None, None, None, None, None, "blue"]
    cfg = actions._ball_layout(image)
    assert [b.color for b in detect_balls(image, cfg)] == ["red", "blue"]
    assert slot_index_from_box((372, 382, 36, 36), cfg.offset) == 7
    assert len(ctx.recognition_calls) == 1
    assert ctx.tasker.controller.screencap_count == 0


def _paint_disk(image, center, color, radius=15):
    cx, cy = center
    yy, xx = np.mgrid[0 : image.shape[0], 0 : image.shape[1]]
    mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= radius * radius
    image[mask] = color


def test_slotwise_accepts_standard_and_avoidance_slot_layouts():
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    _paint_disk(image, SIGNAL_BALL_SLOT_AVOID_CENTERS[0], (0, 255, 255))  # yellow
    _paint_disk(image, SIGNAL_BALL_SLOT_AVOID_CENTERS[3], (0, 0, 255))  # red
    _paint_disk(image, SIGNAL_BALL_SLOT_AVOID_CENTERS[7], (255, 0, 0))  # blue
    avoid = detect_balls_slotwise(image, VisionConfig())
    avoid_seq = [None] * 8
    for obs in avoid:
        avoid_seq[obs.slot] = obs.color
    assert avoid_seq == ["yellow", None, None, "red", None, None, None, "blue"]

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    _paint_disk(image, SIGNAL_BALL_SLOT_CENTERS[0], (255, 0, 0))  # blue
    _paint_disk(image, SIGNAL_BALL_SLOT_CENTERS[7], (0, 0, 255))  # red
    standard = detect_balls_slotwise(image, VisionConfig())
    standard_seq = [None] * 8
    for obs in standard:
        standard_seq[obs.slot] = obs.color
    assert standard_seq == ["blue", None, None, None, None, None, None, "red"]


def test_slot_index_from_box_accepts_standard_and_avoidance_boxes():
    for centers in (SIGNAL_BALL_SLOT_CENTERS, SIGNAL_BALL_SLOT_AVOID_CENTERS):
        for idx, (cx, cy) in enumerate(centers):
            box = (cx - 28, cy - 28, 56, 56)
            assert slot_index_from_box(box) == idx


def test_energy_bar_value_handles_shifted_left_hud():
    standard = np.zeros((720, 1280, 3), dtype=np.uint8)
    standard[60:70, 30:130] = (255, 0, 0)
    shifted = np.zeros((720, 1280, 3), dtype=np.uint8)
    shifted[60:70, 75:175] = (255, 0, 0)
    assert energy_bar_value(standard) > 0
    assert energy_bar_value(shifted) == energy_bar_value(standard)
