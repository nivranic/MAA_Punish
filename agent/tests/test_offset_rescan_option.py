"""按键偏移重扫频率: one global option decides when the layout entry node captures again.

The entry node itself stays disabled in the resource. The option turns it on and names the cadence;
a missing or incomplete offset file is captured whatever the cadence.
"""

from copy import deepcopy
import datetime as dt
import json
import jsonc
import os
from pathlib import Path
import time

import numpy as np
import pytest
from maa.controller import CustomController
from maa.resource import Resource
from maa.tasker import Tasker

from action.basics.InterfaceZone import roi_zone_controller as policy
from action.combat.entry import inverse_crown_layout as layout
from recognition.exclusives.CheckROIZoneCache import CheckROIZoneCache
from test_support.fakes import FakeContext

ROOT = Path(__file__).resolve().parents[2]
LANGUAGES = ("zh_cn", "zh_tw", "en_us", "ja_jp")
OPTION = "按键偏移重扫频率"
ENTRY = "覆盖布局菜单"
SCAN_TASK = "手动更新组件区域"
CADENCE_BY_CASE = {"每天": "daily", "每周": "weekly", "每月": "monthly", "仅手动": "manual", "关闭": "never"}


def _options() -> dict:
    return json.loads((ROOT / "options" / "global_option.json").read_text(encoding="utf-8"))


def _case(name: str) -> dict:
    return next(case for case in _options()["option"][OPTION]["cases"] if case["name"] == name)


def _entry_override(name: str) -> dict:
    return _case(name)["pipeline_override"][ENTRY]


def test_option_is_a_global_select_whose_default_is_daily():
    data = _options()
    assert OPTION in data["global_option"] and OPTION in data["option"]
    option = data["option"][OPTION]
    assert option["type"] == "select"
    assert [case["name"] for case in option["cases"]] == list(CADENCE_BY_CASE)
    assert option["default_case"] == option["cases"][0]["name"] == "每天"


@pytest.mark.parametrize("name", list(CADENCE_BY_CASE))
def test_each_case_configures_only_the_entry_node(name):
    override = _case(name)["pipeline_override"]
    assert set(override) == {ENTRY}
    assert override[ENTRY]["attach"] == {"rescan": CADENCE_BY_CASE[name]}
    assert override[ENTRY]["enabled"] is (name != "关闭")
    # The node's recognition is left as the resource defines it; only the cadence is added.
    assert "recognition" not in override[ENTRY]
    assert "next" not in override[ENTRY]


def test_resource_entry_stays_disabled_without_the_option():
    base = json.loads((ROOT / "resource/base/pipeline/Common/Read_Interface/Read_Zone.json")
                      .read_text(encoding="utf-8"))[ENTRY]
    assert base["enabled"] is False
    assert base["recognition"]["param"]["custom_recognition"] == "CheckROIZoneCache"
    assert base["recognition"]["param"]["custom_recognition_param"] == {"controller": "adb"}
    assert base["next"] == ["缓存ROI偏移配置"]
    # The win32 resource only swaps the controller.
    win32 = json.loads((ROOT / "resource/pgr_win32/pipeline/Common/Read_Interface/Read_Zone.json")
                       .read_text(encoding="utf-8"))[ENTRY]
    assert win32 == {"recognition": {"param": {"custom_recognition_param": {"controller": "win32"}}}}


@pytest.mark.parametrize("name", list(CADENCE_BY_CASE))
def test_every_case_keeps_the_node_the_crown_specialty_validates(name):
    nodes = json.loads((ROOT / "resource/base/pipeline/Common/Read_Interface/Read_Zone.json")
                      .read_text(encoding="utf-8"))
    capture = jsonc.loads((ROOT / "resource/base/pipeline/Common/Read_Interface/Cache_Roi_Zone.json")
                         .read_text(encoding="utf-8"))
    node = deepcopy(nodes[ENTRY])
    node.update(deepcopy(_entry_override(name)))
    context = FakeContext()
    context.node_data.update({ENTRY: node, "识别区域": deepcopy(capture["识别区域"])})

    assert layout._controller(context) == "adb"
    assert context.get_node_data(ENTRY)["enabled"] is (name != "关闭")


def test_manual_scan_task_is_in_the_tools_group_and_reuses_the_capture_chain():
    interface = json.loads((ROOT / "interface.json").read_text(encoding="utf-8"))
    tools = next(preset for preset in interface["preset"] if preset["name"] == "preset_tools")
    row = next(task for task in tools["task"] if task["name"] == SCAN_TASK)
    assert row["enabled"] is False
    assert f"./tasks/{SCAN_TASK}.json" in interface["import"]
    task = json.loads((ROOT / "tasks" / f"{SCAN_TASK}.json").read_text(encoding="utf-8"))["task"][0]
    assert task["name"] == SCAN_TASK and task["group"] == ["tools"]
    # The same chain the battle entries use: the manual scan records scanned_at too.
    assert task["entry"] == "缓存ROI偏移配置"
    chain = jsonc.loads((ROOT / "resource/base/pipeline/Common/Read_Interface/Cache_Roi_Zone.json")
                       .read_text(encoding="utf-8"))
    assert chain["识别区域"]["action"]["param"]["custom_action"] == "LoadROIZone"
    assert chain["识别区域"]["action"]["param"]["custom_action_param"]["from_screen"] is True


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_language_names_the_option_its_cases_and_the_scan_task(language):
    text = (ROOT / "i18n" / f"{language}.json").read_text(encoding="utf-8")
    strings = json.loads(text)
    assert strings[f"option.{OPTION}.label"]
    assert strings[f"option.{OPTION}.description"]
    for name in CADENCE_BY_CASE:
        assert strings[f"case.{OPTION}.{name}"], name
        assert _case(name)["label"] == f"$case.{OPTION}.{name}"
    assert strings[f"task.{SCAN_TASK}"] and strings[f"task.{SCAN_TASK}.description"]
    assert "缓存组件信息" not in text, "the replaced switch must not stay in any language"


def test_the_replaced_switch_is_gone_from_the_options():
    data = _options()
    assert "缓存组件信息" not in data["global_option"] and "缓存组件信息" not in data["option"]
    # Nothing else may switch the entry node on or off behind the new option.
    writers = [
        (name, case.get("name"))
        for name, option in data["option"].items()
        for override in [option, *option.get("cases", [])]
        if isinstance(override.get("pipeline_override"), dict) and ENTRY in override["pipeline_override"]
        for case in [override]
    ]
    assert writers == [(OPTION, "每天"), (OPTION, "每周"), (OPTION, "每月"), (OPTION, "仅手动"), (OPTION, "关闭")]


def test_cadence_names_are_the_only_values_the_entry_node_accepts():
    for name, cadence in CADENCE_BY_CASE.items():
        assert cadence in policy.RESCAN_CADENCES
        assert policy.normalize_rescan(cadence) == cadence


# ---- real MaaFramework resource and context: the option's attach must reach the recognition ----

OLD = dt.datetime(2020, 1, 1).timestamp()


class _ImageOnly(CustomController):
    def connect(self): return True
    def request_uuid(self): return "offset-rescan-option-memory-only"
    def get_features(self): return 0
    def screencap(self): return np.zeros((720, 1280, 3), np.uint8)
    def reject(self, *args): raise AssertionError("deciding whether to rescan must not touch the phone")
    click = swipe = touch_down = touch_move = touch_up = click_key = input_text = start_app = stop_app = reject


@pytest.fixture
def native(tmp_path, monkeypatch):
    path = tmp_path / "adb_zone_offset.json"
    monkeypatch.setitem(policy.OFFSET_FILES, "adb", path)
    resource = Resource()
    assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    assert resource.register_custom_recognition("CheckROIZoneCache", CheckROIZoneCache())
    controller = _ImageOnly()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    return tasker, path


def _zones():
    return {key: {"hit": True, "default": list(rect), "recognized": list(rect), "offset": [0, 0, 0, 0]}
            for key, _, rect in policy.zones_for("adb")}


def _run_entry(tasker, *pipeline):
    """Run the resource's entry node alone; the task ends on ScanHit or ScanMiss."""
    job = tasker.post_task("覆盖布局菜单", [
        *pipeline,
        {"覆盖布局菜单": {"next": ["ScanHit"], "on_error": "ScanMiss", "inverse": False, "timeout": 3000,
                           "pre_delay": 0, "post_delay": 0, "rate_limit": 0},
         "ScanHit": {"recognition": "DirectHit"},
         "ScanMiss": {"recognition": "DirectHit"}},
    ])
    job.wait()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        detail = tasker.get_task_detail(job.job_id)
        if detail is not None and detail.status.done and not tasker.running:
            return [tasker.get_node_detail(node_id).name for node_id in detail.node_id_list]
        time.sleep(0.005)
    pytest.fail("the native task did not settle")


def test_native_option_attach_decides_whether_the_entry_hits(native):
    tasker, path = native
    daily = deepcopy(_case("每天")["pipeline_override"])
    manual = deepcopy(_case("仅手动")["pipeline_override"])

    # Missing file: captured whatever the cadence.
    assert _run_entry(tasker, daily)[-1] == "ScanHit"

    # A complete file from before the option existed: aged by its modification time.
    path.write_text(json.dumps(_zones()), encoding="utf-8")
    os.utime(path, (OLD, OLD))
    assert _run_entry(tasker, daily)[-1] == "ScanHit"
    assert _run_entry(tasker, manual)[-1] == "ScanMiss"
    # Without the option the node is off in the resource; switched on with no cadence it only checks the file.
    assert _run_entry(tasker)[-1] == "ScanMiss"
    assert _run_entry(tasker, {"覆盖布局菜单": {"enabled": True}})[-1] == "ScanMiss"

    # Captured today: loaded, not captured again.
    path.write_text(json.dumps({**_zones(), policy.SCANNED_AT_KEY: dt.datetime.now().isoformat(timespec="seconds")}),
                    encoding="utf-8")
    assert _run_entry(tasker, daily)[-1] == "ScanMiss"


def test_native_disabled_option_never_runs_the_entry(native):
    tasker, _ = native
    # The task starts at the entry by name here, so "off" shows as a disabled node that cannot hit.
    names = _run_entry(tasker, deepcopy(_case("关闭")["pipeline_override"]))
    assert names[-1] == "ScanMiss"
