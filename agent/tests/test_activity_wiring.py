"""Freeze the 「活动领取」 task declaration, node wiring and language contract.

活动页随版本更换，这个任务是一次性入口：不进 preset_daily、不挂日常断点，
所以只校验「声明能被加载、引用不悬空、语言键齐全、失败能回主界面」。
"""

from pathlib import Path
import json
import re

import jsonc

ROOT = Path(__file__).resolve().parents[2]
PIPE = ROOT / "resource" / "base" / "pipeline"
TASK_FILE = ROOT / "tasks" / "活动领取.json"
ACTIVITY_FILES = [
    "Activity/Activity_Common.jsonc",
    "Activity/TimeTrace.jsonc",
    "Activity/Trial.jsonc",
    "Activity/Nightmare.jsonc",
    "Activity/Dream.jsonc",
    "Activity/Playtest.jsonc",
    "Activity/Pixel.jsonc",
    "Activity/Story.jsonc",
]
LANGUAGES = ["zh_cn", "zh_tw", "ja_jp", "en_us"]
KEYS = [
    "task.活动领取",
    "task.活动领取.description",
    "option.活动_目标.label",
    "case.活动_目标.全部",
    "case.活动_目标.仅时轨迹记",
    "case.活动_目标.仅尽心者尽美",
    "case.活动_目标.仅魇愿失衡",
    "case.活动_目标.仅试玩区",
    "case.活动_目标.仅流光",
]
REF_PREFIX = re.compile(r"^(?:\[[^\]]*\]\s*)+")
OURS_PREFIXES = ("活动", "魇愿", "筑梦", "试玩", "像素", "流光")


def _load_nodes(pipe):
    nodes = {}
    for path in pipe.rglob("*"):
        if path.suffix in (".jsonc", ".json"):
            nodes.update(jsonc.loads(path.read_text(encoding="utf-8")))
    return nodes


def _interface_sources():
    pending, seen = [ROOT / "interface.json"], set()
    while pending:
        path = pending.pop().resolve()
        if path in seen:
            continue
        seen.add(path)
        data = jsonc.loads(path.read_text(encoding="utf-8"))
        yield path.relative_to(ROOT).as_posix(), data
        pending.extend(path.parent / name for name in data.get("import", []))


def test_task_is_imported_once_and_lives_in_tools():
    task = json.loads(TASK_FILE.read_text(encoding="utf-8"))["task"]
    assert len(task) == 1
    declared = task[0]
    assert declared["name"] == "活动领取"
    assert declared["entry"] == "活动领取"
    assert declared["group"] == ["tools"]
    assert declared["default_check"] is False
    imports = [name for _, data in _interface_sources() for name in data.get("import", [])]
    assert imports.count("./tasks/活动领取.json") == 1


def test_task_is_not_part_of_daily_preset():
    for path, data in _interface_sources():
        for preset in data.get("preset", []):
            names = {item["name"] for item in preset.get("task", [])}
            assert "活动领取" not in names, (path, preset.get("name"))


def test_every_activity_file_loads_and_entry_node_exists():
    nodes = _load_nodes(PIPE)
    for rel in ACTIVITY_FILES:
        assert (PIPE / rel).is_file(), rel
    assert nodes["活动领取"]["next"][0] == "活动_主界面检查"


def test_all_activity_references_resolve_and_fail_open():
    nodes = _load_nodes(PIPE)
    ours = {name for name in nodes if name.startswith(OURS_PREFIXES)}
    assert "活动_完成" in ours
    assert nodes["活动_完成"]["next"] == []
    missing = []
    for name in ours:
        body = nodes[name]
        refs = list(body.get("next", [])) + list(body.get("on_error", []))
        for ref in refs:
            target = REF_PREFIX.sub("", ref)
            if target and target not in nodes:
                missing.append((name, target))
    assert not missing, missing
    # 每个活动子流程都要能回到主界面，不允许把未知页当终点。
    assert "活动_回主界面_接尽心" in nodes["活动_时轨迹记_完成"]["next"]
    assert nodes["活动_尽心_返回"]["action"]["param"]["target"] == [258, 37]
    assert nodes["活动_尽心_返回"]["next"][0] == "魇愿_入口"
    assert "魇愿_入口" in nodes["活动_主界面检查"]["next"]
    assert nodes["魇愿_返回主界面"]["next"][0] == "筑梦_入口"


def test_activity_nodes_do_not_touch_daily_admission():
    nodes = _load_nodes(PIPE)
    forbidden = {"日常账本准入", "空任务", "重置日常断点"}
    for name in nodes:
        if not name.startswith(OURS_PREFIXES):
            continue
        refs = set(nodes[name].get("next", [])) | set(nodes[name].get("on_error", []))
        assert forbidden.isdisjoint({REF_PREFIX.sub("", ref) for ref in refs}), name
        assert not name.startswith(("日常断点_", "日常完成_")), name


def test_i18n_keys_exist_in_every_language():
    for lang in LANGUAGES:
        data = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        for key in KEYS:
            assert key in data, (lang, key)
            assert str(data[key]).strip(), (lang, key)


def test_option_cases_cover_targets():
    option = json.loads(TASK_FILE.read_text(encoding="utf-8"))["option"]["活动_目标"]
    assert option["type"] == "select"
    assert option["default_case"] == "仅时轨迹记"
    cases = {case["name"]: case for case in option["cases"]}
    assert set(cases) == {"全部", "仅时轨迹记", "仅尽心者尽美", "仅魇愿失衡", "仅试玩区", "仅流光"}
    # 流光入口还没跑通，除「仅流光」外一律关掉，免得默认链走到它再落活动_完成。
    off = {"流光_入口": {"enabled": False}}
    assert cases["全部"]["pipeline_override"] == off
    assert cases["仅时轨迹记"]["pipeline_override"] == {
        "活动_尽心_入口": {"enabled": False},
        "魇愿_入口": {"enabled": False},
        "筑梦_入口": {"enabled": False},
        "试玩_入口": {"enabled": False},
        "流光_入口": {"enabled": False},
    }
    assert cases["仅尽心者尽美"]["pipeline_override"] == {
        "活动_时轨迹记_入口": {"enabled": False},
        "魇愿_入口": {"enabled": False},
        "筑梦_入口": {"enabled": False},
        "试玩_入口": {"enabled": False},
        "流光_入口": {"enabled": False},
    }
    assert cases["仅魇愿失衡"]["pipeline_override"] == {
        "活动_时轨迹记_入口": {"enabled": False},
        "活动_尽心_入口": {"enabled": False},
        "筑梦_入口": {"enabled": False},
        "试玩_入口": {"enabled": False},
        "流光_入口": {"enabled": False},
    }
    assert cases["仅试玩区"]["pipeline_override"] == {
        "活动_时轨迹记_入口": {"enabled": False},
        "活动_尽心_入口": {"enabled": False},
        "魇愿_入口": {"enabled": False},
        "筑梦_入口": {"enabled": False},
        "流光_入口": {"enabled": False},
    }
    assert cases["仅流光"]["pipeline_override"] == {
        "活动_时轨迹记_入口": {"enabled": False},
        "活动_尽心_入口": {"enabled": False},
        "魇愿_入口": {"enabled": False},
        "筑梦_入口": {"enabled": False},
        "试玩_入口": {"enabled": False},
    }
