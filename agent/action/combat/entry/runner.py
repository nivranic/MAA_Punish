# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 战斗框架入口
作者:overflow65537
"""

from dataclasses import replace

from maa.context import Context
from maa.custom_action import CustomAction

from action.combat.core.provider import (
    CombatCheck,
    CombatExitPolicyError,
    ExplicitTeamEntryError,
    Roguelike3IdentityError,
    roguelike3_identity_required,
)
from action.combat.entry.battle_capture import capture_battle_first_frame
from action.combat.core.fresh_entry import preparation_entry_requested
from action.combat.core.session import (
    CombatOutcome,
    CombatTask,
    emit_combat_outcome,
)
from action.combat.core.team import load_team_roster_from_context
from action.combat.entry.inverse_crown_layout import require_inverse_crown_layout
from action.combat.config.inverse_crown_profile import (
    InverseCrownProfile,
    InverseCrownProfileError,
    InverseCrownUnavailable,
)
from logger_component import LoggerComponent

_logger_component: LoggerComponent | None = None


def _logger():
    # Like the session, keep one component for the Agent lifetime.
    global _logger_component
    if _logger_component is None:
        _logger_component = LoggerComponent(__name__)
    return _logger_component.logger


def auto_loop_profile(
    context: Context, profile: InverseCrownProfile
) -> InverseCrownProfile:
    """逆冕在队里而这一场没有显式档案时，自动启用她在场的那套循环。

    点普攻、看箭头环、按住球读厄债、放大招是逆冕唯一的角色脚本，战区、映射和别的带逆冕的队伍都走它，
    大招收尾后把场交给下一位（轮切）。囚笼例外：用户自己的囚笼录屏是逆冕站场打到底，按站场启用。
    原状态机只留给布局校验不过的场合（非触屏、八区没校准）；校验失败不算这一场失败，照原样返回。
    """
    if profile.enabled:
        return profile
    try:
        roster = load_team_roster_from_context(context)
    except Exception as exc:
        _logger().info("逆冕新打法未启用: 色位读取失败 %s", type(exc).__name__)
        return profile
    if not roster or not any(cls == "InverseCrown" for cls in roster.values()):
        return profile
    profile, reason = loop_profile_on_calibrated_layout(context, profile)
    if reason is not None:
        _logger().info("逆冕新打法未启用: %s", reason)
        return profile
    _logger().info(
        "逆冕新打法: 队里有逆冕，在场按循环打，%s",
        "站场到战斗结束" if profile.scene == "single" else "大招后交给下一位",
    )
    return profile


def loop_profile_on_calibrated_layout(
    context: Context, profile: InverseCrownProfile
) -> tuple[InverseCrownProfile, str | None]:
    """布局校验通过就返回启用后的档案；不过时返回原档案和原因，不算这一场失败。

    囚笼站场打到底，其余大招后交给下一位。入口按名单启用和进战后认出逆冕再启用（``CombatTask``）共用这一步。
    """
    try:
        require_inverse_crown_layout(context)
    except InverseCrownUnavailable as exc:
        return profile, str(exc)
    try:
        cage_node = context.get_node_data("选择角色程序") or {}
    except Exception:
        cage_node = {}
    cage = bool((cage_node.get("attach") or {}).get("cage", False))
    return replace(profile, enabled=True, scene="single" if cage else "rotation"), None


class CombatRunner(CustomAction):
    """战斗 CustomAction：一次调用内跑完 combat_once。"""

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        capture_battle_first_frame(context)
        self.last_outcome: CombatOutcome | None = None
        combat: CombatTask | None = None
        r3_identity = False
        try:
            node_data = context.get_node_data(argv.node_name)
            r3_identity = roguelike3_identity_required(node_data)
            profile = InverseCrownProfile.from_node_data(node_data)
            from_preparation = preparation_entry_requested(
                argv.node_name, getattr(argv, "custom_action_param", ""),
            )
            if from_preparation and not profile.enabled:
                raise InverseCrownProfileError("preparation entry requires enabled profile")
            if profile.enabled:
                require_inverse_crown_layout(context)
            elif not r3_identity:
                profile = auto_loop_profile(context, profile)
            attach = (node_data or {}).get("attach") or {}
            combat_check = CombatCheck(exit_nodes=attach.get("combat_exit_nodes", ()))
            combat_options = {"inverse_crown_profile": profile}
            if r3_identity:
                combat_options["roguelike3_identity_required"] = True
            combat = CombatTask(context, combat_check, **combat_options)
            if from_preparation:
                combat.combat_once(from_preparation=True)
            else:
                combat.combat_once()
        except CombatExitPolicyError as exc:
            self._record_preflight_outcome("combat_exit_policy_invalid", "REJECTED", type(exc).__name__)
            return CustomAction.RunResult(success=False)
        except Roguelike3IdentityError as exc:
            if combat is None:
                self._record_preflight_outcome("r3_identity_policy_invalid", "REJECTED", type(exc).__name__)
            return CustomAction.RunResult(success=False)
        except (ExplicitTeamEntryError, InverseCrownProfileError, InverseCrownUnavailable) as exc:
            if combat is None:
                self._record_preflight_outcome(
                    "profile_invalid" if isinstance(exc, InverseCrownProfileError) else exc.reason,
                    "REJECTED", type(exc).__name__,
                )
            return CustomAction.RunResult(success=False)
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if combat is None:
                self._record_preflight_outcome(
                    "preflight_exception", "ERROR", type(exc).__name__,
                )
            # ctypes 不会把 Python 回调异常翻译成原生 action 失败：裸 raise 会
            # 让原生 job 停留在非终态（invalid(0)），App 编排层判 task_not_terminal
            # 后掐断整条任务链——2026-11-23 14:47 幻痛囚笼 CombatInputError 泄漏
            # 实锤（wait_status=0，12 个后续任务被跳过）；17:11 CombatCaptureError
            # 同洞致 run CANCELLED。统一收口为 success=False 的干净节点失败：任务
            # 走 graceful_failure_visited 正常收束、链继续；异常类型保留在 outcome，
            # R03 的 StopTask 消费的同样是 success=False。
            return CustomAction.RunResult(success=False)
        finally:
            if combat is not None:
                self.last_outcome = combat.outcome
        # Ordinary mode retains its existing callback result contract. This is
        # callback completion, not a claim that the game battle was won.
        return CustomAction.RunResult(success=True)

    def _record_preflight_outcome(
        self, reason: str, callback_status: str, exception_type: str
    ) -> None:
        self.last_outcome = CombatOutcome(
            exit_reason=reason,
            callback_status=callback_status,
            exception_type=exception_type,
        )
        # Preflight errors happen before CombatTask creates its own component.
        try:
            component = LoggerComponent(__name__)
            emit_combat_outcome(component, self.last_outcome)
        except BaseException as exc:
            # A primary preflight error already owns the bool/raise contract.
            # Preserve it and expose only the failed emission's type in memory.
            self.last_outcome = replace(
                self.last_outcome, emission_exception_type=type(exc).__name__,
            )
