"""Native daily completion: real color checks, synthetic pages, no device input."""

from pathlib import Path

import json
import numpy as np
import pytest
from maa.controller import CustomController
from maa.custom_recognition import CustomRecognition
from maa.resource import Resource
from maa.tasker import Tasker

from action.basics import daily_progress as dp
from action.basics.ClickAnchor import ClickAnchor
from action.basics.Post_Stop import PostStop
from test_support.daily_progress import register_daily_progress
from test_support.native_lifecycle import stop_and_wait_idle


ROOT = Path(__file__).resolve().parents[2]
CHEST_X = (621, 754, 887, 1020, 1154)
TIERS = {"0-19": (0, 19), "20-39": (20, 39), "40-59": (40, 59),
         "60-79": (60, 79), "80-99": (80, 99), "100": (100, 200)}


def _trace(tasker, job):
    """失败时的现场：任务状态加节点名；拿不到详情（任务异常结束）也不让断言消息自己再抛。"""
    detail = job.get()
    return job.status, None if detail is None else [tasker.get_node_detail(i).name for i in detail.node_id_list]


def native_resource(tmp_path, language="base"):
    Tasker.set_log_dir(tmp_path / "native")
    Tasker.set_debug_mode(False)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.set_cpu()
    assert resource.post_bundle(ROOT / "resource/base").wait().succeeded
    if language != "base":
        assert resource.post_bundle(ROOT / "resource" / language).wait().succeeded
    # v3.14.23 起「停止任务」节点改用 Custom/PostStop，原生测试需注册与生产一致的动作。
    assert resource.register_custom_action("PostStop", PostStop())
    return resource


class MemoryController(CustomController):
    def connect(self): return True
    def request_uuid(self): return "daily-activity-regression"
    def get_features(self): return 0
    def screencap(self): return np.zeros((720, 1280, 3), np.uint8)


def predicate(name):
    return {"recognition": {"type": "Custom", "param": {"custom_recognition": name}}}


@pytest.mark.parametrize("home,counter", [(True, True), (True, False), (False, True), (False, False)])
def test_stamina_entry_requires_home_and_same_frame_counter(tmp_path, home, counter):
    clicks = []

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "主界面_战斗节点" and home:
                return (990, 258, 120, 100)
            if argv.node_name == "拟战_主页血清数量" and counter:
                return (920, 60, 60, 30)
            if argv.node_name == "拟战_需补血清" and counter:
                return (920, 60, 60, 30)
            return None

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("DailyStaminaPage", Page())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    overrides = {name: predicate("DailyStaminaPage")
                 for name in ("主界面_战斗节点", "拟战_主页血清数量", "拟战_需补血清")}
    overrides["吃体力药"] = {"next": [], "on_error": [], "pre_delay": 0, "post_delay": 0, "timeout": 100}
    try:
        job = tasker.post_task("吃体力药", overrides).wait()
        assert job.succeeded is (home and counter)
        assert len(clicks) == int(home and counter)
        for x, y in clicks:
            assert 920 <= x < 980 and 60 <= y < 90
    finally:
        stop_and_wait_idle(tasker)


def test_stamina_entry_skips_the_serum_page_when_one_battle_is_affordable(tmp_path):
    # 2026-11-27 05:09 真机：血清 39/240 仍被 吃体力药 拉去开血清页并用掉一个 60 毫升包。
    # 门槛命中时（血清 <30）才允许点；这里反过来喂「够一场」的帧，必须零点击。
    clicks = []

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "主界面_战斗节点":
                return (990, 258, 120, 100)
            if argv.node_name == "拟战_主页血清数量":
                return (920, 60, 60, 30)
            return None

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("DailyStaminaPage", Page())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    overrides = {name: predicate("DailyStaminaPage")
                 for name in ("主界面_战斗节点", "拟战_主页血清数量", "拟战_需补血清")}
    overrides["吃体力药"] = {"next": [], "on_error": [], "pre_delay": 0, "post_delay": 0, "timeout": 100}
    try:
        job = tasker.post_task("吃体力药", overrides).wait()
        assert job.failed
        assert clicks == []
    finally:
        stop_and_wait_idle(tasker)


def test_stamina_usage_keeps_existing_switch_and_never_enters_black_card_purchase():
    task = json.loads((ROOT / "tasks/拟战场域.json").read_text(encoding="utf-8"))
    cases = {case["name"]: case["pipeline_override"]
             for case in task["option"]["使用临期体力"]["cases"]}
    for overrides in cases.values():
        assert "拟战场域" not in overrides and dp.ADMIT_NODE not in overrides
    yes = cases["Yes"]["日常断点_拟战场域"]["next"]
    no = cases["No"]["日常断点_拟战场域"]["next"]
    assert no[0] == "拟战场域_作战任务"
    assert "吃体力药" not in no
    assert yes == ["吃体力药", *no]
    import jsonc
    nodes = jsonc.loads((ROOT / "resource/base/pipeline/daily_battle/Stamina.jsonc").read_text(encoding="utf-8"))
    assert nodes["无体力药"]["next"] == ["退出血清界面"]
    assert nodes["无体力药"].get("action", {"type": "DoNothing"})["type"] == "DoNothing"


@pytest.mark.parametrize("choice,work", [("Yes", "吃体力药"), ("No", "拟战场域_作战任务")])
def test_stamina_case_routes_through_admission_before_any_work(tmp_path, monkeypatch, choice, work):
    entry, guard = "拟战场域", "日常断点_拟战场域"
    task = json.loads((ROOT / "tasks/拟战场域.json").read_text(encoding="utf-8"))
    patch = next(case["pipeline_override"] for case in task["option"]["使用临期体力"]["cases"]
                 if case["name"] == choice)
    # Both candidate destinations are recognizable; only the actual case order
    # should decide which is tried. Neither test route sends a use/purchase input.
    for name in ("吃体力药", "拟战场域_作战任务"):
        patch[name] = {"recognition": "DirectHit", "action": "DoNothing", "next": [],
                       "pre_delay": 0, "post_delay": 0}
    ledger = tmp_path / "daily-progress.json"
    resource, controller, tasker = native_resource(tmp_path, "ja_JP"), MemoryController(), Tasker()
    register_daily_progress(resource, monkeypatch, ledger)
    assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)
    try:
        ledger.write_bytes(b"\xff broken")
        bad = tasker.post_task(entry, patch).wait()
        assert bad.failed
        assert [tasker.get_node_detail(i).name for i in bad.get().node_id_list] == [entry, dp.ADMIT_NODE]
        assert ledger.read_bytes() == b"\xff broken"
        dp.write_ledger({"version": 1, "entries": {}}, ledger)
        good = tasker.post_task(entry, patch).wait()
        assert good.succeeded
        assert [tasker.get_node_detail(i).name for i in good.get().node_id_list] == [entry, dp.ADMIT_NODE, guard, work]
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize("opener", ["打开邮件_圖片", "打开邮件_文字"])
def test_japanese_mail_keeps_its_navigation_behind_admission(tmp_path, monkeypatch, opener):
    task = json.loads((ROOT / "tasks/领取邮件.json").read_text(encoding="utf-8"))["task"][0]
    entry, guard = task["entry"], "日常断点_领取邮件"
    clicks = []

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            if not clicks and argv.node_name == opener:
                return (130, 410, 50, 50)
            if len(clicks) == 1 and argv.node_name == "领取全部":
                return (212, 612, 207, 55)
            return None

    ledger = tmp_path / "daily-progress.json"
    resource, controller, tasker = native_resource(tmp_path, "ja_JP"), Controller(), Tasker()
    register_daily_progress(resource, monkeypatch, ledger)
    assert resource.register_custom_recognition("JapaneseMailPage", Page())
    assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)
    patch = {name: {**predicate("JapaneseMailPage"), "pre_delay": 0, "post_delay": 0}
             for name in ("打开邮件_圖片", "打开邮件_文字", "领取全部")}
    patch["领取全部"]["next"] = []
    patch[guard] = {"timeout": 300, "rate_limit": 0}
    try:
        ledger.write_bytes(b"\xff broken")
        bad = tasker.post_task(entry, patch).wait()
        assert not clicks, clicks
        assert bad.failed and [tasker.get_node_detail(i).name for i in bad.get().node_id_list] == [entry, dp.ADMIT_NODE]
        assert ledger.read_bytes() == b"\xff broken"
        dp.write_ledger({"version": 1, "entries": {}}, ledger)
        good = tasker.post_task(entry, patch).wait()
        names = [tasker.get_node_detail(i).name for i in good.get().node_id_list]
        assert good.succeeded and names == [entry, dp.ADMIT_NODE, guard, opener, "领取全部"]
        assert len(clicks) == 2 and not dp.is_done("领取邮件", path=ledger)
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize("home,arrow", [(True, True), (True, False), (False, True), (False, False)])
def test_compact_menu_expansion_requires_same_frame_home_and_arrow(tmp_path, home, arrow):
    clicks = []

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            if argv.node_name == "主界面_战斗节点" and home:
                return (1000, 330, 130, 80)
            if argv.node_name == "切换主界面状态_按钮" and arrow:
                return (1140, 490, 35, 30)
            return None

    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("CompactHome", Page())
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task("切换主界面状态", {
            "主界面_战斗节点": predicate("CompactHome"),
            "切换主界面状态_按钮": predicate("CompactHome"),
            "切换主界面状态": {"next": [], "on_error": [], "pre_delay": 0, "post_delay": 0},
        }).wait()
        assert job.succeeded is (home and arrow)
        assert len(clicks) == int(home and arrow)
        assert all(1140 <= x < 1175 and 490 <= y < 520 for x, y in clicks)
    finally:
        stop_and_wait_idle(tasker)


# 完成有两条路：五档宝箱全领（每日活跃宝箱全部已领）与「当前档领完就没了」
# （每日活跃不足返回）。7.0.0 起后者也按正常领完收尾，不再报任务失败——真机
# 2026-12-19 复跑就是这个走向（任务面板左上角常驻「主界面」返回键）。
@pytest.mark.parametrize("value,claimed,collects,outcome,claim_works", [
    (0, (), 0, "shortfall", True),
    (50, (), 1, "shortfall", True),
    (50, (0, 1), 0, "shortfall", True),
    (50, (0, 1, 2, 3, 4), 0, "shortfall", True),
    (99, (), 1, "shortfall", True),
    (100, (), 1, "all-claimed", True),
    (130, (0, 1), 1, "all-claimed", True),
    (200, (0, 1, 2, 3, 4), 0, "all-claimed", True),
    (100, (0, 1, 2, 3), 1, "incomplete", False),
])
def test_reward_completion_requires_score_and_all_five_claimed(
        tmp_path, monkeypatch, value, claimed, collects, outcome, claim_works):
    state = {"page": "daily", "claimed": set(claimed), "collections": 0, "home": [], "clicks": []}

    class Controller(MemoryController):
        def screencap(self):
            frame = super().screencap()
            if state["page"] == "daily":
                for index in state["claimed"]:
                    x = CHEST_X[index]
                    frame[621:651, x-15:x+15] = (0, 255, 0)
            return frame

        def click(self, x, y):
            state["clicks"].append((x, y))
            # 新流程用 Click 默认随机点：识别框取「目标XX」OCR 框，再 target_offset
            # [0,-55,0,0]，落点在宝箱中心附近 100x50 的矩形内，不再固定 y=638。
            chest = next(
                (index for index, cx in enumerate(CHEST_X)
                 if cx - 50 <= x < cx + 50 and 613 <= y < 663),
                None,
            )
            if chest is not None:
                assert state["page"] == "daily"
                state["collections"] += 1
                if claim_works:
                    state["claimed"].update(i for i in range(5) if value >= (i+1)*20)
                    state["page"] = "reward"
            elif (x, y) == (446, 30):
                assert state["page"] == "reward"
                state["page"] = "daily"
            else:
                state["home"].append((x, y))
                state["page"] = "home"
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            name = argv.node_name
            if name == "关闭奖励":
                return (400, 20, 30, 30) if state["page"] == "reward" else None
            if name == "主界面_战斗节点":
                # 短差路径点完面板返回键就已经在主界面：这一层必须能认出来，
                # 否则 日常完成_领取任务 的 next 走空、整条任务落进失败兜底。
                return (990, 258, 126, 96) if state["page"] == "home" else None
            if state["page"] != "daily":
                return None
            if name in {"每日任务", "返回主菜单_文字"}:
                return (245, 20, 70, 35)
            if name.startswith("领取活跃"):
                branch = name.removeprefix("领取活跃")
                minimum, maximum = TIERS[branch]
                if not (minimum <= value <= maximum):
                    return None
                if branch == "0-19":
                    return (245, 20, 70, 35)
                # 生产流程取「目标XX」OCR 框中心再向上偏移 55 像素点宝箱；
                # 这里直接给「目标XX」标签框，中心 (CHEST_X, 693) → 偏移后 (CHEST_X, 638)。
                chest_x = CHEST_X[list(TIERS).index(branch) - 1]
                return (chest_x - 50, 668, 100, 50)
            return None

    ledger = tmp_path / "daily-progress.json"
    resource = native_resource(tmp_path)
    assert resource.register_custom_recognition("DailyRewardPage", Page())
    assert resource.register_custom_action("ClickAnchor", ClickAnchor())
    register_daily_progress(resource, monkeypatch, ledger)
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    overrides = {name: predicate("DailyRewardPage") for name in (
        "每日任务", "返回主菜单_文字", "关闭奖励", "一键领取_任务", "主界面_战斗节点",
        *("领取活跃"+tier for tier in TIERS))}
    # Begin on the synthetic daily page, but use the actual entry/admission and
    # Mark before validating the reward flow. Only omit the unrelated navigation.
    overrides["日常断点_领取任务"] = {"next": ["每日任务"]}
    overrides["每日任务"].update(action="DoNothing", pre_delay=0, post_delay=0)
    overrides["返回主菜单"] = {"next": [], "post_delay": 0}
    overrides["任务失败优雅退出"] = {"next": [], "on_error": []}
    for name in [*("领取活跃"+tier for tier in TIERS), "每日活跃不足返回", "关闭奖励"]:
        overrides.setdefault(name, {}).update(pre_delay=0, post_delay=0, timeout=250, rate_limit=0,
                                             post_wait_freezes={"time": 0})
    try:
        job = tasker.post_task("任务", overrides).wait()
        # 2026-11-26 16:17 全量回归里入场测试的四个语言参数偶发同时 job.succeeded 为假；失败时把状态和节点名留下。
        assert job.succeeded, _trace(tasker, job)
        names = [tasker.get_node_detail(i).name for i in job.get().node_id_list]
        assert names[:4] == ["任务", dp.ADMIT_NODE, "日常断点_领取任务", "每日任务"]
        assert ("任务失败优雅退出" not in names) is (outcome != "incomplete"), (outcome, " | ".join(names))
        assert ("每日活跃宝箱全部已领" in names) is (outcome == "all-claimed"), (outcome, " | ".join(names))
        assert ("每日活跃不足返回" in names) is (outcome == "shortfall"), (outcome, " | ".join(names))
        assert ("日常完成_领取任务" in names) is (outcome != "incomplete"), (outcome, " | ".join(names))
        assert dp.is_done("领取任务", path=ledger) is (outcome != "incomplete")
        assert state["collections"] == collects, state["clicks"]
        # 两条完成路径都从任务面板点返回：短差路走标签框内的普通点击，
        # 全领路走 ClickAnchor right（上游 v3.14.23 起带 x=-20 左移），所以分别校验点击落点。
        assert all(245 <= x < 316 and 20 <= y < 55 for x, y in state["home"]), state["home"]
        if outcome == "all-claimed":
            assert (295, 37) in state["home"], state["home"]
    finally:
        stop_and_wait_idle(tasker)


@pytest.mark.parametrize("language", ["base", "zh_TW", "ja_JP", "en_US"])
@pytest.mark.parametrize("menu_appears,profile_opens", [(True, True), (False, False), (True, False)])
def test_task_entry_requires_assistant_menu_and_profile_before_claiming(
        tmp_path, monkeypatch, language, menu_appears, profile_opens):
    clicks = []
    state = {"page": "home"}

    class Controller(MemoryController):
        def click(self, x, y):
            clicks.append((x, y))
            if (x, y) == (620, 150):
                assert state["page"] == "home"
                if menu_appears:
                    state["page"] = "menu"
            elif 460 <= x < 520 and 270 <= y < 305:
                assert state["page"] == "menu"
                state["page"] = "profile" if profile_opens else "home"
            elif 75 <= x < 105 and 20 <= y < 50:
                assert state["page"] == "profile"
                state["page"] = "home"
            else:
                raise AssertionError((x, y, state))
            return True

    class Home(CustomRecognition):
        def analyze(self, context, argv):
            name = argv.node_name
            if name == "主界面_战斗节点" and state["page"] in {"home", "menu"}:
                return (990, 258, 120, 100)
            if name == "每日助理交流_入口文字" and state["page"] == "menu":
                return (460, 270, 60, 35)
            if name == "每日助理交流_档案文字" and state["page"] == "profile":
                return (810, 90, 100, 30)
            if name == "返回" and state["page"] == "profile":
                return (75, 20, 30, 30)
            return None

    resource = native_resource(tmp_path, language)
    assert resource.register_custom_recognition("DailyAssistantHome", Home())
    register_daily_progress(resource, monkeypatch, tmp_path / "daily-progress.json")
    controller = Controller()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    try:
        overrides = {name: predicate("DailyAssistantHome") for name in (
            "主界面_战斗节点", "每日助理交流_入口文字", "每日助理交流_档案文字", "返回")}
        for name in ("每日助理交流", "每日助理交流_进入", "每日助理交流_完成返回"):
            overrides[name] = {"pre_delay": 0, "post_delay": 0, "timeout": 150, "rate_limit": 0}
        overrides["任务_领取"] = {"next": [], "pre_delay": 0, "post_delay": 0}
        overrides["任务失败优雅退出"] = {"next": [], "on_error": []}
        job = tasker.post_task("任务", overrides).wait()
        # 2026-11-26 16:17 全量回归里入场测试的四个语言参数偶发同时 job.succeeded 为假；失败时把状态和节点名留下。
        assert job.succeeded, _trace(tasker, job)
        names = [tasker.get_node_detail(i).name for i in job.get().node_id_list]
        assert names[:3] == ["任务", dp.ADMIT_NODE, "日常断点_领取任务"]
        assert "空任务" not in names
        completed = menu_appears and profile_opens
        # 2026-11-26 device evidence: tapping the assistant opens a trust
        # dialogue instead of a 交流 page, so the profile never opens. The
        # claim step now skips 交流 and opens the task page instead of
        # aborting the whole task.
        assert "任务_领取" in names
        assert ("每日助理交流_完成返回" in names) is completed
        assert ("助理交流入口缺失_转任务" in names) is not completed
        assert "任务失败优雅退出" not in names
        assert clicks[0] == (620, 150)
        assert len(clicks) == 1 + int(menu_appears) + int(completed)
        if completed:
            assert names == ["任务", dp.ADMIT_NODE, "日常断点_领取任务", "每日助理交流",
                             "每日助理交流_进入", "每日助理交流_完成返回", "任务_领取"]
    finally:
        stop_and_wait_idle(tasker)
