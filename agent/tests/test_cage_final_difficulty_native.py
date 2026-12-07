"""Replay D06's saved Hell/zero-score page through production And/Or nodes.

Set MAA_CAGE_OCR_RESOURCE to an existing resource bundle with model/ocr.
The two ignored local crops contain no account metadata and retain their original
720p coordinates. Missing-crop cases test necessary inputs, not real game pages.
Offline recognition does not accept stamina handling or the full Cage flow.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import cv2
import jsonc
import numpy as np
import pytest

from maa.controller import CustomController
from maa.custom_action import CustomAction
from maa.resource import Resource
from maa.tasker import Tasker

from test_support.device_evidence import evidence_path
from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
NODES = jsonc.loads((ROOT / "resource/base/pipeline/Phantom_Pain_Cage.jsonc").read_text(encoding="utf-8"))
FIXTURES = Path(__file__).parent / "fixtures/cage_final_difficulty"
PROVENANCE = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
ORIGINAL_ROI = [794, 141, 413, 117]
RECOGNITIONS = (
    "检查是否是最终难度", "没有分数", "是最终难度但是没有分数",
    "作战准备", "没打满", "囚笼_A区地狱_第1次", "囚笼_A区地狱_失败停止", "A区退出", "B区退出", "C区退出",
)


class ReadOnlyController(CustomController):
    def connect(self): return True
    def request_uuid(self): return "offline-cage-final-difficulty-replay"
    def get_features(self): return 0
    def screencap(self): raise AssertionError("Saved replay image must be explicit")
    def deny(self, *args): raise AssertionError("No input or app operations during saved-frame replay")
    click = swipe = touch_down = touch_move = touch_up = click_key = input_text = key_down = key_up = start_app = stop_app = deny


def fixture_page(*, omit=None):
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    for key, row in PROVENANCE["crops"].items():
        raw = evidence_path("cage_final_difficulty", row["file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == row["sha256"]
        crop = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        x, y, width, height = row["rect"]
        assert crop.shape == (height, width, 3)
        if key != omit:
            image[y:y + height, x:x + width] = crop
    return image


def replay(tmp_path, image, *, original_roi=False):
    configured = os.environ.get("MAA_CAGE_OCR_RESOURCE")
    bundle = Path(configured) if configured else ROOT / "resource/base"
    if not (bundle / "model/ocr/rec.onnx").is_file():
        if configured:
            pytest.fail("MAA_CAGE_OCR_RESOURCE has no model/ocr/rec.onnx")
        pytest.skip("Initialize OCR models or set MAA_CAGE_OCR_RESOURCE")
    assert Tasker.set_log_dir(tmp_path / "native-log")
    Tasker.set_debug_mode(False)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource, controller, tasker = Resource(), ReadOnlyController(), Tasker()
    assert resource.set_cpu()
    # A model-bearing external bundle is loaded once; current pipeline bytes
    # are overlaid separately only when it is a different resource path.
    assert resource.post_bundle(bundle).wait().succeeded
    if bundle.resolve() != (ROOT / "resource/base").resolve():
        assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    overrides = deepcopy(NODES)
    if original_roi:
        overrides["检查是否是最终难度"]["recognition"]["param"]["roi"] = ORIGINAL_ROI
    results, errors = {}, []

    class Inspect(CustomAction):
        def run(self, context, argv):
            try:
                for name in RECOGNITIONS:
                    result = context.run_recognition(name, image, overrides)
                    assert result is not None, name
                    results[name] = dict(hit=result.hit, raw_detail=result.raw_detail)
                return CustomAction.RunResult(success=True)
            except Exception as error:
                # Exceptions escaping ctypes callbacks can leave Tasker marked
                # succeeded, so transfer errors to the outer pytest assertion.
                errors.append(repr(error))
                return CustomAction.RunResult(success=False)

    assert resource.register_custom_action("OfflineCageInspect", Inspect())
    job = tasker.post_task("OfflineCageInspect", {"OfflineCageInspect": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "OfflineCageInspect"}},
        "next": [], "on_error": [], "pre_delay": 0, "post_delay": 0,
    }})
    try:
        job.wait()
        assert errors == []
        assert job.succeeded
        assert set(results) == set(RECOGNITIONS)
        return results
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize("original_roi,expected_hit", [(True, False), (False, True)])
def test_hell_zero_score_reaches_prepare_without_becoming_completed(tmp_path, original_roi, expected_hit):
    results = replay(tmp_path, fixture_page(), original_roi=original_roi)
    assert results["检查是否是最终难度"]["hit"] is expected_hit
    texts = [row["text"] for row in results["检查是否是最终难度"]["raw_detail"]["all"]]
    assert ("狱" if original_roi else "地狱") in texts
    assert results["没有分数"]["hit"] is True
    assert results["作战准备"]["hit"] is True
    for node in ("是最终难度但是没有分数", "没打满", "囚笼_A区地狱_第1次", "囚笼_A区地狱_失败停止"):
        assert results[node]["hit"] is expected_hit, node
    # 离区只认「停在地狱页」：零分页照样算走完一轮；旧 ROI 读不到页眉时离区也不成立。
    for node in ("A区退出", "B区退出", "C区退出"):
        assert results[node]["hit"] is expected_hit, node


@pytest.mark.parametrize("omit", ["hell_zero", "prepare_button"])
def test_missing_required_pixels_does_not_match_ready_to_fight(tmp_path, omit):
    results = replay(tmp_path, fixture_page(omit=omit))
    assert results["没打满"]["hit"] is False
    assert results["检查是否是最终难度"]["hit"] is (omit != "hell_zero")
    assert results["作战准备"]["hit"] is (omit != "prepare_button")
    # 离区要同时看到作战准备与地狱页眉：缺页眉或缺按钮都不成立。
    for node in ("A区退出", "B区退出", "C区退出"):
        assert results[node]["hit"] is False, node


@pytest.mark.parametrize("name", ["检查B区", "检查C区"])
def test_boss_card_color_wins_over_smaller_total_score_digits(tmp_path, name):
    x, y, _, _ = NODES[name]["recognition"]["param"]["roi"]
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    color = cv2.cvtColor(np.uint8([[[102, 230, 175]]]), cv2.COLOR_HSV2BGR)[0, 0]
    frame[y + 200:y + 221, x + 10:x + 20] = color
    frame[y + 44:y + 74, x + 80:x + 165] = color

    class CardController(ReadOnlyController):
        def screencap(self):
            return frame

    Tasker.set_log_dir(tmp_path / "native-log")
    Tasker.set_debug_mode(False)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource, controller, tasker = Resource(), CardController(), Tasker()
    assert resource.set_cpu()
    assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    job = tasker.post_task(name, {name: {
        "action": "DoNothing", "next": [], "on_error": [],
        "timeout": 0, "pre_delay": 0, "post_delay": 0,
    }})
    try:
        job.wait()
        assert job.succeeded
        node = tasker.get_node_detail(job.get().node_id_list[-1])
        assert list(node.recognition.box) == [x + 80, y + 44, 85, 30]
    finally:
        stop_and_wait_idle(tasker)
