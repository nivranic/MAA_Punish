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
MAA_Punish 战斗循环
作者:overflow65537
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.capture import FrameMetadata, capture_frame
from action.combat.input_control import CombatInputError
from action.combat.config.inverse_crown_profile import (
    InverseCrownProfile,
    InverseCrownUnavailable,
)
from action.combat.core.field import FieldTracker
from action.combat.core.opening_switch import keep_main_only, opening_switch_to_red
from action.combat.core.provider import (
    BaseCombatCheck,
    ExplicitTeamEntryError,
    HpObservation,
    Roguelike3IdentityError,
    parse_explicit_entry_roster,
    require_roguelike3_field_identity,
)
from action.combat.core.role import BaseRole, SwitchPriority, resolve_cls_label
from action.combat.core.role_detect import (
    attack_templates_for_cls,
    detect_current_role,
    is_cls_on_field,
    is_dodge_button_visible,
)
from action.combat.core.role_factory import (
    ROLE_CLASS_MAP,
    create_role,
    require_inverse_crown_identity,
)
from action.combat.core.switch import (
    attempt_switch_to_color, blind_attack_click, CHAR_CHECK_ATTACK_COUNT,
    detect_visible_team_colors,
)
from action.combat.core.team import (
    GENERIC_CLS_NAME, TEAM_COLORS, TeamSnapshot, load_confirmed_role_names,
    load_team_roster_from_context, role_display_name_to_cls,
)
from action.combat.qte import QteFrame
from action.combat.timing import active_delay
from action.combat.telemetry import CombatTelemetry
from action.combat.config.LoadSetting import ROLE_ACTIONS
from logger_component import LoggerComponent
from audit_config import AUDIT_CONFIG

if TYPE_CHECKING:
    from maa.context import Context


def _role_type_for_cls(cls_name: str) -> str:
    for role_info in ROLE_ACTIONS.values():
        if role_info.get("cls_name") == cls_name:
            return str(role_info.get("type", ""))
    return ""


@dataclass(frozen=True, slots=True)
class RoleBinding:
    """One actual construction, retained even if strict validation rejects it."""

    sequence: int
    color: str
    requested_cls_name: str
    implementation_name: str
    fallback_reason: str | None


@dataclass(frozen=True, slots=True)
class CombatOutcome:
    """Callback execution and game outcome are independent evidence."""

    exit_reason: str
    callback_status: str = "COMPLETED"
    game_outcome: str = "UNKNOWN"
    cleanup_reason: str | None = None
    exception_type: str | None = None
    cleanup_exception_type: str | None = None
    emission_exception_type: str | None = None
    loop_count: int = 0
    battle_state: str = "unknown"
    field_identity: str = "unknown"
    role_bindings: tuple[RoleBinding, ...] = ()
    role_bindings_truncated: int = 0

    def to_event(self) -> dict[str, Any]:
        return {"event": "combat_result", "schema_version": 1, **asdict(self)}


def emit_combat_outcome(component: LoggerComponent, outcome: CombatOutcome) -> None:
    """Use the established sink in each process-start logging mode."""
    event = outcome.to_event()
    if AUDIT_CONFIG.enabled:
        component.emit_audit(event)
    else:
        component.logger.info(
            "战斗结果: %s",
            json.dumps(event, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False),
        )


class CombatTask:
    """战斗任务：进战 → 循环 perform → 退战。"""

    WAIT_COMBAT_TIME = 6.0
    SLEEP_CHECK_INTERVAL = 0.0
    WAIT_POLL_INTERVAL = 0.2
    COMBAT_UI_LOST_TIMEOUT = 8.0
    # UI 丢失时存一张结算页取证图；节点在 Common/ 里，动作是既有 ScreenShot。
    UI_LOST_SCREENSHOT_NODE = "战斗UI丢失_截图"
    HP_ZERO_TIMEOUT = 5.0
    SWITCH_COOLDOWN = 15.0  # 离场后再上场 CD（每色位独立）
    FIELD_MIN_STAY = 5.0  # 上场后最少站场才可再切走（防抖）
    SWITCH_FAIL_COOLDOWN = 2.0
    SWITCH_VERIFY_TIMEOUT = 12.0
    # 同一色位连续这么多次切不到，就认定本场切不动（多为该队员已阵亡）。
    SWITCH_DEAD_AFTER_FAILURES = 2
    SWITCH_VERIFY_POLL = 0.05
    SWITCH_STUB = False
    SWITCH_DISABLED = False
    # 全局选项「战斗换人」写进这个低代码节点的 enabled；切人前读取（main 的 7.0.0 选项）。
    SWITCH_GATE_NODE = "换人开关"
    ROLE_BINDING_HISTORY_LIMIT = 64
    # R03 身份守卫：瞬时不可观察（开场演出/大招过场/技能特效遮 HUD）的宽限预算。
    # 预算内跳过输入等待观察恢复；确认后清零；超时仍按 unknown 拒绝（fail-closed）。
    R3_IDENTITY_GRACE_SECONDS = 15.0
    R3_DEATH_IDENTITY_MAX_AGE = 2.0

    def __init__(
        self,
        context: Context,
        combat_check: BaseCombatCheck,
        *,
        wait_combat_time: float | None = None,
        sleep_check_interval: float | None = None,
        combat_ui_lost_timeout: float | None = None,
        hp_zero_timeout: float | None = None,
        switch_cooldown: float | None = None,
        switch_fail_cooldown: float | None = None,
        field_min_stay: float | None = None,
        inverse_crown_profile: InverseCrownProfile | None = None,
        roguelike3_identity_required: bool = False,
    ):
        self.context = context
        self.combat_check = combat_check
        self.roguelike3_identity_required = roguelike3_identity_required
        # A distinct immutable snapshot belongs to each combat invocation.
        self.inverse_crown_profile = replace(
            inverse_crown_profile
            if inverse_crown_profile is not None
            else InverseCrownProfile()
        )
        self.input_scope = None
        if self.inverse_crown_profile.enabled:
            from action.combat.input_control import CombatInputScope

            self.input_scope = CombatInputScope(context, self, generation=uuid4().int)
            if self._give_up_allowed():
                self.input_scope.give_up_battle = True
        self.field_identity = "unknown"
        self._ordinary_identity_unknown_since: float | None = None
        # 站场的逆冕本场确认过、之后被别人顶替。阵亡那种剩下的战斗只观察；被还活着的队友换下去的那种，
        # 隔一会儿点一下她自己的头像，把她换回来。
        self._standing_confirmed = False
        self._standing_replaced = False
        self._standing_replaced_by: str | None = None  # 顶上场的那位的 cls_name；None 表示不往回换
        self._standing_recovery_taps = 0
        self._standing_recovery_next_at = 0.0
        # 角色脚本某一步失败后放弃本场输入：只观察到战斗结束，整条任务不停。
        self._gave_up_reason: str | None = None
        self._gave_up_at: float | None = None
        # 专项长按因为战斗结束而松手：不算失败，由主循环按退出原因正常收尾。
        self._hold_yielded = False
        self.r3_identity_grace_until: float | None = None
        self.fresh_entry = None
        self._entry_start_attempted = False
        self._loading_entry_team = False
        self.wait_combat_time = (
            wait_combat_time if wait_combat_time is not None else self.WAIT_COMBAT_TIME
        )
        self.sleep_check_interval = (
            sleep_check_interval
            if sleep_check_interval is not None
            else self.SLEEP_CHECK_INTERVAL
        )
        self.combat_ui_lost_timeout = (
            combat_ui_lost_timeout
            if combat_ui_lost_timeout is not None
            else self.COMBAT_UI_LOST_TIMEOUT
        )
        self.hp_zero_timeout = (
            hp_zero_timeout if hp_zero_timeout is not None else self.HP_ZERO_TIMEOUT
        )
        self.switch_cooldown = (
            switch_cooldown if switch_cooldown is not None else self.SWITCH_COOLDOWN
        )
        self.switch_fail_cooldown = (
            switch_fail_cooldown
            if switch_fail_cooldown is not None
            else self.SWITCH_FAIL_COOLDOWN
        )
        self.field_min_stay = (
            field_min_stay if field_min_stay is not None else self.FIELD_MIN_STAY
        )

        self._in_combat = False
        self.combat_ui_visible = False
        self.dispatch_frame = None
        self.battle_state = "unknown"
        self.out_of_combat_reason = ""
        self.loop_count = 0
        self._rotation_opener_done = False
        self._rotation_opener_since: float | None = None
        self.outcome: CombatOutcome | None = None
        self._role_bindings: list[RoleBinding] = []
        self._role_binding_latest: dict[str, tuple[str, str, str | None]] = {}
        self._role_binding_count = 0
        self._role_bindings_truncated = 0
        self._callback_status = "COMPLETED"
        self._exception_type: str | None = None
        self._last_in_combat_time = 0.0
        self._combat_ui_missing_since: float | None = None
        self._hp_zero_since: float | None = None
        # 轮切逆冕零血后读回正血，说明可能已自动交给队友；下一拍必须重新认人。
        self._rotation_handoff_pending = False
        self.frame: Any | None = None
        self.qte_frame: QteFrame | None = None

        self.team: TeamSnapshot | None = None
        self.roles: dict[str, BaseRole] = {}
        self.current_role_name: str = ""
        # main 的轮切角色（feral/lucid_dreamer/anabasis）每拍读这个快照；mine 的旧角色不读。
        self.snapshot: BattleSnapshot | None = None
        self._last_field_cls: str = ""
        # 进战时发布过实名的色位（预设编队）。这里的 GeneralFight 是确定的成员，不是占位。
        self._confirmed_role_names: dict[str, str] | None = None
        self.last_switch_attempt_time: float = 0.0
        self._switch_attempt_cooldown: float = 0.0
        self._role_swap_cd_until: dict[str, float] = {}
        self._r3_defeated_colors: set[str] = set()
        # 幻痛囚笼实录（台账 §2.622）：队员阵亡后游戏自动换人，但轮转仍按原色位
        # 想切回去，QTE 点 12 秒切不动，一场战斗被这样白烧四次。同一色位连续
        # 失败到阈值后本场不再尝试，等下一场重新给机会。
        self._switch_dead_colors: set[str] = set()
        self._switch_fail_streak: dict[str, int] = {}
        self._ui_lost_frame_saved = False
        self._r3_living_identity: tuple[str, int, float] | None = None
        self.current_field_since: float = 0.0
        # 闪避键跟踪：本场见过之后，由主循环每拍刷新；供轮切必杀确认判断演出是否结束。
        self._dodge_button_seen = False
        self._dodge_missing_ticks = 0

        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger

        # 7.0.0 合并 main 的轮切/队友首发：main 的 CombatTask 用 telemetry 记本场计数、
        # 用 FieldTracker 跟踪「场上是谁」（血量上限→身份/阵亡）。mine 的出招与切人
        # 仍是原有逻辑，这两个对象做旁路记录；opening_switch 的名单裁剪见 load_team。
        self.field = FieldTracker(self)
        self.telemetry = CombatTelemetry()
        # opening_switch_to_red 的结果：None=没开/没做，True/False=切人结果。
        self._opening_switched: bool | None = None
        self._combat_started_at = 0.0

    @property
    def combat_ui_lost_elapsed(self) -> float:
        """自本轮首次实际未命中战斗 UI 以来经过的秒数。"""
        if not self._in_combat or self.combat_ui_visible or self._combat_ui_missing_since is None:
            return 0.0
        return max(0.0, time.monotonic() - self._combat_ui_missing_since)

    @property
    def dodge_button_missing(self) -> bool:
        """本场见过闪避键，但主循环最近一帧未见。"""
        return self._dodge_button_seen and self._dodge_missing_ticks > 0

    def combat_once(self, *, from_preparation: bool = False) -> None:
        """执行一次完整战斗流程。"""
        self.logger.info("战斗会话启动，等待进入战斗...")
        try:
            self.ensure_strategy_ready()
            if not self.roguelike3_identity_required:
                published = load_team_roster_from_context(self.context, include_current=True)
                explicit_entry = parse_explicit_entry_roster(self.context, published)
                if (from_preparation and explicit_entry is not None
                        and explicit_entry[0].current_cls() != "InverseCrown"):
                    raise ExplicitTeamEntryError("explicit_preparation_requires_inverse_crown")
            if from_preparation:
                from action.combat.core.fresh_entry import begin_from_preparation

                self.fresh_entry = begin_from_preparation(self)
            self._wait_in_combat()
            if not self._in_combat:
                return

            self._last_in_combat_time = time.monotonic()
            self._combat_ui_missing_since = None
            self.combat_ui_visible = True
            self.logger.info("进入战斗")
            self._combat_started_at = time.monotonic()
            self.telemetry.reset(now=self._combat_started_at)
            # 队友首发时先切回红位（主角色），之后照旧单人作战；开关见 core/opening_switch.py。
            # 结果只供 load_team 决定要不要把名单裁成单人（切人没确认成功时不动名单）。
            self._opening_switched = opening_switch_to_red(self.context, self.logger)

            self._loading_entry_team = True
            try:
                loaded = self.load_team()
            finally:
                self._loading_entry_team = False
            if self._entry_exit_pending():
                return
            if not loaded:
                self.out_of_combat_reason = "team_detect_failed"
                return
            if self.fresh_entry is not None:
                self.fresh_entry.bind_first_hud(self)

            while self._in_combat:
                if self._should_stop():
                    self.out_of_combat_reason = "stopped"
                    break

                checked_frame = self._capture_frame()
                exit_reason = self._check_combat_presence()
                if exit_reason:
                    self.out_of_combat_reason = exit_reason
                    break

                self._maybe_skip_in_combat_cutscene()
                self.dispatch_frame = checked_frame
                try:
                    self.perform()
                except (CombatInputError, InverseCrownUnavailable) as exc:
                    self._give_up_battle_input(exc)
                finally:
                    self.dispatch_frame = None

                if self.combat_check.combat_end_condition(self.context, self):
                    self.out_of_combat_reason = "combat_end_condition"
                    break
                if self._gave_up_reason is not None and (
                    time.monotonic() - (self._gave_up_at or 0.0) >= self.GIVE_UP_OBSERVE_SECONDS
                ):
                    # The fight outlasted a full battle length without showing an end: let the
                    # pipeline's own HUD node start a fresh session instead of watching forever.
                    self.out_of_combat_reason = "give_up_observe_timeout"
                    break
                if not self.combat_check.on_combat_check(self.context, self):
                    self.out_of_combat_reason = "on_combat_check_failed"
                    break

                self.battle_state = self.combat_check.check_battle_state(
                    self.context, self
                )
                self._sleep_check()
        except Roguelike3IdentityError as exc:
            self.out_of_combat_reason = exc.reason
            self._callback_status = "REJECTED"
            self._exception_type = type(exc).__name__
            raise
        except (ExplicitTeamEntryError, InverseCrownUnavailable) as exc:
            self.out_of_combat_reason = exc.reason
            self._callback_status = "REJECTED"
            self._exception_type = type(exc).__name__
            raise
        except CombatInputError as exc:
            scope = self.input_scope
            if (
                scope is not None and scope.failure_reason == "stopped"
                and self.context.tasker.stopping and scope.owned_contact is None
                and not scope.release_pending and not scope.capture_in_flight
            ):
                # The UI owns the asynchronous task cancellation. The hold's
                # finally block has released its contact before arriving here.
                # combat_end still records any unconfirmed native Stop job.
                self.out_of_combat_reason = "stopped"
            else:
                self.out_of_combat_reason = self.out_of_combat_reason or "exception"
                self._callback_status = "ERROR"
                self._exception_type = type(exc).__name__
                raise
        except BaseException as exc:
            self.out_of_combat_reason = self.out_of_combat_reason or "exception"
            self._callback_status = "ERROR"
            # Exception messages can contain device/configuration secrets.
            self._exception_type = type(exc).__name__
            raise
        finally:
            self.combat_end()

    def ensure_strategy_ready(self, role: BaseRole | None = None) -> None:
        """Support the on-field loop (single and rotation), keeping R03's policy separate."""
        if self.inverse_crown_profile.enabled and (
            not self.inverse_crown_profile.loop_active or self.roguelike3_identity_required
        ):
            raise InverseCrownUnavailable(
                "strategy_not_ready",
                actual=role.implementation_name if role is not None else "unknown",
            )

    def is_observation_protected(self) -> bool:
        """Specialized identity/exit/wait checks may not add attack or dodge."""
        if self.is_inverse_crown_active():
            return True
        role = self.get_current_role()
        return role is not None and role.is_input_protected()

    def is_inverse_crown_active(self) -> bool:
        """Apply the standing policy to InverseCrown in the selected team.

        轮切场景不算站场：她在场时照常允许切人，大招后由她把场交给下一位。其余已启用的场景保持原来的屏蔽。
        """
        if not self.inverse_crown_profile.enabled or self.inverse_crown_profile.scene == "rotation":
            return False
        role = self.get_current_role()
        # Entry recognition stays observation-only until a role is available.
        return role is None or role.requested_cls_name == "InverseCrown"

    def _inverse_crown_rotation(self) -> bool:
        """这一场逆冕在场走循环、大招后离场：身份闸门不按站场那套拒绝这一场。"""
        profile = self.inverse_crown_profile
        return profile.enabled and profile.scene == "rotation"

    def _require_field_identity(
        self, role: BaseRole | None, display_name: str, detected_cls: str
    ) -> None:
        if role is None:
            self.field_identity = "unknown"
            raise InverseCrownUnavailable("strategy_identity_unknown")
        require_inverse_crown_identity(role)
        if display_name == "未知" or detected_cls == GENERIC_CLS_NAME:
            self.field_identity = "unknown"
            raise InverseCrownUnavailable(
                "field_identity_unknown", actual=role.implementation_name
            )
        if detected_cls != "InverseCrown":
            self.field_identity = "mismatch"
            raise InverseCrownUnavailable(
                "field_identity_mismatch", actual=detected_cls
            )
        self.field_identity = "confirmed"
        self._ordinary_identity_unknown_since = None
        self._standing_confirmed = True

    BATTLE_OVER_REASONS = frozenset({"outer_interface", "combat_ui_lost", "combat_end_condition"})

    def battle_over_for_hold(self, reason: str) -> bool:
        """单体场景的专项长按遇到这些原因时松手即可，不算失败、不停任务。

        战斗本身结束（结算页、HUD 消失、结束条件），或者站场的逆冕确认过之后血量读到 0。
        2026-12-09 囚笼：结算页落在长按里，长按失败顺手请求了停任务，管线没走到下一关。
        """
        if reason in self.BATTLE_OVER_REASONS:
            return True
        if reason != "hp_zero":
            return False
        if self._standing_may_leave():
            return True
        # 轮切里逆冕阵亡后由游戏把操作权交给下一位。零血只表示本拍不能
        # 再发输入，不是脚本失败；继续计时/观察，等血量恢复或重识别队友。
        profile = self.inverse_crown_profile
        return profile.enabled and profile.scene == "rotation"

    def _standing_may_leave(self) -> bool:
        if (
            not self.inverse_crown_profile.enabled
            or self.inverse_crown_profile.scene != "single"
            or not self._standing_confirmed
        ):
            return False
        self._mark_standing_replaced("血量读数为 0")
        return True

    def _mark_standing_replaced(self, evidence: str, *, replaced_by: str | None = None) -> None:
        if self._standing_replaced:
            return
        self._standing_replaced = True
        self.field_identity = "replaced"
        self._standing_replaced_by = replaced_by
        self._standing_recovery_taps = 0
        self._standing_recovery_next_at = 0.0
        if replaced_by is None:
            self.logger.warning("逆冕已不在场上（%s），本场不再输入，等战斗结束", evidence)
        else:
            self.logger.warning("逆冕被队友顶下了场（%s），点她的头像换回来", evidence)

    GIVE_UP_OBSERVE_SECONDS = 300.0

    def _give_up_allowed(self) -> bool:
        """Only the single-target InverseCrown scene lets a failed stage end this battle's input.

        Every other mode keeps its contract: a failed stage stops the task.
        """
        return (
            self.inverse_crown_profile.enabled
            and self.inverse_crown_profile.scene == "single"
            and not self.roguelike3_identity_required
        )

    def _give_up_battle_input(self, exc: BaseException) -> None:
        """单体场景里角色脚本失败：本场不再输入，只观察到战斗结束，管线照常往下走。

        2026-12-09 囚笼三场分别停在三处不同的脚本异常上，每一处都顺手停了整条任务。
        接管的条件：逆冕本场确认过、界面没有请求停止、作用域里没有挂着或未确认的触点；
        其余情况原样抛出。
        """
        scope = self.input_scope
        if (
            not self._give_up_allowed()
            or not self._standing_confirmed
            or self._gave_up_reason is not None
            or self.context.tasker.stopping
            or scope is None
            or scope._stop_requested
            or not scope.contact_idle()
        ):
            raise exc
        if not scope.close():
            raise exc
        from action.combat.input_control import CombatInputScope

        # 观察还要截图，而失败的作用域已经封住；换一个只用来观察的新作用域。
        self.input_scope = CombatInputScope(self.context, self, generation=uuid4().int)
        self.input_scope.give_up_battle = True
        self._gave_up_reason = (
            scope.failure_reason or getattr(exc, "reason", None) or type(exc).__name__
        )
        self._gave_up_at = time.monotonic()
        self.field_identity = "gave_up"
        self.logger.warning(
            "逆冕脚本放弃本场输入（%s），只观察到战斗结束", self._gave_up_reason,
        )

    def _standing_role_replaced(self, display_name: str, detected_cls: str) -> bool:
        """单体场景里站场的逆冕本场确认过，现在场上是别人。

        阵亡后游戏把操作权交给还活着的队友（2026-12-09 囚笼 A 区地狱：阵亡 5 秒后以
        field_identity_unknown 拒绝，整条任务在战斗还没结束时就被停掉）：本场改为只观察，
        等结算页出现后正常返回，管线照常走后续关卡。血量没读到 0 就被换了下去的，是活着的逆冕
        被顶下场（2026-12-10 一次误点把万事换了进场），改去点她自己的头像换回来。
        本场从没确认过逆冕的属于进战问题，仍由调用方拒绝。
        """
        if (
            detected_cls == "InverseCrown"
            or display_name == "未知"
            or not self.inverse_crown_profile.enabled
            or self.inverse_crown_profile.scene != "single"
            or not self._standing_confirmed
        ):
            return False
        self._mark_standing_replaced(
            f"识别为 {display_name} / {detected_cls}",
            replaced_by=None if self._hp_zero_since is not None else detected_cls,
        )
        return True

    # 被队友顶下场之后，隔这么久点一下逆冕自己的头像，最多点这么多次（她退场后约 15 s 才能再上）。
    STANDING_RECOVERY_TAP_INTERVAL = 2.0
    STANDING_RECOVERY_MAX_TAPS = 16

    def _recover_replaced_standing(self, role: BaseRole) -> bool:
        """逆冕被队友顶下场之后，每拍先看她回没回到场上，没回来就隔一会儿点一下她自己的头像。

        2026-12-10 囚笼 A 区：一次误点把万事换了进场，脚本停手，逆冕在场外空等 57 s，直到万事倒下
        才拿回操作权。回到场上（点回来的，或者顶她的人倒下后操作权自己交回）就从开场普攻接着打；
        点满次数还不回来，剩下的战斗照旧只观察。阵亡那种（``_standing_replaced_by`` 为空）不在这里探。
        """
        if self._standing_replaced_by is None:
            return True
        image = self.frame
        if image is None:
            return True
        if is_cls_on_field(self.context, image, role.cls_name):
            self.logger.info("逆冕回到场上，从开场普攻接着打（点了 %d 下）", self._standing_recovery_taps)
            self._standing_replaced = False
            self.field_identity = "confirmed"
            role.on_standing_recovered()
            return True
        if self._standing_recovery_taps >= self.STANDING_RECOVERY_MAX_TAPS:
            self._standing_replaced_by = None
            self.logger.warning(
                "逆冕换不回来（点了 %d 下），本场不再输入，等战斗结束", self._standing_recovery_taps,
            )
            return True
        now = time.monotonic()
        scope = self.input_scope
        if (
            now < self._standing_recovery_next_at or self._hp_zero_since is not None
            or scope is None or scope.blocked or scope.closed or scope._stop_requested
            or not scope.contact_idle() or self.context.tasker.stopping
        ):
            return True
        # 每一下之前重新认在场的是谁：头像栈的位置由在场的那位决定，点偏了换上来另一个人时，下一下要跟着换位置。
        _, detected_cls = detect_current_role(
            self.context, image,
            prefer_cls=self._prefer_cls_for_field_refresh(role.cls_name),
            skip_cls=(role.cls_name,),
            on_tick=None,
        )
        if detected_cls == "未知":
            return True
        self._standing_replaced_by = detected_cls
        self._standing_recovery_next_at = now + self.STANDING_RECOVERY_TAP_INTERVAL
        if role.switch_back(detected_cls):
            self._standing_recovery_taps += 1
        return True

    def _defer_ordinary_identity_unknown(self, role: BaseRole) -> bool:
        """Pause ordinary protected input while a fresh frame can restore identity."""
        self.field_identity = "unknown"
        now = time.monotonic()
        if self._ordinary_identity_unknown_since is None:
            self._ordinary_identity_unknown_since = now
            self.logger.info("场上身份暂未确认，暂停输入等待新帧复核")
        if now - self._ordinary_identity_unknown_since >= self.combat_ui_lost_timeout:
            self._require_field_identity(role, "未知", GENERIC_CLS_NAME)
        return True

    # 战斗内演出检测冷却（秒）：智识镜像类 BOSS 入场演出会盖住战斗画面且输入
    # 无效，runner 空转至节点预算耗尽（2026-11-20 seg163-166 实锤 60-75min）。
    _CUTSCENE_SKIP_COOLDOWN = 8.0

    def _maybe_skip_in_combat_cutscene(self) -> None:
        """低频检测矩阵循生战斗内的演出按钮并点击推进。"""
        if not self.roguelike3_identity_required:
            return
        now = time.monotonic()
        if now - getattr(self, "_cutscene_skip_at", 0.0) < self._CUTSCENE_SKIP_COOLDOWN:
            return
        self._cutscene_skip_at = now
        image = self.frame
        if image is None:
            return
        node = "矩阵循生_叙事右下按钮"
        top_node = "矩阵循生_顶部演出跳过"
        try:
            detail = self.context.run_recognition(node, image)
            hit_node = None
            if detail is not None and getattr(detail, "hit", False) is True:
                hit_node = node
            else:
                top_detail = self.context.run_recognition(top_node, image)
                if top_detail is not None and getattr(top_detail, "hit", False) is True:
                    detail, hit_node = top_detail, top_node
            if hit_node is None:
                return
            box = getattr(detail, "box", None)
            if box is not None:
                self.context.run_action(hit_node, box=box)
            else:
                self.context.run_action(hit_node)
        except Exception:
            return
        self.logger.info("战斗内演出/按钮推进: %s", hit_node)

    def perform(self) -> None:
        """dispatch 当前角色 do_perform。"""
        self.loop_count += 1
        self.telemetry.loops += 1
        role = self.get_current_role()
        if role is None:
            return
        if self._gave_up_reason is not None:
            return
        if self._hp_zero_since is not None:
            return
        if self._should_stop():
            return
        if not self.combat_ui_visible:
            # 暂停键是半透明的，背景一亮模板就漏（2026-12-11 囚笼 c21：开场连漏 4 拍、5 秒）。开场找逆冕只认
            # 当前帧上的 QTE 图标，图标在就照常切，不等暂停键恢复；别的出招照旧等。
            if self._opener_pending(role):
                self._rotation_opener(role)
            return

        self.logger.debug(
            "dispatch loop=%s cls=%s color=%s phase=%s switch=%s cd=%.1fs",
            self.loop_count,
            role.cls_name,
            role.color,
            role.phase,
            self.can_switch(),
            self.switch_cooldown_remaining(),
        )
        if self._rotation_opener(role):
            return
        # 只有轮切角色（Rotation）读 snapshot；旧角色不组装，避免每拍多跑识别。
        # 测试会自己先造好并注入，只有缺省时才组装（避免多截一帧）。
        if self.snapshot is None and getattr(role, "NEEDS_SNAPSHOT", False):
            self._refresh_snapshot()
        role.perform()
        self.snapshot = None

    def _refresh_snapshot(self) -> None:
        """用本 tick 已截的帧组装感知快照；策略只读快照，不重复截屏。"""
        role = self.get_current_role()
        # mine 的主循环把本拍帧放在 dispatch_frame（frame 只给测试/特例用）。
        image = self.frame if self.frame is not None else self.dispatch_frame
        if role is None or image is None:
            self.snapshot = None
            return
        build_snapshot = getattr(getattr(role, "action", None), "build_snapshot", None)
        if build_snapshot is None:
            # 旧角色/测试替身没有感知快照能力，不参与轮切读快照。
            self.snapshot = None
            return
        snapshot = build_snapshot(image)
        try:
            qte_colors = self.combat_check.detect_qte_colors(self.context, self)
        except Exception:  # noqa: BLE001 - QTE 感知失败不应中断战斗
            qte_colors = []
        self.snapshot = snapshot.with_qte(tuple(qte_colors))

    # 冰队轮切顺序（类名）：逆冕 → 骇影 → 万事 → 逆冕。用户 11-09 录屏战区段一圈约 44 s。
    # 7.0.0 合并前万事还没有专属脚本，名单里是 GeneralFight 占位；合并后 LoadSetting 把
    # 「万事·明晰梦」映射到 LucidDreamer，真实冰队集合是 {InverseCrown, Spectre, LucidDreamer}。
    # 这里不改的话 _ice_rotation_team() 永远为假，开场换逆冕和实名位免扫描会静默失效。
    ICE_ROTATION = ("InverseCrown", "Spectre", "LucidDreamer")
    # 开场换逆冕只在这个时间窗内尝试（切人失败会把当前角色的阶段重置成 idle，不能一直试）。
    # 2026-12-11 囚笼 c18 C 区：第一次尝试 0.6 秒就失败，万事的一拍打了 9.6 秒，下一拍正好到 10 秒窗口的边，
    # 开场随即作废。窗口放到 20 秒，给慢一拍留出再试一次的余量。
    ROTATION_OPENER_WINDOW = 20.0
    # 开场这么久以内认不到逆冕的 QTE 就只等、每一拍再看，不让当前角色出招；过了就照常出招、下一拍再看。
    # 2026-12-11 囚笼 c21：QTE 模型会隔几帧漏认一次蓝键（图标在画面上，真帧回放 14 秒里漏了 4 段、最长 3 秒），
    # 之前只等 3 秒，第一次没认到就把场交给通用脚本，万事的一拍 12–20 秒，逆冕等到万事阵亡才上场。
    ROTATION_OPENER_WAIT_SECONDS = 10.0

    def _team_cls_names(self) -> list[str]:
        return [role.cls_name for role in self.roles.values() if role is not None]

    def _ice_rotation_team(self) -> bool:
        """全队正好是冰队三人时才照录屏的顺序介入；带逆冕的其他队伍沿用原有选择。"""
        return set(self._team_cls_names()) == set(self.ICE_ROTATION)

    def _rotation_preferred_cls(self, requester: BaseRole) -> str | None:
        """冰队里离场时优先交给顺序里的下一位。"""
        if not self._ice_rotation_team() or requester.cls_name not in self.ICE_ROTATION:
            return None
        if not self._rotation_opener_done and requester.cls_name != "InverseCrown":
            return "InverseCrown"
        order = self.ICE_ROTATION
        return order[(order.index(requester.cls_name) + 1) % len(order)]

    def _opener_applies(self, role: BaseRole | None) -> bool:
        """这一场走不走「开场先换逆冕」：冰队三人、首发不是逆冕、切人没被屏蔽。"""
        if role is None:
            return False
        return not (
            self.is_switch_disabled() or self.team is None or self.team.is_solo()
            or not self._ice_rotation_team() or role.cls_name == "InverseCrown"
        )

    def _opener_pending(self, role: BaseRole) -> bool:
        return not self._rotation_opener_done and self._opener_applies(role)

    def _named_slot_skips_field_scan(self, color: str) -> bool:
        """冰队里已发布实名的色位，进战和切到位之后不再对照攻击图标认人。

        ``_correct_role_from_field`` 只会把 GeneralFight 占位改写成专属 cls；实名色位（预设编队）改不了，
        认不认都按名单打。认一次要先盲发普攻再扫图标，真机上 6–7 秒：2026-12-11 囚笼 c21 进战后 11 秒
        才去找逆冕的 QTE，切到位后又 2.3 秒才开始她的循环。R03 和受保护的输入（站场的逆冕）照旧认。
        """
        if self.roguelike3_identity_required or self.is_observation_protected():
            return False
        if self.team is None or self.team.is_solo() or not self._ice_rotation_team():
            return False
        return self.slot_identity_confirmed(color)

    def _rotation_opener(self, role: BaseRole) -> bool:
        """开场先把逆冕换上来（用户 11-09 录屏囚笼三场：万事只站 0.7 s）。

        只在开局 ``ROTATION_OPENER_WINDOW`` 秒内尝试，这一次定向换人不等
        ``FIELD_MIN_STAY``（上场防抖是给往复切换用的）；切不了（重试 CD）时
        当前角色照常出招，下一拍再试。时间窗过了就按各自脚本打。

        只认逆冕。2026-12-11 囚笼 c18 B 区：逆冕的 QTE 那一帧不在可见集里，通用选择器回落到
        骇影，开场随即记为完成——骇影站了 25 秒、万事 27 秒，逆冕 73 秒才上场。现在逆冕的 QTE
        不亮就什么都不发，当前角色照常出招，下一拍再看。
        """
        if self._rotation_opener_done:
            return False
        if not self._opener_applies(role):
            self._rotation_opener_done = True
            return False
        now = time.monotonic()
        if self._rotation_opener_since is None:
            self._rotation_opener_since = now
        if now - self._rotation_opener_since >= self.ROTATION_OPENER_WINDOW:
            self.logger.info(
                "轮切: 开场 %.0f s 内没能切到逆冕，按各自脚本打", self.ROTATION_OPENER_WINDOW,
            )
            self._rotation_opener_done = True
            return False
        # 切不了就不去调 request_role_switch：那条路会把当前角色的阶段重置成 idle。
        if not self.can_switch(opening=True):
            self.logger.debug(
                "轮切: 开场这一拍不能切人（重试 CD 剩余 %.1fs）", self.switch_retry_cooldown_remaining(),
            )
            return False
        # 同理，逆冕的 QTE 这一帧不亮也不去调：选不到目标的那条路同样会重置阶段、进重试 CD。
        target = self.choose_switch_color(role, only_cls="InverseCrown")
        if target is None:
            waited = time.monotonic() - self._rotation_opener_since
            if waited < self.ROTATION_OPENER_WAIT_SECONDS:
                self.logger.debug("轮切: 开场第 %.1f 秒没认到逆冕的 QTE，只等", waited)
                return True
            self.logger.debug("轮切: 开场第 %.1f 秒没认到逆冕的 QTE，先让当前角色出招", waited)
            return False
        # 目标已经选过一次；再选一次只是多花一秒多，切人执行自己会在新帧上重新认 QTE。
        if self.request_role_switch(role, opening=True, only_cls="InverseCrown", target_color=target):
            self._rotation_opener_done = True
            return True
        return False

    def slot_identity_confirmed(self, color: str) -> bool:
        """这个色位的成员进战时发布过实名（预设编队）。

        发布过实名的色位是确定的成员，不是等场上识别来补全的占位；既包括没有专属脚本的
        GeneralFight，也包括 7.0.0 合并后新增的专属脚本（如 LucidDreamer）。
        2026-12-09 战区：逆冕离场换万事，切人 0.2 秒就「到位」、一下没点，名单还被改成
        「R 位是逆冕」，之后两场都切不回来。
        """
        if self.team is None or self._confirmed_role_names is None:
            return False
        key = color.upper()
        name = self._confirmed_role_names.get(key)
        return bool(name) and role_display_name_to_cls(name) == self.team.cls_at(key)

    def _set_team_cls_at(self, color: str, cls_name: str) -> None:
        if self.team is None:
            return
        key = color.upper()
        if key == "R":
            self.team.R = cls_name
        elif key == "B":
            self.team.B = cls_name
        elif key == "Y":
            self.team.Y = cls_name

    def record_role_binding(self, role: BaseRole) -> None:
        """Snapshot before validation/assignment so failed fallbacks survive."""
        identity = (
            role.requested_cls_name, role.implementation_name, role.fallback_reason,
        )
        if self._role_binding_latest.get(role.color) == identity:
            return
        self._role_binding_latest[role.color] = identity
        self._role_binding_count += 1
        self._role_bindings.append(RoleBinding(
            sequence=self._role_binding_count,
            color=role.color,
            requested_cls_name=role.requested_cls_name,
            implementation_name=role.implementation_name,
            fallback_reason=role.fallback_reason,
        ))
        if len(self._role_bindings) > self.ROLE_BINDING_HISTORY_LIMIT:
            self._role_bindings.pop(0)
            self._role_bindings_truncated += 1

    def _rebind_role_at(self, color: str, cls_name: str) -> None:
        """按场上识别修正色位策略（roster 标 GeneralFight 但实际为专属角色等）。"""
        if self.team is None:
            return
        key = color.upper()
        old_cls = self.team.cls_at(key)
        role = self.roles.get(key)
        if old_cls == cls_name and role is not None and role.cls_name == cls_name:
            return
        if cls_name not in ROLE_CLASS_MAP:
            self.logger.warning("色位 %s 识别为未知策略 %s，保持 %s", key, cls_name, old_cls)
            return
        if cls_name == "InverseCrown":
            self._enable_inverse_crown_loop()
        self.logger.info("色位 %s roster 修正: %s -> %s", key, old_cls, cls_name)
        self._set_team_cls_at(key, cls_name)
        self.roles[key] = create_role(self, key, cls_name)

    def _enable_inverse_crown_loop(self) -> None:
        """名单里没有逆冕、进战后才认出她：这一场也按循环打，不回原状态机。

        用户 2026-12-11：逆冕的旧打法全部换成新的。映射「沿用当前队伍」和带淘汰成员的续打发布的都是占位名单，
        入口按名单启用不了，这里在把她绑上场时补上。布局校验不过（非触屏、八区没校准）照旧走原状态机。
        """
        if self.inverse_crown_profile.enabled or self.roguelike3_identity_required:
            return
        # entry.runner 在模块顶层导入本模块，只能用到时再导入。
        from action.combat.entry.runner import loop_profile_on_calibrated_layout

        profile, reason = loop_profile_on_calibrated_layout(self.context, self.inverse_crown_profile)
        if reason is not None:
            self.logger.info("逆冕新打法未启用: %s", reason)
            return
        self.inverse_crown_profile = profile
        if self.input_scope is None:
            from action.combat.input_control import CombatInputScope

            self.input_scope = CombatInputScope(self.context, self, generation=uuid4().int)
            if self._give_up_allowed():
                self.input_scope.give_up_battle = True
        self.logger.info(
            "逆冕新打法: 进战后才认出逆冕，在场按循环打，%s",
            "站场到战斗结束" if profile.scene == "single" else "大招后交给下一位",
        )

    def _blind_attack_tick(self) -> None:
        """角色识别等阻塞流程中周期性盲发普攻（检查角色前连点两次）。"""
        stopped = self._entry_exit_pending() if self._loading_entry_team else self._should_stop()
        if stopped or self.is_observation_protected() or self.roguelike3_identity_required:
            return
        blind_attack_click(
            self.context, attack_count=CHAR_CHECK_ATTACK_COUNT, combat=self
        )

    def _require_roguelike3_role_identity(
        self, role: BaseRole | None, display_name: str, detected_cls: str,
    ) -> None:
        self.field_identity = "unknown"
        require_roguelike3_field_identity(display_name, detected_cls)
        if (
            role is None
            or role.requested_cls_name != detected_cls
            or role.fallback_reason is not None
            or role.implementation_name.rsplit(".", 1)[-1] != detected_cls
        ):
            raise Roguelike3IdentityError("r3_strategy_identity_mismatch")
        self.field_identity = "confirmed"

    def _defer_r3_identity_rejection(self, role: BaseRole) -> bool:
        """R03 守卫的瞬时不可观察宽限：预算内跳过输入等待观察恢复，超时仍拒绝。

        开场演出/大招过场/技能特效会暂时遮住 HUD，此刻"看不到"不等于"身份不明"，
        与普通路径的跳 tick 语义对齐；确认后清零预算，超时按 unknown 拒绝（fail-closed）。
        """
        now = time.monotonic()
        if self.r3_identity_grace_until is None:
            self.r3_identity_grace_until = now + self.R3_IDENTITY_GRACE_SECONDS
            self.logger.info(
                "r3 identity: 场上身份暂时不可观察（缺帧/过场遮HUD/攻击图标被特效遮挡），"
                "进入 %.0fs 宽限期（不发送战斗输入）",
                self.R3_IDENTITY_GRACE_SECONDS,
            )
            return True
        if now >= self.r3_identity_grace_until:
            self.r3_identity_grace_until = None
            self._require_roguelike3_role_identity(role, "未知", GENERIC_CLS_NAME)
        return True

    def _correct_role_from_field(
        self, color: str, roster_cls: str, image: Any, *, solo: bool = False
    ) -> tuple[str, str]:
        """切人/进战后对照 attack_template，必要时将 GeneralFight 占位修正为专属 cls。"""
        protected = self.is_observation_protected()
        r3_identity = self.roguelike3_identity_required
        if not protected and not r3_identity:
            self._blind_attack_tick()
            if self._loading_entry_team and self._entry_exit_pending():
                return "未知", roster_cls
        prefer = [roster_cls] if roster_cls else []
        display_name, detected_cls = detect_current_role(
            self.context,
            image,
            prefer_cls=prefer,
            on_tick=None if protected or r3_identity else self._blind_attack_tick,
            cancel_after_tick=self._entry_exit_pending if self._loading_entry_team else None,
        )
        if self._loading_entry_team and self._entry_exit_pending():
            return "未知", roster_cls
        key = color.upper()
        if r3_identity:
            role = self.roles.get(key)
            if (
                role is not None
                and self.team is not None
                and self.team.is_solo()
                and display_name.strip()
                and display_name.strip().casefold() not in ("未知", "unknown")
                and detected_cls != role.requested_cls_name
            ):
                # 贴心搭档等事件战斗会把单人编队的场上角色换成事件指定角色
                # （20261117 run_050802 实证：roster=露西亚·誓焰[试用]，入场帧
                # 尘铭攻击图标 0.979 命中，requested Pyroath != detected
                # GeneralFight 直接 fail-closed 杀掉整局）。单人队场上唯一、
                # 无队友歧义，且 display_name 已知（未知已在 guard 内拒绝），
                # 按场上实际重绑色位走通用策略；多色位编队保持 fail-closed。
                self._rebind_role_at(key, detected_cls)
                role = self.roles.get(key)
            self._require_roguelike3_role_identity(
                role, display_name, detected_cls,
            )
            self._remember_r3_living_identity(display_name, detected_cls, image)
            return display_name, detected_cls
        if protected:
            self._require_field_identity(self.roles.get(key), display_name, detected_cls)
            return display_name, detected_cls

        if roster_cls == detected_cls:
            return display_name, roster_cls

        if (
            roster_cls == "GeneralFight"
            and detected_cls not in ("GeneralFight",)
            and not self.slot_identity_confirmed(key)
        ):
            self._rebind_role_at(key, detected_cls)
            return display_name, detected_cls

        if detected_cls not in ("GeneralFight",) and display_name != "未知":
            if solo:
                if is_cls_on_field(self.context, image, roster_cls):
                    return display_name, roster_cls
                self.logger.info(
                    "solo 进战: roster=%s 与场上 %s (%s) 不一致，按场上角色修正",
                    roster_cls,
                    display_name,
                    detected_cls,
                )
                self._rebind_role_at(key, detected_cls)
                return display_name, detected_cls
            self.logger.warning(
                "色位 %s roster=%s 与场上 %s (%s) 不一致，保持原策略",
                key,
                roster_cls,
                display_name,
                detected_cls,
            )
            return display_name, roster_cls

        if solo and display_name != "未知" and detected_cls != roster_cls:
            if is_cls_on_field(self.context, image, roster_cls):
                return display_name, roster_cls
            self.logger.info(
                "solo 进战: roster=%s 与场上 %s (%s) 不一致，按场上角色修正",
                roster_cls,
                display_name,
                detected_cls,
            )
            self._rebind_role_at(key, detected_cls)
            return display_name, detected_cls

        if display_name != "未知":
            return display_name, roster_cls
        return "未知", roster_cls

    def _prefer_cls_for_field_refresh(self, current_cls: str) -> list[str]:
        """场上失配时优先认：上次命中 → 其余色位。"""
        prefer: list[str] = []
        last = self._last_field_cls
        if last and last != current_cls:
            prefer.append(last)
        if self.team is not None:
            for color in TEAM_COLORS:
                cls_name = self.team.cls_at(color)
                if cls_name and cls_name != current_cls and cls_name not in prefer:
                    prefer.append(cls_name)
        return prefer

    def _reconcile_r3_field_color(
        self, role: BaseRole, display_name: str, detected_cls: str, image: Any,
    ) -> bool:
        """Select an existing, uniquely identified field role without rewriting its roster."""
        if (
            self.team is None
            or self.context.tasker.stopping
            or role is not self.roles.get(self.team.current.upper())
        ):
            return False
        matches = [color for color in self.team.filled_colors()
                   if self.team.cls_at(color) == detected_cls]
        if len(matches) != 1 or matches[0] == self.team.current.upper():
            return False
        target = matches[0]
        names = None
        if detected_cls == GENERIC_CLS_NAME:
            names = load_confirmed_role_names(
                self.context, {color: self.team.cls_at(color) for color in TEAM_COLORS},
            )
            if names is None or ROLE_ACTIONS[names[target]].get("name") != display_name:
                return False
        visible = set(detect_visible_team_colors(self.context, image))
        if role.color.upper() == "B" and "B" not in visible:
            # The observed dim bench badge is below the QTE detector threshold.
            # This read-only evidence is local to R03 field reconciliation;
            # switch permission still requires the original QTE detector.
            marker = self.context.run_recognition("矩阵循生_场外蓝位暗色标记", image)
            if marker and marker.hit:
                visible.add("B")
        last_living_arrival = False
        if (
            self.roguelike3_identity_required and not visible
            and role.color.upper() in self._r3_defeated_colors
            and set(self.team.filled_colors()) - self._r3_defeated_colors == {target}
        ):
            # Dead bench portraits can lose their QTE color badge. A confirmed
            # death plus the sole named survivor and positive current HP is
            # independent evidence for the game's automatic handoff.
            confirmed_names = names or load_confirmed_role_names(
                self.context, {color: self.team.cls_at(color) for color in TEAM_COLORS},
            )
            last_living_arrival = (
                confirmed_names is not None
                and self.combat_check.read_hp_from_frame(self.context, image).alive
            )
        if self.context.tasker.stopping:
            return False
        if (
            target in visible or role.color.upper() not in visible
            or not visible.issubset(self.team.filled_colors())
        ) and not last_living_arrival:
            # The real 1978-HP frame has a blue corner badge but the same
            # Oblivion bench portrait as the confirmed red-badge frame. Only
            # this fully named pair may use the independent portrait evidence;
            # this does not authorize a switch or rewrite the published roster.
            if not (
                role.color.upper() == "R" and target == "B" and visible == {"B"}
                and names == {"R": "露娜·终焉", "B": "薇拉·瑰丽", "Y": ""}
            ):
                return False
            portrait = self.context.run_recognition("矩阵循生_场外终焉头像", image)
            if not (portrait and portrait.hit):
                return False
        target_role = self.roles.get(target)
        self._require_roguelike3_role_identity(target_role, display_name, detected_cls)
        previous = self.team.current
        self.team.current = target
        self.current_role_name = display_name
        self.current_field_since = time.monotonic()
        self._last_field_cls = detected_cls
        self.r3_identity_grace_until = None
        self._r3_defeated_colors.discard(target)
        target_role.reset_state()
        self.logger.info("R03 同帧场上色位校正: %s -> %s (%s)", previous, target, detected_cls)
        return True

    def refresh_field_role(self, role: BaseRole) -> bool:
        """
        每 tick 校验当前角色 attack_template；失配则重识别并更新 team.current。

        先认闪避键：不在则跳过（技能特效/过场会挡 HUD）。
        在则先匹配当前 cls；未命中再按上次结果 / 队友优先扫表。

        :return: True 表示已切换主站角色，本 tick 应跳过后续战斗逻辑。
        """
        protected = self.is_observation_protected()
        if (
            self._inverse_crown_rotation()
            and role.cls_name == "InverseCrown"
            and self.team is not None
            and self.team.current.upper() == role.color.upper()
            and self.slot_identity_confirmed(role.color)
            and not self._rotation_handoff_pending
            and self._hp_zero_since is None
        ):
            # 预设实名色位由名单确认成员；7.0 的攻击图标模板认不出新外观，
            # 每拍扫表会花掉整个 1s 决策帧预算，导致循环只会延期、无法出招。
            # 零血之后（见 _check_hp_zero_exit）撤掉信任，重新认实际在场队友。
            self._last_field_cls = role.cls_name
            self.field_identity = "confirmed"
            self._ordinary_identity_unknown_since = None
            return False
        if self.roguelike3_identity_required:
            if self.team is None or self.frame is None:
                # 瞬时不可观察：宽限期内跳过输入，不判负（fail-closed 预算在 defer 内）。
                return self._defer_r3_identity_rejection(role)
            image = self.frame
            # 检查闪避 ROI 按标准战斗 HUD 标定，R03 动作 HUD 的闪避键在 ROI 之外
            # （2026-11-03 run_101003 拒识帧实证），改用严格血量 OCR 作 HUD 在场
            # 证据，与入口身份确认同源：血量条只在战斗 HUD 存在。
            hp = self.combat_check.read_hp_from_frame(self.context, image)
            if hp.maximum is None:
                # 技能特效/过场会暂时遮 HUD：同上，宽限期内不输入、不判负。
                self.logger.info(
                    "r3 tick hp 证据不可读: reason=%s text=%r", hp.reason, hp.text,
                )
                return self._defer_r3_identity_rejection(role)
            if hp.current == 0:
                # 死亡期不判身份、不发输入：死亡演出/意识重启弹窗帧上的识别结果
                # 不来自在场角色，严格失配会把可复活的死亡误判成策略失配
                # （run_20261108_132443 实证 0HP 后 8 秒即 REJECTED，宽限预算
                # 因 HP 仍可读而完全不生效）。交回每 tick 先行的 0HP 退战预算；
                # 复活点击由 pipeline 的重启 overlay 节点接管，宽限超时仍 fail-closed。
                self.logger.info(
                    "r3 tick 血量为 0（text=%r），死亡期跳过身份判定，等待 0HP 退战",
                    hp.text,
                )
                return self._defer_r3_identity_rejection(role)
            if self.team.is_solo():
                # 单人队无切换可发生：在场连续性由游戏机制保证；模板再校验只会
                # 死锁（确认前禁输入→无攻击帧→attack_template 永不命中）。
                # HP 证据确认后直接放行战斗逻辑，由角色自身动作产生后续攻击帧。
                self.logger.info("r3 tick 单人 HP 证据确认身份: text=%r", hp.text)
                self.field_identity = "confirmed"
                self.r3_identity_grace_until = None
                self._r3_defeated_colors.discard(role.color.upper())
                return False
            display_name, detected_cls = detect_current_role(
                self.context, image, prefer_cls=[role.cls_name], on_tick=None,
            )
            if display_name == "未知":
                # HUD 可见但攻击图标模板全 miss：大招生成特效会短暂改画攻击键图标
                # （真机实证：连续确认 10 拍后单帧全 miss）。同一宽限预算内跳过输入，
                # 预算耗尽仍未知才判负——真正的场外未知角色仍 fail-closed 拒绝。
                return self._defer_r3_identity_rejection(role)
            if (
                hp.alive and detected_cls != role.requested_cls_name
                and self._reconcile_r3_field_color(role, display_name, detected_cls, image)
            ):
                # The previous role must not execute on this observation. The
                # next tick independently validates the existing target role.
                return True
            self._require_roguelike3_role_identity(role, display_name, detected_cls)
            self._remember_r3_living_identity(display_name, detected_cls, image, hp=hp)
            self._r3_defeated_colors.discard(role.color.upper())
            self.r3_identity_grace_until = None
            self._last_field_cls = detected_cls
            self.current_role_name = display_name
            return False
        if protected and self._standing_replaced:
            return self._recover_replaced_standing(role)
        if protected:
            require_inverse_crown_identity(role)
            # A missing frame or hidden HUD does not positively identify the
            # controlled character. The future strategy may retry observation.
            if (
                (self.team is None or self.frame is None)
                and not self._inverse_crown_rotation()
            ):
                self._require_field_identity(role, "未知", GENERIC_CLS_NAME)
        if self.team is None:
            return False

        if (
            not attack_templates_for_cls(role.cls_name)
            and role.cls_name != GENERIC_CLS_NAME
        ):
            if protected and not self._inverse_crown_rotation():
                self._require_field_identity(role, "未知", GENERIC_CLS_NAME)
            return False

        image = self.frame
        if image is None:
            return False

        if not self._observe_dodge_button(image):
            if protected:
                if self.inverse_crown_profile.loop_active:
                    return self._defer_ordinary_identity_unknown(role)
                self._require_field_identity(role, "未知", GENERIC_CLS_NAME)
            return False

        if not protected:
            self._blind_attack_tick()
        if is_cls_on_field(self.context, image, role.cls_name):
            self._last_field_cls = role.cls_name
            self._ordinary_identity_unknown_since = None
            self._rotation_handoff_pending = False
            if protected:
                self._require_field_identity(role, role.cls_name, role.cls_name)
            return False

        display_name, detected_cls = detect_current_role(
            self.context,
            image,
            prefer_cls=self._prefer_cls_for_field_refresh(role.cls_name),
            skip_cls=(role.cls_name,),
            on_tick=None if protected else self._blind_attack_tick,
        )
        if protected:
            if display_name == "未知" and (
                not self.inverse_crown_profile.enabled or self.inverse_crown_profile.loop_active
            ):
                return self._defer_ordinary_identity_unknown(role)
            if self._standing_role_replaced(display_name, detected_cls):
                return True
            if not self._inverse_crown_rotation():
                self._require_field_identity(role, display_name, detected_cls)
                return False
            # 轮切里逆冕被队友顶下场（或阵亡后游戏交了操作权）：落到下面普通流程认场上的人。
        if detected_cls == role.cls_name or display_name == "未知":
            return False

        self._last_field_cls = detected_cls
        cur = self.team.current.upper()
        if (
            self.team.cls_at(cur) == role.cls_name
            and role.cls_name == "GeneralFight"
            and not self.slot_identity_confirmed(cur)
        ):
            self.logger.info(
                "场上校验: 色位 %s roster=%s，识别为 %s (%s)，修正策略",
                cur,
                role.cls_name,
                display_name,
                detected_cls,
            )
            self._rebind_role_at(cur, detected_cls)
            self.current_role_name = display_name
            return True

        new_color: str | None = None
        for color in TEAM_COLORS:
            if self.team.cls_at(color) == detected_cls:
                new_color = color
                break

        if new_color is None:
            gf_color = next(
                (
                    c for c in TEAM_COLORS
                    if self.team.cls_at(c) == "GeneralFight"
                    and not self.slot_identity_confirmed(c)
                ),
                None,
            )
            if gf_color:
                self.logger.info(
                    "场上校验: 期望 %s 不在场，识别为 %s (%s)，写入色位 %s",
                    role.cls_name,
                    display_name,
                    detected_cls,
                    gf_color,
                )
                self._rebind_role_at(gf_color, detected_cls)
                new_color = gf_color
            elif self.slot_identity_confirmed(cur):
                # 发布过实名的色位不改写：单帧认成名单外的角色时按原成员继续打。
                self.logger.warning(
                    "场上校验: 色位 %s 是已确认的 %s，识别为 %s (%s)，不改名单",
                    cur,
                    role.cls_name,
                    display_name,
                    detected_cls,
                )
                return False
            else:
                self.logger.info(
                    "场上校验: 期望 %s 不在场，识别为 %s (%s)，修正当前色位 %s",
                    role.cls_name,
                    display_name,
                    detected_cls,
                    cur,
                )
                self._rebind_role_at(cur, detected_cls)
                self.current_role_name = display_name
                self.current_field_since = time.monotonic()
                return True

        if new_color == self.team.current.upper():
            return False

        self.logger.info(
            "场上校验: 期望 %s 不在场，重识别为 %s (%s) @%s",
            role.cls_name,
            display_name,
            detected_cls,
            new_color,
        )
        self.team.current = new_color
        self._rotation_handoff_pending = False
        self.current_role_name = display_name
        self.current_field_since = time.monotonic()
        target_role = self.roles.get(new_color)
        if target_role is not None:
            target_role.reset_state()
        return True

    def refresh_field_role_on_idle(self, role: BaseRole) -> bool:
        """兼容旧名，等同 ``refresh_field_role``。"""
        return self.refresh_field_role(role)

    def _observe_dodge_button(self, image: Any) -> bool:
        """记录一帧闪避键可见性：本场见过后，未见就累计缺失拍数。"""
        visible = image is not None and is_dodge_button_visible(self.context, image)
        if visible:
            self._dodge_button_seen = True
            self._dodge_missing_ticks = 0
        elif self._dodge_button_seen:
            self._dodge_missing_ticks += 1
        return visible

    def load_team(self) -> bool:
        """进战识别当前角色，仅调用一次。"""
        # R03：入场帧若恰逢开场演出遮 HUD，detect_team 的内联身份检查会以
        # unknown 拒绝——那是瞬时不可观察而非身份不明，宽限预算内重取帧重试；
        # mismatch 等已证实证据仍立即抛出（fail-closed）。
        deadline = (
            time.monotonic() + self.R3_IDENTITY_GRACE_SECONDS
            if self.roguelike3_identity_required
            else None
        )
        logged = False
        while True:
            if self._loading_entry_team and self._entry_exit_pending():
                return False
            try:
                snapshot = self.combat_check.detect_team(self.context, self)
            except Roguelike3IdentityError as exc:
                if (
                    self._loading_entry_team
                    and exc.reason == "r3_field_identity_unknown"
                    and self._entry_exit_on_current_frame()
                ):
                    return False
                retryable = (
                    deadline is not None
                    and exc.reason == "r3_field_identity_unknown"
                    and time.monotonic() < deadline
                )
                if not retryable:
                    raise
                if not logged:
                    self.logger.info(
                        "r3 identity: 入场帧疑似开场演出遮 HUD，%.0fs 内重试入场识别（不发送输入）",
                        self.R3_IDENTITY_GRACE_SECONDS,
                    )
                    logged = True
                time.sleep(0.5)
                self.frame = None
                continue
            break
        # Team inference can recapture for QTE, even if no assist was sent.
        # A positive exit on that frame (or an earlier assist frame) must win
        # over either a valid roster or a generic team-detection failure.
        if self._loading_entry_team and self._entry_exit_on_current_frame():
            return False
        if snapshot is None:
            self.logger.warning("角色识别失败")
            return False

        # 队友首发：开局切回红位成功后，进战名单只留红位。否则招募来的队友会留在名单里，
        # 局内加血上限的增益会被血量追踪当成「R 阵亡、游戏自动换人」（main 2026-12-12 11:49
        # 实录 13512→14158）。只有节点开关打开且确实发起了切人才裁，mine 原有单人/三人
        # 名单不受影响；切人没确认成功（_opening_switched is False）时按原流程走。
        snapshot = keep_main_only(
            self.context, snapshot, self._opening_switched, self.logger,
        )
        self.team = snapshot
        self.roles = {}
        self._rotation_opener_done = False
        self._rotation_opener_since = None
        self._confirmed_role_names = load_confirmed_role_names(
            self.context, {color: snapshot.cls_at(color) for color in TEAM_COLORS}
        )
        for color in TEAM_COLORS:
            cls_name = snapshot.cls_at(color)
            if cls_name:
                self.roles[color] = create_role(self, color, cls_name)
        for role in self.roles.values():
            role.reset_state()

        if snapshot.entry_verified:
            if self.is_observation_protected():
                self._require_field_identity(
                    self.get_current_role(), self.current_role_name, snapshot.current_cls(),
                )
        else:
            cur = snapshot.current.upper()
            if self._named_slot_skips_field_scan(cur):
                self.logger.info("轮切: 首发色位已实名，进战不认人，直接找逆冕的 QTE")
                self.current_role_name = resolve_cls_label(snapshot.current_cls())
            else:
                image = self.frame
                if image is None:
                    image = self._capture_frame()
                if self.roguelike3_identity_required:
                    # R03 入场校正：演出遮 HUD 的瞬时未知不在此判负，交由 tick 宽限兜底。
                    display_name = self._confirm_entry_field_identity(cur)
                else:
                    display_name, _ = self._correct_role_from_field(
                        cur, self.team.cls_at(cur), image, solo=self.team.is_solo()
                    )
                if display_name != "未知":
                    self.current_role_name = display_name

        self.current_field_since = time.monotonic()
        # 场上追踪器与本场名单对齐（后续血量上限对账/死亡换人用，main 的机制）。
        self.field.reset()
        self.field.role = self.get_current_role()
        self.field.display_name = self.current_role_name
        return True

    def _confirm_entry_field_identity(self, color: str) -> str:
        """R03 入场身份确认（单次）：识别得出则立即校验，识别不出交由 tick 宽限。

        入场帧若恰逢开场演出遮 HUD，此处模板全 miss 属瞬时不可观察；
        战斗循环的 refresh_field_role 宽限期会在 HUD 恢复后确认或超时拒绝，
        期间不发送任何战斗输入（fail-closed 预算由 tick 侧守护）。
        """
        image = self.frame
        if image is None:
            image = self._capture_frame()
        roster_cls = self.team.cls_at(color) if self.team else ""
        display_name, detected_cls = detect_current_role(
            self.context, image, prefer_cls=[roster_cls], on_tick=None,
        )
        if display_name == "未知":
            self.logger.info("r3 identity: 入场帧未识别出上场角色，交由战斗循环宽限确认")
            return display_name
        role = self.roles.get(color.upper())
        # A callback may resume after dialogue and an automatic death handoff.
        # Reuse the tick's named-roster/bench proof before treating red as the
        # observed field slot. Never infer a living arrival from zero/unknown HP.
        if (
            role is not None and detected_cls != roster_cls
            and not self.context.tasker.stopping
            and self.combat_check.read_hp_from_frame(self.context, image).alive
            and self._reconcile_r3_field_color(role, display_name, detected_cls, image)
        ):
            return display_name
        self._require_roguelike3_role_identity(
            role, display_name, detected_cls,
        )
        return display_name

    def get_current_role(self) -> BaseRole | None:
        if self.team is None:
            return None
        return self.roles.get(self.team.current.upper())

    def choose_switch_color(
        self, requester: BaseRole, *, only_cls: str | None = None,
    ) -> str | None:
        """选切人目标色位；仅考虑当前可见 QTE 的 roster 色位。``only_cls`` 给定时只在这个类名的成员里选。"""
        if self.is_switch_disabled() or self.team is None or self.team.is_solo():
            return None
        from_cls = resolve_cls_label(requester.cls_name)

        if self.SWITCH_STUB:
            others = self.team.other_filled_colors()
            return others[0] if others else None

        # 只在这个类名的成员里找时，QTE 模型也只看它的色位：真机上每看一个色位 0.3–1.4 秒
        # （2026-12-11 囚笼 c21：开场三个都看要 3.2 秒，看到蓝键时已经过了两秒多）。
        wanted = list(self.team.other_filled_colors())
        if only_cls is not None:
            wanted = [
                color for color in wanted
                if (member := self.roles.get(color)) is not None and member.cls_name == only_cls
            ]
        qte_colors = (
            set(self.combat_check.detect_qte_colors(self.context, self, wanted)) if wanted else set()
        )
        now = time.monotonic()
        candidates: list[str] = []
        for color in self.team.other_filled_colors():
            if color in self._r3_defeated_colors:
                continue
            if self._switch_dead(color):
                continue
            if color not in qte_colors:
                continue
            cd_until = self._role_swap_cd_until.get(color, 0.0)
            if cd_until > now:
                role = self.roles.get(color)
                name = resolve_cls_label(role.cls_name) if role else color
                self.logger.debug(
                    "切人目标 %s (%s) 再上场 CD 中剩余 %.1fs",
                    name,
                    color,
                    cd_until - now,
                )
                continue
            candidates.append(color)
        if not candidates:
            return None

        allowed: list[tuple[str, SwitchPriority, BaseRole]] = []
        for color in candidates:
            role = self.roles.get(color)
            if role is None:
                continue
            if only_cls is not None and role.cls_name != only_cls:
                continue
            priority = role.get_switch_priority(requester)
            if priority != SwitchPriority.NO:
                allowed.append((color, priority, role))

        if not allowed:
            return None

        must_targets = [c for c, pri, _ in allowed if pri == SwitchPriority.MUST]
        if must_targets:
            return must_targets[0]

        preferred = self._rotation_preferred_cls(requester)
        if preferred is not None:
            for color, _, role in allowed:
                if role.cls_name == preferred:
                    self.logger.debug("轮切: %s 离场优先交给 %s", from_cls, preferred)
                    return color

        requester_type = _role_type_for_cls(requester.cls_name)
        if requester_type == "Attacker":
            for prefer_type in ("Support", "Tank"):
                for color, _, role in allowed:
                    if _role_type_for_cls(role.cls_name) == prefer_type:
                        return color

        return allowed[self.loop_count % len(allowed)][0]

    def _switch_dead(self, color: str) -> bool:
        """本场不再尝试的色位：连续切不动（mine），或被 FieldTracker 标死（main 的血量上限对账）。"""
        key = color.upper()
        return key in self._switch_dead_colors or self.field.is_dead(key)

    def request_role_switch(
        self, requester: BaseRole, *, opening: bool = False, only_cls: str | None = None,
        target_color: str | None = None,
    ) -> bool:
        """切人统一入口：由 BaseRole.perform(switch) 或 switch_next() 调用。

        ``opening``：开场的定向换人（逆冕先上）不等站场时长。``only_cls``：只切这个类名的成员。
        ``target_color``：调用方已经选好的目标色位，不再选第二次。
        """
        # main 的遥测语义：只要角色层发起了 request 就记一次（不管后面能不能切）。
        self.telemetry.switch_requests += 1
        from_name = resolve_cls_label(requester.cls_name)
        if self.is_switch_disabled():
            self.logger.info("切人跳过 [%s]: 切人已屏蔽", from_name)
            requester.on_switch_failed()
            return False
        if not self.can_switch(opening=opening):
            retry = self.switch_retry_cooldown_remaining()
            stay = self.field_stay_cooldown_remaining()
            if retry > 0:
                self.logger.info(
                    "切人跳过 [%s @%s]: 重试 CD 中剩余 %.1fs",
                    from_name,
                    requester.color,
                    retry,
                )
            elif stay > 0:
                self.logger.info(
                    "切人跳过 [%s @%s]: 站场 CD 中剩余 %.1fs",
                    from_name,
                    requester.color,
                    stay,
                )
            requester.on_switch_failed()
            return False

        if target_color is None:
            target_color = self.choose_switch_color(requester, only_cls=only_cls)
        if not target_color:
            self.logger.info(
                "切人跳过 [%s @%s]: 无可用 QTE 目标",
                from_name,
                requester.color,
            )
            self.last_switch_attempt_time = time.monotonic()
            self._switch_attempt_cooldown = self.switch_fail_cooldown
            requester.on_switch_failed()
            return False

        target_cls = self.team.cls_at(target_color) if self.team else ""
        self.logger.info(
            "切人执行 [%s @%s] -> [%s @%s]",
            from_name,
            requester.color,
            resolve_cls_label(target_cls),
            target_color,
        )
        if self.switch_to_color(target_color, attacker=requester, opening=opening):
            self.telemetry.switch_successes += 1
            requester.reset_state()
            requester.on_switch_succeeded()
            return True

        requester.on_switch_failed()
        return False

    def is_switch_disabled(self) -> bool:
        """切人总开关：类常量硬开关 + 低代码节点「换人开关」的 enabled。"""
        if self.SWITCH_DISABLED or self.is_inverse_crown_active():
            return True
        try:
            node = self.context.get_node_data(self.SWITCH_GATE_NODE) or {}
        except Exception:  # noqa: BLE001 - 没有这个节点（其他模式）就是开
            return False
        return not bool(node.get("enabled", True)) if isinstance(node, dict) else False

    def get_current_cls(self) -> str | None:
        if self.team is None:
            return None
        return self.team.current_cls()

    def can_switch(self, *, opening: bool = False) -> bool:
        """当前主站是否可发起切人（站场最短时长 + 失败重试 CD）。

        ``opening``：开场的定向换人不等站场时长，失败重试 CD 照旧。
        """
        if self.is_switch_disabled():
            return False
        if self.SWITCH_STUB:
            return True
        if self.switch_retry_cooldown_remaining() > 0:
            return False
        return opening or self.field_stay_cooldown_remaining() <= 0.0

    def switch_retry_cooldown_remaining(self) -> float:
        """切人失败后的重试 CD 剩余秒数。"""
        if self.last_switch_attempt_time <= 0 or self._switch_attempt_cooldown <= 0:
            return 0.0
        return max(
            0.0,
            self._switch_attempt_cooldown
            - (time.monotonic() - self.last_switch_attempt_time),
        )

    def field_stay_cooldown_remaining(self) -> float:
        """当前主站距可再切走剩余秒数（上场防抖）。"""
        if self.current_field_since <= 0:
            return 0.0
        elapsed = time.monotonic() - self.current_field_since
        return max(0.0, self.field_min_stay - elapsed)

    def role_reentry_cooldown_remaining(self, color: str) -> float:
        """指定色位离场后再切入的 CD 剩余秒数。"""
        cd_until = self._role_swap_cd_until.get(color.upper(), 0.0)
        return max(0.0, cd_until - time.monotonic())

    def role_swap_cooldown_remaining(self, color: str) -> float:
        """兼容旧名。"""
        return self.role_reentry_cooldown_remaining(color)

    def switch_cooldown_remaining(self) -> float:
        """当前主站发起切人的最大阻塞剩余秒数（站场 / 重试取较大）。"""
        return max(
            self.switch_retry_cooldown_remaining(),
            self.field_stay_cooldown_remaining(),
        )

    def switch_to_color(
        self, color: str, *, attacker: BaseRole | None = None, opening: bool = False,
    ) -> bool:
        """
        按色位切人：须先识别到目标 QTE，再盲发「攻击 + 换人」直到切换成功或超时。

        战前 roster 已写入 team；验证用 attack_template 比对目标色位 cls。
        CD 未好或 QTE 不可见 / 验证超时 → False，保持当前角色流程。
        ``opening``：开场的定向换人不等站场时长。
        """
        if self.is_switch_disabled():
            self.logger.debug("切人已暂时屏蔽")
            return False

        if self.team is None:
            return False

        target = color.upper()
        if target not in TEAM_COLORS:
            self.logger.warning("无效切人色位: %s", color)
            return False

        if target in self._r3_defeated_colors:
            self.logger.info("R03 切人跳过: %s 本场已确认阵亡", target)
            return False

        if self._switch_dead(target):
            self.logger.debug(
                "切人跳过: %s 本场已判定阵亡或连续 %d 次切不动，不再尝试",
                target,
                self._switch_fail_streak.get(target, 0),
            )
            return False

        if target == self.team.current.upper():
            return False

        target_cls = self.team.cls_at(target)
        if not target_cls:
            self.logger.debug("色位 %s 无人，跳过切人", target)
            return False

        if self.SWITCH_STUB:
            self.team.current = target
            now = time.monotonic()
            if attacker is not None:
                self._role_swap_cd_until[attacker.color.upper()] = (
                    now + self.switch_cooldown
                )
            self.current_field_since = now
            target_role = self.roles.get(target)
            if target_role is not None:
                target_role.reset_state()
            self.logger.info(
                "切人 stub -> %s (%s)",
                target,
                self.team.current_cls(),
            )
            return True

        if not self.can_switch(opening=opening):
            stay = self.field_stay_cooldown_remaining()
            retry = self.switch_retry_cooldown_remaining()
            if retry > 0:
                self.logger.info(
                    "切人重试 CD 中，剩余 %.1fs（当前 %s）",
                    retry,
                    self.team.current_cls(),
                )
            elif stay > 0:
                self.logger.info(
                    "站场 CD 中，剩余 %.1fs（当前 %s）",
                    stay,
                    self.team.current_cls(),
                )
            return False

        attacker_cb = (lambda: attacker.action.attack()) if attacker else None
        verify_timeout = self.SWITCH_VERIFY_TIMEOUT
        if attacker is not None and attacker.switch_verify_timeout is not None:
            verify_timeout = attacker.switch_verify_timeout
        switch_started = time.monotonic()
        self._r3_living_identity = None
        if not attempt_switch_to_color(
            self.context,
            target,
            target_cls,
            attacker_callback=attacker_cb,
            verify_timeout=verify_timeout,
            poll_interval=self.SWITCH_VERIFY_POLL,
            should_stop=self._should_stop,
            combat=self,
            confirmed=self.slot_identity_confirmed(target),
        ):
            elapsed = time.monotonic() - switch_started
            self.last_switch_attempt_time = time.monotonic()
            self._switch_attempt_cooldown = self.switch_fail_cooldown
            streak = self._switch_fail_streak.get(target, 0) + 1
            self._switch_fail_streak[target] = streak
            self.logger.info(
                "切人失败: %.1fs/%.1fs 内未切到 %s (%s)，继续当前角色（重试 CD %.0fs）",
                elapsed,
                verify_timeout,
                target,
                target_cls,
                self.switch_fail_cooldown,
            )
            if streak >= self.SWITCH_DEAD_AFTER_FAILURES:
                self._switch_dead_colors.add(target)
                self.logger.info(
                    "切人放弃: %s 本场连续 %d 次切不到，剩余战斗不再尝试该色位",
                    target,
                    streak,
                )
            return False

        self._switch_fail_streak.pop(target, None)
        self._switch_dead_colors.discard(target)
        now = time.monotonic()
        if attacker is not None:
            outgoing = attacker.color.upper()
            self._role_swap_cd_until[outgoing] = now + self.switch_cooldown
            self.logger.info(
                "再上场 CD: %s @%s %.0fs",
                resolve_cls_label(attacker.cls_name),
                outgoing,
                self.switch_cooldown,
            )
        if self._named_slot_skips_field_scan(target):
            self.logger.debug("轮切: %s 色位已实名，切到位后不再认人", target)
            self.current_role_name = resolve_cls_label(self.team.cls_at(target))
        else:
            image = self.frame
            if image is None:
                image = self._capture_frame()
            display_name, target_cls = self._correct_role_from_field(
                target, self.team.cls_at(target), image
            )
            if display_name != "未知":
                self.current_role_name = display_name
        self.team.current = target
        self._rotation_handoff_pending = False
        self.current_field_since = now
        target_role = self.roles.get(target)
        if target_role is not None:
            target_role.reset_state()
            self.field.role = target_role
        self.field.display_name = self.current_role_name
        self.logger.info(
            "切人成功 -> %s (%s)",
            target,
            self.team.current_cls(),
        )
        return True

    def combat_end(self) -> None:
        """Close input, freeze/emit once, then clear mutable combat state."""
        if self.fresh_entry is not None:
            self.fresh_entry.retire()
        if self.outcome is not None:
            return
        had_primary_error = self._exception_type is not None
        cleanup_reason = None
        cleanup_error: BaseException | None = None
        if self.input_scope is not None:
            try:
                if not self.input_scope.close():
                    cleanup_reason = "input_stop_unconfirmed"
            except BaseException as exc:
                cleanup_reason = "input_cleanup_exception"
                cleanup_error = exc
        if cleanup_reason and not self.out_of_combat_reason:
            # Preserve the prior empty-reason cleanup contract without
            # overwriting a real trigger such as stopped/hp_zero/exception.
            self.out_of_combat_reason = cleanup_reason
        if cleanup_error is not None and self._exception_type is None:
            self._callback_status = "ERROR"
            self._exception_type = type(cleanup_error).__name__
        self.outcome = CombatOutcome(
            exit_reason=self.out_of_combat_reason or "unknown",
            callback_status=self._callback_status,
            cleanup_reason=cleanup_reason,
            exception_type=self._exception_type,
            cleanup_exception_type=(
                type(cleanup_error).__name__ if cleanup_error is not None else None
            ),
            loop_count=self.loop_count,
            battle_state=self.battle_state,
            field_identity=self.field_identity,
            role_bindings=tuple(self._role_bindings),
            role_bindings_truncated=self._role_bindings_truncated,
        )
        # 本场遥测只落日志，不参与退战/出招决策（main 的 Phase 0 语义）。
        self.telemetry.exit_reason = self.outcome.exit_reason
        self.logger.info("战斗遥测: %s", self.telemetry.format_summary())
        emission_error: BaseException | None = None
        try:
            emit_combat_outcome(self._logger_component, self.outcome)
        except BaseException as exc:
            emission_error = exc
            # The failed sink cannot reliably report its own failure. Keep a
            # redacted immutable diagnostic for Runner/last_outcome instead.
            only_emission_error = not had_primary_error and cleanup_error is None
            self.outcome = replace(
                self.outcome,
                emission_exception_type=type(exc).__name__,
                callback_status="ERROR" if only_emission_error else self.outcome.callback_status,
                exception_type=type(exc).__name__ if only_emission_error else self.outcome.exception_type,
            )
        finally:
            self._clear_combat_state(log_end=emission_error is None)
        if cleanup_error is not None and not had_primary_error:
            raise cleanup_error
        if emission_error is not None and not had_primary_error:
            raise emission_error

    def _clear_combat_state(self, *, log_end: bool = True) -> None:
        self._in_combat = False
        self.combat_ui_visible = False
        self._combat_ui_missing_since = None
        self.frame = None
        self.qte_frame = None
        self.team = None
        self.roles = {}
        self.current_role_name = ""
        self.snapshot = None
        self._last_field_cls = ""
        self.field_identity = "unknown"
        self._ordinary_identity_unknown_since = None
        self._standing_confirmed = False
        self._standing_replaced = False
        self._standing_replaced_by = None
        self._standing_recovery_taps = 0
        self._standing_recovery_next_at = 0.0
        self._gave_up_reason = None
        self._gave_up_at = None
        self._hold_yielded = False
        self.last_switch_attempt_time = 0.0
        self._switch_attempt_cooldown = 0.0
        self._role_swap_cd_until = {}
        self._r3_defeated_colors.clear()
        self._switch_dead_colors.clear()
        self._switch_fail_streak.clear()
        self._ui_lost_frame_saved = False
        self._r3_living_identity = None
        self.current_field_since = 0.0
        self._hp_zero_since = None
        self._rotation_handoff_pending = False
        self._dodge_button_seen = False
        self._dodge_missing_ticks = 0
        self.field.reset()
        if log_end:
            reason = self.out_of_combat_reason or "unknown"
            self.logger.info("战斗结束: %s", reason)

    def _capture_frame(self) -> Any:
        """每轮循环截屏一次，供 in_combat / in_outer_interface 等复用。"""
        return capture_frame(self.context, self)

    def _check_combat_presence(self, *, current_hp: int | None = None) -> str:
        """
        更新战斗 UI 可见状态并判断是否应退战。

        固定 overlay（重启等）→ 血量连续为 0 → in_combat → in_outer_interface → 8 秒丢失超时。
        """
        exit_overlay = self.combat_check.match_exit_overlay(self.context, self)
        if exit_overlay:
            self.logger.info("识别到战斗退出界面: %s", exit_overlay)
            return "outer_interface"

        # 逆冕被顶替、或脚本已放弃本场输入后只等结算页：全灭的瞬间 HUD 还在，按血量 0 退战
        # 会让管线在战斗没结束时重启 CombatRunner。结算页替换 HUD 后由下面的丢失超时退出。
        if not self._standing_replaced and self._gave_up_reason is None:
            hp_exit = self._check_hp_zero_exit(current_hp=current_hp)
            if hp_exit:
                return hp_exit

        if self.combat_check.in_combat(self.context, self):
            self.combat_ui_visible = True
            self._last_in_combat_time = time.monotonic()
            self._combat_ui_missing_since = None
            return ""

        self.combat_ui_visible = False
        if self.fresh_entry is not None:
            self.fresh_entry.retire()

        if self.combat_check.in_outer_interface(self.context, self):
            return "outer_interface"

        now = time.monotonic()
        if self._combat_ui_missing_since is None:
            # A long role action can leave a gap between observations. Only a
            # real missing frame starts the existing continuous-loss budget.
            self._combat_ui_missing_since = now
        lost_elapsed = now - self._combat_ui_missing_since
        if lost_elapsed >= self.combat_ui_lost_timeout:
            self.logger.info(
                "战斗 UI 未命中超时 (%.1f/%.1fs)",
                lost_elapsed,
                self.combat_ui_lost_timeout,
            )
            self._dump_ui_lost_frame()
            return "combat_ui_lost"
        return ""

    def _dump_ui_lost_frame(self) -> None:
        """战斗 UI 丢失那一帧多半是结算/失败页：让 ScreenShot 节点存一张到 pi/debug，
        供之后做「真胜利/真失败」识别模板。每场最多一张，失败只记警告。"""
        if self._ui_lost_frame_saved:
            return
        self._ui_lost_frame_saved = True
        try:
            self.context.run_task(self.UI_LOST_SCREENSHOT_NODE)
        except Exception as exc:
            self.logger.warning("战斗UI丢失截图失败: %s", exc)

    def observe_hold_state(
        self, image: Any, *, same_frame_hp: tuple[FrameMetadata, HpObservation] | None = None,
    ) -> bool:
        """Check stop/death/exit from this scope's current frame, without input.

        True asks the hold owner to release and stop; a transient hidden HUD
        keeps the existing presence budget. This method never captures a frame.
        A strict positive HP read is reusable only for this exact capture.
        """
        if self._should_stop():
            self.out_of_combat_reason = "stopped"
            return True
        scope = self.input_scope
        metadata = getattr(scope, "frame_metadata", None)
        if (
            scope is None
            or scope.closed
            or scope.blocked
            or metadata is None
            or metadata.generation != scope.generation
            or self.frame is not image
        ):
            self.out_of_combat_reason = "input_frame_invalid"
            return True
        current_hp = None
        if same_frame_hp is not None:
            observed_frame, observed_hp = same_frame_hp
            if observed_frame is metadata and observed_hp.alive:
                current_hp = observed_hp.current
        exit_reason = self._check_combat_presence(current_hp=current_hp)
        if not exit_reason and self.combat_check.combat_end_condition(self.context, self):
            exit_reason = "combat_end_condition"
        if exit_reason:
            self.out_of_combat_reason = exit_reason
            return True
        return False

    def _check_hp_zero_exit(self, *, current_hp: int | None = None) -> str:
        """当前血量连续为 0 达到阈值则退战；读到非 0 会重置计时。"""
        hp = current_hp if current_hp is not None else self.combat_check.read_current_hp(self.context, self)
        if hp is not None and hp > 0:
            if self._hp_zero_since is not None and self._inverse_crown_rotation():
                self._rotation_handoff_pending = True
            self._hp_zero_since = None
            return ""
        if hp is None and self._hp_zero_since is None:
            return ""

        if hp == 0:
            self._observe_r3_defeated_role()

        now = time.monotonic()
        if self._hp_zero_since is None:
            self._hp_zero_since = now
            self.logger.info("识别到血量为 0，开始计时")
            role = self.get_current_role()
            if (
                role is not None and role.is_input_protected()
                and not self.inverse_crown_profile.enabled
            ):
                # A defeated ordinary role cannot finish its previous rotation.
                # Retire that phase before the game's automatic teammate handoff.
                role.reset_state()
            return ""

        elapsed = now - self._hp_zero_since
        if elapsed >= self.hp_zero_timeout:
            self.logger.info(
                "血量为 0 持续超时 (%.1f/%.1fs)",
                elapsed,
                self.hp_zero_timeout,
            )
            return "hp_zero"
        return ""

    def _observe_r3_defeated_role(self) -> None:
        """Remember a named teammate's death only from strict same-frame evidence.

        A defeated bench icon can still match QTE.onnx. Do not spend a switch
        window clicking it after the game has handed control to a living role.
        This state belongs to one battle and is cleared on observed revival.
        """
        if (
            not self.roguelike3_identity_required or self.team is None
            or self.frame is None or self._should_stop()
        ):
            return
        hp = self.combat_check.read_hp_from_frame(self.context, self.frame)
        if hp.current != 0 or hp.maximum is None or hp.maximum <= 0:
            return
        observed_at = time.monotonic()
        recent = self._r3_living_identity
        if (
            recent is not None and recent[0] == self.team.current.upper()
            and recent[1] == hp.maximum
            and 0 <= observed_at - recent[2] <= self.R3_DEATH_IDENTITY_MAX_AGE
        ):
            # Death darkens the attack icon before the next tick. This bounded
            # continuity only removes a switch target; it never admits input.
            self._record_r3_defeat(recent[0], hp.text)
            return
        display_name, detected_cls = detect_current_role(
            self.context, self.frame, on_tick=None,
        )
        if self._should_stop():
            return
        color = self._r3_named_field_color(display_name, detected_cls)
        if color is not None:
            self._record_r3_defeat(color, hp.text)

    def _r3_named_field_color(self, display_name: str, detected_cls: str) -> str | None:
        if self.team is None or display_name == "未知":
            return None
        names = load_confirmed_role_names(
            self.context, {color: self.team.cls_at(color) for color in TEAM_COLORS},
        )
        if names is None:
            return None
        matches = [
            color for color in self.team.filled_colors()
            if self.team.cls_at(color) == detected_cls
            and ROLE_ACTIONS[names[color]].get("name") == display_name
        ]
        if len(matches) != 1:
            return None
        color = matches[0]
        role = self.roles.get(color)
        if (
            role is None or role.requested_cls_name != detected_cls
            or role.fallback_reason is not None
            or role.implementation_name.rsplit(".", 1)[-1] != detected_cls
        ):
            return None
        return color

    def _remember_r3_living_identity(
        self, display_name: str, detected_cls: str, image: Any,
        *, hp: HpObservation | None = None,
    ) -> None:
        """Bind the existing positive identity check to HP on that exact frame."""
        if not self.roguelike3_identity_required or self._should_stop():
            return
        color = self._r3_named_field_color(display_name, detected_cls)
        if color is None:
            self._r3_living_identity = None
            return
        if hp is None:
            hp = self.combat_check.read_hp_from_frame(self.context, image)
        if hp.alive:
            self._r3_living_identity = (color, hp.maximum, time.monotonic())
        elif hp.current == 0 and hp.maximum is not None and hp.maximum > 0:
            self._record_r3_defeat(color, hp.text)

    def _record_r3_defeat(self, color: str, hp_text: str) -> None:
        if color not in self._r3_defeated_colors:
            self._r3_defeated_colors.add(color)
            self.logger.info("R03 本场阵亡: @%s hp=%s", color, hp_text)
        self._r3_living_identity = None

    def _entry_exit_pending(self) -> bool:
        """Keep a proven exit for the whole entry; an observed Stop wins."""
        if self._should_stop():
            self.out_of_combat_reason = "stopped"
        return bool(self.out_of_combat_reason)

    def _entry_exit_on_current_frame(self) -> bool:
        if self._entry_exit_pending():
            return True
        if self.frame is None:
            return False
        overlay = self.combat_check.match_exit_overlay(self.context, self)
        if self._entry_exit_pending():
            return True
        if not overlay:
            return False
        self.out_of_combat_reason = "outer_interface"
        self.logger.info("识别到战斗退出界面: %s", overlay)
        return True

    def _entry_hud_ready(self, image: Any) -> bool:
        """A current frame may authorize entry input only with a positive HUD."""
        if image is None or self.frame is not image or self._entry_exit_on_current_frame():
            return False
        hud = self.combat_check.in_combat(self.context, self)
        return not self._entry_exit_pending() and hud

    def _wait_in_combat(self) -> None:
        deadline = time.monotonic() + self.wait_combat_time
        while time.monotonic() < deadline:
            if self._entry_exit_pending():
                return
            image = self._capture_frame()
            if self._entry_hud_ready(image):
                self._in_combat = True
                return
            if self._entry_exit_pending():
                return
            time.sleep(self.WAIT_POLL_INTERVAL)

        if self._entry_exit_pending():
            return
        self.logger.info("等待进入战斗超时")
        self.out_of_combat_reason = "enter_timeout"

    def _should_stop(self) -> bool:
        return bool(self.context.tasker.stopping)

    def _sleep_check(self) -> None:
        if self._should_stop() or self._hp_zero_since is not None or self.sleep_check_interval <= 0:
            return
        role = self.get_current_role()
        on_tick = (
            role.action.attack
            if role is not None and not self.is_observation_protected()
            else None
        )
        active_delay(
            self.sleep_check_interval,
            on_tick=on_tick,
            should_stop=self._should_stop,
        )
