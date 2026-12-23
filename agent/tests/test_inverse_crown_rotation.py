"""轮切场景：逆冕在场走同一套循环，大招收尾后把场交给下一位。

用户 2026-12-11：「战区、映射里的逆冕仍是旧打法，这样不对啊，要改成新的打法，所有的逆冕旧打法都要换成新的」。
战区、映射和别的带逆冕的队伍由入口自动启用（用例在 test_inverse_crown_layout.py）。
轮切顺序的依据是用户 11-09 录屏战区段：逆冕 228.5 s 上场，大招命中约 4 s 后切骇影，再切万事（台账 §2.637）。
"""

from unittest.mock import Mock

import pytest

from action.combat.config.inverse_crown_profile import InverseCrownProfile, InverseCrownUnavailable
from action.combat.core import session as session_module
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.roles import inverse_crown as module
from test_ice_rotation import _combat
from test_inverse_crown_stationary import YES, observations, setup_role as setup_signal_role
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult, make_hit

ROTATION = InverseCrownProfile(enabled=True, scene="rotation")
SINGLE = InverseCrownProfile(enabled=True, scene="single")
ATTACK, SKILL = ("down", 1105, 500), ("down", 1000, 650)


def _loop_role(monkeypatch, scene="rotation"):
    return setup_signal_role(monkeypatch, scene=scene, signal_consumer=False)


def _downs(controller):
    return [post for post in controller.posts if isinstance(post, tuple)]


# ---- 角色侧：大招之后离场


def test_after_the_ultimate_a_rotation_role_hands_the_field_to_the_next_member(monkeypatch):
    role, combat, _, controller, _ = _loop_role(monkeypatch)
    observations(monkeypatch, role, [dict(ultimate_ready=YES), dict(resource_appearance="empty")])
    role.do_perform()
    assert role.phase == "ultimate_finish"

    role.do_perform()  # 大招收尾：不发输入，下一拍走切人
    assert role.phase == "switch" and role._single_stage == "ball"
    assert _downs(controller) == [SKILL]

    switch = Mock(return_value=True)
    monkeypatch.setattr(combat, "request_role_switch", switch)
    role.perform()
    assert switch.call_count == 1 and switch.call_args.args[0] is role
    assert _downs(controller) == [SKILL]  # 离场这一拍不点普攻、不按球


def test_a_single_scene_role_keeps_the_field_after_the_ultimate(monkeypatch):
    """囚笼照旧站场：大招收尾之后回到循环，不进切人阶段。"""
    role, _, _, controller, _ = _loop_role(monkeypatch, scene="single")
    observations(monkeypatch, role, [dict(ultimate_ready=YES), dict(resource_appearance="empty")])
    role.do_perform()
    role.do_perform()
    assert role.phase == "prepare" and role._single_stage == "ball"
    assert _downs(controller) == [SKILL]


def test_a_rotation_role_resets_to_a_new_round_when_the_session_clears_her_state(monkeypatch):
    """切人成功、场上认成别人时会话都会清她的状态；轮切里要清得掉，下一次上场从开场重新起一轮。"""
    role, *_ = _loop_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    role.do_perform()
    assert role._single_stage == "ball" and role._stationary_deadline is not None

    role.reset_state()
    assert role.phase == "idle" and role._single_stage == "opening"


def test_a_single_scene_role_keeps_an_unfinished_stage_across_a_reset_request(monkeypatch):
    role, *_ = _loop_role(monkeypatch, scene="single")
    observations(monkeypatch, role, [{}])
    role.do_perform()
    assert role._single_stage == "ball"

    role.reset_state()
    assert role.phase == "prepare" and role._single_stage == "ball"


# ---- 会话侧：场景闸门与身份闸门


@pytest.mark.parametrize("scene, rejected", [
    ("rotation", False), ("single", False), ("multi", True), ("unknown", True),
])
def test_only_the_loop_scenes_pass_the_strategy_gate(monkeypatch, scene, rejected):
    combat = _combat(monkeypatch, current="B", profile=InverseCrownProfile(enabled=True, scene=scene))
    if rejected:
        with pytest.raises(InverseCrownUnavailable, match="strategy_not_ready"):
            combat.ensure_strategy_ready(combat.roles["B"])
    else:
        combat.ensure_strategy_ready(combat.roles["B"])


def test_rotation_keeps_switches_enabled_while_inverse_crown_is_on_field(monkeypatch):
    combat = _combat(monkeypatch, current="B", profile=ROTATION)
    assert not combat.is_inverse_crown_active() and not combat.is_switch_disabled()
    assert combat.can_switch(opening=True)
    assert combat.roles["B"].is_input_protected()  # 她的输入期间会话照样不补普攻、不补闪避

    standing = _combat(monkeypatch, current="B", profile=SINGLE)
    assert standing.is_inverse_crown_active() and standing.is_switch_disabled()


def test_rotation_never_borrows_the_r03_policy():
    context = FakeContext(recognition_map={"检查闪避": make_hit(), "自动闪避": make_hit()})
    combat = CombatTask(
        context, CombatCheck(), inverse_crown_profile=ROTATION, roguelike3_identity_required=True,
    )
    with pytest.raises(InverseCrownUnavailable, match="strategy_not_ready"):
        combat.ensure_strategy_ready()


def test_a_rotation_role_dispatches_to_the_on_field_loop(monkeypatch):
    combat = _combat(monkeypatch, current="B", profile=ROTATION)
    role = combat.roles["B"]
    loop, stationary = Mock(), Mock()
    monkeypatch.setattr(role, "_perform_single", loop)
    monkeypatch.setattr(role, "_perform_stationary", stationary)

    role.do_perform()

    assert loop.call_count == 1 and stationary.call_count == 0


def test_a_replaced_rotation_role_is_recognized_like_an_ordinary_member(monkeypatch):
    """轮切里逆冕被队友顶下场（或阵亡后游戏交了操作权）：照普通流程认场上的人，不按站场那套拒绝这一场。"""
    combat = _combat(monkeypatch, current="B", profile=ROTATION)
    combat.frame = combat.context.tasker.controller.image
    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_args: True)
    assert combat.refresh_field_role(combat.roles["B"]) is False
    assert combat.field_identity == "confirmed" and combat._standing_confirmed

    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_args: False)
    monkeypatch.setattr(
        session_module, "detect_current_role", lambda *args, **kwargs: ("万事·明晰梦", "LucidDreamer"),
    )
    assert combat.refresh_field_role(combat.roles["B"]) is True
    assert combat.team.current == "R" and not combat._standing_replaced
    assert combat.context.actions == []


def test_rotation_zero_hp_observation_waits_without_input_or_stopping(monkeypatch):
    """映射轮切里逆冕阵亡：零血帧不授权输入，也不以脚本异常停掉整条日常。"""
    role, combat, context, controller, _ = _loop_role(monkeypatch)
    context.recognition_map["检查血量"] = FakeRecognitionResult(
        hit=True, best_result=FakeBestResult(box=(19, 15, 141, 29), text="0/100"),
    )

    role.do_perform()

    assert not controller.touches
    assert role.phase == "prepare"
    assert not combat.input_scope.blocked and not combat.input_scope.stop_unconfirmed
    assert context.tasker.stop_requests == 0


def test_rotation_zero_hp_ends_a_hold_without_marking_her_standing_replaced(monkeypatch):
    combat = _combat(monkeypatch, current="B", profile=ROTATION)
    combat._standing_confirmed = True

    assert combat.battle_over_for_hold("hp_zero") is True
    assert not combat._standing_replaced


def test_confirmed_rotation_inverse_crown_skips_the_slow_field_template_scan(monkeypatch):
    """预设实名后健康在场不再每拍扫攻击模板，把决策帧留给逆冕循环。"""
    names = {"R": "万事·明晰梦", "B": "露西亚·逆冕", "Y": "布偶熊·骇影"}
    combat = _combat(monkeypatch, current="B", profile=ROTATION, names=names)
    role = combat.roles["B"]
    combat.frame = object()
    monkeypatch.setattr(
        session_module, "is_dodge_button_visible",
        lambda *_: pytest.fail("confirmed healthy InverseCrown must not scan the HUD"),
    )
    monkeypatch.setattr(
        session_module, "detect_current_role",
        lambda *a, **k: pytest.fail("confirmed healthy InverseCrown must not scan templates"),
    )

    assert combat.refresh_field_role(role) is False
    assert combat.field_identity == "confirmed"
    assert combat._last_field_cls == "InverseCrown"


def test_positive_hp_after_zero_forces_handoff_scan_and_clears_it_on_the_teammate(monkeypatch):
    names = {"R": "万事·明晰梦", "B": "露西亚·逆冕", "Y": "布偶熊·骇影"}
    combat = _combat(monkeypatch, current="B", profile=ROTATION, names=names)
    role = combat.roles["B"]

    combat._check_hp_zero_exit(current_hp=0)
    assert combat._hp_zero_since is not None and not combat._rotation_handoff_pending
    combat._check_hp_zero_exit(current_hp=120)
    assert combat._hp_zero_since is None and combat._rotation_handoff_pending

    combat.frame = object()
    scanned = []
    monkeypatch.setattr(session_module, "is_dodge_button_visible", lambda *_: True)
    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_: False)

    def detect(*args, **kwargs):
        scanned.append(1)
        return "布偶熊·骇影", "Spectre"

    monkeypatch.setattr(session_module, "detect_current_role", detect)
    assert combat.refresh_field_role(role) is True
    assert scanned == [1]
    assert combat.team.current == "Y"
    assert not combat._rotation_handoff_pending


# ---- 普攻：同一帧上连点


def test_eight_attack_taps_share_two_frames(monkeypatch):
    """八下普攻用两帧：每帧第一下之前截一帧、过共享退战观察，连着的后面三下不再截图（2026-12-11，用户：接着点普攻就行）。"""
    role, combat, _, controller, _ = _loop_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    role._single_stage = "settle"
    observed = []
    original = combat.observe_hold_state

    def observe(image, **kwargs):
        observed.append(1)
        return original(image, **kwargs)

    monkeypatch.setattr(combat, "observe_hold_state", observe)
    captures = controller.posts.count("capture")

    role.do_perform()

    frames = -(-module._SINGLE_SETTLE_ATTACK_TAPS // module._SINGLE_TAPS_PER_FRAME)
    assert _downs(controller) == [ATTACK] * module._SINGLE_SETTLE_ATTACK_TAPS
    assert controller.posts.count("capture") - captures == frames
    assert len(observed) == frames
    assert controller.posts.count("up") == module._SINGLE_SETTLE_ATTACK_TAPS
