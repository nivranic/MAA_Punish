"""超刻 farm 阶段必须读取 ROLE_ACTIONS 的 profile，而不是不存在的 self.profile。

2026-12-30 真机取证（R01 通俗，21:51:48）：战斗中角色为超刻（Hyperreal），
dispatch loop=6 phase=farm 后抛出 AttributeError，CombatRunner 以
exit_reason=exception 结束，任务失败优雅退出、战斗无人操作判负。
"""

from types import SimpleNamespace

from action.combat.roles.hyperreal import Hyperreal


class RecordingAction:
    def __init__(self):
        self.calls = []
        self.logger = SimpleNamespace(info=lambda *args, **kwargs: None)

    def check_Skill_energy_bar(self):
        return False

    def check_status(self, node):
        return False

    def continuous_attack(self, burst, interval_ms):
        self.calls.append(("continuous_attack", burst, interval_ms))

    def build_snapshot(self):
        return "snapshot"

    def plan_elimination(self, snapshot, target_ball, style="balanced"):
        self.calls.append(("plan_elimination", snapshot, target_ball, style))
        return SimpleNamespace(target=0)

    def count_signal_balls(self):
        return 0

    def ball_elimination_target(self, plan):
        self.calls.append(("ball_elimination_target", plan))

    def attack(self):
        self.calls.append(("attack",))


def make_role(cls_name="Hyperreal"):
    role = Hyperreal.__new__(Hyperreal)
    role.phase = "farm"
    role.cls_name = cls_name
    role.requested_cls_name = cls_name
    role.combat = SimpleNamespace(
        context=SimpleNamespace(tasker=SimpleNamespace(stopping=False))
    )
    role.action = RecordingAction()
    role._last_core_at = 0.0
    role._core_ticks = 0
    role._core_deadline = 0.0
    return role


def test_hyperreal_farm_uses_configured_red_target_first_profile():
    role = make_role()
    role._phase_farm()
    plans = [call for call in role.action.calls if call[0] == "plan_elimination"]
    assert plans == [("plan_elimination", "snapshot", "red", "target_first")]
    assert role.phase == "idle"


def test_hyperreal_farm_profile_falls_back_to_default_for_unknown_cls():
    role = make_role("UnknownRole")
    role._phase_farm()
    plans = [call for call in role.action.calls if call[0] == "plan_elimination"]
    assert plans == [("plan_elimination", "snapshot", "any", "balanced")]
