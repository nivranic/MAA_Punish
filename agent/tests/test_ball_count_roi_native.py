"""信号球数量 ROI 必须覆盖宣叙妄响战斗 HUD 的球数文本位置。

2026-12-31 真机取证（vivo V2606A 1280x720，宣叙妄响战斗帧）：球数文本「5/16」「10/16」
落在 x≈946..991、y≈568..591，原 ROI [1120,551,140,29] 对 4 张真实战斗帧 0 命中，
``CombatActions.count_signal_balls`` 恒返回 0 —— 深谣不消 2 号球、超刻 farm 不触发球数条件。
同一批帧上把 ROI 扩到覆盖左侧位置后，MAA 原生引擎 OCR 读回 3/16、5/16、10/16、6/16。
"""

import jsonc
from pathlib import Path

import cv2
import numpy as np
import pytest
from maa.controller import CustomController
from maa.resource import Resource
from maa.tasker import Tasker

from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
COMMON = ROOT / "resource/base/pipeline/Auto_Battle/Check_Characters_Skill/Common.jsonc"
# 标准/避让布局（原 ROI 覆盖范围）与宣叙妄响真机实测位置（球数文本外接框）。
STANDARD_BAND = (1120, 551, 1260, 580)
SHIFTED_BAND = (946, 568, 991, 591)


def _roi():
    data = jsonc.loads(COMMON.read_text(encoding="utf-8"))
    return data["_信号球数量"]["recognition"]["param"]["roi"]


def _covers(roi, band):
    x, y, w, h = roi
    x1, y1, x2, y2 = band
    return x <= x1 and y <= y1 and x + w >= x2 and y + h >= y2


def test_ball_count_roi_covers_standard_and_roguelike_hud():
    roi = _roi()
    assert _covers(roi, STANDARD_BAND), ("standard layout no longer covered", roi)
    assert _covers(roi, SHIFTED_BAND), ("roguelike HUD ball count not covered", roi)


class Controller(CustomController):
    def __init__(self, frame):
        super().__init__()
        self.frame = frame

    def connect(self): return True
    def request_uuid(self): return "ball-count-roi-regression"
    def get_features(self): return 0
    def screencap(self): return self.frame


def _run(frame, tmp_path, node="_信号球数量"):
    Tasker.set_log_dir(tmp_path / "native")
    Tasker.set_debug_mode(False)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.set_cpu()
    assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    controller, tasker = Controller(frame), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task(node, {
            node: {"next": [], "on_error": [], "timeout": 300, "pre_delay": 0, "post_delay": 0},
        }).wait()
        return job.succeeded
    finally:
        stop_and_wait_idle(tasker)


def _frame_with_white_block(x, y):
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[y:y + 16, x:x + 40] = 255
    return frame


@pytest.mark.parametrize("x,y", [(949, 568), (1150, 555)])
def test_ball_count_color_gate_hits_white_text_at_both_positions(tmp_path, x, y):
    assert _run(_frame_with_white_block(x, y), tmp_path)


def test_ball_count_color_gate_misses_empty_frame(tmp_path):
    assert not _run(np.zeros((720, 1280, 3), np.uint8), tmp_path)
