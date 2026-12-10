"""Single-target runtime entry, continuous combo, and input cleanup regressions."""

from dataclasses import replace

import numpy as np
import pytest

from action.combat.config.inverse_crown_profile import InverseCrownUnavailable
from action.combat.input_control import CombatInputError, CombatInputTimeout
from action.combat.roles import inverse_crown as module
from test_inverse_crown_stationary import observations, setup_role as setup_signal_role, YES
from test_inverse_crown_visual import appearance_frame
from test_support.fakes import TimedFakeJob, make_hit


def setup_role(monkeypatch):
    return setup_signal_role(monkeypatch, signal_consumer=False)


def _downs(controller):
    return [post for post in controller.posts if isinstance(post, tuple)]


def _record_holds(monkeypatch, controller, clock):
    """Record ``[down, up]`` clock times for every contact the controller receives."""
    intervals = []
    down, up = controller.post_touch_down, controller.post_touch_up

    def record_down(*args, **kwargs):
        intervals.append([clock.now])
        return down(*args, **kwargs)

    def record_up(*args, **kwargs):
        intervals[-1].append(clock.now)
        return up(*args, **kwargs)

    monkeypatch.setattr(controller, "post_touch_down", record_down)
    monkeypatch.setattr(controller, "post_touch_up", record_up)
    return intervals


def _debt_frame(lit):
    """720p frame whose debt bar (76..289, rows 62..65) has its first ``lit`` columns red."""
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[62:65, 76:76 + lit] = (50, 70, 180)
    return frame


def _show_frame_from(monkeypatch, controller, clock, frame, at):
    """Every capture at or after ``at`` returns ``frame``."""
    original = controller.post_screencap

    def screencap():
        if clock.now >= at:
            controller.image = frame
        return original()

    monkeypatch.setattr(controller, "post_screencap", screencap)


def _show_debt_after_each_ball_press(monkeypatch, controller, lits):
    """每按完一下球（松手），厄债条换成 ``lits`` 里的下一种点亮列数，最后一种保持不变。"""
    presses = 0
    up, screencap = controller.post_touch_up, controller.post_screencap

    def record_up(*args, **kwargs):
        nonlocal presses
        downs = [post for post in controller.posts if isinstance(post, tuple)]
        if downs and downs[-1][1] == 975:
            presses += 1
        return up(*args, **kwargs)

    def capture():
        controller.image = _debt_frame(lits[min(presses, len(lits) - 1)])
        return screencap()

    monkeypatch.setattr(controller, "post_touch_up", record_up)
    monkeypatch.setattr(controller, "post_screencap", capture)


def test_single_scene_accepts_unknown_account_facts_but_multi_remains_unavailable(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    combat.ensure_strategy_ready()
    combat.ensure_strategy_ready(role)
    assert not context.actions and not controller.touches
    combat.inverse_crown_profile = replace(combat.inverse_crown_profile, scene="multi")
    with pytest.raises(InverseCrownUnavailable, match="strategy_not_ready"):
        combat.ensure_strategy_ready()


def test_single_normal_role_entry_reaches_single_consumer(monkeypatch):
    role, combat, _, _, _ = setup_role(monkeypatch)
    calls = []
    monkeypatch.setattr(combat, "refresh_field_role", lambda _role: False)
    monkeypatch.setattr(role, "_perform_single", lambda: calls.append("single"))
    monkeypatch.setattr(role, "_perform_stationary", lambda: pytest.fail("multi consumer"))
    monkeypatch.setattr(role, "_phase_idle", lambda: pytest.fail("ordinary rotation"))
    role.perform()
    assert calls == ["single"]


def test_other_cage_team_keeps_its_ordinary_role_and_switch_behavior():
    from test_inverse_crown_profile import _combat

    combat = _combat()
    combat.inverse_crown_profile = replace(combat.inverse_crown_profile, scene="single")
    combat.team.current = "B"
    assert not combat.is_inverse_crown_active()
    assert not combat.is_observation_protected()
    assert not combat.is_switch_disabled()
    combat.ensure_strategy_ready(combat.get_current_role())
    combat.team.current = "R"
    assert combat.is_inverse_crown_active() and combat.is_switch_disabled()


def test_stages_follow_the_recorded_order_and_stay_on_field(monkeypatch):
    """用户 11-09 录屏的顺序：先普攻攒球，再一下一下按红／蓝球。

    这里厄债条一直不涨：第一下按 1.5 s，没涨就补 2 s 普攻、下一下按 3 s，再没涨就按到最长 8 s，
    之后一直是「按 8 s＋补普攻」。2026-12-09 囚笼 A 区：上场先按球 3 s，厄债不动，所以普攻在前。
    这里原先断言的是「按球 3 s 紧接长按普攻 4 s」，12-10 上午改成「按住球最长 8 s」。
    """
    role, combat, context, controller, clock = setup_role(monkeypatch)
    controller.image = _debt_frame(0)
    intervals = _record_holds(monkeypatch, controller, clock)
    observations(monkeypatch, role, [{}] * 14)
    holds = module._SINGLE_BALL_HOLDS
    expected = [("攻击", 1105, 500, module._SINGLE_OPENING_ATTACK_SECONDS)]
    for seconds in holds + (holds[-1],):
        expected.append(("长按1号球", 975, 510, seconds))
        expected.append(("攻击", 1105, 500, module._SINGLE_SETTLE_ATTACK_SECONDS))
    ticks = len(expected) + len(holds) + 1  # 每按完一下球，松手后空一拍再看条

    for _ in range(ticks):
        role.do_perform()
        assert role.phase == "prepare" and not role._settlement_pending
        assert combat.input_scope.owned_contact is None and not combat.input_scope.release_pending

    assert _downs(controller) == [("down", x, y) for _, x, y, _ in expected]
    assert controller.posts.count("up") == len(expected)
    for (node, _, _, seconds), (down, released) in zip(expected, intervals):
        if node == "长按1号球":
            # 条一直读不出满：按满这一档的时长照常松手。
            assert seconds <= released - down < seconds + 0.6
        else:
            assert released - down == pytest.approx(seconds, abs=0.05)
    assert role._single_ball_step == len(holds) - 1
    assert role.phase == "prepare" and not context.actions


def test_ball_presses_follow_one_another_while_the_debt_bar_grows(monkeypatch):
    """录屏的按法：厄债条每按一下涨一格，就一直按 1.5 s，中间不补普攻；读满就按大招（键亮没认出来也一样）。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    intervals = _record_holds(monkeypatch, controller, clock)
    infos = []
    monkeypatch.setattr(role.action.logger, "info", lambda fmt, *args: infos.append(fmt % args))
    observations(monkeypatch, role, [{}] * 12)
    _show_debt_after_each_ball_press(monkeypatch, controller, [0, 53, 106, 160, 213])

    for _ in range(9):
        role.do_perform()

    attack, ball, skill = ("down", 1105, 500), ("down", 975, 510), ("down", 1000, 650)
    assert _downs(controller) == [attack, ball, ball, ball, ball, skill]
    short = module._SINGLE_BALL_HOLDS[0]
    assert all(short <= released - down < short + 0.3 for down, released in intervals[1:5])
    assert role._single_ball_step == 0 and role.phase == "ultimate_finish"
    assert [line for line in infos if " ball_press " in line] == [
        "inverse_crown_single ball_press seconds=1.5 debt=0.00->0.25 grew=True next_seconds=1.5",
        "inverse_crown_single ball_press seconds=1.5 debt=0.25->0.50 grew=True next_seconds=1.5",
        "inverse_crown_single ball_press seconds=1.5 debt=0.50->0.75 grew=True next_seconds=1.5",
    ]
    assert any(line.startswith("inverse_crown_single ultimate_start_source=debt_bar") for line in infos)
    assert intervals[-1][1] - intervals[-1][0] == pytest.approx(module._SINGLE_SKILL_HOLD_SECONDS, abs=0.05)
    assert combat.input_scope.owned_contact is None and not context.actions


def test_an_unreadable_debt_bar_falls_back_to_the_long_holds(monkeypatch):
    """不是 720p 布局时读不出厄债条（这里用默认的 2×2 帧）：每按一下都当作没涨，两下之后就退回「长按 8 s＋补普攻」。"""
    role, _, _, controller, clock = setup_role(monkeypatch)
    intervals = _record_holds(monkeypatch, controller, clock)
    infos = []
    monkeypatch.setattr(role.action.logger, "info", lambda fmt, *args: infos.append(fmt % args))
    observations(monkeypatch, role, [{}] * 14)

    for _ in range(13):
        role.do_perform()

    attack, ball = ("down", 1105, 500), ("down", 975, 510)
    assert _downs(controller) == [attack, ball] * 4 + [attack]
    holds = module._SINGLE_BALL_HOLDS
    for seconds, (down, released) in zip(holds + (holds[-1],), intervals[1:8:2]):
        assert seconds <= released - down < seconds + 0.6
    assert role._single_ball_step == len(holds) - 1
    judged = [line for line in infos if " ball_press " in line]
    assert len(judged) == 4 and all("debt=unreadable->unreadable grew=False" in line for line in judged)


def test_long_ball_hold_ends_as_soon_as_the_debt_bar_reads_full(monkeypatch):
    """按到最长那一档（8 s）时，按住期间条读到满就松手，不等最长时间；下一拍条读满就按大招。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    intervals = _record_holds(monkeypatch, controller, clock)
    infos = []
    monkeypatch.setattr(role.action.logger, "info", lambda fmt, *args: infos.append(fmt % args))
    observations(monkeypatch, role, [{}] * 4)
    role._single_ball_step = len(module._SINGLE_BALL_HOLDS) - 1
    role.do_perform()  # opening attacks
    _show_frame_from(monkeypatch, controller, clock, _debt_frame(213), at=clock.now + 1.9)

    role.do_perform()  # ball hold: the bar lights up 1.9 s in

    ball = intervals[-1]
    assert module._SINGLE_BALL_MIN_SECONDS <= ball[1] - ball[0] < 2.2
    assert "inverse_crown_single input=长按1号球 max_ms=8000 ends_with=observed released=true" in infos
    assert role.phase == "prepare" and role._single_stage == "ball_wait"

    role.do_perform()  # the next decision frame reads the full bar: ultimate, no settle attack

    assert _downs(controller) == [("down", 1105, 500), ("down", 975, 510), ("down", 1000, 650)]
    assert intervals[-1][1] - intervals[-1][0] == pytest.approx(module._SINGLE_SKILL_HOLD_SECONDS, abs=0.05)
    assert any(line.startswith("inverse_crown_single ultimate_start_source=debt_bar") for line in infos)
    assert role.phase == "ultimate_finish"
    assert combat.input_scope.owned_contact is None and not context.actions


def test_full_bar_before_any_ball_hold_does_not_start_the_ultimate(monkeypatch):
    """刚上场条就读满（键亮没认出来）时先照录屏打普攻和按球，不凭一条读数就按大招。"""
    role, _, context, controller, _ = setup_role(monkeypatch)
    controller.image = _debt_frame(213)
    observations(monkeypatch, role, [{}])
    role.do_perform()
    assert _downs(controller) == [("down", 1105, 500)] and not context.actions


def test_ready_ultimate_uses_hold_and_waits_for_resource_consumption(monkeypatch):
    role, combat, context, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [
        dict(ultimate_ready=YES),
        dict(resource_appearance="unknown"),
        dict(resource_appearance="full"),
        dict(resource_appearance="empty"),
    ])
    role.do_perform()
    assert role.phase == "ultimate_finish" and clock.now >= 2
    for _ in range(2):
        role.do_perform()
        assert role.phase == "ultimate_finish"
    role.do_perform()
    assert role.phase == "prepare"
    assert [p for p in controller.posts if isinstance(p, tuple)] == [("down", 1000, 650)]
    assert combat.input_scope.owned_contact is None and not context.actions


def _with_dispatch_frame(monkeypatch, *, blue=True):
    role, combat, context, controller, clock = setup_role(monkeypatch)
    geometry = module._SINGLE_ULTIMATE_GEOMETRY
    monkeypatch.setattr(combat, "refresh_field_role", lambda _role: False)
    monkeypatch.setattr(role, "_stationary_visual_geometry", lambda _image: geometry)
    controller.image = appearance_frame(geometry, blue=blue)
    combat.dispatch_frame = combat.input_scope.capture_frame()
    clock.now += 0.693
    controller.image = appearance_frame(geometry, resource="empty")
    controller.posts.clear()
    return role, combat, context, controller, clock


def test_single_dispatch_frame_starts_ultimate_before_the_next_capture(monkeypatch):
    role, combat, _, controller, _ = _with_dispatch_frame(monkeypatch)
    role.perform()
    assert controller.posts[0] == ("down", 1000, 650)
    assert controller.posts[-1] == "up" and controller.posts.count("up") == 1
    assert role.phase == "ultimate_finish" and not combat.input_scope.release_pending
    role.perform()
    assert role.phase == "prepare" and controller.posts.count("up") == 1


def _assert_fell_back_to_the_opening_attack(controller, role, scope):
    """The dispatch frame authorized no skill: the fresh decision posted the opening attack only."""
    assert controller.posts[0] == "capture"
    assert _downs(controller) == [("down", 1105, 500)]
    assert controller.posts[-1] == "up" and controller.posts.count("up") == 1
    assert role.phase == "prepare" and not scope.blocked and not scope.release_pending


def test_single_dispatch_frame_does_not_combine_two_single_positives(monkeypatch):
    role, combat, _, controller, _ = _with_dispatch_frame(monkeypatch, blue=False)
    role.perform()
    _assert_fell_back_to_the_opening_attack(controller, role, combat.input_scope)


def test_unreadable_dispatch_hp_falls_back_to_fresh_strict_hp(monkeypatch):
    from action.combat.core.provider import HpObservation

    role, combat, _, controller, _ = _with_dispatch_frame(monkeypatch)
    image = combat.dispatch_frame
    original = combat.combat_check.read_hp_from_frame

    def read_hp(context, frame):
        if frame is image:
            return HpObservation(None, None, "hp_out_of_range")
        return original(context, frame)

    monkeypatch.setattr(combat.combat_check, "read_hp_from_frame", read_hp)
    role.perform()
    _assert_fell_back_to_the_opening_attack(controller, role, combat.input_scope)


def test_replaced_dispatch_frame_during_hp_read_stops_before_input(monkeypatch):
    role, combat, _, controller, _ = _with_dispatch_frame(monkeypatch)
    original = combat.combat_check.read_hp_from_frame

    def read_hp(context, frame):
        combat.frame = controller.image
        return original(context, frame)

    monkeypatch.setattr(combat.combat_check, "read_hp_from_frame", read_hp)
    with pytest.raises(CombatInputError, match="hp_frame_replaced"):
        role.perform()
    assert controller.posts == [] and combat.input_scope.blocked


@pytest.mark.parametrize("boundary", ["hp", "geometry", "hold_start"])
def test_expired_dispatch_ultimate_falls_back_to_fresh_frame_without_skill(monkeypatch, boundary):
    role, combat, context, controller, clock = _with_dispatch_frame(monkeypatch)
    image = combat.dispatch_frame
    scope = combat.input_scope
    if boundary == "hp":
        original = combat.combat_check.read_hp_from_frame

        def read_hp(ctx, frame):
            if frame is image:
                clock.now += 0.4
            return original(ctx, frame)

        monkeypatch.setattr(combat.combat_check, "read_hp_from_frame", read_hp)
    elif boundary == "geometry":
        def read_geometry(frame):
            if frame is image:
                clock.now += 0.4
            return module._SINGLE_ULTIMATE_GEOMETRY

        monkeypatch.setattr(role, "_stationary_visual_geometry", read_geometry)
    else:
        original = context.get_node_data

        def get_node_data(name):
            if name == "技能":
                clock.now += 0.4
            return original(name)

        monkeypatch.setattr(context, "get_node_data", get_node_data)
    role.perform()
    _assert_fell_back_to_the_opening_attack(controller, role, scope)


def test_unfinished_settlement_never_starts_an_ultimate(monkeypatch):
    role, _, _, controller, _ = setup_role(monkeypatch)
    role._settlement_pending = True
    observations(monkeypatch, role, [dict(ultimate_ready=YES)])
    with pytest.raises(CombatInputError, match="unfinished_single_settlement"):
        role.do_perform()
    assert not controller.touches and role._settlement_pending


def test_public_single_rebuilds_after_two_observed_consumptions(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    observations(monkeypatch, role, [
        {}, dict(ultimate_ready=YES), dict(resource_appearance="full"), dict(resource_appearance="empty"),
        {}, dict(ultimate_ready=YES), dict(resource_appearance="full"), dict(resource_appearance="empty"),
        {},
    ])
    expected_phases = ["prepare", "ultimate_finish", "ultimate_finish", "prepare"] * 2 + ["prepare"]
    for phase in expected_phases:
        role.do_perform()
        assert role.phase == phase and combat.input_scope.owned_contact is None
    attack, skill = ("down", 1105, 500), ("down", 1000, 650)
    assert [p for p in controller.posts if isinstance(p, tuple)] == [attack, skill, attack, skill, attack]
    assert controller.posts.count("up") == 5 and not context.actions


def test_no_ready_signal_replenishes_resource_instead_of_waiting_without_input(monkeypatch):
    role, _, context, controller, _ = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    role.do_perform()
    assert ("down", 1105, 500) in controller.posts
    assert controller.posts[-1] == "up"
    assert role.phase == "prepare" and not context.actions


def test_slow_shared_observation_does_not_block_the_opening_attack(monkeypatch):
    role, combat, _, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    original = combat.observe_hold_state

    def slow_observe(image, **kwargs):
        clock.now += 0.6
        return original(image, **kwargs)

    monkeypatch.setattr(combat, "observe_hold_state", slow_observe)
    role.do_perform()
    assert ("down", 1105, 500) in controller.posts
    assert not combat.input_scope.blocked


def test_prepare_does_not_reread_hp_before_the_first_down(monkeypatch):
    """The decision frame's strict HP read is the only one before Down.

    原先这里量的是点按前的共享观察复用同一帧的血量、不重复 OCR；现在第一下是长按，按下前没有共享观察，
    断言换成「按下之前只读过一次严格血量」，按下之后的逐帧观察照常。
    """
    role, combat, _, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    strict_hp = combat.combat_check.read_hp_from_frame
    strict_reads, shared_reads = [], []

    def read_strict(context, image):
        strict_reads.append(clock.now)
        clock.now += 0.20
        return strict_hp(context, image)

    def read_duplicate(*_):
        shared_reads.append(clock.now)
        clock.now += 0.30
        return 100

    monkeypatch.setattr(combat.combat_check, "read_hp_from_frame", read_strict)
    monkeypatch.setattr(combat.combat_check, "read_current_hp", read_duplicate)
    holds = _record_holds(monkeypatch, controller, clock)
    role.do_perform()

    assert strict_reads == [pytest.approx(0.0)] and holds[0][0] == pytest.approx(0.20)
    assert all(at >= holds[0][0] for at in shared_reads)
    assert controller.posts[:3] == ["capture", "capture", ("down", 1105, 500)]
    assert role.phase == "prepare"


@pytest.mark.parametrize("stale_frame", [True, False])
def test_shared_observation_rereads_hp_without_bound_positive_evidence(monkeypatch, stale_frame):
    from action.combat.core.provider import HpObservation

    _, combat, _, _, _ = setup_role(monkeypatch)
    scope = combat.input_scope
    older_frame = scope.frame_metadata
    scope.capture_frame()
    binding = older_frame if stale_frame else scope.frame_metadata
    hp = HpObservation(100, 100, "alive") if stale_frame else HpObservation(0, 100, "dead")
    fresh_reads = []

    def read_fresh(*_):
        fresh_reads.append(combat.frame)
        return 80

    monkeypatch.setattr(combat.combat_check, "read_current_hp", read_fresh)
    assert not combat.observe_hold_state(combat.frame, same_frame_hp=(binding, hp))
    assert fresh_reads == [combat.frame]


def test_slow_observation_defers_the_stage_and_the_next_frame_starts_it(monkeypatch):
    """观察本身跨过 1 s：这帧不授权输入，顺延到下一帧，不封作用域、不停任务。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    scope = combat.input_scope
    seen = observations(monkeypatch, role, [{}, {}])
    read = role._read_stationary_signals

    def slow_first(image):
        snapshot = read(image)
        if len(seen) == 1:
            clock.now += module._SNAPSHOT_MAX_AGE + 0.01
        return snapshot

    monkeypatch.setattr(role, "_read_stationary_signals", slow_first)
    role.do_perform()
    assert controller.posts == ["capture", "capture"]
    assert role.phase == "prepare" and combat.frame is None and scope.frame_metadata is None
    assert not scope.blocked and not scope.release_pending and context.tasker.stop_requests == 0

    role.do_perform()
    assert seen[1].sequence > seen[0].sequence
    assert _downs(controller) == [("down", 1105, 500)] and controller.posts[-1] == "up"
    assert scope.owned_contact is None and not scope.release_pending
    assert role.phase == "prepare" and not scope.blocked


def test_expired_decision_frames_never_spend_a_budget_into_giving_up(monkeypatch):
    """2026-12-09 囚笼 A、C 区：一帧过期之后准备预算接着耗尽，脚本放弃本场、站桩到结束。

    现在过期的帧只顺延，等帧的时间不计准备预算：连续 40 拍都过期、预算只剩 0.5 s 也不抛错。
    """
    role, combat, context, controller, clock = setup_role(monkeypatch)
    scope = combat.input_scope
    combat._in_combat = True  # the fight is running; the session sets this before it dispatches
    observations(monkeypatch, role, [{}])
    read = role._read_stationary_signals

    def always_slow(image):
        snapshot = read(image)
        clock.now += module._SNAPSHOT_MAX_AGE + 0.01
        return snapshot

    monkeypatch.setattr(role, "_read_stationary_signals", always_slow)
    role._stationary_deadline = clock.now + 0.5
    for _ in range(40):
        role.do_perform()
        assert role.phase == "prepare" and not scope.blocked and context.tasker.stop_requests == 0
    assert not controller.touches and scope.owned_contact is None and not scope.release_pending
    assert role._stationary_deadline > clock.now


@pytest.mark.parametrize("acquire_takes, prepare_budget", [(1.01, 30.0), (1.0, 30.0), (0.6, 0.5)])
def test_stage_start_is_rechecked_after_the_last_synchronous_call(monkeypatch, acquire_takes, prepare_budget):
    """按下前最后一次同步调用（取控制器）跨过开始期限：不发 Down，只顺延；下一拍照常按。

    原先跨过期限会抛开始超时、封掉作用域。长按路径的 Down 还没下发，顺延即可。
    """
    role, combat, context, controller, clock = setup_role(monkeypatch)
    scope = combat.input_scope
    observations(monkeypatch, role, [{}, {}])
    role._single_prepare()
    clock.now = role._stationary_deadline - prepare_budget
    acquire = scope.controller_for_jobs

    def slow():
        if not scope.capture_in_flight:
            clock.now += acquire_takes
        return acquire()

    monkeypatch.setattr(scope, "controller_for_jobs", slow)
    role.do_perform()
    assert controller.posts == ["capture", "capture"] and not controller.touches
    assert role.phase == "prepare" and combat.frame is None and scope.frame_metadata is None
    assert not scope.blocked and context.tasker.stop_requests == 0
    assert scope.owned_contact is None and not scope.release_pending

    monkeypatch.setattr(scope, "controller_for_jobs", acquire)
    role.do_perform()
    assert _downs(controller) == [("down", 1105, 500)] and controller.posts[-1] == "up"
    assert role.phase == "prepare" and not scope.blocked and scope.owned_contact is None


@pytest.mark.parametrize("boundary, reason", [
    ("negative_age", "invalid_or_expired_snapshot"),
    ("replaced_frame", "observation_frame_replaced"),
    ("replaced_retained_frame", "observation_frame_replaced"),
    ("pending_capture", "当前主触点或截图已被占用"),
    ("pending_release", "当前主触点或截图已被占用"),
    ("stopped", "战斗已请求停止"),
])
def test_other_pre_down_failures_are_not_mistaken_for_a_deferral(monkeypatch, boundary, reason):
    """只有「帧过期」才顺延；按下前的其他异常照旧失败，不能被顺延吞掉。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    scope = combat.input_scope
    observations(monkeypatch, role, [{}])
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    read = role._read_stationary_signals

    def disturb(image):
        snapshot = read(image)
        if boundary == "negative_age":
            clock.now = scope.frame_metadata.captured_at - 0.01
        elif boundary == "replaced_frame":
            combat.frame = object()
        elif boundary == "replaced_retained_frame":
            scope.last_frame_metadata = replace(scope.last_frame_metadata)
        elif boundary == "pending_capture":
            scope.capture_in_flight = True
        elif boundary == "pending_release":
            scope.release_pending = True
        elif boundary == "stopped":
            context.tasker.stopping = True
        return snapshot

    monkeypatch.setattr(role, "_read_stationary_signals", disturb)
    with pytest.raises(CombatInputError, match=reason):
        role.do_perform()
    assert controller.posts == ["capture", "capture"] and not controller.touches
    assert role.phase == "recover" and scope.blocked
    # A tasker that is already stopping takes no second stop request.
    assert context.tasker.stop_requests == (0 if boundary == "stopped" else 1)
    assert not warnings


def test_single_slash_signal_skips_that_frame_and_posts_no_down(monkeypatch):
    """The single scene never enters the slash branch, so the slash pixel test has no meaning there.

    2026-12-09 cage A-zone hell: a boss's red effects turned it positive at 12:25:59 and the old
    guard stopped the whole task. The frame now yields to the next observation; either way no Down.
    """
    role, combat, context, controller, _ = setup_role(monkeypatch)
    observed = observations(monkeypatch, role, [dict(slash_phase=YES)])
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))

    role.do_perform()

    assert not warnings and role.phase == "prepare"
    assert controller.posts == ["capture", "capture"]
    # The skipped frame authorized nothing: the next decision must come from a newer frame.
    assert role._stationary_last_sequence < observed[0].sequence
    scope = combat.input_scope
    assert not scope.blocked and not scope.release_pending and context.tasker.stop_requests == 0


def test_new_decision_frame_with_hidden_hud_waits_without_requiring_hp(monkeypatch):
    from action.combat.core import session

    role, combat, context, controller, _ = setup_role(monkeypatch)
    role.phase = "ultimate_finish"
    role._stationary_deadline = 15.0
    combat._last_in_combat_time = session.time.monotonic()
    context.recognition_map["战斗中"] = None
    context.recognition_map["检查血量"] = None
    role.do_perform()
    assert not combat.combat_ui_visible
    assert not combat.input_scope.blocked and not controller.touches
    assert role.phase == "ultimate_finish" and role._stationary_deadline == 15.0


def test_new_decision_frame_with_exit_overlay_finishes_without_requesting_stop(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    role.phase = "ultimate_finish"
    role._stationary_deadline = 15.0
    combat._in_combat = True
    context.recognition_map["检查血量"] = None
    monkeypatch.setattr(combat.combat_check, "match_exit_overlay", lambda *_: True)
    role.do_perform()
    assert not combat._in_combat and combat.out_of_combat_reason == "outer_interface"
    assert not combat.input_scope.blocked and not controller.touches
    assert not combat.input_scope.stop_unconfirmed


def test_prepare_hp_recognition_miss_waits_without_input_or_extending_budget(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    context.recognition_map["检查血量"] = None
    role.do_perform()
    assert not combat.input_scope.blocked and not controller.touches
    deadline = role._stationary_deadline
    role.do_perform()
    assert role._stationary_deadline == deadline and not controller.touches


@pytest.mark.parametrize("reason", ["hp_text_invalid", "hp_recognition_error", "hp_out_of_range"])
def test_single_still_rejects_invalid_hp_and_recognition_errors(monkeypatch, reason):
    from action.combat.core.provider import HpObservation

    role, combat, _, controller, _ = setup_role(monkeypatch)
    monkeypatch.setattr(combat.combat_check, "read_hp_from_frame", lambda *_: HpObservation(None, None, reason))
    with pytest.raises(CombatInputError, match=f"hp_refused:{reason}"):
        role.do_perform()
    assert combat.input_scope.blocked and not controller.touches


def test_ultimate_cinematic_with_pause_icon_but_hidden_hp_waits_and_recovers(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    observations(monkeypatch, role, [dict(ultimate_ready=YES), dict(resource_appearance="empty")])
    role.do_perform()
    assert role.phase == "ultimate_finish"
    hp = context.recognition_map["检查血量"]
    context.recognition_map["检查血量"] = None
    deadline = role._stationary_deadline
    before = list(controller.touches)
    role.do_perform()
    assert combat.combat_ui_visible and not combat.input_scope.blocked
    assert role.phase == "ultimate_finish" and role._stationary_deadline == deadline
    assert controller.touches == before and combat.input_scope.owned_contact is None
    context.recognition_map["检查血量"] = hp
    role.do_perform()
    assert role.phase == "prepare" and controller.touches == before


@pytest.mark.parametrize("reason,pending", [("stopped", False), ("capture_failed", False), ("stopped", True)])
def test_only_external_stop_with_released_input_is_recorded_as_stopped(monkeypatch, reason, pending):
    _, combat, context, _, _ = setup_role(monkeypatch)
    monkeypatch.setattr(combat, "_wait_in_combat", lambda: setattr(combat, "_in_combat", True))
    monkeypatch.setattr(combat, "load_team", lambda: True)
    monkeypatch.setattr(combat, "_check_combat_presence", lambda: "")

    def interrupted():
        context.tasker.stopping = True
        combat.input_scope.request_stop(reason)
        combat.input_scope.release_pending = pending
        raise CombatInputError(reason)

    monkeypatch.setattr(combat, "perform", interrupted)
    if reason == "stopped" and not pending:
        combat.combat_once()
        assert combat.outcome.exit_reason == "stopped"
        assert combat.outcome.callback_status == "COMPLETED"
        assert combat.outcome.exception_type is None
    else:
        with pytest.raises(CombatInputError, match=reason):
            combat.combat_once()
        assert combat.outcome.callback_status == "ERROR"
        assert combat.outcome.exception_type == "CombatInputError"
    assert combat.outcome.cleanup_reason == "input_stop_unconfirmed"


@pytest.mark.parametrize("appearance", ["warm_endpoint", "dark_endpoint", "interior_glow", "white_frame"])
def test_full_resource_endpoint_glow_does_not_accept_gaps_or_screen_flash(appearance):
    """整条红色填充时端点泛白或条内出现白色高光都算满；暗缺口、暗端点、整屏白闪不算。

    2026-12-09 囚笼实战帧：满条左段会变成白色高光，原先「条内别处发白不算满」的规则把这种满条读成 unknown。
    """
    geometry = module._StationaryVisualGeometry(
        (1280, 720), (76, 62, 213, 3), (942, 594, 124, 126), (1004, 657),
    )
    frame = appearance_frame(geometry)
    if appearance == "warm_endpoint":
        frame[62:65, 284:289] = (220, 235, 255)
    elif appearance == "dark_endpoint":
        frame[62:65, 288] = (60, 60, 80)
    elif appearance == "interior_glow":
        frame[62:65, 175:180] = (220, 235, 255)
    else:
        frame[:] = 255
    expected = "unknown" if appearance in {"dark_endpoint", "white_frame"} else "full"
    assert module._stationary_resource_appearance(frame, geometry) == expected


# ---- 2026-12-09 囚笼地狱：大招演出约 4 s 就结束，资源条在实战背景下读不出「空」 ----


def _press_ultimate(monkeypatch, *, appearance):
    role, combat, context, controller, clock = setup_role(monkeypatch)
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    observations(monkeypatch, role, [dict(ultimate_ready=YES)] + [dict(resource_appearance=appearance)] * 8)
    role.do_perform()
    assert role.phase == "ultimate_finish" and not warnings
    return role, combat, context, controller, clock, warnings, clock.now


def test_ultimate_finish_resumes_when_the_bar_stops_reading_full(monkeypatch):
    role, combat, context, controller, clock, warnings, released = _press_ultimate(monkeypatch, appearance="unknown")

    clock.now = released + module._SINGLE_FINISH_RESUME_SECONDS - 0.5
    role.do_perform()
    assert role.phase == "ultimate_finish" and not warnings
    assert _downs(controller) == [("down", 1000, 650)]

    clock.now = released + module._SINGLE_FINISH_RESUME_SECONDS
    role.do_perform()
    assert role.phase == "prepare" and role._single_finish_started is None
    assert len(warnings) == 1
    assert warnings[0].startswith("inverse_crown_single ultimate_finish_wait_bounded resource=unknown elapsed=")
    assert float(warnings[0].rsplit("=", 1)[1].removesuffix("s")) >= module._SINGLE_FINISH_RESUME_SECONDS
    # Waiting posted nothing; the next frame restarts from the opening attacks.
    assert _downs(controller) == [("down", 1000, 650)]
    assert combat.input_scope.owned_contact is None and not context.actions
    role.do_perform()
    assert _downs(controller) == [("down", 1000, 650), ("down", 1105, 500)]
    assert role._single_stage == "ball" and role._single_ball_seconds == 0.0


def test_ultimate_finish_bar_still_full_keeps_waiting_and_empty_still_counts_as_consumed(monkeypatch):
    role, combat, _, controller, clock = setup_role(monkeypatch)
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    observations(monkeypatch, role, [
        dict(ultimate_ready=YES), dict(resource_appearance="full"),
        dict(resource_appearance="full"), dict(resource_appearance="empty"),
    ])
    role.do_perform()
    released = clock.now
    for _ in range(2):
        clock.now = released + module._SINGLE_FINISH_RESUME_SECONDS + 1
        role.do_perform()
        assert role.phase == "ultimate_finish" and not warnings
    assert _downs(controller) == [("down", 1000, 650)]

    role.do_perform()
    assert role.phase == "prepare" and not warnings
    assert _downs(controller) == [("down", 1000, 650)]


def test_ultimate_finish_without_a_press_never_resumes_on_an_unclear_bar(monkeypatch):
    role, combat, _, controller, clock, warnings, released = _press_ultimate(monkeypatch, appearance="unknown")
    # A role already in the stage (not the press that set the marker) keeps the old rule until the
    # stage's 45 s bound: only a bar that reads empty leaves the stage earlier.
    role._single_finish_started = None
    clock.now = released + module._SINGLE_FINISH_RESUME_SECONDS + 1
    role.do_perform()
    assert role.phase == "ultimate_finish" and not warnings
    assert _downs(controller) == [("down", 1000, 650)]


# ---- 2026-12-09 囚笼第二场：结算页落在长按里，长按失败顺手停了整条任务 ----


def _hold_with_shared_observation(monkeypatch, *, reason):
    role, combat, context, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))

    def shared_observe(_image):
        combat.out_of_combat_reason = reason
        return True

    monkeypatch.setattr(combat, "observe_hold_state", shared_observe)
    return role, combat, context, controller, warnings


def test_battle_ending_inside_a_hold_releases_it_and_ends_the_fight_normally(monkeypatch):
    role, combat, context, controller, warnings = _hold_with_shared_observation(monkeypatch, reason="outer_interface")
    role.do_perform()  # returns: the session's own loop now sees the result page and exits
    assert combat._hold_yielded and combat.out_of_combat_reason == "outer_interface"
    assert not combat.input_scope.blocked and combat.input_scope.owned_contact is None
    assert not combat.input_scope.release_pending and not combat.input_scope.stop_unconfirmed
    # One contact (the opening attack), released; nothing asked the task to stop.
    assert _downs(controller) == [("down", 1105, 500)]
    assert controller.posts.count("up") == 1
    assert context.tasker.stop_requests == 0 and not warnings
    assert role.phase == "prepare"


def test_standing_character_falling_inside_a_hold_switches_to_watching(monkeypatch):
    role, combat, context, controller, _ = _hold_with_shared_observation(monkeypatch, reason="")
    monkeypatch.setattr(combat, "observe_hold_state", lambda _image: False)
    warnings = []
    monkeypatch.setattr(combat.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    combat._standing_confirmed = True
    combat._hp_zero_since = 1.0  # the first zero read arrives while the opening attack is held down
    role.do_perform()
    assert combat._hold_yielded and combat._standing_replaced
    assert warnings == ["逆冕已不在场上（血量读数为 0），本场不再输入，等战斗结束"]
    assert _downs(controller) == [("down", 1105, 500)]
    assert controller.posts.count("up") == 1
    assert not combat.input_scope.blocked and context.tasker.stop_requests == 0


def test_a_stop_request_inside_a_hold_still_stops_everything(monkeypatch):
    role, combat, context, controller, _ = _hold_with_shared_observation(monkeypatch, reason="stopped")
    with pytest.raises(CombatInputError, match="共享观察确认停止主输入"):
        role.do_perform()
    assert not combat._hold_yielded
    assert combat.input_scope.blocked and context.tasker.stop_requests == 1
    assert _downs(controller) == [("down", 1105, 500)] and controller.posts.count("up") == 1


def test_zero_hp_inside_a_hold_without_a_confirmed_standing_character_still_stops(monkeypatch):
    role, combat, context, controller, _ = _hold_with_shared_observation(monkeypatch, reason="")
    monkeypatch.setattr(combat, "observe_hold_state", lambda _image: False)
    combat._hp_zero_since = 1.0
    with pytest.raises(CombatInputError, match="inverse_crown:hp_zero"):
        role.do_perform()
    assert not combat._hold_yielded and not combat._standing_replaced
    assert context.tasker.stop_requests == 1 and controller.posts.count("up") == 1
