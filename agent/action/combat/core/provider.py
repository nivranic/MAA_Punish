# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, distribute, sublicense, and/or sell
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
MAA_Punish 战斗识别
作者:overflow65537
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from maa.define import OCRResult

from action.combat.capture import capture_frame
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.role import resolve_cls_label
from action.combat.core.role_detect import detect_current_role
from action.combat.core.switch import (
    CHAR_CHECK_ATTACK_COUNT,
    blind_attack_click,
    detect_visible_team_colors,
)
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_COLORS,
    TeamSnapshot,
    entry_qte_bench_colors,
    format_team_snapshot_line,
    load_confirmed_role_names,
    load_team_roster_from_context,
    roster_from_entry_qte,
    should_infer_team_size_from_qte,
)
from action.combat.qte import detect_qte
from action.combat.qte_release import recognize_release_qte

if TYPE_CHECKING:
    from maa.context import Context

    from action.combat.core.session import CombatTask

logger = logging.getLogger(__name__)

# 退战时优先于「战斗中」检测的固定 overlay 节点（全模式启用）
COMBAT_EXIT_OVERLAY_NODES = ("重启_寒境曙光",)
COMBAT_HP_NODE = "检查血量"
_HP_FRACTION_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
_STRICT_HP_FRACTION_RE = re.compile(r"\s*([0-9]+)\s*/\s*([0-9]+)\s*")


class Roguelike3IdentityError(RuntimeError):
    """A task-local R03 identity policy rejected further combat input."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class CombatExitPolicyError(ValueError):
    """The current task supplied an invalid recognition-only exit list."""


class ExplicitTeamEntryError(RuntimeError):
    """A declared battle roster could not authorize entry."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def parse_explicit_entry_roster(
    context: Context, published: dict[str, str] | None,
) -> tuple[TeamSnapshot, str] | None:
    """Validate the roster without observing or interacting with the game."""
    if not published or "current" not in published:
        return None
    snapshot = None if should_infer_team_size_from_qte(published) else TeamSnapshot.from_dict(published)
    role_names = load_confirmed_role_names(context, published) if snapshot is not None else None
    if snapshot is None or role_names is None:
        raise ExplicitTeamEntryError("explicit_entry_roster_invalid")
    return snapshot, role_names[snapshot.current]


def roguelike3_identity_required(node_data: dict | None) -> bool:
    """Consume only the current CombatRunner node's explicit task policy."""
    # Preserve the shared inverse-profile parser's malformed-node contract.
    if not isinstance(node_data, dict):
        return False
    attach = node_data.get("attach") or {}
    if not isinstance(attach, dict) or "roguelike3_identity" not in attach:
        return False
    policy = attach["roguelike3_identity"]
    if (
        not isinstance(policy, dict)
        or set(policy) != {"version", "require_known_field"}
        or type(policy["version"]) is not int
        or policy["version"] != 1
        or policy["require_known_field"] is not True
    ):
        raise Roguelike3IdentityError("r3_identity_policy_invalid")
    return True


def require_roguelike3_field_identity(
    display_name: str, detected_cls: str, expected_cls: str = "",
) -> None:
    """Known generic characters are valid; an unknown generic fallback is not."""
    if (
        not isinstance(display_name, str)
        or not display_name.strip()
        or display_name.strip().casefold() in ("未知", "unknown")
        or not isinstance(detected_cls, str)
        or not detected_cls.strip()
    ):
        raise Roguelike3IdentityError("r3_field_identity_unknown")
    if expected_cls and expected_cls != GENERIC_CLS_NAME and detected_cls != expected_cls:
        raise Roguelike3IdentityError("r3_field_identity_mismatch")


def parse_hp_current(text: str) -> int | None:
    """从「当前/上限」OCR 文本解析当前血量；无法解析时返回 None。"""
    match = _HP_FRACTION_RE.search(text or "")
    if match is None:
        return None
    return int(match.group(1))


@dataclass(frozen=True, slots=True)
class HpObservation:
    """Strict HP evidence; unknown and zero never authorize a new input."""

    current: int | None
    maximum: int | None
    reason: str
    text: str = ""
    error_type: str = ""

    @property
    def alive(self) -> bool:
        return (
            self.reason == "alive"
            and self.current is not None
            and self.maximum is not None
            and 0 < self.current <= self.maximum
        )


def parse_hp_fraction(text: Any) -> HpObservation:
    """Require the entire current/maximum fraction, without OCR substitutions.

    In particular, the observed truncated 10509/105 is unknown, not alive.
    This opt-in parser deliberately does not change parse_hp_current semantics.
    """
    if not isinstance(text, str):
        return HpObservation(None, None, "hp_text_invalid")
    evidence = text[:128]
    match = _STRICT_HP_FRACTION_RE.fullmatch(text)
    if match is None:
        return HpObservation(None, None, "hp_text_invalid", evidence)
    try:
        current, maximum = int(match.group(1)), int(match.group(2))
    except ValueError:
        return HpObservation(None, None, "hp_text_invalid", evidence)
    if maximum <= 0 or not 0 <= current <= maximum:
        return HpObservation(None, None, "hp_out_of_range", evidence)
    return HpObservation(current, maximum, "alive" if current > 0 else "dead", evidence)


class BaseCombatCheck(ABC):
    """战斗识别基类。"""

    exit_nodes: tuple[str, ...] = ()

    def _get_frame(self, context: Context, combat: CombatTask) -> Any:
        """优先复用 combat.frame，避免同轮循环重复截屏。"""
        if combat.frame is not None:
            return combat.frame
        return capture_frame(context, combat)

    @abstractmethod
    def in_combat(self, context: Context, combat: CombatTask) -> bool:
        """是否识别到战斗 UI（如闪避键）。动画遮挡导致短暂未命中时，框架不会立刻退战。"""

    def match_exit_overlay(self, context: Context, combat: CombatTask) -> str | None:
        """识别固定退战界面和本任务的交接条件；不执行节点动作。"""
        image = self._get_frame(context, combat)
        for name in (*COMBAT_EXIT_OVERLAY_NODES, *self.exit_nodes):
            result = context.run_recognition(name, image)
            if result and result.hit:
                logger.debug("识别到战斗退出界面: %s", name)
                return name
        return None

    def read_current_hp(self, context: Context, combat: CombatTask) -> int | None:
        """读取节点「检查血量」的当前值；未识别或无法解析时返回 None。"""
        image = self._get_frame(context, combat)
        result = context.run_recognition(COMBAT_HP_NODE, image)
        if not (result and result.hit and result.best_result is not None):
            return None
        text = getattr(result.best_result, "text", None)
        if not text:
            return None
        return parse_hp_current(str(text))

    def read_hp_from_frame(self, context: Context, image: Any) -> HpObservation:
        """Read strict HP from the supplied frame and current Context HP node.

        No capture, Controller lookup, ROI override, or fallback to cached_image.
        An ambiguous numeric run or trailing background letters may be reread
        with a white-text filter in an isolated Context. Both observed numeric
        fields must remain unchanged.
        The caller owns frame provenance and any device-specific calibration.
        """
        if image is None:
            return HpObservation(None, None, "hp_frame_missing")
        try:
            result = context.run_recognition(COMBAT_HP_NODE, image)
        except Exception as exc:
            return HpObservation(None, None, "hp_recognition_error", error_type=type(exc).__name__)
        if result is None:
            return HpObservation(None, None, "hp_not_recognized")
        try:
            hit = getattr(result, "hit", None)
            if type(hit) is not bool:
                return HpObservation(None, None, "hp_detail_invalid")
            if not hit:
                recovered = self._reread_hp_fraction(context, image, result)
                if recovered is not None:
                    return recovered
                return HpObservation(None, None, "hp_not_recognized")
            best = getattr(result, "best_result", None)
            text = getattr(best, "text", None)
            if best is None or not isinstance(text, str):
                return HpObservation(None, None, "hp_detail_invalid")
            hp = parse_hp_fraction(text)
            if hp.reason == "hp_text_invalid":
                recovered = self._reread_hp_fraction(context, image, result)
                if recovered is not None:
                    return recovered
        except Exception as exc:
            return HpObservation(None, None, "hp_detail_invalid", error_type=type(exc).__name__)
        return hp

    @staticmethod
    def _reread_hp_fraction(context: Context, image: Any, result: Any) -> HpObservation | None:
        """Resolve observed slash/background ambiguity without guessing digits.

        Filtering all HP reads loses valid low-HP/death text. Restrict the
        second pass to one failed all-digit result or a complete fraction with
        trailing letters. Require exact agreement of both numeric fields.
        """
        readings = getattr(result, "all_results", None)
        if not isinstance(readings, list) or len(readings) != 1:
            return None
        raw = readings[0]
        if not isinstance(raw, OCRResult) or not isinstance(raw.text, str):
            return None
        separator_error = (
            result.hit is False and re.fullmatch(r"[0-9]{3,13}", raw.text) is not None
        )
        trailing = None
        if result.hit is True and getattr(result.best_result, "text", None) == raw.text:
            trailing = re.fullmatch(r"\s*([0-9]+)\s*/\s*([0-9]+)\s*[A-Za-z]+\s*", raw.text)
            if trailing and parse_hp_fraction(f"{trailing[1]}/{trailing[2]}").reason not in {"alive", "dead"}:
                return None
        if not separator_error and trailing is None:
            return None
        if getattr(context.tasker, "stopping", False):
            return None
        try:
            child = context.clone()
            if not child.override_pipeline({COMBAT_HP_NODE: {
                "recognition": {"param": {"color_filter": "检查血量_白字"}},
            }}):
                return None
            reread = child.run_recognition(COMBAT_HP_NODE, image)
            if getattr(context.tasker, "stopping", False):
                return None
            if not reread or reread.hit is not True:
                return None
            text = getattr(reread.best_result, "text", None)
            hp = parse_hp_fraction(text)
            if hp.reason not in {"alive", "dead"}:
                return None
            match = _STRICT_HP_FRACTION_RE.fullmatch(text)
            if trailing is not None:
                if match.groups() != trailing.groups():
                    return None
            elif raw.text not in {match[1] + separator + match[2] for separator in ("1", "7")}:
                return None
            logger.info("同帧血量复核: %s -> %s", raw.text, text)
            return hp
        except Exception:
            # An unavailable second read never converts unknown HP to alive.
            return None

    def in_outer_interface(self, context: Context, combat: CombatTask) -> bool:
        """是否处于战斗外界面（结算、菜单、大地图等）。仅在 in_combat 未命中时调用。"""
        return False

    def _require_r3_hud_field_identity(
        self, context: Context, image: Any, published: dict[str, str],
    ) -> None:
        """同帧无输入身份证据：严格血量 OCR 可解析 + QTE 色位不超出名单。

        血量条只在战斗 HUD 存在（过场遮罩时不可读→暂态 unknown，交由既有
        宽限预算重试）；不依赖检查闪避模板——其 ROI 按标准战斗 HUD 标定，
        R03 动作 HUD 的闪避键在 ROI 之外（2026-11-03 run_101003 拒识帧实证）。
        与像素身份同样 fail-closed：色位超出名单=异队，立即拒绝（mismatch 不
        给宽限）。名单为空（组成不可验，如 R03 编队未走 RoleSelection）时跳过
        色位核对，战斗按通用单人队兜底。证据全部来自同一帧，且全程零输入。
        """
        expected = {
            color for color in TEAM_COLORS if str(published.get(color) or "").strip()
        }
        if expected:
            visible = detect_visible_team_colors(context, image)
            if any(color not in expected for color in visible):
                raise Roguelike3IdentityError("r3_field_identity_mismatch")
        hp = self.read_hp_from_frame(context, image)
        logger.info(
            "r3 hud 证据: expected=%s hp=%s text=%r", sorted(expected), hp.reason, hp.text,
        )
        if hp.maximum is None:
            raise Roguelike3IdentityError("r3_field_identity_unknown")

    def detect_team(self, context: Context, combat: CombatTask) -> TeamSnapshot | None:
        """识别进战时的队伍与当前色位。"""
        return None

    def detect_qte_colors(
        self, context: Context, combat: CombatTask, colors: list[str] | None = None,
    ) -> list[str]:
        """当前 QTE 换人区可见且有色位配置的色位（不含 current）。``colors``：只看这些色位。"""
        if combat.team is None or combat.team.is_solo():
            return []
        image = self._get_frame(context, combat)
        combat.qte_frame = detect_qte(context, image, getattr(combat, "qte_frame", None))
        allowed = set(TEAM_COLORS) if colors is None else {c.upper() for c in colors}
        filled = set(combat.team.filled_colors())
        cur = combat.team.current.upper()
        return [
            c
            for c in TEAM_COLORS
            if c != cur
            and c in filled
            and c in allowed
            and combat.qte_frame.switch_target(c) is not None
        ]

    def combat_end_condition(self, context: Context, combat: CombatTask) -> bool:
        """额外结束条件（如 Boss 死亡、任务完成）。默认不主动结束。"""
        return False

    def check_battle_state(self, context: Context, combat: CombatTask) -> str:
        """战斗状态识别（阶段、大招、切人等）。Phase 1 仅写入 combat，不参与分支。"""
        return "unknown"

    def on_combat_check(self, context: Context, combat: CombatTask) -> bool:
        """每轮循环前置校验。返回 False 则强制退战。"""
        return True


class CombatCheck(BaseCombatCheck):
    """战斗识别实现。在此类中编写/调整识别逻辑。"""

    def __init__(self, *, exit_nodes: tuple[str, ...] | list[str] = ()):
        if not isinstance(exit_nodes, (tuple, list)) or any(
            not isinstance(name, str) or not name.strip() for name in exit_nodes
        ):
            raise CombatExitPolicyError("combat_exit_nodes must be a list of node names")
        self.exit_nodes = tuple(dict.fromkeys(exit_nodes))

    def in_combat(self, context: Context, combat: CombatTask) -> bool:
        """
        是否识别到战斗 UI。

        默认复用 Pipeline 节点「战斗中」（闪避键模板）。
        部分角色攻击动画会短暂遮挡该 UI，框架侧会容忍连续未命中 8 秒。
        """
        image = self._get_frame(context, combat)
        result = context.run_recognition("战斗中", image)
        return bool(result and result.hit)

    def in_outer_interface(self, context: Context, combat: CombatTask) -> bool:
        """
        是否处于战斗外界面。命中后立即退战。

        仅在 in_combat 未命中时由框架调用；可复用 combat.frame。
        """
        image = self._get_frame(context, combat)
        result = context.run_recognition("返回主菜单", image)
        return bool(result and result.hit)

    def _verify_explicit_team_on_frame(
        self, context: Context, combat: CombatTask, snapshot: TeamSnapshot, role_name: str,
    ) -> bool:
        """核对实名首发和后排色位，仅使用同一帧与识别节点。"""
        if context.tasker.stopping:
            return False
        image = self._get_frame(context, combat)
        if getattr(combat, "_loading_entry_team", False) and combat._entry_exit_on_current_frame():
            return False
        if context.tasker.stopping:
            return False
        if image is None:
            raise ExplicitTeamEntryError("explicit_entry_hud_unconfirmed")

        expected_name = str(ROLE_ACTIONS[role_name].get("name") or role_name)
        expected_cls = snapshot.current_cls()
        actual_name, actual_cls = detect_current_role(context, image, on_tick=None)
        if context.tasker.stopping:
            return False
        if (actual_name, actual_cls) != (expected_name, expected_cls):
            logger.warning(
                "显式首发与场上角色不符: 色位=%s 预期=%s/%s 实际=%s/%s",
                snapshot.current, expected_name, expected_cls, actual_name, actual_cls,
            )
            raise ExplicitTeamEntryError("explicit_entry_hud_unconfirmed")

        visible = set(detect_visible_team_colors(context, image))
        for color in TEAM_COLORS:
            if color not in visible and recognize_release_qte(context, color, image) is not None:
                visible.add(color)
        if context.tasker.stopping:
            return False
        expected = set(snapshot.other_filled_colors())
        if visible != expected:
            logger.warning(
                "显式队伍的后排色位与本帧不符: 预期=%s 实际=%s",
                sorted(expected), sorted(visible),
            )
            raise ExplicitTeamEntryError("explicit_entry_hud_unconfirmed")
        return True

    def detect_team(self, context: Context, combat: CombatTask) -> TeamSnapshot | None:
        """
        进战实名编队可指定首发；既有选人名单默认首发红位。

        有专属战斗逻辑时采用选人名单。无实名首发且名单全是通用作战（或无名单）时，
        先识别场上角色，再截一帧看黄/蓝 QTE 定人数。
        """
        r3_identity = getattr(combat, "roguelike3_identity_required", False)
        published = load_team_roster_from_context(context, include_current=not r3_identity)
        explicit_entry = parse_explicit_entry_roster(context, published)
        if explicit_entry is not None:
            snapshot, role_name = explicit_entry
            if not self._verify_explicit_team_on_frame(context, combat, snapshot, role_name):
                return None
            snapshot.entry_verified = True
            combat.current_role_name = role_name
            logger.info(format_team_snapshot_line(snapshot))
            return snapshot

        use_published = not should_infer_team_size_from_qte(published)
        if use_published and not r3_identity:
            snapshot = TeamSnapshot.from_dict({**(published or {}), "current": "R"})
            if snapshot is None:
                fallback = (published or {}).get("R") or GENERIC_CLS_NAME
                logger.warning("选人名单无法组成队伍，按单人队: %s", published)
                return TeamSnapshot.solo(fallback)
            combat.current_role_name = resolve_cls_label(snapshot.R)
            logger.debug("进战采用选人名单，跳过 QTE 人数判断")
            logger.info(format_team_snapshot_line(snapshot))
            return snapshot

        if r3_identity and use_published:
            # R03 身份策略禁止确认前发输入，attack_template 认角色又需要出招帧，
            # 像素身份在首战必然死锁（2026-11-03 run_091539/092554 实证 15s
            # 干净帧零命中）。名单+同帧 HUD 组成级证据同样 fail-closed。
            snapshot = TeamSnapshot.from_dict({**(published or {}), "current": "R"})
            if snapshot is None or not snapshot.R:
                raise Roguelike3IdentityError("r3_published_roster_invalid")
            image = self._get_frame(context, combat)
            self._require_r3_hud_field_identity(context, image, published or {})
            combat.field_identity = "confirmed"
            combat.current_role_name = resolve_cls_label(snapshot.R)
            logger.info(
                "进战名单+HUD证据确认身份（无输入）: %s",
                format_team_snapshot_line(snapshot),
            )
            return snapshot

        if r3_identity:
            # R03 编队走自家节点（选择首发/编队完成），战斗队伍色位从未发布——
            # 组成不可验，按通用单人队应战（CombatRunner 对未知角色存活）；
            # HUD 证据（闪避键+严格血量）仍确保只在真实战斗画面放行。
            image = self._get_frame(context, combat)
            self._require_r3_hud_field_identity(context, image, {})
            combat.field_identity = "confirmed"
            combat.current_role_name = resolve_cls_label(GENERIC_CLS_NAME)
            logger.info("进战无名单，HUD证据确认在战（通用单人队、无输入）")
            return TeamSnapshot.solo(GENERIC_CLS_NAME)

        image = self._get_frame(context, combat)
        prefer: list[str] = []
        if published:
            for color in TEAM_COLORS:
                cls_name = str(published.get(color) or "").strip()
                if cls_name and cls_name not in prefer:
                    prefer.append(cls_name)
        protected = (
            hasattr(combat, "is_observation_protected")
            and combat.is_observation_protected()
        )
        loading_entry = getattr(combat, "_loading_entry_team", False)
        display_name, field_cls = detect_current_role(
            context,
            image,
            prefer_cls=prefer,
            cancel_after_tick=combat._entry_exit_pending if loading_entry else None,
            on_tick=(
                None if protected or r3_identity else lambda: blind_attack_click(
                    context, attack_count=CHAR_CHECK_ATTACK_COUNT, combat=combat
                )
            ),
        )
        if loading_entry and combat._entry_exit_pending():
            # A later assist frame handed control back to the task owner.
            return None
        if r3_identity:
            combat.field_identity = "unknown"
            require_roguelike3_field_identity(
                display_name, field_cls, (published or {}).get("R", ""),
            )
            combat.field_identity = "confirmed"
        combat.current_role_name = display_name

        if use_published:
            snapshot = TeamSnapshot.from_dict({**published, "current": "R"})
            if snapshot is None or not snapshot.R:
                raise Roguelike3IdentityError("r3_published_roster_invalid")
            return snapshot

        combat.frame = None
        image = self._get_frame(context, combat)
        if loading_entry and combat._entry_exit_on_current_frame():
            return None
        visible_qte = detect_visible_team_colors(context, image)

        roster = roster_from_entry_qte(field_cls, visible_qte, published)
        bench = entry_qte_bench_colors(visible_qte)
        if len(bench) >= 2:
            team_type = "三人队"
        elif len(bench) == 1:
            team_type = "两人队"
        else:
            team_type = "单人队"
        logger.debug(
            "进战 QTE 检查: 可见=%s → %s",
            ",".join(bench) or "无",
            team_type,
        )

        snapshot = TeamSnapshot.from_dict({**roster, "current": "R"})
        if snapshot is None:
            return TeamSnapshot.solo(roster.get("R") or field_cls or GENERIC_CLS_NAME)

        logger.info(format_team_snapshot_line(snapshot))
        return snapshot
