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

"""逆冕战斗程序。

普通轮切路径沿用原状态机（普攻积球 → 特殊球长按 → 蓄力横扫 → 大招 → 切人），
大招改成长按 ``_ULT_HOLD_MS``（万劫），等到资源条读空再收尾。

单体站场路径（囚笼，2026-12-10 照用户 11-09 录屏改）：上场先普攻攒球，再一下一下按红／蓝球——
每下之后看厄债条，涨了就接着按，没涨就补一段普攻并把下一按加长；条满、大招键亮就按住大招，
演出完从头再来。这条路径没有「预算耗尽即放弃本场」的分支。

厄债条与大招键的像素判据按 2026-12-09 囚笼实战帧标定；各处时长是输入预算，不证明游戏内状态。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, fields, replace
from enum import Enum
import json
import math

import numpy as np

from action.combat.core.role import BaseRole
from action.combat.core.provider import HpObservation
from action.combat.config.inverse_crown_profile import InverseCrownUnavailable
from action.combat.input_control import (
    CombatHoldStartTimeout,
    CombatHoldYielded,
    CombatInputError,
    CombatTapStartTimeout,
)
from action.combat.input_control import primary_input_position
from action.basics.InterfaceZone import roi_zone_controller as roi_zones
from action.basics.InterfaceZone.hud_roi_calibration import hud_overrides_from_cache

_ENERGY_FULL_NODE = "检查逆冕能量即将满"
_ENERGY_EMPTY_NODE = "检查逆冕能量空"
_SPECIAL_BALL_NODE = "检查逆冕特殊球"
_SKILL_CHARGE_TIMEOUT = 10.0
_SKILL_CAST_MAX = 20
_FARM_MAX_TICKS = 20
_SPECIAL_BALL_MIN = 7
# 信号球攒到这个数就去按特殊球打连段。数值沿用原先的「红环阈值」（SS 8、SSS 12，方案 3.2 阶级表；未识别阶级不继承账号上限），
# 但含义更正：特殊球外圈那道红色刻度环是深渊相倒计时，不是大招就绪信号（2026-12-10，台账 §2.637）。
_RED_RING_READY_BASE = 8
_RED_RING_READY_SSS = 12
# 以下时长为临时先验，未经真机标定；只作输入预算，不证明游戏内状态。
_BURST_HOLD_MS = 3000
_CHARGED_SLASH_MS = 4000
_SINGLE_PREPARE_TIMEOUT = 30.0
# 2026-12-07 囚笼 A 区地狱首战：技能 2 s 松手后 15 s 内 HUD 没回来，预算耗尽抛 CombatInputError，
# 失效保护顺手停掉了整条任务链。本阶段只观察、不发输入，预算放到 45 s；演出实际时长等连续录像标定。
_SINGLE_FINISH_TIMEOUT = 45.0
# 2026-12-09 囚笼 C 区地狱：大招演出约 4 s（录像 128–131 s 为过场帧，132 s HUD 回来），资源条也从红满
# 变成空槽，但「空」要 639 个像素全部落在训练场标定的窄色带里，实战背景下一直是 unknown，站桩 32 s
# 后才碰上一帧命中，松手后 15 s 阵亡。松手满此时长、HUD 可读且资源条不再是满的，就回到准备阶段。
_SINGLE_FINISH_RESUME_SECONDS = 6.0
# 2026-12-10 按用户 11-09 录屏与攻略原文改（台账 §2.637）：大招要 360 厄债，大招键亮后按住到蓄力条满是万劫。
# 录屏两场分别按了约 3 s 和约 4.5 s，这里留余量；按满前松手是断念。
_SINGLE_SKILL_HOLD_SECONDS = 5.5
# 上场先点普攻约 3 s 攒球（录屏连击 3→11）。A 区实战：刚上场就按球键 3 s，厄债不动，先长按普攻之后才开始涨。
_SINGLE_OPENING_ATTACK_SECONDS = 3.0
# 按红／蓝球（一键连）攒厄债。录屏是一下一下按：每下按住 0.8–1.0 s、松手约 0.8 s，四下攒满。
# 「一直按住会不会自己连」没有证据，所以先按短的：这一下按完厄债条没涨，就补一段普攻、下一次按得更长；
# 最长一档就是 12-10 上午之前的长按。按住期间条读到满就松手，至少按 1.5 s 再看条。
_SINGLE_BALL_MIN_SECONDS = 1.5
_SINGLE_BALL_HOLDS = (1.5, 3.0, 8.0)
# 松手前后厄债条点亮占比至少差这么多（约 30 厄债，一格 90 的三分之一）才算这一下按出了东西。
_SINGLE_DEBT_GAIN = 0.08
# 按完球条还没满时补一段普攻再按（踏破最后一段得 90 厄债）。
_SINGLE_SETTLE_ATTACK_SECONDS = 2.0
# 普通轮切路径的大招长按（万劫）。
_ULT_HOLD_MS = 5500
# 厄债条「满」：红填充加白色高光占到 95% 以上（2026-12-09 囚笼 A 区录像，满条期间 0.95–1.00，没满时不超过 0.50）。
_DEBT_FULL_RATIO = 0.95


def _debt_bar_lit(image) -> tuple[float, float] | None:
    """厄债条里「点亮」与「红色填充」各自的占比；不是 720p 布局时返回 None。

    点亮＝红色填充或白色高光。实战里满条的左段会变成白色高光（2026-12-09 囚笼 C 区），
    所以白色也算点亮；但红色必须过半，整屏白闪才不会被读成满。
    """
    if (
        not isinstance(image, np.ndarray) or image.dtype != np.uint8
        or image.shape != (720, 1280, 3)
    ):
        return None
    bar = image[62:65, 76:289].astype(np.int16)
    blue, green, red = (bar[..., channel] for channel in range(3))
    warm = (red >= 120) & (red - blue >= 50) & (red - green >= 20)
    white = (blue >= 190) & (green >= 190) & (red >= 190)
    return float(np.mean(warm | white)), float(np.mean(warm))


def debt_fill_ratio(image) -> float | None:
    """厄债条点亮的占比；不是 720p 布局或坐标越界时返回 None。

    万事等人的蓝色必杀能量条不计入，所以逆冕刚上场、条还显示成蓝色时读数是 0。
    只描述外观，不换算厄债点数。
    """
    lit = _debt_bar_lit(image)
    return None if lit is None else lit[0]


def debt_is_full(image) -> bool:
    """厄债条读满：点亮 95% 以上且红色填充过半。

    2026-12-09 囚笼 A 区录像：满条期间点亮占比 0.95–1.00，没满时不超过 0.50。
    """
    lit = _debt_bar_lit(image)
    return lit is not None and lit[0] >= _DEBT_FULL_RATIO and lit[1] >= 0.5

# Budgets for the experimental signal-driven consumer. The live single-target
# input cycle uses its own preparation/consumption limits and bounded holds.
_STATIONARY_BUDGETS = {
    "prepare": 5.0,
    "special_hold": 5.0,
    "attack_settlement": 5.0,
    "ultimate_charge": 10.0,
    "slash_attack": 10.0,
    "ultimate_finish": 10.0,
}
_SNAPSHOT_MAX_AGE = 1.0  # Host acquisition-completion age, not device frame age.


class _StationarySnapshotExpired(CombatInputError):
    """A correctly bound observation aged out before input."""


def _stationary_special_color(image, node) -> str:
    """Read conservative BGR color evidence, never activation or skill phase.

    The inner-circle proportions and channel margins were checked against the
    labelled 720p red/blue frames. Other layouts, gray slots and real occlusion
    still need device examples; unsupported or conflicting evidence is UNKNOWN.
    """
    if (
        not isinstance(image, np.ndarray) or image.dtype != np.uint8
        or image.ndim != 3 or image.shape[2] != 3 or not image.size
        or not isinstance(node, dict)
    ):
        return "unknown"
    recognition = node.get("recognition")
    param = recognition.get("param") if isinstance(recognition, dict) else None
    if not isinstance(param, dict):
        return "unknown"
    roi, offset = param.get("roi"), param.get("roi_offset")
    if any(
        not isinstance(rect, list) or len(rect) != 4
        or any(type(value) is not int for value in rect)
        for rect in (roi, offset)
    ):
        return "unknown"
    x, y, width, height = (value + shift for value, shift in zip(roi, offset))
    if (
        roi[2] <= 0 or roi[3] <= 0 or offset[2:] != [0, 0]
        or min(width, height) < 20
        or x < 0 or y < 0 or x + width > image.shape[1]
        or y + height > image.shape[0]
    ):
        return "unknown"

    # Stay inside the colored center: the outer ring can itself contain red
    # while the center is blue. int16 prevents uint8 subtraction wrapping.
    pixels = image[y:y + height, x:x + width].astype(np.int16)
    blue, green, red = (pixels[..., channel] for channel in range(3))
    blue_support = (blue >= 90) & (blue - red >= 25) & (blue - green >= 8)
    red_support = (red >= 90) & (red - blue >= 25) & (red - green >= 25)
    yy, xx = np.ogrid[:height, :width]
    cx, cy = (width - 1) / 2, (height - 1) / 2
    inner = (xx - cx) ** 2 + (yy - cy) ** 2 <= (min(width, height) * 0.22) ** 2
    quadrants = (
        inner & (xx < cx) & (yy < cy), inner & (xx >= cx) & (yy < cy),
        inner & (xx < cx) & (yy >= cy), inner & (xx >= cx) & (yy >= cy),
    )
    for color, support, opposite in (
        ("blue", blue_support, red_support), ("red", red_support, blue_support),
    ):
        if (
            np.mean(support[inner]) >= 0.60
            and np.mean(opposite[inner]) <= 0.02
            and all(np.mean(support[quadrant]) >= 0.40 for quadrant in quadrants)
        ):
            return color
    return "unknown"


class _HoldYielded(BaseException):
    """A hold released because the battle ended (or the standing character fell).

    Raised only after the scope confirmed the release. It is not an Exception on purpose:
    the stage handlers that fail the scope on any error must not see it; only do_perform does.
    """


class _Signal(Enum):
    UNKNOWN = "unknown"
    NO = "no"
    YES = "yes"


class _HoldOutcome(Enum):
    """单体路径一次阶段输入的结果。"""

    DEFERRED = "deferred"    # 决策帧在按下前过期：没有下发任何触摸，下一拍重来
    HELD = "held"            # 固定长按按满了请求的时长
    OBSERVED = "observed"    # 自适应长按等到了要观察的状态
    EXHAUSTED = "exhausted"  # 自适应长按按到最长时间也没等到


@dataclass(frozen=True, slots=True)
class _StationaryVisualGeometry:
    screen_size: tuple[int, int]
    resource_roi: tuple[int, int, int, int]
    skill_roi: tuple[int, int, int, int]
    skill_center: tuple[int, int]
    core_roi: tuple[int, int, int, int] | None = None


_SINGLE_ULTIMATE_GEOMETRY = _StationaryVisualGeometry(
    (1280, 720), (76, 62, 213, 3), (942, 594, 124, 126), (1004, 657), (493, 602, 294, 50),
)


def _supported_visual_geometry(image, geometry) -> bool:
    """Only the manually compared 720p dimensions are supported initially."""
    if (
        not isinstance(image, np.ndarray) or image.dtype != np.uint8
        or image.shape != (720, 1280, 3)
        or not isinstance(geometry, _StationaryVisualGeometry)
        or type(geometry.screen_size) is not tuple
        or any(type(value) is not int for value in geometry.screen_size)
        or geometry.screen_size != (1280, 720)
    ):
        return False
    for rect in (geometry.resource_roi, geometry.skill_roi):
        if (type(rect) is not tuple or len(rect) != 4
                or any(type(value) is not int for value in rect)):
            return False
        x, y, width, height = rect
        if x < 0 or y < 0 or x + width > 1280 or y + height > 720:
            return False
    x, _, width, height = geometry.resource_roi
    if (width, height) != (213, 3) or x <= 0 or x + width >= 1280:
        return False  # Both adjacent columns must be observable for EMPTY.
    x, y, width, height = geometry.skill_roi
    return (
        (width, height) == (124, 126)
        and type(geometry.skill_center) is tuple and len(geometry.skill_center) == 2
        and all(type(value) is int for value in geometry.skill_center)
        and geometry.skill_center == (x + width // 2, y + height // 2)
    )


def _stationary_resource_appearance(image, geometry) -> str:
    """Describe the complete calibrated bar; never infer a resource value."""
    if not _supported_visual_geometry(image, geometry):
        return "unknown"
    x, y, width, height = geometry.resource_roi
    pixels = image[y:y + height, x:x + width].astype(np.int16)

    def warm(bgr):
        blue, green, red = (bgr[..., channel] for channel in range(3))
        return (red >= 120) & (red - blue >= 50) & (red - green >= 20)

    blue, green, red = (pixels[..., channel] for channel in range(3))
    filled = warm(pixels)
    # A full bar's endpoint blooms toward warm white. The observed bloom is
    # confined to the last five columns. Dark gaps and white elsewhere still
    # cannot establish a full bar.
    endpoint_glow = (blue >= 200) & (green >= 210) & (red >= 245) & (red > green) & (green > blue)
    if np.all(filled[:, :-5]) and np.all(filled[:, -5:] | endpoint_glow[:, -5:]):
        return "full"
    # 2026-12-09 囚笼实战帧：满条左段会变成白色高光（C 区 13:56 那帧左侧 58 列），右段由红渐变到橙。
    # 红色填充过半、其余基本全是亮白、端点也点亮时按满处理（白到红的过渡处有几列偏粉，允许 3%）。
    # 整屏白闪时红色不足一半，仍然读不出满。
    white = (blue >= 190) & (green >= 190) & (red >= 190)
    lit = filled | white
    if (
        white.any() and np.mean(filled) >= 0.5 and np.mean(lit[:, :-5]) >= 0.97
        and np.all(lit[:, -5:] | endpoint_glow[:, -5:])
    ):
        return "full"
    dark = (
        (blue >= 35) & (blue <= 110) & (green >= 35) & (green <= 115)
        & (red >= 60) & (red <= 125) & (red - blue >= 8)
        & (red - blue <= 40) & (red - green >= 5) & (red - green <= 40)
    )
    if np.all(dark):
        boundaries = image[y:y + height, [x - 1, x + width]].astype(np.int16)
        if np.all(np.count_nonzero(warm(boundaries), axis=0) >= 2):
            return "empty"
    return "unknown"


def _stationary_skill_blue_ring(image, geometry) -> _Signal:
    """Positive distributed blue visibility only, never skill readiness/NO."""
    if not _supported_visual_geometry(image, geometry):
        return _Signal.UNKNOWN
    x, y, width, height = geometry.skill_roi
    cx, cy = geometry.skill_center
    yy, xx = np.ogrid[y:y + height, x:x + width]
    dx, dy = xx - cx, yy - cy
    radius = np.sqrt(dx ** 2 + dy ** 2)
    size = min(width, height)
    ring = (radius >= 0.41 * size) & (radius <= 0.50 * size)
    pixels = image[y:y + height, x:x + width].astype(np.int16)
    blue, green, red = (pixels[..., channel] for channel in range(3))
    cyan = (blue >= 150) & (green >= 90) & (blue - red >= 25) & (blue - green >= 5)
    sectors = (np.arctan2(dy, dx) % (2 * np.pi) / (np.pi / 4)).astype(np.int8)
    supported = sum(np.mean(cyan[ring & (sectors == sector)]) >= 0.50
                    for sector in range(8))
    center = radius <= 0.28 * size
    white = np.all(pixels >= 200, axis=2) & (np.max(pixels, axis=2) - np.min(pixels, axis=2) <= 35)
    if np.mean(cyan[ring]) >= 0.50 and supported >= 6 and np.mean(white[center]) >= 0.03:
        return _Signal.YES
    # 实战里键亮的样子（2026-12-09 囚笼 A 区录像 96.7–111.1 s、C 区 13:56 整帧）：一圈发白的细环，
    # 盘面是淡灰蓝，没有饱和的青色。亮带里亮度 200 以上的像素占 8% 以上、且比环外背景亮 15 以上才算；
    # 没亮的那段时间这两个数是 0–5% 和不超过 11。
    bright_ring = (radius >= 0.42 * size) & (radius <= 0.48 * size)
    outside = (radius >= 0.53 * size) & (radius <= 0.60 * size)
    peak = np.max(pixels, axis=2)
    if (
        np.mean(peak[bright_ring] >= 200) >= 0.08
        and np.mean(peak[bright_ring]) - np.mean(peak[outside]) >= 15
    ):
        return _Signal.YES
    return _Signal.UNKNOWN


def _stationary_abyss_shape(image, geometry) -> _Signal:
    """Recognize only the sampled smooth hilt/blade root, never absence/NO.

    The core display is shared by charging/other moves. Only the caller's
    special-hold/necessary-attack context may give this shape phase meaning.
    These landmarks are specific to the 720p layout in the real ROI fixtures;
    no scaling, free search, elapsed time or previous-frame result is used.
    """
    if (
        not _supported_visual_geometry(image, geometry)
        or geometry.resource_roi != (76, 62, 213, 3)
        or geometry.skill_roi != (942, 594, 124, 126)
        or geometry.core_roi != (493, 602, 294, 50)
    ):
        return _Signal.UNKNOWN
    # Absolute x539..604/y619..637 includes the segmented left hilt, short
    # blade root and clean bands above/below. The remaining blade may be grey
    # as the countdown shrinks; its length must not become a phase timer.
    pixels = image[619:638, 539:605].astype(np.int16)
    blue, green, red = (pixels[..., channel] for channel in range(3))
    pink = (red >= 180) & (red - green >= 50) & (red - blue >= 25)
    hilt_and_root = (pink[7:12, 4:19], pink[7:12, 23:40], pink[7:12, 43:58])
    lower_tips = (pink[13, 9:13], pink[13, 51:56])
    if (
        all(np.mean(part) >= 0.95 for part in hilt_and_root)
        and all(np.mean(part) >= 0.75 for part in lower_tips)
        # The notch and two shallow shoulders distinguish the smooth hilt
        # from a solid stripe and the wider, serrated charge appearance.
        and np.mean(pink[9, 19:23]) <= 0.25
        and np.mean(pink[6, 8:48]) <= 0.05
        and np.mean(pink[12, 21:42]) <= 0.15
        and np.mean(pink[:5]) <= 0.01
        and np.mean(pink[14:]) <= 0.01
    ):
        return _Signal.YES
    return _Signal.UNKNOWN


def _stationary_slash_phase(image, geometry) -> _Signal:
    """Classify the 万劫 slash form or its positive absence; never infer entry.

    slash_phase covers only the 万劫 finisher (满厄债+必杀满蓄力大太刀): its
    red-storm form floods the core display bottom band (2026-11-24 木桩训练
    calibration set: execution frame bottom-row pink 1529 with total 4134;
    the setup-page red-platform decoy keeps the bottom band empty at total
    ~1000). The sheathed idle blade mass in the core top band or the
    right-edge red-sheath display positively marks the not-slash state.
    断念 thrust/sweep transients are contrast moves and stay UNKNOWN — they
    never authorize the slash branch, nor does a charged ring or any timer.
    """
    if (
        not _supported_visual_geometry(image, geometry)
        or geometry.resource_roi != (76, 62, 213, 3)
        or geometry.skill_roi != (942, 594, 124, 126)
        or geometry.core_roi != (493, 602, 294, 50)
    ):
        return _Signal.UNKNOWN
    core = image[602:652, 493:787].astype(np.int16)
    blue, green, red = (core[..., channel] for channel in range(3))
    pink = (red >= 180) & (red - green >= 50) & (red - blue >= 25)
    if int(pink[34:].sum()) >= 200 and int(pink.sum()) >= 800:
        return _Signal.YES
    top = pink[:17]
    if int(top[:, 49:98].sum()) >= 5 and int(top[:, 98:147].sum()) >= 90:
        return _Signal.NO
    sheath = image[465:595, 1060:1280].astype(np.int16)
    blue, green, red = (sheath[..., channel] for channel in range(3))
    gold = (
        (red >= 150) & (green >= 110) & (blue <= 90)
        & (red - blue >= 80) & (green - blue >= 40)
    )
    scarlet = (red >= 110) & (red - green >= 45) & (red - blue >= 45)
    if int(gold.sum()) >= 2 and int(scarlet.sum()) >= 400:
        return _Signal.NO
    return _Signal.UNKNOWN


@dataclass(frozen=True, slots=True)
class _StationarySignals:
    generation: int
    sequence: int
    captured_at: float
    hp: HpObservation | None = None
    special_color: str = "unknown"
    resource_appearance: str = "unknown"
    skill_blue_ring: _Signal = _Signal.UNKNOWN
    special_activated: _Signal = _Signal.UNKNOWN
    abyss_phase: _Signal = _Signal.UNKNOWN
    settlement_required: _Signal = _Signal.UNKNOWN
    long_attack_complete: _Signal = _Signal.UNKNOWN
    ultimate_ready: _Signal = _Signal.UNKNOWN
    ultimate_charge_complete: _Signal = _Signal.UNKNOWN
    ultimate_finished: _Signal = _Signal.UNKNOWN
    slash_phase: _Signal = _Signal.UNKNOWN
    initial_basis: str = "unknown"

    def __post_init__(self):
        if self.special_color not in {"red", "blue", "unknown"}:
            raise ValueError("invalid special-ball color")
        if type(self.resource_appearance) is not str or self.resource_appearance not in {"empty", "full", "unknown"}:
            raise ValueError("invalid resource appearance")
        if type(self.skill_blue_ring) is not _Signal or self.skill_blue_ring not in {_Signal.YES, _Signal.UNKNOWN}:
            raise ValueError("blue-ring visibility requires positive or unknown evidence")
        if type(self.initial_basis) is not str or self.initial_basis not in {"unknown", "same_call_entry_rule_inference"}:
            raise ValueError("invalid initial signal source")
        if self.initial_basis == "same_call_entry_rule_inference" and (
            self.settlement_required is not _Signal.NO or self.special_activated is not _Signal.YES
        ):
            raise ValueError("initial inference must carry both first-opportunity facts")
        for item in fields(self):
            if item.name not in {"generation", "sequence", "captured_at", "hp", "special_color", "resource_appearance", "initial_basis"}:
                if not isinstance(getattr(self, item.name), _Signal):
                    raise ValueError("stationary observations must use three-valued signals")


class InverseCrown(BaseRole):
    """逆冕普通轮切与显式单体站场循环。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._skill_charge_deadline = 0.0
        self._skill_cast_ticks = 0
        self._skill_sub = ""
        self._skill_switch_after = False
        self._farm_ticks = 0
        self._post_ult_qte_used = False
        self._stationary_deadline = None
        self._stationary_last_sequence = 0
        self._settlement_pending = False
        # 长期资源记账（方案 3.5：阶段资源/补资源动作/耗时；循环复位只清统计）。
        self._resource_stats = {"rebuild_taps": 0, "started_at": None}
        # 恢复当拍抑制盲开大（方案 3.5 恢复/退出行）。
        self._recovery_resume = False
        # 单体路径照录屏走的阶段：opening（普攻攒球）→ ball（按一下红／蓝球）→ ball_wait（松手后空一拍看条）
        # → settle（这一下没涨就补普攻）。
        self._single_stage = "opening"
        self._single_finish_started = None
        self._single_ball_seconds = 0.0
        self._single_ball_step = 0  # _SINGLE_BALL_HOLDS 的下标：这一下按多长
        self._single_ball_pressed = False  # 上一拍按过球，这一拍要看条涨没涨
        self._single_debt_before = None  # 上一拍按下之前的厄债条读数

    def reset_state(self) -> None:
        entry = getattr(self.combat, "fresh_entry", None)
        if entry is not None and entry.role is self:
            entry.retire()
        if self.inverse_crown_profile.enabled and (
            self.phase not in {"idle", "prepare"}
            or (self.phase == "prepare" and self._stationary_deadline is not None)
        ):
            # A cycle reset cannot erase an unfinished hold/settlement or failure.
            return
        stats = self._resource_stats
        if stats["rebuild_taps"]:
            elapsed = time.monotonic() - stats["started_at"] if stats["started_at"] else 0.0
            self.action.logger.info(
                "inverse_crown 资源统计: rebuild_taps=%d elapsed=%.1fs",
                stats["rebuild_taps"], elapsed,
            )
        self._resource_stats = {"rebuild_taps": 0, "started_at": None}
        # 方案3.4：循环复位只清辅助统计，真实冷却与待确认请求保留。
        self.action.assist_tracker.cycle_reset()
        super().reset_state()
        self._skill_charge_deadline = 0.0
        self._skill_cast_ticks = 0
        self._skill_sub = ""
        self._skill_switch_after = False
        self._farm_ticks = 0
        self._post_ult_qte_used = False
        self._stationary_deadline = None
        self._single_stage = "opening"
        self._single_finish_started = None
        self._single_ball_seconds = 0.0
        self._single_ball_step = 0
        self._single_ball_pressed = False
        self._single_debt_before = None

    def is_input_protected(self) -> bool:
        # Special-ball holding, its required attack settlement, and ultimate
        # release keep protection. Ordinary charge only attacks while waiting
        # for readiness, so shared warning reactions must remain available.
        return self.inverse_crown_profile.enabled or self.phase in {
            "special_press", "special_attack", "burst_hold", "burst_slash",
        } or (
            self.phase == "skill" and self._skill_sub in {"cast", "finish"}
        )

    def do_perform(self) -> None:
        if self.inverse_crown_profile.enabled:
            try:
                if self.inverse_crown_profile.scene == "single":
                    self._perform_single()
                else:
                    self._perform_stationary()
            except _HoldYielded:
                # Nothing more to input this battle; the session's loop ends it.
                return
            return
        if self.combat.context.tasker.stopping:
            return

        if self.phase == "idle":
            self._phase_idle()
        elif self.phase == "ball_dump":
            self._phase_ball_dump()
        elif self.phase == "special_press":
            self._phase_special_press()
        elif self.phase == "special_attack":
            self._phase_special_attack()
        elif self.phase == "burst_hold":
            self._phase_burst_hold()
        elif self.phase == "burst_slash":
            self._phase_burst_slash()
        elif self.phase == "skill":
            self._phase_skill()
        elif self.phase == "farm":
            self._phase_farm()
        else:
            self.action.logger.info(
                "inverse_crown recovery: requested=%s actual=undispatched_phase",
                self.phase,
            )
            self._recovery_resume = True
            self.phase = "idle"
            self._phase_idle()

    def _single_hold(self, node_name: str, seconds: float, *, start_deadline=None,
                     should_stop=None, until=None, minimum=None) -> _HoldOutcome:
        """Execute one bounded input, releasing through the existing scope.

        The elapsed interval completes the requested hold, not a claim about
        the game's charge state. Shared frame observation still checks stop,
        death and battle exit. Ultimate consumption is checked separately.

        With ``until`` the hold also ends once that predicate holds on a
        shared frame after ``minimum`` seconds (OBSERVED). A hold that reaches
        ``seconds`` without it is released the same way (EXHAUSTED), timed from
        the first frame observed after Down: the predicate turns true on that
        soft limit, so the release never depends on the scope's hard deadline,
        which a slow last frame would overrun.
        """
        scope = self.combat.input_scope
        scope.assert_active()
        if getattr(self.combat, "fresh_entry", None) is not None:
            self.combat.fresh_entry.retire()
        hit = False
        held_since = None

        def observe(_image):
            nonlocal hit, held_since
            if self.combat._hp_zero_since is not None:
                if self.combat.battle_over_for_hold("hp_zero"):
                    raise CombatHoldYielded("hp_zero")
                scope.request_stop("hp_zero")
                raise CombatInputError("inverse_crown:hp_zero")
            if until is None:
                return True  # shared stop/death checks passed; the scope times the hold
            now = scope.monotonic()
            if held_since is None:
                held_since = now
            if until(_image):
                hit = True
                return True
            return now - held_since >= seconds

        completed = self.action.hold_primary_input(
            node_name,
            # An adaptive hold spends one more capture before its soft limit.
            duration=seconds + (2 if until is not None else 1) * scope.capture_timeout
            + scope.input_timeout + 2.0,
            observe=observe,
            start_deadline=start_deadline,
            minimum_hold=seconds if minimum is None else minimum,
            should_stop=should_stop,
            yield_on_end=True,
        )
        if completed is not True and self.combat._hold_yielded:
            # The battle ended (or the standing character fell) inside this hold. Release was
            # confirmed by the scope; the session's own loop ends the fight from the same reason.
            self.action.logger.info(
                "inverse_crown_single hold_yielded reason=%s input=%s",
                self.combat.out_of_combat_reason, node_name,
            )
            self._single_prepare()
            raise _HoldYielded(self.combat.out_of_combat_reason)
        if completed is not True or scope.owned_contact is not None or scope.release_pending:
            raise CombatInputError("inverse_crown:single_hold_unconfirmed")
        scope.assert_active()
        if until is None:
            self.action.logger.info(
                "inverse_crown_single input=%s requested_ms=%d host_dwell_met=true released=true",
                node_name, round(seconds * 1000),
            )
            return _HoldOutcome.HELD
        self.action.logger.info(
            "inverse_crown_single input=%s max_ms=%d ends_with=%s released=true",
            node_name, round(seconds * 1000), "observed" if hit else "soft_limit",
        )
        return _HoldOutcome.OBSERVED if hit else _HoldOutcome.EXHAUSTED

    def _single_stage_hold(self, node_name: str, snapshot, **hold) -> _HoldOutcome:
        """One stage input on ``snapshot``.

        A decision frame that aged out before Down posts nothing and only
        defers the stage to the next tick; the scope stays usable.
        """
        try:
            self._validate_stationary_snapshot(snapshot, retained=True, defer_expired=True)
        except _StationarySnapshotExpired:
            return self._defer_stage(node_name)
        self._check_stationary_budget()
        try:
            return self._single_hold(
                node_name,
                start_deadline=min(
                    snapshot.captured_at + _SNAPSHOT_MAX_AGE, self._stationary_deadline,
                ),
                **hold,
            )
        except CombatHoldStartTimeout:
            # The start check has proved no native Down was posted.
            return self._defer_stage(node_name)

    def _defer_stage(self, node_name: str) -> _HoldOutcome:
        scope = self.combat.input_scope
        if (
            scope.owned_contact is not None or scope.release_pending
            or scope.capture_in_flight or scope.pending_capture is not None
        ):
            raise CombatInputError("inverse_crown:stage_deferral_input_pending")
        scope.assert_active()
        # The aged-out frame must not look like a decision to a later tick.
        scope.invalidate_frame()
        self.action.logger.debug(
            "inverse_crown_single stage_deferred input=%s reason=decision_frame_expired", node_name,
        )
        return _HoldOutcome.DEFERRED

    def _require_decision_frame(self, image, metadata) -> None:
        """The observation and its frame must still be the scope's current pair before input."""
        scope = self.combat.input_scope
        if (
            self.combat.frame is not image or scope.frame_metadata is not metadata
            or scope.last_frame_metadata is not metadata
        ):
            raise CombatInputError("inverse_crown:observation_frame_replaced")

    def _single_debt_grew(self) -> bool:
        """Judge the ball press that ended on an earlier tick, on this frame.

        True presses again with the same length. False queues the short attack
        and holds the next press longer. A bar that cannot be read (other
        layouts) never reads as growth, so those fall back to the long holds.
        """
        self._single_ball_pressed = False
        pressed = _SINGLE_BALL_HOLDS[self._single_ball_step]
        before, self._single_debt_before = self._single_debt_before, None
        after = debt_fill_ratio(self.combat.frame)
        grew = (
            before is not None and after is not None
            and after - before >= _SINGLE_DEBT_GAIN
        )
        if not grew:
            self._single_ball_step = min(
                self._single_ball_step + 1, len(_SINGLE_BALL_HOLDS) - 1,
            )
        self.action.logger.info(
            "inverse_crown_single ball_press seconds=%.1f debt=%s->%s grew=%s next_seconds=%.1f",
            pressed,
            "unreadable" if before is None else f"{before:.2f}",
            "unreadable" if after is None else f"{after:.2f}",
            grew,
            _SINGLE_BALL_HOLDS[self._single_ball_step],
        )
        return grew

    def _single_stage_input(self, snapshot) -> None:
        """The user's recorded order: attacks, then one ball press at a time.

        The recording presses the special ball about one second at a time,
        four times, until the debt bar is full. A press is judged on the frame
        after a pause tick: the bar grew, so the same length presses again; it
        did not, so a short attack comes first (the guide's charged normal
        attack grants debt and rebuilds orbs) and the next press is held
        longer. Every completed or deferred stage re-enters prepare with a
        fresh budget, so no preparation timer ends this battle's input.
        """
        stage = self._single_stage
        scope = self.combat.input_scope
        if stage == "opening":
            self.phase = "opening_attack"
            outcome = self._single_stage_hold("攻击", snapshot, seconds=_SINGLE_OPENING_ATTACK_SECONDS)
            if outcome is not _HoldOutcome.DEFERRED:
                self._single_stage = "ball"
        elif stage == "ball_wait":
            # 松手后的头一帧可能还在放连段的收尾：这一拍只观察，下一拍再读条。
            self._single_stage = "ball"
        elif stage == "ball":
            if self._single_ball_pressed and not self._single_debt_grew():
                self._single_stage = "settle"
            else:
                self.phase = "special_hold"
                before = debt_fill_ratio(self.combat.frame)
                started = scope.monotonic()
                outcome = self._single_stage_hold(
                    "长按1号球", snapshot,
                    seconds=_SINGLE_BALL_HOLDS[self._single_ball_step],
                    minimum=_SINGLE_BALL_MIN_SECONDS, until=debt_is_full,
                )
                if outcome is not _HoldOutcome.DEFERRED:
                    self._single_ball_seconds += scope.monotonic() - started
                    self._single_debt_before, self._single_ball_pressed = before, True
                    self._single_stage = "ball_wait"
        if self._single_stage == "settle":
            self.phase = "attack_settlement"
            outcome = self._single_stage_hold("攻击", snapshot, seconds=_SINGLE_SETTLE_ATTACK_SECONDS)
            if outcome is not _HoldOutcome.DEFERRED:
                self._single_stage = "ball"
        self._single_prepare()

    def _wait_without_input(self) -> None:
        """This frame authorizes no input: watch for the fight's end and keep prepare's budget paused."""
        if self.combat.observe_hold_state(self.combat.frame):
            self.combat._in_combat = False
        if self.phase == "prepare" and self.combat._in_combat:
            # 读不到可用观察的这段时间不计准备预算，免得长演出之后被当成卡住而放弃本场。
            self._stationary_deadline = self.combat.input_scope.monotonic() + _SINGLE_PREPARE_TIMEOUT

    def _single_prepare(self) -> None:
        self.phase = "prepare"
        self._single_finish_started = None
        self._stationary_deadline = self.combat.input_scope.monotonic() + _SINGLE_PREPARE_TIMEOUT

    def _single_resume(self) -> None:
        """The ultimate wait is over: start again from the opening attacks."""
        self._single_stage = "opening"
        self._single_ball_seconds = 0.0
        self._single_ball_step = 0
        self._single_ball_pressed = False
        self._single_debt_before = None
        self._single_prepare()

    def _single_ultimate(self, snapshot, *, should_stop=None) -> None:
        scope = self.combat.input_scope
        self.phase = "ultimate_charge"
        self._single_hold(
            "技能", _SINGLE_SKILL_HOLD_SECONDS,
            start_deadline=min(
                snapshot.captured_at + _SNAPSHOT_MAX_AGE, self._stationary_deadline,
            ),
            should_stop=should_stop,
        )
        self.phase = "ultimate_finish"
        self._stationary_deadline = scope.monotonic() + _SINGLE_FINISH_TIMEOUT
        self._single_finish_started = scope.monotonic()

    def _single_finish_wait_expired(self, scope, snapshot) -> bool:
        """The ultimate's cinematic is over for all the strategy can observe.

        A frame with readable HP is back and the bar is no longer in the full state that
        could have authorized the skill. That is not proof of consumption, so the next
        skill still needs a full bar on a new decision frame. A bar that still reads
        full keeps waiting, up to the stage's own bound.
        """
        started = getattr(self, "_single_finish_started", None)
        return (
            started is not None
            and snapshot.resource_appearance != "full"
            and scope.monotonic() - started >= _SINGLE_FINISH_RESUME_SECONDS
        )

    def _try_single_dispatch_ultimate(self, scope) -> bool:
        combat = self.combat
        context, image, metadata = combat.context, combat.frame, scope.frame_metadata
        if (
            image is None or image is not combat.dispatch_frame
            or metadata is None or metadata is not scope.last_frame_metadata
            or metadata.generation != scope.generation
            or metadata.sequence <= self._stationary_last_sequence
            or not 0 <= scope.monotonic() - metadata.captured_at < _SNAPSHOT_MAX_AGE
            or scope.owned_contact is not None or scope.release_pending
            or scope.capture_in_flight or scope.pending_capture is not None
        ):
            return False
        # Cheap pixel filtering limits the extra OCR and live layout readback
        # to frames that could satisfy the complete skill gate.
        geometry = _SINGLE_ULTIMATE_GEOMETRY
        if (
            _stationary_resource_appearance(image, geometry) != "full"
            or _stationary_skill_blue_ring(image, geometry) is not _Signal.YES
        ):
            return False

        def check_start_binding():
            if scope.owned_contact is None and (
                combat.input_scope is not scope or combat.context is not context
                or scope.context is not context or combat.frame is not image
                or combat.dispatch_frame is not image or scope.frame_metadata is not metadata
                or scope.last_frame_metadata is not metadata
                or scope.release_pending or scope.capture_in_flight or scope.pending_capture is not None
            ):
                raise CombatInputError("inverse_crown:dispatch_frame_replaced")
            return False

        try:
            snapshot = self._observe_stationary(image, dispatch_candidate=True)
        except _StationarySnapshotExpired:
            check_start_binding()
            return False
        check_start_binding()
        self._check_stationary_budget()
        if snapshot is None or snapshot.ultimate_ready is not _Signal.YES:
            return False
        try:
            self._single_ultimate(snapshot, should_stop=check_start_binding)
        except CombatHoldStartTimeout as exc:
            if exc.checked_at >= self._stationary_deadline:
                raise
            # The start check has proved no native Down was posted.
            check_start_binding()
            self.phase = "prepare"
            return False
        self.action.logger.info(
            "inverse_crown_single ultimate_start_source=dispatch sequence=%d",
            snapshot.sequence,
        )
        return True

    def _perform_single(self) -> None:
        """Single-target standing cycle in the user's recorded order.

        Opening attacks build orbs, then the special ball is pressed one hold
        at a time until the debt bar is full (2026-12-09: holding the ball
        first thing after the switch gained nothing, so the attacks come
        first). Full resource plus the illuminated skill button authorizes
        the skill; a later bar that stops reading full ends the cinematic
        wait. No preparation timer ends this battle's input: each completed
        hold re-enters prepare, and the ultimate wait resumes into prepare
        at its bound instead of giving the battle up.
        """
        scope = self.combat.input_scope
        if scope is None:
            raise CombatInputError("inverse_crown:input_scope_missing")
        try:
            scope.assert_active()
            if self.phase == "idle":
                self._single_prepare()
            if self.phase not in {"prepare", "ultimate_finish"}:
                raise CombatInputError("inverse_crown:unfinished_single_stage")
            if self._settlement_pending:
                raise CombatInputError("inverse_crown:unfinished_single_settlement")
            # The finish wait only observes; its bound is applied below, not as a failed stage.
            waiting = self.phase == "ultimate_finish"
            self._check_stationary_budget(bounded_wait=waiting)
            if self.phase == "prepare" and self._try_single_dispatch_ultimate(scope):
                return
            # Most frames still need a dedicated capture at the decision point.
            self._check_stationary_budget(bounded_wait=waiting)
            image = scope.capture_frame()
            metadata = scope.frame_metadata
            try:
                snapshot = self._observe_stationary(
                    image, allow_missing_hp=True, skip_slash=True, defer_expired=True,
                    bounded_wait=waiting,
                )
            except _StationarySnapshotExpired:
                # 血量或信号读取跨过了 1 s：这一帧太旧，不能授权输入。等下一帧，不算失败
                # （2026-12-09 囚笼 A、C 区都是这样一帧过期之后就放弃了本场）。
                self._wait_without_input()
                scope.invalidate_frame()
                return
            if snapshot is None:
                # Effects/cinematics can briefly hide HP, and result pages
                # remove it. Observe without input under the unchanged stage
                # deadline. Normal input paths already share this exit check;
                # duplicating it on every frame would spend the freshness budget.
                self._wait_without_input()
                return
            self._check_stationary_budget(bounded_wait=waiting)
            if self.phase == "ultimate_finish":
                if snapshot.resource_appearance == "empty":
                    self.action.logger.info("inverse_crown_single ultimate_resource_consumed=true")
                    self._single_resume()
                elif self._single_finish_wait_expired(scope, snapshot):
                    self.action.logger.warning(
                        "inverse_crown_single ultimate_finish_wait_bounded resource=%s elapsed=%.1fs",
                        snapshot.resource_appearance,
                        scope.monotonic() - self._single_finish_started,
                    )
                    self._single_resume()
                elif scope.monotonic() >= self._stationary_deadline:
                    # 45 s 内既没读到「空」也没离开「满」：不再等下去，回准备阶段按新观察重新判断，
                    # 不再因此放弃本场输入（2026-12-09 A、C 区就是这样站桩到结束的）。
                    self.action.logger.warning(
                        "inverse_crown_single ultimate_finish_wait_timeout resource=%s",
                        snapshot.resource_appearance,
                    )
                    self._single_resume()
                return
            self._require_decision_frame(image, metadata)
            bar_full = snapshot.resource_appearance == "full" or debt_is_full(image)
            if snapshot.ultimate_ready is _Signal.YES or (
                bar_full and self._single_ball_seconds >= _SINGLE_BALL_MIN_SECONDS
            ):
                if snapshot.ultimate_ready is not _Signal.YES:
                    # 满厄债时大招键就亮（攻略原文）。键亮没认出来、但这一轮已经按过球且条读满时照样按一次；
                    # 没就绪时按键没有效果。
                    self.action.logger.info(
                        "inverse_crown_single ultimate_start_source=debt_bar held_ball=%.1fs",
                        self._single_ball_seconds,
                    )
                try:
                    self._single_ultimate(snapshot)
                except CombatHoldStartTimeout:
                    # No skill Down was posted: the next frame decides again.
                    self._defer_stage("技能")
                    self._single_prepare()
                return
            self._single_stage_input(snapshot)
        except _HoldYielded:
            # The scope already released cleanly; this is not a failed stage.
            raise
        except BaseException as exc:
            failed_phase = self.phase
            self.phase = "recover"
            scope.fail(f"inverse_crown:requested={failed_phase}/{self._skill_sub or '-'}_actual_failed:{type(exc).__name__}")
            raise

    def _read_stationary_signals(self, image) -> _StationarySignals:
        """Consume only the supplied scope frame; no controller or input access.

        The smooth core shape has phase meaning only during our own single
        target special/necessary-attack chain. Other contexts, absence and
        obstruction remain UNKNOWN. In the sampled prepare layout, the full
        bar and blue rim have a same-field skill-start positive; availability
        still does not establish cleared settlement or any action completion.
        """
        metadata = self.combat.input_scope.frame_metadata
        phase = getattr(self, "phase", None)
        try:
            node = self.combat.context.get_node_data(_SPECIAL_BALL_NODE)
        except Exception:
            node = None
        geometry = self._stationary_visual_geometry(image)
        resource_appearance = _stationary_resource_appearance(image, geometry)
        skill_blue_ring = _stationary_skill_blue_ring(image, geometry)
        abyss_phase = _Signal.UNKNOWN
        if (
            phase in {"special_hold", "attack_settlement"}
            and getattr(self, "phase", None) == phase
            and self.inverse_crown_profile.enabled
            and self.inverse_crown_profile.scene == "single"
        ):
            abyss_phase = _stationary_abyss_shape(image, geometry)
        ultimate_ready = _Signal.UNKNOWN
        if (
            phase == "prepare" and getattr(self, "phase", None) == phase
            and self.inverse_crown_profile.enabled
            and self.inverse_crown_profile.scene == "single"
            and resource_appearance == "full" and skill_blue_ring is _Signal.YES
            and geometry == _SINGLE_ULTIMATE_GEOMETRY
        ):
            ultimate_ready = _Signal.YES
        slash_phase = _stationary_slash_phase(image, geometry)
        initial = False
        entry = getattr(self.combat, "fresh_entry", None)
        if entry is not None and geometry is None:
            entry.retire()
        if entry is not None and geometry is not None and phase == "prepare" and self.phase == phase:
            initial = entry.available(self.combat, self)
        return _StationarySignals(
            metadata.generation, metadata.sequence, metadata.captured_at,
            special_color=_stationary_special_color(image, node),
            resource_appearance=resource_appearance,
            skill_blue_ring=skill_blue_ring,
            abyss_phase=abyss_phase,
            ultimate_ready=ultimate_ready,
            slash_phase=slash_phase,
            settlement_required=_Signal.NO if initial else _Signal.UNKNOWN,
            special_activated=_Signal.YES if initial else _Signal.UNKNOWN,
            initial_basis="same_call_entry_rule_inference" if initial else "unknown",
        )

    def _stationary_visual_geometry(self, image) -> _StationaryVisualGeometry | None:
        """Recheck saved HUD/current Context without capturing or applying nodes.

        Cache hashes bind geometry, not element semantics. Initial use is limited
        to the manually compared HUD dimensions; layout/skin changes need a new
        comparison. No calibration or successful observation is retained here.
        """
        if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.shape != (720, 1280, 3):
            return None
        context = self.combat.context
        try:
            # entry.__init__ loads the runner/session, so resolve this helper
            # only after role discovery has finished, never at module import.
            from action.combat.entry.inverse_crown_layout import _controller as layout_controller

            controller = layout_controller(context)
            path = roi_zones.offset_path(controller)
            saved_bytes = path.read_bytes()
            saved = json.loads(saved_bytes)
            overrides = hud_overrides_from_cache(saved, controller, (1280, 720))

            def read_hud():
                snapshot = []
                for name, kind in (("检查血量", "OCR"), (_ENERGY_EMPTY_NODE, "ColorMatch")):
                    node = context.get_node_data(name)
                    recognition = node.get("recognition") if isinstance(node, dict) else None
                    if not isinstance(recognition, dict) or recognition.get("type") != kind:
                        return None
                    param = recognition.get("param")
                    if not isinstance(param, dict):
                        return None
                    roi, offset = param.get("roi"), param.get("roi_offset")
                    if any(not isinstance(rect, list) or len(rect) != 4
                           or any(type(value) is not int for value in rect) for rect in (roi, offset)):
                        return None
                    if offset != [0, 0, 0, 0] or roi != overrides[name]["recognition"]["param"]["roi"]:
                        return None
                    snapshot.append((name, kind, tuple(roi), tuple(offset)))
                return tuple(snapshot)

            hud_snapshot = read_hud()
            if hud_snapshot is None:
                return None
            skill_roi = tuple(saved["skill_zone"]["recognized"])
            center = primary_input_position(context, "技能")
            geometry = _StationaryVisualGeometry(
                (1280, 720), tuple(overrides[_ENERGY_EMPTY_NODE]["recognition"]["param"]["roi"]),
                skill_roi, center, tuple(saved["corepass_zone"]["recognized"]),
            )
            # One bounded readback after the synchronous skill lookup. Copy
            # parameters so mutation of an earlier returned dict cannot change
            # the initial snapshot. This is neither atomic nor a native deadline.
            if layout_controller(context) != controller or read_hud() != hud_snapshot:
                return None
            if context is not self.combat.context or path.read_bytes() != saved_bytes:
                return None
            return geometry if _supported_visual_geometry(image, geometry) else None
        except Exception:
            return None

    def _validate_stationary_snapshot(self, snapshot, *, retained=False, defer_expired=False):
        scope = self.combat.input_scope
        scope.assert_active()
        metadata = scope.last_frame_metadata if retained else scope.frame_metadata
        if (
            not isinstance(snapshot, _StationarySignals)
            or metadata is None
            or snapshot.hp is None
            or not snapshot.hp.alive
            or snapshot.generation != scope.generation
            or (snapshot.generation, snapshot.sequence, snapshot.captured_at)
            != (metadata.generation, metadata.sequence, metadata.captured_at)
            or not math.isfinite(snapshot.captured_at)
        ):
            raise CombatInputError("inverse_crown:invalid_or_expired_snapshot")
        if retained:
            if snapshot.sequence != self._stationary_last_sequence:
                raise CombatInputError("inverse_crown:handoff_snapshot_replaced")
        elif snapshot.sequence <= self._stationary_last_sequence:
            raise CombatInputError("inverse_crown:repeated_snapshot")
        age = scope.monotonic() - snapshot.captured_at
        if not 0 <= age <= _SNAPSHOT_MAX_AGE:
            if defer_expired and math.isfinite(age) and age > _SNAPSHOT_MAX_AGE:
                raise _StationarySnapshotExpired("inverse_crown:invalid_or_expired_snapshot")
            raise CombatInputError("inverse_crown:invalid_or_expired_snapshot")

    def _observe_stationary(self, image, *, allow_missing_hp=False,
                            dispatch_candidate=False, skip_slash=False,
                            defer_expired=False, bounded_wait=False) -> _StationarySignals | None:
        """Read one decision frame.

        ``defer_expired`` turns an observation that aged out into
        ``_StationarySnapshotExpired``, so the single cycle can wait for the
        next frame instead of failing the scope. ``bounded_wait`` skips the
        stage-budget check for a stage that only observes.
        """
        scope = self.combat.input_scope
        scope.assert_active()
        if image is None or image is not self.combat.frame or scope.frame_metadata is None:
            raise CombatInputError("inverse_crown:observation_frame_invalid")
        metadata = scope.frame_metadata
        hp = self.combat.combat_check.read_hp_from_frame(self.combat.context, image)
        if self.combat.input_scope is not scope:
            raise CombatInputError("inverse_crown:observation_scope_replaced")
        scope.assert_active()
        if scope.frame_metadata is not metadata or self.combat.frame is not image:
            raise CombatInputError("inverse_crown:hp_frame_replaced")
        self._check_stationary_budget(bounded_wait=bounded_wait)
        if not hp.alive:
            if dispatch_candidate:
                # A frame that has not authorized input can yield to the
                # ordinary fresh decision, which still requires strict HP.
                return None
            # Effects and ultimate cinematics can hide the HP text. Only a
            # recognition miss permits this released-input wait; malformed HP
            # and recognition errors still fail. No input/consumption is inferred.
            if allow_missing_hp and hp.reason == "hp_not_recognized":
                return None
            raise CombatInputError(f"inverse_crown:hp_refused:{hp.reason}")
        # OCR is synchronous: positive text is insufficient if that read spent
        # the stage budget, became stale, or replaced this scope/frame binding.
        self._validate_stationary_snapshot(_StationarySignals(
            metadata.generation, metadata.sequence, metadata.captured_at, hp=hp,
        ), defer_expired=dispatch_candidate or defer_expired)
        snapshot = replace(self._read_stationary_signals(image), hp=hp)
        if self.combat.input_scope is not scope:
            raise CombatInputError("inverse_crown:observation_scope_replaced")
        self._validate_stationary_snapshot(
            snapshot, defer_expired=dispatch_candidate or defer_expired)
        if self.inverse_crown_profile.scene == "single" and snapshot.slash_phase is _Signal.YES:
            # 单体场景不进斩击分支，这个像素检测在实战里只会在 Boss 的红色特效中变阳
            # （2026-12-09 囚笼 A 区地狱）。尚未授权输入的帧直接让给下一次观察。
            if dispatch_candidate:
                return None
            if skip_slash:
                self.action.logger.debug(
                    "inverse_crown_single slash_signal_skipped phase=%s sequence=%d",
                    self.phase, snapshot.sequence,
                )
                return None
            self.action.logger.warning(
                "inverse_crown_stationary guard=unexpected_slash_branch phase=%s sequence=%d",
                self.phase, snapshot.sequence,
            )
            raise CombatInputError("inverse_crown:unexpected_slash_branch")
        self._stationary_last_sequence = snapshot.sequence
        return snapshot

    def _enter_stationary(self, phase):
        self.phase = phase
        self._stationary_deadline = (
            self.combat.input_scope.monotonic() + _STATIONARY_BUDGETS[phase]
        )

    def _check_stationary_budget(self, *, bounded_wait: bool = False) -> None:
        """Raise once the stage budget is spent.

        ``bounded_wait`` marks a caller that only observes and applies its own
        bound: 实战单体流程的大招收尾到期回准备阶段，不在这里放弃本场。
        """
        if bounded_wait:
            return
        if self.combat.input_scope.monotonic() >= self._stationary_deadline:
            self.action.logger.warning("inverse_crown_stationary guard=budget_exhausted phase=%s", self.phase)
            raise CombatInputError(f"inverse_crown:{self.phase}_budget_exhausted")

    def _hold_stationary(self, node_name, snapshot, completed, *, handoff=False):
        """One existing scope hold; return only a newly observed completion.

        Retained metadata supports an immediate Up -> next Down handoff in this
        call. It cannot authorize a later tick or survive an intervening capture.
        """
        scope = self.combat.input_scope
        self._validate_stationary_snapshot(snapshot, retained=True)
        if not handoff and (
            scope.frame_metadata is not scope.last_frame_metadata
            or self.combat.frame is None
        ):
            raise CombatInputError("inverse_crown:current_start_frame_missing")
        if scope.owned_contact is not None or scope.release_pending or scope.capture_in_flight:
            raise CombatInputError("inverse_crown:handoff_input_pending")
        self._check_stationary_budget()
        latest = None

        def should_stop():
            if self.combat.input_scope is not scope:
                raise CombatInputError("inverse_crown:handoff_scope_replaced")
            self._check_stationary_budget()
            # hold_semantic resolves the Context again before Down. Validate
            # after that synchronous read too, without acquiring a controller.
            if scope.owned_contact is None:
                self._validate_stationary_snapshot(snapshot, retained=True)
            return False

        def observe(image):
            nonlocal latest
            self._check_stationary_budget()
            latest = self._observe_stationary(image)
            self._check_stationary_budget()
            return completed(latest)

        if getattr(self.combat, "fresh_entry", None) is not None:
            self.combat.fresh_entry.retire()
        complete = self.action.hold_primary_input(
            node_name,
            duration=self._stationary_deadline - scope.monotonic(),
            observe=observe,
            should_stop=should_stop,
        )
        if complete is not True or latest is None:
            raise CombatInputError(f"inverse_crown:{self.phase}_not_completed")
        if self.combat.input_scope is not scope:
            raise CombatInputError("inverse_crown:handoff_scope_replaced")
        # A release may itself take time or fail. Never advance using an old
        # callback result unless the current scope confirms release and binding.
        self._validate_stationary_snapshot(latest, retained=True)
        self._check_stationary_budget()
        if scope.owned_contact is not None or scope.release_pending:
            raise CombatInputError("inverse_crown:release_not_confirmed")
        return latest

    def _rebuild_stationary_resource(self, snapshot, *, defer_expired=False):
        """One ordinary attack; the next tick must supply a new observation."""
        combat = self.combat
        scope, context, image = combat.input_scope, combat.context, combat.frame
        metadata = scope.frame_metadata

        def before_down():
            if (
                self.combat is not combat or combat.input_scope is not scope
                or combat.context is not context or scope.context is not context
                or combat.frame is not image or scope.frame_metadata is not metadata
                or scope.last_frame_metadata is not metadata
                or self.phase != "prepare" or self._settlement_pending
            ):
                raise CombatInputError("inverse_crown:rebuild_binding_changed")
            self._check_stationary_budget()
            if defer_expired:
                if (scope.owned_contact is not None or scope.release_pending
                        or scope.capture_in_flight or scope.pending_capture is not None):
                    raise CombatInputError("inverse_crown:rebuild_input_pending")
                self._validate_stationary_snapshot(snapshot, retained=True, defer_expired=True)
            else:
                self._validate_stationary_snapshot(snapshot, retained=True)
            return False

        try:
            before_down()
            if getattr(combat, "fresh_entry", None) is not None:
                combat.fresh_entry.retire()
            prepare_deadline = self._stationary_deadline
            try:
                completed = self.action.tap_primary_input(
                    "攻击",
                    start_deadline=min(snapshot.captured_at + _SNAPSHOT_MAX_AGE, prepare_deadline),
                    should_stop=before_down,
                    same_frame_hp=(metadata, snapshot.hp),
                )
            except CombatTapStartTimeout as exc:
                if (
                    defer_expired and exc.checked_at < prepare_deadline
                    and exc.checked_at - snapshot.captured_at > _SNAPSHOT_MAX_AGE
                ):
                    # Revalidate ownership and stage without repeating the shared OCR.
                    before_down()
                raise
        except _StationarySnapshotExpired:
            # tap_semantic clears the current frame before posting Down.
            if scope.frame_metadata is not metadata:
                raise
            self._check_stationary_budget()
            scope.invalidate_frame()
            self.action.logger.debug("inverse_crown_single resource tap deferred: decision frame expired before Down")
            return
        if completed is not True:
            raise CombatInputError("inverse_crown:resource_tap_not_completed")
        if combat.input_scope is not scope or scope.owned_contact is not None or scope.release_pending:
            raise CombatInputError("inverse_crown:resource_tap_release_unconfirmed")
        scope.assert_active()
        self._check_stationary_budget()
        stats = self._resource_stats
        stats["rebuild_taps"] += 1
        if stats["started_at"] is None:
            stats["started_at"] = time.monotonic()
        # Keep prepare's original deadline. Re-entering here could turn an
        # unavailable detector/resource into an unbounded attack loop.

    def _settle_stationary_attack(self, snapshot, *, handoff=False):
        self._settlement_pending = True
        if snapshot.abyss_phase is not _Signal.YES:
            return  # No new Down while the necessary phase is unknown/absent.
        self._hold_stationary(
            "攻击", snapshot,
            lambda current: current.long_attack_complete is _Signal.YES,
            handoff=handoff,
        )
        self._settlement_pending = False
        self._enter_stationary("prepare")

    def _perform_stationary_multi(self, snapshot):
        """Consume an observed slash phase; entry remains unimplemented.

        Neither an uncharged ultimate nor a timer establishes slash entry.
        The hold budget only bounds input while confirmed slash frames persist.
        """
        if self.phase == "ultimate_finish":
            if (
                not self._settlement_pending
                and snapshot.settlement_required is _Signal.NO
                and snapshot.slash_phase is _Signal.NO
                and snapshot.ultimate_finished is _Signal.YES
            ):
                self._enter_stationary("prepare")
            return
        if self.phase != "prepare":
            raise CombatInputError("inverse_crown:unfinished_stationary_stage")
        if self._settlement_pending or snapshot.settlement_required is not _Signal.NO:
            raise InverseCrownUnavailable(
                "multi_slash_settlement_not_clear", actual=self.implementation_name,
            )
        if snapshot.slash_phase is not _Signal.YES:
            raise InverseCrownUnavailable(
                "multi_slash_entry_not_ready", actual=self.implementation_name,
            )

        def exited(current):
            if current.settlement_required is not _Signal.NO:
                raise CombatInputError("inverse_crown:multi_slash_settlement_not_clear")
            if current.slash_phase is _Signal.UNKNOWN:
                raise CombatInputError("inverse_crown:multi_slash_phase_unknown")
            return current.slash_phase is _Signal.NO

        self._enter_stationary("slash_attack")
        self._hold_stationary("攻击", snapshot, exited)
        # Even a YES on the exit frame cannot confirm the next phase. Only a
        # later capture may finish the ultimate after confirmed input release.
        self._enter_stationary("ultimate_finish")

    def _perform_stationary(self):
        if self.inverse_crown_profile.scene not in {"single", "multi"}:
            raise InverseCrownUnavailable("stationary_scene_required", actual=self.implementation_name)
        scope = self.combat.input_scope
        if scope is None:
            raise CombatInputError("inverse_crown:input_scope_missing")
        try:
            scope.assert_active()
            if self.phase == "idle":
                self._enter_stationary("prepare")
            if self.phase not in _STATIONARY_BUDGETS:
                raise CombatInputError("inverse_crown:stationary_state_invalid")
            self._check_stationary_budget()
            snapshot = self._observe_stationary(self.combat.frame)
            self._check_stationary_budget()

            if self.inverse_crown_profile.scene == "multi":
                self._perform_stationary_multi(snapshot)
                return

            if self.phase == "ultimate_finish":
                if snapshot.ultimate_finished is _Signal.YES:
                    self._enter_stationary("prepare")
                return

            if self._settlement_pending or snapshot.settlement_required is _Signal.YES:
                if not self._settlement_pending:
                    self._settlement_pending = True
                    self._enter_stationary("attack_settlement")
                self._settle_stationary_attack(snapshot)
                return

            if self.phase != "prepare":
                raise CombatInputError("inverse_crown:unfinished_stationary_stage")
            # UNKNOWN is not evidence that no necessary settlement is pending.
            if snapshot.settlement_required is not _Signal.NO:
                return
            if snapshot.ultimate_ready is _Signal.YES:
                self._enter_stationary("ultimate_charge")
                self._hold_stationary(
                    "技能", snapshot,
                    lambda current: current.ultimate_charge_complete is _Signal.YES,
                )
                self._enter_stationary("ultimate_finish")
                return
            if (
                snapshot.special_activated is _Signal.YES
                and snapshot.special_color in {"red", "blue"}
            ):
                self._enter_stationary("special_hold")
                completed = self._hold_stationary(
                    "长按1号球", snapshot,
                    lambda current: (
                        current.abyss_phase is _Signal.YES
                        and current.settlement_required is _Signal.YES
                    ) or (
                        current.settlement_required is _Signal.NO
                        and current.ultimate_ready is _Signal.YES
                    ),
                )
                if completed.settlement_required is _Signal.YES:
                    self._settlement_pending = True
                    self._enter_stationary("attack_settlement")
                    # Keep the necessary transition in this invocation: no
                    # extra capture, role scan, QTE, or main-loop delay here.
                    self._settle_stationary_attack(completed, handoff=True)
                else:
                    self._enter_stationary("prepare")
                return
            if all(getattr(snapshot, name) is _Signal.NO for name in (
                "settlement_required", "abyss_phase", "slash_phase",
                "special_activated", "ultimate_ready",
            )):
                self._rebuild_stationary_resource(snapshot)
        except Exception as exc:
            if getattr(self.combat, "fresh_entry", None) is not None:
                self.combat.fresh_entry.retire()
            failed_phase = self.phase
            self.phase = "recover"
            scope.fail(f"inverse_crown:requested={failed_phase}/{self._skill_sub or '-'}_actual_failed:{type(exc).__name__}")
            raise
    def _energy_almost_full(self) -> bool:
        if self.action.check_status(_ENERGY_FULL_NODE):
            return True
        # 2026-12-09 囚笼实战：满条左段是白色高光，节点的红色 ColorMatch 会漏；条按占比读满也算。
        return debt_is_full(self.action._get_image())

    def _debt_empty(self, image) -> bool:
        if self.action.check_status(_ENERGY_EMPTY_NODE, image=image):
            return True
        # 节点的「空」要求整条落进训练场标定的窄色带，实战背景下读不出来；条上一点亮色都没有也算空。
        ratio = debt_fill_ratio(image)
        return ratio is not None and ratio <= 0.02

    def _red_ring_ready_threshold(self) -> int:
        rank = self.inverse_crown_profile.effective_rank
        return _RED_RING_READY_SSS if rank.startswith("SSS") else _RED_RING_READY_BASE

    def _special_ball_ready(self) -> bool:
        return bool(self.action.check_status(_SPECIAL_BALL_NODE))

    def _is_cage_mode(self) -> bool:
        node = self.combat.context.get_node_data("选择角色程序")
        if node is None:
            return False
        return bool(node.get("attach", {}).get("cage", False))

    def _enter_skill(self, *, switch_after: bool) -> None:
        """进大招阶段：等厄债条满，再长按大招到蓄力满（万劫）。

        囚笼与战区不分派：特殊球外圈那道红色刻度环是深渊相倒计时，不是大招就绪信号，
        「红环就绪就点按施法」的分支已去掉（2026-12-10 按攻略原文与用户录屏更正，台账 §2.637）。
        """
        self._skill_switch_after = switch_after
        # 循环标记按新机会更新：每个大招周期一次后置 QTE，同场后续大招不被首个周期锁死。
        self._post_ult_qte_used = False
        self.action.logger.info("cage: %s，等厄债条满后长按大招", self._is_cage_mode())
        self._skill_sub = "charge"
        self._skill_charge_deadline = time.monotonic() + _SKILL_CHARGE_TIMEOUT
        self._skill_cast_ticks = 0
        self.phase = "skill"

    def _finish_skill(self) -> None:
        if not self._post_ult_qte_used:
            self.action.auxiliary_machine()
            # ready 确认单点：避免固定队友坐标盲点触发换人（方案 3.4）。
            self.action.use_ready_qte()
            self._post_ult_qte_used = True
        self._skill_sub = ""
        self.phase = "switch" if self._skill_switch_after else "idle"

    def _phase_idle(self) -> None:
        self.action.lens_lock()
        self.action.attack()

        if self._recovery_resume:
            # 恢复当拍只做允许的回落（资源进度），不盲目再次开大（方案144行）。
            self._recovery_resume = False
        elif self._energy_almost_full():
            self.action.logger.info("大招")
            self._enter_skill(switch_after=True)
            return

        ball_count = self.action.count_signal_balls()
        if ball_count >= self._red_ring_ready_threshold():
            self.action.logger.info("信号球 %s 个，长按特殊球打连段", ball_count)
            self.phase = "burst_hold"
            return

        if ball_count > _SPECIAL_BALL_MIN and self._special_ball_ready():
            self.action.logger.info("特殊球就绪")
            self.phase = "special_press"
            return

        self.action.logger.info("特殊球未就绪")
        self._farm_ticks = 0
        self.phase = "farm"

    def _phase_ball_dump(self) -> None:
        self.action.ball_elimination_target()
        self.phase = "idle"

    def _phase_special_press(self) -> None:
        self.combat.context.run_action(
            "长按1号球",
            pipeline_override={"长按1号球": {"duration": 5500}},
        )
        self.action.logger.info("特殊球按下完成")
        self.phase = "special_attack"

    def _phase_special_attack(self) -> None:
        self.action.logger.info("特殊球后长按普攻蓄力横扫")
        result = self.action.long_press_attack(_CHARGED_SLASH_MS)
        if self.combat.context.tasker.stopping:
            return
        if result is not True and getattr(result, "success", None) is not True:
            raise InverseCrownUnavailable(
                "special_attack_hold_failed", actual=self.implementation_name,
            )
        self._enter_skill(switch_after=True)

    def _phase_burst_hold(self) -> None:
        """沿用第1槽特殊球的已校准长按入口。"""
        self.action.logger.info("长按第1槽特殊球")
        result = self.combat.context.run_action(
            "长按1号球",
            pipeline_override={
                "长按1号球": {"action": {"param": {"duration": _BURST_HOLD_MS}}}
            },
        )
        if self.combat.context.tasker.stopping:
            return
        if result is not True and getattr(result, "success", None) is not True:
            raise InverseCrownUnavailable(
                "special_hold_failed", actual=self.implementation_name,
            )
        self.phase = "burst_slash"

    def _phase_burst_slash(self) -> None:
        """长按普攻蓄力横扫，随后进大招阶段。"""
        self.action.logger.info("长按普攻蓄力横扫")
        self.action.long_press_attack(_CHARGED_SLASH_MS)
        self._enter_skill(switch_after=True)

    def _phase_skill(self) -> None:
        if self._skill_sub == "charge":
            if self._energy_almost_full():
                self._skill_sub = "cast"
                self._skill_cast_ticks = 0
            elif time.monotonic() >= self._skill_charge_deadline:
                # A charge timeout does not confirm a cast or its completion.
                self.action.logger.info(
                    "inverse_crown recovery: requested=skill/charge actual=charge_timeout"
                )
                self._recovery_resume = True
                self._skill_sub = ""
                self._skill_charge_deadline = 0.0
                self._skill_cast_ticks = 0
                self._skill_switch_after = False
                self.phase = "idle"
            else:
                self.action.attack()
        elif self._skill_sub == "cast":
            first_cast = self._skill_cast_ticks == 0
            self._skill_cast_ticks += 1
            if first_cast:
                # 万劫：按住大招到蓄力条满（录屏两场按了约 3 s 和约 4.5 s）。
                result = self.action.long_press_skill(_ULT_HOLD_MS)
                if self.combat.context.tasker.stopping:
                    return
                if result is not True and getattr(result, "success", None) is not True:
                    raise InverseCrownUnavailable(
                        "skill_hold_failed", actual=self.implementation_name,
                    )
            image = self.action._get_image()
            if self.combat.context.tasker.stopping:
                return
            empty = self._debt_empty(image)
            if self.combat.context.tasker.stopping:
                return
            if empty:
                self._skill_sub = "finish"
            elif self._skill_cast_ticks >= _SKILL_CAST_MAX:
                raise InverseCrownUnavailable(
                    "skill_empty_not_confirmed", actual=self.implementation_name,
                )
        elif self._skill_sub == "finish":
            #self.action.long_press_attack(4000)
            self._finish_skill()
        else:
            self.action.logger.info(
                "inverse_crown recovery: requested=skill/%s actual=unknown_sub",
                self._skill_sub or "-",
            )
            self._recovery_resume = True
            self.phase = "idle"

    def _phase_farm(self) -> None:
        self.action.attack()
        if self._special_ball_ready():
            self.action.logger.info("特殊球就绪")
            self.phase = "idle"
            return
        self._farm_ticks += 1
        if self._farm_ticks >= _FARM_MAX_TICKS:
            self.phase = "idle"
