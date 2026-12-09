"""A failed InverseCrown stage gives up its battle's input instead of stopping the whole task.

2026-12-09 cage A-zone hell: three fights stopped the daily at three different script errors (identity
rejected after a death, a hold that saw the battle end, a slash pixel test turned positive by boss effects).
The single-target scene now ends its own input, watches until the fight is over and lets the pipeline go on.
Every other mode keeps the old contract.
"""

from types import SimpleNamespace

import pytest

from action.combat.config.inverse_crown_profile import InverseCrownProfile, InverseCrownUnavailable
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.input_control import CombatInputError
from test_inverse_crown_stationary import setup_role as setup_signal_role
from test_support.fakes import FakeContext, make_hit


def _combat(scene):
    return CombatTask(
        FakeContext(), CombatCheck(),
        inverse_crown_profile=InverseCrownProfile(enabled=True, scene=scene),
    )


def _loop(monkeypatch, *, scene="single", confirmed=True):
    """One real combat loop with the entry replaced: each frame advances a fake clock by one second."""
    combat = _combat(scene)
    clock = [100.0]
    frames = []
    monkeypatch.setattr("action.combat.core.session.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(combat, "ensure_strategy_ready", lambda: None)
    monkeypatch.setattr(combat, "_wait_in_combat", lambda: setattr(combat, "_in_combat", True))
    monkeypatch.setattr(combat, "load_team", lambda: True)
    monkeypatch.setattr(combat, "can_switch", lambda: False)
    monkeypatch.setattr(combat, "switch_cooldown_remaining", lambda: 0.0)
    monkeypatch.setattr(combat.combat_check, "combat_end_condition", lambda *_: False)
    monkeypatch.setattr(combat.combat_check, "on_combat_check", lambda *_: True)

    hud = {"hit": make_hit()}

    def capture():
        frames.append(clock[0])
        clock[0] += 1.0
        assert len(frames) < 80, "the loop did not end"
        if len(frames) >= 10:
            hud["hit"] = None  # the result page replaces the HUD
            combat.context.recognition_map["战斗中"] = None
        return None

    monkeypatch.setattr(combat, "_capture_frame", capture)
    combat._standing_confirmed = confirmed
    hp = make_hit()
    hp.best_result.text = "100/100"
    combat.context.recognition_map["检查血量"] = hp
    combat.context.recognition_map["战斗中"] = hud["hit"]
    return combat, clock, frames


def _failing_role(combat, calls, *, error=None, stop=False):
    """The standing character's next stage fails: the scope is failed, then the error is raised."""

    def perform():
        calls.append(1)
        if stop:
            combat.input_scope.request_stop("stopped")
            combat.context.tasker.stopping = True
        elif error is None:
            combat.input_scope.fail("inverse_crown:prepare_budget_exhausted")
        raise error or CombatInputError(
            combat.input_scope.failure_reason or "inverse_crown:prepare_budget_exhausted"
        )

    combat.get_current_role = lambda: SimpleNamespace(
        cls_name="InverseCrown", requested_cls_name="InverseCrown", color="B", phase="prepare",
        perform=perform, is_input_protected=lambda: True, action=None,
    )


@pytest.mark.parametrize("scene, allowed", [("single", True), ("multi", False), ("unknown", False)])
def test_only_the_single_scene_lets_a_failed_stage_give_up_its_battle(scene, allowed):
    assert _combat(scene).input_scope.give_up_battle is allowed


def test_the_roguelike_identity_guard_keeps_stopping_the_task():
    combat = CombatTask(
        FakeContext(), CombatCheck(), roguelike3_identity_required=True,
        inverse_crown_profile=InverseCrownProfile(enabled=True, scene="single"),
    )
    assert combat.input_scope.give_up_battle is False


@pytest.mark.parametrize("give_up, stops", [(True, 0), (False, 1)])
def test_scope_failure_with_nothing_held(give_up, stops):
    combat = _combat("single")
    scope, tasker = combat.input_scope, combat.context.tasker
    scope.give_up_battle = give_up

    scope.fail("inverse_crown:prepare_budget_exhausted")

    assert scope.blocked and scope.failure_reason == "inverse_crown:prepare_budget_exhausted"
    assert tasker.stop_requests == stops
    assert scope.stop_unconfirmed is (not give_up)


@pytest.mark.parametrize("held", [False, True])
def test_controller_trouble_still_stops_the_task_at_once(held):
    combat = _combat("single")
    scope, tasker = combat.input_scope, combat.context.tasker
    if held:
        scope.owned_contact = 0
        scope.release_pending = True

    scope.fail("capture_failed: controller disconnected", hard=True)
    scope._settle_failure()

    assert scope.blocked and tasker.stop_requests == 1


def test_a_failure_left_with_an_unreleased_contact_stops_once_settled():
    combat = _combat("single")
    scope, tasker = combat.input_scope, combat.context.tasker
    scope.give_up_battle = True
    scope.owned_contact = 0
    scope.release_pending = True

    scope.fail("release_unconfirmed: up failed")  # deferred for the caller's release
    assert tasker.stop_requests == 0
    scope._settle_failure()  # the release did not succeed: nothing may keep running
    assert tasker.stop_requests == 1 and scope.stop_unconfirmed


@pytest.mark.parametrize("give_up, stops", [(True, 0), (False, 1)])
def test_a_failure_inside_a_hold_is_settled_after_the_contact_is_released(monkeypatch, give_up, stops):
    role, combat, context, controller, _ = setup_signal_role(monkeypatch, signal_consumer=False)
    scope = combat.input_scope
    scope.give_up_battle = give_up
    before = len(controller.posts)

    def observe(_image):
        raise RuntimeError("observer broke while the contact was down")

    with pytest.raises(RuntimeError, match="observer broke"):
        scope.hold_semantic("攻击", duration=0.3, observe=observe)

    assert controller.posts[before:] == [("down", 1105, 500), "capture", "up"]
    assert scope.blocked and scope.owned_contact is None and not scope.release_pending
    assert context.tasker.stop_requests == stops


def test_a_hold_whose_release_fails_still_stops_the_task_even_when_giving_up(monkeypatch):
    role, combat, context, controller, _ = setup_signal_role(monkeypatch, signal_consumer=False)
    scope = combat.input_scope
    scope.give_up_battle = True
    controller.up_success = False

    def observe(_image):
        raise RuntimeError("observer broke while the contact was down")

    with pytest.raises(RuntimeError):
        scope.hold_semantic("攻击", duration=0.3, observe=observe)

    assert scope.release_pending and context.tasker.stop_requests == 1


def test_a_failed_stage_gives_up_the_battle_and_watches_until_the_result_page(monkeypatch):
    combat, clock, frames = _loop(monkeypatch)
    scope_before = combat.input_scope
    calls = []
    _failing_role(combat, calls)
    warnings = []
    monkeypatch.setattr(combat.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))

    combat.combat_once()

    assert calls == [1]  # the failing stage ran once; no later frame reached the role
    assert warnings == ["逆冕脚本放弃本场输入（inverse_crown:prepare_budget_exhausted），只观察到战斗结束"]
    assert scope_before.closed and combat.input_scope is not scope_before
    assert combat.context.tasker.stop_requests == 0 and combat.context.actions == []
    outcome = combat.outcome
    assert outcome.exit_reason == "combat_ui_lost"
    assert outcome.callback_status == "COMPLETED"
    assert outcome.exception_type is None and outcome.cleanup_reason is None
    assert outcome.field_identity == "gave_up" and combat._gave_up_reason is None


def test_giving_up_waits_for_the_result_page_and_not_for_zero_hp(monkeypatch):
    combat, clock, frames = _loop(monkeypatch)
    calls = []
    _failing_role(combat, calls)
    monkeypatch.setattr(combat.logger, "warning", lambda fmt, *args: None)
    hp = combat.context.recognition_map["检查血量"]
    zero_seen_while_watching = []

    def capture():
        frames.append(clock[0])
        clock[0] += 1.0
        assert len(frames) < 80, "the loop did not end"
        if calls:  # the stage has failed: the whole team goes down from here on, HUD still up
            hp.best_result.text = "0/100"
            zero_seen_while_watching.append(combat._hp_zero_since)
        if len(frames) >= 9:
            combat.context.recognition_map["战斗中"] = None  # the result page replaces the HUD
        return None

    monkeypatch.setattr(combat, "_capture_frame", capture)
    combat.combat_once()

    assert len(zero_seen_while_watching) >= 14  # far longer than the five-second zero-HP exit
    assert not any(zero_seen_while_watching)
    assert combat.outcome.exit_reason == "combat_ui_lost"
    assert combat.outcome.callback_status == "COMPLETED" and calls == [1]


def test_a_stop_request_from_the_ui_inside_the_failed_stage_still_stops(monkeypatch):
    combat, clock, frames = _loop(monkeypatch)
    _failing_role(combat, [], stop=True)

    combat.combat_once()

    assert combat.outcome.exit_reason == "stopped"
    assert combat.context.tasker.stop_requests == 1 and not combat.context.actions


def test_other_scenes_keep_stopping_the_task_on_a_failed_stage(monkeypatch):
    combat, clock, frames = _loop(monkeypatch, scene="multi")
    _failing_role(combat, [])

    with pytest.raises(CombatInputError, match="prepare_budget_exhausted"):
        combat.combat_once()

    assert combat.context.tasker.stop_requests == 1
    assert combat.outcome.exit_reason == "exception"
    assert combat.outcome.callback_status == "ERROR"


def test_a_battle_that_never_confirmed_the_standing_character_is_not_adopted(monkeypatch):
    combat, clock, frames = _loop(monkeypatch, confirmed=False)
    _failing_role(combat, [])

    with pytest.raises(CombatInputError, match="prepare_budget_exhausted"):
        combat.combat_once()

    assert combat.outcome.exit_reason == "exception"
    assert combat.outcome.callback_status == "ERROR" and combat._gave_up_reason is None


def test_identity_rejected_after_confirmation_gives_up_instead_of_rejecting(monkeypatch):
    combat, clock, frames = _loop(monkeypatch)
    calls = []
    _failing_role(combat, calls, error=InverseCrownUnavailable("field_identity_unknown"))

    combat.combat_once()

    assert calls == [1] and combat.outcome.exit_reason == "combat_ui_lost"
    assert combat.outcome.callback_status == "COMPLETED"
    assert combat.outcome.field_identity == "gave_up"


def test_identity_rejected_before_any_confirmation_is_still_a_rejection(monkeypatch):
    combat, clock, frames = _loop(monkeypatch, confirmed=False)
    _failing_role(combat, [], error=InverseCrownUnavailable("field_identity_unknown"))

    with pytest.raises(InverseCrownUnavailable, match="field_identity_unknown"):
        combat.combat_once()

    assert combat.outcome.callback_status == "REJECTED"


def test_giving_up_never_watches_longer_than_one_battle_length(monkeypatch):
    combat, clock, frames = _loop(monkeypatch)
    _failing_role(combat, [])
    monkeypatch.setattr(combat.logger, "warning", lambda fmt, *args: None)

    def capture():
        frames.append(clock[0])
        clock[0] += combat.GIVE_UP_OBSERVE_SECONDS if frames else 1.0
        assert len(frames) < 8, "the loop did not end"
        return None

    monkeypatch.setattr(combat, "_capture_frame", capture)
    combat.combat_once()

    assert combat.outcome.exit_reason == "give_up_observe_timeout"
    assert combat.outcome.callback_status == "COMPLETED" and len(frames) == 2


def test_clearing_the_combat_state_forgets_the_give_up():
    combat = _combat("single")
    combat._gave_up_reason, combat._gave_up_at = "x", 1.0

    combat._clear_combat_state(log_end=False)

    assert combat._gave_up_reason is None and combat._gave_up_at is None
