"""Fixed daily/weekly reward counters and non-event routing.

Real screenshots/OCR and modal negatives are replayed separately. These
contract checks do not prove an eligible reward was collected in the game.
"""

from pathlib import Path
import re

import jsonc
import numpy as np
import pytest
from maa.tasker import Tasker

from action.basics.daily_progress import ADMIT_NODE, GUARD_POINTER, REJECT_NODE
from test_r01_zero_refresh_native import Controller, load_resource
from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
NODES = jsonc.loads((ROOT / "resource/base/pipeline/Collect_Quest.jsonc").read_text(encoding="utf-8"))
REWARDS = ("领取补签卡1", "领取补签卡2")


@pytest.mark.parametrize("text,expected", [
    ("0", (False, False)), ("1", (False, False)), ("4", (False, False)),
    ("5", (True, False)), ("9", (True, False)), ("10", (True, True)),
    ("12", (True, True)), ("20", (True, True)),
    ("", (False, False)), ("05", (False, False)), ("+5", (False, False)),
    ("-5", (False, False)), ("5.0", (False, False)), ("5a", (False, False)),
    ("a10", (False, False)), (" 5", (False, False)), ("10 ", (False, False)),
    ("0 /10", (False, False)), ("4/10", (False, False)),
    ("5/10", (False, False)), ("10/10", (False, False)),
])
def test_only_complete_eligible_numerator_matches(text, expected):
    # Maa uses a regex search, so anchors must reject partial/denominator hits.
    counts = [NODES[name]["recognition"]["param"]["all_of"][2] for name in REWARDS]
    actual = tuple(bool(re.search(NODES[name]["recognition"]["param"]["expected"], text))
                   for name in counts)
    assert actual == expected


@pytest.mark.parametrize("name,visible_reward_box", [
    ("领取补签卡1", (798, 611, 54, 54)),
    ("领取补签卡2", (1129, 611, 53, 54)),
])
def test_weekly_reward_uses_selected_page_and_visible_reward_target(name, visible_reward_box):
    node = NODES[name]
    assert node["recognition"]["type"] == "And"
    parts = node["recognition"]["param"]["all_of"]
    # The existing Weekly OCR gets its language override; a tab label alone
    # is also visible on Daily and Duty, so it cannot establish selection.
    assert parts[:2] == ["每周任务", "每周任务选中背景"]
    assert all(isinstance(part, str) for part in parts)
    counter = NODES[parts[2]]["recognition"]
    assert counter["type"] == "OCR"
    assert counter["param"]["only_rec"] is True
    assert counter["param"]["roi"] == [348, 654, 59, 55]
    ticket = NODES[parts[3]]["recognition"]
    assert ticket["type"] == "ColorMatch"
    assert ticket["param"]["roi"] == list(visible_reward_box)
    x, y = node["action"]["param"]["target"]
    bx, by, width, height = visible_reward_box
    assert bx <= x < bx + width and by <= y < by + height
    assert node["action"]["type"] == "Click"
    assert node["max_hit"] == 1
    assert node["next"] == ["关闭奖励"]


@pytest.mark.parametrize("name", REWARDS)
@pytest.mark.parametrize("state", ["both_visible", "claimed", "other_claimed", "missing"])
def test_native_weekly_reward_requires_visible_ticket_in_its_own_slot(tmp_path, name, state):
    parts = NODES[name]["recognition"]["param"]["all_of"]
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    clicked = []
    for slot in REWARDS:
        slot_parts = NODES[slot]["recognition"]["param"]["all_of"]
        x, y, _, _ = NODES[slot_parts[3]]["recognition"]["param"]["roi"]
        color = (243, 200, 50)
        if (state == "claimed" and slot == name) or (state == "other_claimed" and slot != name):
            color = (120, 243, 50)
        if state == "missing" and slot == name:
            continue
        frame[y + 12:y + 34, x + 12:x + 34] = color

    class Capture(Controller):
        def screencap(self):
            return frame

        def click(self, x, y):
            clicked.append((x, y))
            return True

    resource, controller, tasker = load_resource(tmp_path), Capture(), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    overrides = {part: {"recognition": {"type": "DirectHit"}} for part in parts[:3]}
    overrides[name] = {"next": [], "on_error": [], "timeout": 100, "pre_delay": 0, "post_delay": 0}
    try:
        job = tasker.post_task(name, overrides).wait()
        should_click = state in {"both_visible", "other_claimed"}
        assert job.succeeded is should_click
        target = tuple(NODES[name]["action"]["param"]["target"])
        assert clicked == ([target] if should_click else [])
    finally:
        stop_and_wait_idle(tasker)


def test_reward_jumpbacks_still_return_before_duty_and_daily():
    branches = NODES["每周任务"]["next"]
    assert branches.index("[JumpBack]领取补签卡1") < branches.index("[JumpBack]领取补签卡2")
    assert branches.index("[JumpBack]领取补签卡2") < branches.index("勤务任务")
    assert NODES["每周任务选中背景"]["recognition"]["type"] == "ColorMatch"
    assert NODES["每周任务选中背景"].get("action", {}).get("type", "DoNothing") == "DoNothing"


@pytest.mark.parametrize("value,branch", [(13, "0-19"), (20, "20-39"), (39, "20-39"),
    (40, "40-59"), (60, "60-79"), (80, "80-99"), (99, "80-99"), (100, "100"), (130, "100"), (200, "100")])
def test_daily_activity_reads_complete_numerator_without_the_denominator(value, branch):
    # 上游把「领取活跃X」拆成 And(今日活跃度, 识别活跃X)：ROI/正则落在识别节点上。
    candidates = {name: node for name, node in NODES.items() if name.startswith("识别活跃")}
    for node in candidates.values():
        param = node["recognition"]["param"]
        x, y, width, height = param["roi"]
        # 7.0.0 帧实测（debug/20261217-7.0.0-daily-fail.png；证据见
        # docs/游戏客户端版本适配-20261217/更新与验证记录.md §8.1）："135" 的墨迹在
        # x 303..399、y 634..677（含），"/100" 的斜杠起于 x=403。旧 ROI [328,655,100,49]
        # 在 7.0.0 上裁掉首位 1、上半截，还框进 "/10"，真机读成 "35/10"；新窗口
        # [292,625,104,58] 命中完整 "135"（0.999994）。边界按这个实测窗口卡：
        # 左缘晚于首位墨迹 → 135 会读成 35（正好落进 20-39 档）；
        # 纵向没盖住整行 → OCR 残字；右缘收进 396 → 末位不完整；
        # 右缘到 403 或更右 → 把 "/100" 框进来（旧窗口 428 读到 "/10"）。
        # y + height 是开区间，所以要 ≥ 墨迹末行 677 的下一行 678。
        assert x <= 303
        assert y <= 634 and y + height >= 678
        assert 396 <= x + width < 403
        assert param["only_rec"] is True
        assert re.search(param["expected"], "130/100") is None
    matches = [name for name, node in candidates.items()
               if re.search(node["recognition"]["param"]["expected"], str(value))]
    assert matches == ["识别活跃" + branch]


@pytest.mark.parametrize("branch,box", [
    ("20-39", (594, 610, 54, 54)), ("40-59", (727, 610, 54, 54)),
    ("60-79", (860, 610, 54, 54)), ("80-99", (993, 610, 54, 54)),
    ("100", (1127, 610, 54, 54)),
])
def test_daily_activity_target_is_inside_its_reward_chest(branch, box):
    node = NODES["领取活跃" + branch]
    assert node["action"]["param"]["target_offset"] == [0, -55, 0, 0]
    recognition = node["recognition"]["param"]
    # 点击框取第三个条件「目标XX」的 OCR 结果，再向上偏移 55 像素点回宝箱。
    assert recognition["box_index"] == 2
    target_name = recognition["all_of"][2]
    assert target_name == "目标" + branch.split("-")[0]
    bx, by, width, height = box
    cx, cy = bx + width / 2, by + height / 2
    roi = NODES[target_name]["recognition"]["param"]["roi"]
    assert roi[0] <= cx < roi[0] + roi[2]
    # OCR 框中心在宝箱中心下方 55 像素，加上 target_offset 后正好落回宝箱中心。
    assert roi[1] <= cy + 55 < roi[1] + roi[3]


@pytest.mark.parametrize("bundle", ["base", "zh_TW", "ja_JP", "en_US", "pgr_win32", "playcover"])
def test_fixed_quest_route_keeps_daily_rewards_and_cannot_enter_limited_activity(bundle):
    gate_file = "Tool/Daily_Progress.jsonc"
    gate_nodes = jsonc.loads((ROOT / "resource/base/pipeline" / gate_file).read_text(encoding="utf-8"))
    nodes = {**NODES, **gate_nodes}
    if bundle != "base":
        for relpath in ("Collect_Quest.jsonc", gate_file):
            overlay = ROOT / "resource" / bundle / "pipeline" / relpath
            if overlay.exists():
                for name, override in jsonc.loads(overlay.read_text(encoding="utf-8")).items():
                    nodes[name] = {**nodes.get(name, {}), **override}

    entry = nodes["任务"]
    assert entry["next"] == [ADMIT_NODE] and entry["on_error"] == []
    guard = entry["attach"][GUARD_POINTER]
    assert guard == "日常断点_领取任务"
    assert nodes[guard]["recognition"]["param"]["custom_recognition"] == "DailyProgressCheck"
    for name in (ADMIT_NODE, REJECT_NODE):
        gate = nodes[name]
        assert gate["recognition"]["type"] == "DirectHit" and gate.get("enabled", True)
        assert gate["action"] == {"type": "Custom", "param": {"custom_action": "DailyProgressAdmit"}}
        assert gate["next"] == gate["on_error"] == []

    visited, pending = set(), ["任务"]
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        node = nodes.get(name, {})
        # Admit creates these task-local routes only after the ledger read.
        # Failure has no fallback; done reaches the empty task, not the rewards.
        edges = [guard, REJECT_NODE, "空任务"] if name == ADMIT_NODE else node.get("next", []) + node.get("on_error", [])
        for edge in edges:
            target = edge["name"] if isinstance(edge, dict) else re.sub(r"^(?:\[[^]]+\])+", "", edge)
            if target in nodes:
                pending.append(target)
    assert {"逐浪拾光", "前往任务", "领取_逐浪拾光"}.isdisjoint(visited)
    assert {"每周任务", "勤务任务", "每日任务", "一键领取_任务",
            "一键领取_定期", "领取补签卡1", "领取补签卡2", "领取活跃100"} <= visited


def test_missing_assistant_entry_falls_back_to_task_page():
    # 2026-11-26 device evidence: tapping the assistant opens a trust dialogue
    # overlay (random lines, no 交流 button), so 每日助理交流_进入 timed out and
    # the whole task exited through 任务失败优雅退出. The fallback keeps the
    # weekly claim alive by opening the task page instead.
    entry = NODES["每日助理交流_进入"]
    assert entry["on_error"] == ["助理交流入口缺失_转任务", "任务失败优雅退出"]
    # The assistant click itself also fails when the entry never appears, so
    # both nodes keep the same recovery order.
    assert NODES["每日助理交流"]["on_error"] == ["助理交流入口缺失_转任务", "任务失败优雅退出"]
    fallback = NODES["助理交流入口缺失_转任务"]
    assert fallback["recognition"] == {"type": "And", "param": {"all_of": ["主界面_战斗节点"]}}
    assert fallback["action"] == {"type": "DoNothing"}
    assert fallback["next"] == ["任务_领取"]
    assert fallback["focus"] == {"Node.Recognition.Succeeded": "$focus.助理交流入口缺失_转任务"}
    # 任务_领取 must still be able to open the task page from a main screen.
    assert "[JumpBack]打开任务" in NODES["任务_领取"]["next"]


@pytest.mark.parametrize("locale", ["zh_cn", "zh_tw", "en_us", "ja_jp"])
def test_assistant_fallback_focus_is_translated(locale):
    data = jsonc.loads((ROOT / f"i18n/{locale}.json").read_text(encoding="utf-8"))
    assert data["focus.助理交流入口缺失_转任务"].strip()

def test_daily_activity_claim_nodes_rescan_instead_of_finishing_early():
    # 2026-12-19：领完一档就直奔 每日活跃不足返回，会顺手把任务记成完成，
    # 剩下的档（活跃度够高时通常还有）当天不再领取。改成领完回 每日任务 重判：
    # 已领的档由 每日活跃不足奖励已领 先命中并退出，不会原地打转。
    daily = NODES["每日任务"]["next"]
    assert daily.index("每日活跃不足奖励已领") < min(
        daily.index("领取活跃20-39"), daily.index("领取活跃40-59"),
        daily.index("领取活跃60-79"), daily.index("领取活跃80-99"))
    for branch in ("20-39", "40-59", "60-79", "80-99"):
        assert NODES["领取活跃" + branch]["next"] == ["[JumpBack]关闭奖励", "每日任务"], branch
    # 0 档没有宝箱可领，保持「点返回结束」的老路，别让它去面板里空转。
    assert NODES["领取活跃0-19"]["next"] == ["[JumpBack]关闭奖励", "每日活跃不足返回"]
    # 100 档之后就是全领完，路径不变。
    assert NODES["领取活跃100"]["next"] == ["[JumpBack]关闭奖励", "每日活跃宝箱全部已领"]

def test_daily_claim_tail_ends_on_main_screen_when_panel_already_closed():
    # 2026-12-19 真机（15:19:59 → 15:20:20）：每日活跃不足返回 点的是面板左上角返回键，
    # 点完已经在主界面；尾节点仍要求 返回主菜单，OCR 在 ROI 里读到玩家名「是人间白发」，
    # 空转 20 秒判定失败，最后走 任务失败优雅退出。补一个主界面兜底：
    # 面板真的开着时仍然先走 返回主菜单，行为不变。
    tail = NODES["日常完成_领取任务"]["next"]
    assert tail == ["返回主菜单", "主界面_战斗节点"]
    # 兜底必须是只认主界面、不再依赖面板内的返回键。
    shared = jsonc.loads(
        (ROOT / "resource/base/pipeline/Common/Shared_Recognition.jsonc").read_text(encoding="utf-8")
    )
    recognition = shared["主界面_战斗节点"]["recognition"]
    assert recognition["type"] == "OCR"
    assert recognition["param"]["expected"] == "^战斗$"
    assert "next" not in shared["主界面_战斗节点"]


def test_open_task_roi_covers_full_task_tile_label():
    # 2026-12-19 真机：7.0.0 主界面「任务」牌整体左移到 x≈851 起，旧 roi
    # [880,245,100,50] 把「任」裁掉，OCR 只返回「务」（实拍 box [880,258,29,30]），
    # expected「任务」永不命中，任务面板打不开，领取任务 8 秒空转失败。
    # 约束：左边界要容得下整块文字（≤851），右边界不能越过 x≈962 的「战」字，
    # 否则会把 战斗 牌读进来点错入口。
    roi = NODES["打开任务"]["recognition"]["param"]["roi"]
    left, top, width, height = roi
    assert left <= 851
    assert left + width <= 960
    assert top <= 265 and top + height >= 284
    assert NODES["打开任务"]["recognition"]["param"]["expected"] == "任务"
