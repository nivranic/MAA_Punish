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

在场循环（2026-12-11 起是逆冕唯一的角色脚本）：上场先点普攻攒球，再按住红／蓝球不放，
按住期间盯厄债条，读满（或停涨）才松手；读满松手后的两秒多里，队友头像亮着就绪环、这一轮还没点过，
就点一下放 QTE；条满、大招键亮就按住大招。大招收尾之后不看次数、连续点普攻，球键的箭头环合拢就再按球。
这条路径没有「预算耗尽即放弃本场」的分支。

- 单体站场（囚笼，``scene=single``）：逆冕在场打到底，2026-12-10 照用户 11-09 录屏改。
- 轮切（战区、映射和别的带逆冕的队伍，``scene=rotation``）：同一套循环，大招收尾后把场交给下一位
  （用户 11-09 录屏战区段：大招命中约 4 秒后切骇影）。入口在队里有逆冕、布局校验又通过时自动启用。

原状态机（普攻积球 → 特殊球长按 → 蓄力横扫 → 大招 → 切人）只留给布局校验不过的场合（非触屏、八区没校准）。
普攻是一下一下的点按（2026-12-11）：行者相下长按普攻是无想，攒刃意的是点按的追迹四段；同一帧上连点四下。
按球之前先看球键外圈的箭头环（刃意进度，2026-12-11）：合拢才按，没合拢就接着普攻。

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
from action.combat.core.team import TEAM_COLORS
from action.combat.config.inverse_crown_profile import InverseCrownUnavailable
from action.combat.input_control import (
    CombatHoldStartTimeout,
    CombatHoldYielded,
    CombatInputError,
    CombatInputTimeout,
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
# 2026-12-11 c19 C 区：条一直读不出「空」，两次都是 6 秒期满才回去，实际 6.9 秒和 9.0 秒；录像里按住一结束
# （按下大招后 5.8 秒）演出已经走完、逆冕站在场上。A、B 区读到「空」都在松手后 2–4.6 秒。所以改成 3 秒。
# 2026-12-11 c20 三场：松手后 3.2–4.9 秒才回去，最短的就是这 3 秒；按住一结束演出就走完了（设备录像）。
# 用户同一天说大招之后不用数点了几下、接着点普攻就行，改成 1 秒。
_SINGLE_FINISH_RESUME_SECONDS = 1.0
# 2026-12-10 按用户 11-09 录屏与攻略原文改（台账 §2.637）：大招要 360 厄债，大招键亮后按住到蓄力条满是万劫。
# 录屏两场分别按了约 3 s 和约 4.5 s，这里留余量；按满前松手是断念。
_SINGLE_SKILL_HOLD_SECONDS = 5.5
# 上场先点普攻攒球（录屏：点约 3 秒，连击 3→11）。
# 2026-12-11 囚笼 A／B／C 区设备录像（台账 §2.639）：大招之后球键的箭头环（刃意）是空的，脚本每圈还是按球，
# A 区 3 次、B 区 5 次厄债始终为 0，每次白按 4 秒多、站着挨打。按球之前先看环（见 _BALL_KEY_RING_BINS）。
# 普攻之前是 2–3 秒长按；攻略原文里行者相下长按普攻是无想，攒刃意（30/50/100/180）的是点按的追迹四段，
# 所以改成一下一下点。点按比长按快多少，真机还没验。
# 开场 _SINGLE_OPENING_ATTACK_TAPS 下；按球没让条读满就松手时补 _SINGLE_SETTLE_ATTACK_TAPS 下再按。
# 2026-12-11 囚笼 c18 三场（台账 §2.639）：每轮先点满 16 下才第一次看环，约 7 秒；用户录屏点约 3 秒。
# 进场时环本来就是合拢的，开场点 4 下（c19 三场都是 4 下之后一次按住就读满）。
# 大招之后环是空的，要 12–16 下才长满（c19 A 区：4 下 41/72、8 下 64/72、12 下 71/72），补球仍然一次点满 8 下：
# 每 4 下就停下一拍看环，一拍的开销 1.5–2 秒，比省下的点按还贵。
_SINGLE_OPENING_ATTACK_TAPS = 4
_SINGLE_SETTLE_ATTACK_TAPS = 8
# 大招之后不数点了几下（用户 2026-12-11：接着点普攻就行），直接看环、没合拢就补普攻（阶段从 ball 起步）。
# 2026-12-11 c20：A 区大招松手到下一次按球 23 秒，其中 20 下普攻每下 0.6 秒（每下之前截一帧）。
# 同一帧上连点 _SINGLE_TAPS_PER_FRAME 下：第一下照旧过共享退战观察，后面几下不再逐下截图。
# 这四下约 1 秒，1 秒里不看画面；点得比动画快时游戏怎么处理输入没有验证。
_SINGLE_TAPS_PER_FRAME = 4
# 2026-12-11 囚笼 c21 C 区第二场：大招之后一拍八下、拍与拍之间隔着主循环的 2–4 秒（大招的特效盖住暂停键和
# 认人的图标时更久），大招松手到下一次按球 28 秒。改成环没合拢就在这一拍里接着点：每换一帧读一次环，
# 合拢就停、同一拍接着按球。用户说的是 12–20 下，c19／c21 实测 16–24 下；这里最多 8 帧 32 下。
_SINGLE_MASH_FRAMES = 8
# 按红／蓝球（一键连）攒厄债。攻略原文：按住红／蓝球不松开，自动走「三消黄→满蓄力源响／终声→寂夜→派生」，
# 四次攒满约 7 s。2026-12-10 囚笼 C 区设备录像对照用户录屏（台账 §2.639）：一下一下按、每下 1.5 s 就松手，
# 松手后的空档里深渊相早已退出、刃意为 0，再按落在没激活的球上，三场厄债各只涨了一两格。
# 现在一次按住不放，按住期间逐帧盯厄债条：读满，或连续 _SINGLE_BALL_STALL_SECONDS 没再涨，就松手；
# 条读不出时按满 _SINGLE_BALL_HOLD_SECONDS 再松手。至少按 _SINGLE_BALL_MIN_SECONDS 才看结果。
_SINGLE_BALL_MIN_SECONDS = 1.5
_SINGLE_BALL_HOLD_SECONDS = 10.0
_SINGLE_BALL_STALL_SECONDS = 3.5
# 条读满之后等大招键亮的这段时间里不点普攻、不按球（阶段 ult_wait）。2026-12-11 囚笼 c18 A 区第一轮：
# 读满松手后点了万事的 QTE，QTE 演出里大招键不亮、条也读不出满，阶段还留在按球，于是球键环没合拢又补了
# 8 下普攻，读满到按下大招隔了 13 秒；第二轮没点 QTE 只隔 1.5 秒。等这么久键还不亮，回到补普攻。
_SINGLE_ULT_WAIT_SECONDS = 8.0
# 厄债条点亮占比一次至少涨这么多（约 30 厄债，一格 90 的三分之一）才算这一帧比上一格多。
_SINGLE_DEBT_GAIN = 0.08
# 普通轮切路径的大招长按（万劫）。
_ULT_HOLD_MS = 5500
# 厄债条「满」：红填充加白色高光占到 95% 以上（2026-12-09 囚笼 A 区录像，满条期间 0.95–1.00，没满时不超过 0.50）。
_DEBT_FULL_RATIO = 0.95
# 厄债条读数可不可信：条上方紧挨的四行（58–61）平时基本不亮，整屏闪光时它们和条一起亮
# （2026-12-10 囚笼 C 区大招那几帧，56–68 行全亮到 0.94）。上方四行点亮过半，这一帧条上的亮就不算填充。
_DEBT_ABOVE_ROWS = (58, 62)
_DEBT_FLASH_RATIO = 0.5
# 队友 QTE。逆冕的升阶技能「繁时·源起」（攻略原文）：切换入场、释放必杀拔刀时、满蓄力的源响／终声时，
# 激活队友未冷却的 QTE。就绪的队友头像外圈是饱和的红环（万事）或黄环（骇影），只认亮环，每个头像一轮只点一次。
# 亮环点下去是放 QTE 还是把队友换进场，看这一轮点过没有：2026-12-10 囚笼 A 区设备录像，按球读满松手后
# 1.2 s、2.1 s 各点一下，队友出场打一下就退；大招后普攻结束再点同一个亮环，万事换进了场，脚本停手 57 s。
# 2026-12-11 囚笼 B 区：同一轮里第二次读满松手后又点万事，亮环还在（红占 0.83），这次就是换人，点了 5 下、
# 16 s 后才换回来。所以每个头像从开场（或大招之后）起只点一次，中途再读满也不重新允许；用户 11-09 录屏
# 是按着球点头像，两个头像各点一次。
# 环心在 qte1／qte2 键位目标的右下几像素（设备上量到 (1167,160)／(1166,275)，键位目标 (1162,154)／(1162,265)）。
_QTE_SLOTS = {"qte1": (5, 6), "qte2": (4, 10)}
_QTE_RING_RADII = (50, 56)
_QTE_RING_READY_SHARE = 0.60
_QTE_CENTER_TOLERANCE = 20
# 按球读满松手之后这么多秒内才点队友头像（设备上两次点按落在 1.2 s 和 2.1 s，都是出场打一下就退）。
_QTE_AFTER_BALL_SECONDS = 2.5
# 放完 QTE 等演出结束再按下一下输入：大招要按住 3–4 s 才蓄满，按在演出里会变成蓄力不满的断念。
_QTE_SETTLE_SECONDS = 2.0
_QTE_TAP_EXTRA_WAIT = 1.5
# 红／蓝球键外圈的箭头环是刃意进度，按没合拢才决定按不按球（2026-12-11 囚笼三场设备录像）。环从右下方起逆时针长，
# 合拢成一圈才激活。合拢时按下 8 次全部启动了一键连；没合拢按下 8 次厄债一格没涨（A 区第二次大招后 3 次、
# B 区第一次大招后 5 次），每次白按 4 秒多。进场时环是合拢的，一键连把刃意花光，大招之后要靠普攻重新长
# （C 区 13 秒左右合拢，A、B 区 30–45 秒都没合拢）。键里的图标不能当判据：C 区图标亮蓝时环也只长到三分之二。
# 环心在触点左边 6、下面 5 像素（设备上量到 (969,515)，触点 (975,510)），箭头落在半径 34–49。每个角度格取这一段
# 半径里 3×3 Sobel 梯度的最大值，过 _BALL_KEY_RING_LIT 算亮；录像压缩得糊的片段里箭头的梯度只有 50–100，
# 所以发白的像素（箭头是白芯粉边，沙地不是白）上梯度过 _BALL_KEY_RING_PALE_LIT 也算亮。三段录像 113 个带标签
# 的帧：合拢的 21 个帧里 20 个读满 72（另一个读 69 的是按住球键途中的帧），没合拢的 92 个最多 68 格（差
# 20–25 度没合上的几帧读 66–68）。阈值原来定在 70：2026-12-11 c19 A 区大招之后读到 71/72 就按下去，
# 厄债 4.5 秒一格没涨——录像里环的右下还缺两个箭头、键里的图标是暗的，按住期间环才合拢、图标转亮，
# 可这一下按在没激活的键上，不会自己变成一键连。c19 按成的 8 次读数都是 72/72，所以合拢只认 72。
_BALL_KEY_NODE = "长按1号球"
_BALL_KEY_CENTER_SHIFT = (-6, 5)
_BALL_KEY_RING_RADII = (34, 49)
_BALL_KEY_RING_BINS = 72
_BALL_KEY_RING_LIT = 170
_BALL_KEY_RING_PALE = (170, 110)
_BALL_KEY_RING_PALE_LIT = 110
_BALL_KEY_RING_READY_LIT = _BALL_KEY_RING_BINS
_RING_RADII = np.arange(_BALL_KEY_RING_RADII[0], _BALL_KEY_RING_RADII[1] + 1)
_RING_ANGLES = np.linspace(0.0, 2.0 * np.pi, _BALL_KEY_RING_BINS, endpoint=False)
# 采样点相对环心的行列偏移，角度在外、半径在内，摊平成一维。
_RING_ROWS = np.rint(_RING_RADII[None, :] * np.sin(_RING_ANGLES)[:, None]).astype(np.int64).reshape(-1)
_RING_COLS = np.rint(_RING_RADII[None, :] * np.cos(_RING_ANGLES)[:, None]).astype(np.int64).reshape(-1)


def _is_720p(image) -> bool:
    return (
        isinstance(image, np.ndarray) and image.dtype == np.uint8
        and image.shape == (720, 1280, 3)
    )


def _bar_lit(image, y0: int, y1: int) -> tuple[float, float]:
    bar = image[y0:y1, 76:289].astype(np.int16)
    blue, green, red = (bar[..., channel] for channel in range(3))
    warm = (red >= 120) & (red - blue >= 50) & (red - green >= 20)
    white = (blue >= 190) & (green >= 190) & (red >= 190)
    return float(np.mean(warm | white)), float(np.mean(warm))


def _debt_bar_lit(image) -> tuple[float, float] | None:
    """厄债条里「点亮」与「红色填充」各自的占比；不是 720p 布局时返回 None。

    点亮＝红色填充或白色高光。实战里满条的左段会变成白色高光（2026-12-09 囚笼 C 区），
    所以白色也算点亮；但红色必须过半，整屏白闪才不会被读成满。
    """
    if not _is_720p(image):
        return None
    return _bar_lit(image, 62, 65)


def debt_fill_ratio(image) -> float | None:
    """厄债条点亮的占比；不是 720p 布局或坐标越界时返回 None。

    万事等人的蓝色必杀能量条不计入，所以逆冕刚上场、条还显示成蓝色时读数是 0。
    只描述外观，不换算厄债点数。
    """
    lit = _debt_bar_lit(image)
    return None if lit is None else lit[0]


def debt_bar_readable(image) -> bool:
    """这一帧厄债条上的亮是不是条自己的填充；不是 720p 布局，或条上方四行也被整屏闪光点亮时为 False。"""
    if not _is_720p(image):
        return False
    return _bar_lit(image, *_DEBT_ABOVE_ROWS)[0] < _DEBT_FLASH_RATIO


def readable_debt_fill_ratio(image) -> float | None:
    """这一帧可信的厄债条点亮占比；读不出条或整屏闪光时返回 None。只描述外观，不换算厄债点数。"""
    return debt_fill_ratio(image) if debt_bar_readable(image) else None


def debt_is_full(image) -> bool:
    """厄债条读满：点亮 95% 以上、红色填充过半，且不是整屏闪光。

    2026-12-09 囚笼 A 区录像：满条期间点亮占比 0.95–1.00，没满时不超过 0.50。
    """
    lit = _debt_bar_lit(image)
    return (
        lit is not None and lit[0] >= _DEBT_FULL_RATIO and lit[1] >= 0.5
        and debt_bar_readable(image)
    )


def qte_ring_shares(image, center) -> tuple[float, float] | None:
    """队友头像外圈（半径 50–56）里饱和红、饱和黄各占多少；不是 720p 布局或圆心出界时返回 None。

    颜色按 HSV 取：饱和度 ≥ 0.55、明度 ≥ 0.47；红是色相离 0° 不超过 16°，黄是 33°–71°。
    2026-12-10 囚笼 C 区设备录像：亮环时占环的 60–91%，没亮时（白环、米色环、黑色冷却扇形）不到 30%，
    暖色场地背景混进来也只有 15–20%。
    """
    if not _is_720p(image) or not isinstance(center, tuple) or len(center) != 2:
        return None
    x, y = center
    r_in, r_out = _QTE_RING_RADII
    if not (r_out <= x <= 1280 - r_out and r_out <= y <= 720 - r_out):
        return None
    # int32：chroma*255 最大 65025，int16 会溢出成负数。
    patch = image[y - r_out:y + r_out, x - r_out:x + r_out].astype(np.int32)
    blue, green, red = patch[..., 0], patch[..., 1], patch[..., 2]
    rows, columns = np.ogrid[-r_out:r_out, -r_out:r_out]
    distance2 = rows * rows + columns * columns
    band = (distance2 >= r_in * r_in) & (distance2 < r_out * r_out)
    top = np.maximum(red, np.maximum(green, blue))
    chroma = top - np.minimum(red, np.minimum(green, blue))
    vivid = band & (top >= 120) & (chroma * 255 >= top * 140) & (red == top)
    spread = np.abs(green - blue) * 60
    total = int(band.sum())
    yellow = vivid & (green >= blue) & (spread >= chroma * 33) & (spread < chroma * 71)
    return int((vivid & (spread <= chroma * 16)).sum()) / total, int(yellow.sum()) / total


def qte_ring_ready(image, center) -> str | None:
    """队友头像亮着就绪环时返回环的颜色（``red``／``yellow``），否则 None。"""
    shares = qte_ring_shares(image, center)
    if shares is None:
        return None
    if shares[0] >= _QTE_RING_READY_SHARE:
        return "red"
    if shares[1] >= _QTE_RING_READY_SHARE:
        return "yellow"
    return None


def ball_key_ring_lit(image, touch) -> int | None:
    """红／蓝球键外圈的箭头环亮着几个角度格（满 ``_BALL_KEY_RING_BINS`` 是环合拢）；不是 720p 布局或环出界时返回 None。

    每个角度格看半径 34–49 这一段：3×3 Sobel 梯度的最大值过 ``_BALL_KEY_RING_LIT``，或者发白像素
    （最大通道、最小通道过 ``_BALL_KEY_RING_PALE``）上的梯度过 ``_BALL_KEY_RING_PALE_LIT``，算亮。
    只描述外观，不换算刃意点数；按住球键时键上盖着别的东西，那一帧的读数没有意义。
    """
    if not _is_720p(image) or not isinstance(touch, tuple) or len(touch) != 2:
        return None
    x = touch[0] + _BALL_KEY_CENTER_SHIFT[0]
    y = touch[1] + _BALL_KEY_CENTER_SHIFT[1]
    margin = int(_BALL_KEY_RING_RADII[1]) + 2
    if not (margin <= x <= 1280 - margin and margin <= y <= 720 - margin):
        return None
    patch = image[y - margin:y + margin + 1, x - margin:x + margin + 1].astype(np.int32)
    # 与 cv2 的 BGR 转灰度同一个权重。
    gray = (299 * patch[..., 2] + 587 * patch[..., 1] + 114 * patch[..., 0] + 500) // 1000
    upper, middle, lower = gray[:-2], gray[1:-1], gray[2:]
    gx = (upper[:, 2:] + 2 * middle[:, 2:] + lower[:, 2:]) - (upper[:, :-2] + 2 * middle[:, :-2] + lower[:, :-2])
    gy = (lower[:, :-2] + 2 * lower[:, 1:-1] + lower[:, 2:]) - (upper[:, :-2] + 2 * upper[:, 1:-1] + upper[:, 2:])
    gradient = np.maximum(np.abs(gx), np.abs(gy))
    pale = (patch.max(axis=2) >= _BALL_KEY_RING_PALE[0]) & (patch.min(axis=2) >= _BALL_KEY_RING_PALE[1])
    # 梯度数组的下标 0 对应补丁的第 1 行／列，环心落在 margin − 1。
    rows, columns = _RING_ROWS + margin - 1, _RING_COLS + margin - 1
    values = gradient[rows, columns].reshape(_BALL_KEY_RING_BINS, -1)
    pale_values = (gradient * pale[1:-1, 1:-1])[rows, columns].reshape(_BALL_KEY_RING_BINS, -1)
    lit = (values.max(axis=1) >= _BALL_KEY_RING_LIT) | (pale_values.max(axis=1) >= _BALL_KEY_RING_PALE_LIT)
    return int(lit.sum())


class _DebtWatch:
    """按住球键期间逐帧盯厄债条：读满，或连续 ``stall_seconds`` 没再涨一格外，就返回 True 结束按住。

    读不出条的帧不算停涨。``full`` 记下是不是因为读满才结束的。
    """

    def __init__(self, monotonic, *, stall_seconds: float, gain: float = _SINGLE_DEBT_GAIN):
        self.monotonic = monotonic
        self.stall_seconds = stall_seconds
        self.gain = gain
        self.base = None  # 最近一次涨格后的读数
        self.since = None  # 最近一次涨格（或第一次读到条）的时刻
        self.first = None
        self.samples = 0
        self.full = False

    def __call__(self, image) -> bool:
        now = self.monotonic()
        ratio = readable_debt_fill_ratio(image)
        if ratio is None:
            return False
        self.samples += 1
        if self.first is None:
            self.first = ratio
        if debt_is_full(image):
            self.base = ratio
            self.full = True
            return True
        if self.base is None or ratio >= self.base + self.gain:
            self.base, self.since = ratio, now
        return now - self.since >= self.stall_seconds

    def grew(self) -> bool:
        return self.base is not None and self.first is not None and self.base - self.first >= self.gain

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
        # 单体路径的阶段：opening（点普攻攒球）→ ball（按住红／蓝球不放）→ settle（没读满，补普攻再按）
        # → ult_wait（读满了，只等大招键亮）。
        # 队友头像的亮环只在按球读满松手后的一小段时间里点（见 _QTE_AFTER_BALL_SECONDS），每个头像一轮只点一次。
        self._single_stage = "opening"
        self._single_ult_wait_since = None  # 条读满的时刻；阶段 ult_wait 从这一刻起计时
        self._single_finish_started = None
        self._single_ball_seconds = 0.0
        self._single_ball_released_at = None  # 按球读满松手的时刻；None 表示现在不点队友头像
        self._single_qte_armed = {slot: True for slot in _QTE_SLOTS}  # 这一轮还没点过的头像
        self._single_qte_settle_until = 0.0  # 放完 QTE 之后，到这一刻之前不发输入

    def reset_state(self) -> None:
        entry = getattr(self.combat, "fresh_entry", None)
        if entry is not None and entry.role is self:
            entry.retire()
        # 轮切里她离场后由会话清状态（切人成功、场上认成别人时都会调），下一次上场从开场重新起一轮；
        # 这些调用都在她的拍之外，这时没有挂着的长按。站场场景照旧不清没走完的阶段。
        if (
            self.inverse_crown_profile.enabled
            and self.inverse_crown_profile.scene != "rotation"
            and (
                self.phase not in {"idle", "prepare"}
                or (self.phase == "prepare" and self._stationary_deadline is not None)
            )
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
        self._single_ult_wait_since = None
        self._single_finish_started = None
        self._single_ball_seconds = 0.0
        self._single_ball_released_at = None
        self._single_qte_armed = {slot: True for slot in _QTE_SLOTS}
        self._single_qte_settle_until = 0.0
        self._single_mash_closed = False
        self._single_mash_rings = []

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
                if self.inverse_crown_profile.loop_active:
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

    def _qte_slot_centers(self) -> dict[str, tuple[int, int]]:
        """两个队友头像的环心：qte1／qte2 的键位目标加环心偏移；节点缺参数、偏移带缩放或环心离键位太远时不收。"""
        centers = {}
        for slot, (shift_x, shift_y) in _QTE_SLOTS.items():
            try:
                node = self.combat.context.get_node_data(slot)
                param = node.get("action", {}).get("param") if isinstance(node, dict) else None
                if not isinstance(param, dict):
                    continue
                target, offset = param.get("target"), param.get("target_offset", [0, 0, 0, 0])
                if (
                    not isinstance(target, list) or len(target) not in (2, 4)
                    or any(type(value) is not int for value in target)
                    or not isinstance(offset, list) or len(offset) != 4
                    or any(type(value) is not int for value in offset)
                    or offset[2:] != [0, 0]
                ):
                    continue
                x = target[0] + (target[2] // 2 if len(target) == 4 else 0)
                y = target[1] + (target[3] // 2 if len(target) == 4 else 0)
                x, y = x + offset[0], y + offset[1]
                center = (x + shift_x, y + shift_y)
                if abs(center[0] - x) > _QTE_CENTER_TOLERANCE or abs(center[1] - y) > _QTE_CENTER_TOLERANCE:
                    continue
                centers[slot] = center
            except Exception:
                continue
        return centers

    def _tap_portrait(self, point: tuple[int, int]) -> bool:
        """点一下头像栈上的这个位置，点出去了返回 True。不占用主触点；有输入挂着时抛 CombatInputError。"""
        scope = self.combat.input_scope
        scope.assert_active()
        if (
            scope.owned_contact is not None or scope.release_pending
            or scope.capture_in_flight or scope.pending_capture is not None
            or scope._down_post_uncertain or scope._release_job is not None
        ):
            raise CombatInputError("inverse_crown:qte_tap_input_pending")
        controller = scope.controller_for_jobs()
        try:
            job = controller.post_click(*point)
            scope.wait_job(job, scope.monotonic() + scope.input_timeout + _QTE_TAP_EXTRA_WAIT)
        except (CombatInputTimeout, CombatInputError):
            # 这一下点得慢或没成功，不代表后面的长按也不行；任务要停或作用域已封时照旧上抛。
            if scope.blocked or scope.closed or self.combat.context.tasker.stopping:
                raise
            return False
        finally:
            scope.discard_idle_controller()
        return True

    def _single_tap_qte(self, slot: str, point: tuple[int, int]) -> None:
        """点一下队友头像放 QTE。点完作废当前帧，演出结束前不再发输入。"""
        scope = self.combat.input_scope
        if not self._tap_portrait(point):
            self.action.logger.warning("inverse_crown_single qte_tap_unconfirmed slot=%s", slot)
        scope.invalidate_frame()
        self._single_qte_armed[slot] = False
        self._single_qte_settle_until = scope.monotonic() + _QTE_SETTLE_SECONDS

    def _single_qte_tap(self, snapshot) -> bool:
        """按球读满松手后的这段时间里，有队友头像亮着就绪环、这一轮还没点过，就点一下，返回 True；其余时点、帧太旧时都不点。

        环灭了再亮也不重新算没点过：亮环在 QTE 放完之后照样连亮几十秒（2026-12-10 囚笼 C 区 46 秒），
        分不清是新激活的还是放过的，再点就是换人。一轮里每个头像只点一次，大招之后才重新算。
        """
        centers = self._qte_slot_centers()
        scope = self.combat.input_scope
        released_at = self._single_ball_released_at
        if not centers or released_at is None:
            return False
        if not 0 <= scope.monotonic() - released_at <= _QTE_AFTER_BALL_SECONDS:
            return False
        image = self.combat.frame
        chosen = None
        for slot, center in centers.items():
            if self._single_qte_armed[slot] and chosen is None and qte_ring_ready(image, center):
                chosen = slot, center
        if chosen is None:
            return False
        if not 0 <= scope.monotonic() - snapshot.captured_at < _SNAPSHOT_MAX_AGE:
            return False
        slot, center = chosen
        red, yellow = qte_ring_shares(image, center)
        self.action.logger.info(
            "inverse_crown_single qte_tap slot=%s red=%.2f yellow=%.2f point=%s",
            slot, red, yellow, center,
        )
        self._single_tap_qte(slot, center)
        return True

    def on_standing_recovered(self) -> None:
        """被队友顶下场后又回到场上：从开场普攻重新起一轮。"""
        if not self.inverse_crown_profile.enabled or self.inverse_crown_profile.scene != "single":
            return
        self._single_stage = "opening"
        self._single_ball_seconds = 0.0
        self._single_ball_released_at = None
        self._single_qte_armed = {slot: True for slot in _QTE_SLOTS}
        self._single_qte_settle_until = 0.0
        self._single_prepare()

    def switch_back(self, on_field_cls: str) -> bool:
        """被队友顶下场之后，点一下逆冕自己的头像把她换回来。

        头像栈只列场外的两个人，按 R、B、Y 的顺序自上而下排，在场的那个抽掉（2026-12-10 囚笼 A 区录像：
        万事在场时上逆冕、下骇影；逆冕在场时上万事、下骇影）。在场的人认不出来，或者另一个场外队友跟在场的
        是同一个脚本、分不清谁在场时，不点。
        """
        if not self.inverse_crown_profile.enabled or self.inverse_crown_profile.scene != "single":
            return False
        team = self.combat.team
        if team is None:
            return False
        on_field = [color for color in TEAM_COLORS if team.cls_at(color) == on_field_cls]
        color = self.color.upper()
        if len(on_field) != 1 or color not in TEAM_COLORS or color == on_field[0]:
            return False
        bench = [other for other in TEAM_COLORS if other != on_field[0]]
        center = self._qte_slot_centers().get(("qte1", "qte2")[bench.index(color)])
        if center is None:
            return False
        try:
            sent = self._tap_portrait(center)
        except CombatInputError:
            return False
        if sent:
            self.action.logger.info(
                "inverse_crown_single switch_back_tap on_field=%s point=%s", on_field_cls, center,
            )
        return sent

    def _tap_point_center(self, node_name: str) -> tuple[int, int] | None:
        """一个主输入节点的触点：``target``（两元或四元）加 ``target_offset``；节点缺参数或格式不对时返回 None。"""
        try:
            node = self.combat.context.get_node_data(node_name)
            param = node.get("action", {}).get("param") if isinstance(node, dict) else None
            if not isinstance(param, dict):
                return None
            target, offset = param.get("target"), param.get("target_offset", [0, 0, 0, 0])
            if (
                not isinstance(target, list) or len(target) not in (2, 4)
                or any(type(value) is not int for value in target)
                or not isinstance(offset, list) or len(offset) != 4
                or any(type(value) is not int for value in offset)
                or offset[2:] != [0, 0]
            ):
                return None
            return (
                target[0] + (target[2] // 2 if len(target) == 4 else 0) + offset[0],
                target[1] + (target[3] // 2 if len(target) == 4 else 0) + offset[1],
            )
        except Exception:
            return None

    def _single_attack(self, snapshot, taps: int, *, ring: tuple[int, int] | None = None) -> _HoldOutcome:
        """普攻 ``taps`` 下：每 _SINGLE_TAPS_PER_FRAME 下用一帧，每帧的第一下过共享退战观察，连着点完。

        一拍一下是追迹四段（攒刃意）；行者相下长按普攻是无想，不攒刃意（见 _SINGLE_OPENING_ATTACK_TAPS）。
        同一帧上后面的几下不再逐下截图，只查绑定和停止（2026-12-11，用户：大招之后接着点普攻就行）。
        决策帧过期只顺延；已经点出去几下之后才开始期限到了，这一段就到这里，下一拍进按球。
        战斗结束或站场的逆冕阵亡落在点按里，照长按的规矩松手收场，不算失败。
        ``ring``：球键的环心。给了就在每换一帧时先读箭头环，合拢（``_single_mash_closed``）就停、这一帧不再点。
        """
        scope, combat = self.combat.input_scope, self.combat
        context = combat.context
        self._single_mash_closed = False
        self._single_mash_rings = []
        try:
            self._validate_stationary_snapshot(snapshot, retained=True, defer_expired=True)
        except _StationarySnapshotExpired:
            return self._defer_stage("攻击")
        self._check_stationary_budget()
        if getattr(combat, "fresh_entry", None) is not None:
            combat.fresh_entry.retire()

        def yield_stage(reason: str):
            # The scope owns no contact here; the session's own loop ends the fight from the same reason.
            combat._hold_yielded = True
            self.action.logger.info("inverse_crown_single hold_yielded reason=%s input=攻击", reason)
            self._single_prepare()
            raise _HoldYielded(reason)

        def burst_stop() -> bool:
            if combat.input_scope is not scope or combat.context is not context:
                raise CombatInputError("inverse_crown:attack_binding_changed")
            return bool(context.tasker.stopping)

        sent = 0
        try:
            for index in range(taps):
                first_of_frame = index % _SINGLE_TAPS_PER_FRAME == 0
                if first_of_frame:
                    if index:
                        scope.capture_frame()
                        if ring is not None:
                            frame = self.combat.frame
                            lit = None if frame is None else ball_key_ring_lit(frame, ring)
                            self._single_mash_rings.append(lit)
                            if lit is not None and lit >= _BALL_KEY_RING_READY_LIT:
                                self._single_mash_closed = True
                                break
                    # 只有每帧的第一下之前有当前观察帧（第一下点完这一帧就作废）；连着的后面几下沿用它的授权。
                    image, metadata = combat.frame, scope.frame_metadata
                    if image is None or metadata is None:
                        break
                    if combat._hp_zero_since is not None:
                        if combat.battle_over_for_hold("hp_zero"):
                            yield_stage("hp_zero")
                        scope.request_stop("hp_zero")
                        raise CombatInputError("inverse_crown:hp_zero")

                def before_down():
                    # 准备预算并进了 start_deadline（取两者较早的），跨过期限由 tap_semantic 报开始超时、只顺延。
                    if (
                        combat.input_scope is not scope or combat.context is not context
                        or scope.context is not context or combat.frame is not image
                        or scope.frame_metadata is not metadata
                    ):
                        raise CombatInputError("inverse_crown:attack_binding_changed")
                    return False

                try:
                    if first_of_frame:
                        self.action.tap_primary_input(
                            "攻击",
                            start_deadline=min(metadata.captured_at + _SNAPSHOT_MAX_AGE, self._stationary_deadline),
                            should_stop=before_down,
                            same_frame_hp=(metadata, snapshot.hp) if index == 0 else None,
                            yield_on_end=True,
                        )
                    else:
                        scope.tap_semantic("攻击", should_stop=burst_stop)
                except CombatTapStartTimeout:
                    if not sent:
                        return self._defer_stage("攻击")
                    break
                sent += 1
        except CombatHoldYielded as exc:
            yield_stage(exc.reason)
        self.action.logger.info("inverse_crown_single attack_taps=%d/%d", sent, taps)
        if ring is not None:
            self.action.logger.info(
                "inverse_crown_single mash closed=%s rings=%s",
                self._single_mash_closed,
                ">".join("-" if lit is None else str(lit) for lit in self._single_mash_rings) or "-",
            )
        return _HoldOutcome.HELD if sent else _HoldOutcome.DEFERRED

    def _single_stage_input(self, snapshot) -> None:
        """开场点普攻攒球，然后按住红／蓝球不放，直到厄债条读满或停涨。

        攻略的一键连要求按住不松手（台账 §2.639）。按球之前先看球键的箭头环：合拢（刃意满）才按，没合拢这一拍
        就接着点普攻（每换一帧读一次环），合拢就停、同一拍按球；点到上限还没合拢，下一拍再看。停涨松手之后一律先补普攻
        （一键连三消要信号球），再看环。读满松手之后只等大招
        （阶段 ult_wait）：队友头像亮着就绪环、这一轮还没点过，就在 _QTE_AFTER_BALL_SECONDS 里点一下放 QTE，
        然后按大招；这期间不点普攻也不按球。
        按住期间逐帧看条：读满就松手，连续几秒没再涨格也松手，补几下普攻再按。
        帧过期只顺延；每个完成的阶段都重新进准备阶段，没有计时器会结束本场输入。
        """
        stage = self._single_stage
        scope = self.combat.input_scope
        if stage == "ult_wait":
            # 条已读满：这时不点普攻、不按球（刃意已被一键连花光，球键环没合拢，补普攻只是拖时间），
            # 每一拍只等 _perform_single 认出大招键亮。等太久就回到补普攻，不让一次误读把这一轮卡住。
            waited = scope.monotonic() - self._single_ult_wait_since
            if waited >= _SINGLE_ULT_WAIT_SECONDS:
                self.action.logger.info("inverse_crown_single ult_wait_expired seconds=%.1f", waited)
                self._single_stage = "settle"
        elif stage in ("opening", "settle"):
            self.phase = "opening_attack" if stage == "opening" else "attack_settlement"
            outcome = self._single_attack(
                snapshot, _SINGLE_OPENING_ATTACK_TAPS if stage == "opening" else _SINGLE_SETTLE_ATTACK_TAPS,
            )
            if outcome is not _HoldOutcome.DEFERRED:
                self._single_stage = "ball"
        elif stage == "ball":
            if not self._single_qte_tap(snapshot):
                touch = self._tap_point_center(_BALL_KEY_NODE)
                lit = None if touch is None else ball_key_ring_lit(self.combat.frame, touch)
                if scope.monotonic() >= self._stationary_deadline:
                    # 读环要先解析节点，可能花掉这一拍剩下的预算：不按，下一拍再看。
                    self._defer_stage("长按1号球")
                elif lit is not None and lit < _BALL_KEY_RING_READY_LIT:
                    # 环没合拢：刃意没满，红／蓝球没激活，长按只是一下点按，厄债一格不涨（2026-12-11 囚笼 A／B 区 8 次）。
                    # 这一拍就接着点普攻，每换一帧读一次环：合拢就停、同一拍按球；点到上限还没合拢，下一拍再看。
                    self.action.logger.info("inverse_crown_single ball_wait ring=%d/%d", lit, _BALL_KEY_RING_BINS)
                    self.phase = "attack_settlement"
                    self._single_attack(
                        snapshot, _SINGLE_MASH_FRAMES * _SINGLE_TAPS_PER_FRAME, ring=touch,
                    )
                    if self._single_mash_closed:
                        self._single_chain_ball_hold()
                else:
                    self._single_hold_ball(snapshot, lit)
        self._single_prepare()

    def _single_hold_ball(self, snapshot, ring_lit: int | None) -> None:
        """按住红／蓝球不放，直到厄债条读满或停涨；读满之后只等大招，没读满先补普攻。

        ``ring_lit``：按下之前读到的箭头环格数，只用于日志。
        """
        scope = self.combat.input_scope
        self.phase = "special_hold"
        started = scope.monotonic()
        watch = _DebtWatch(scope.monotonic, stall_seconds=_SINGLE_BALL_STALL_SECONDS)
        outcome = self._single_stage_hold(
            "长按1号球", snapshot,
            seconds=_SINGLE_BALL_HOLD_SECONDS,
            minimum=_SINGLE_BALL_MIN_SECONDS, until=watch,
        )
        if outcome is _HoldOutcome.DEFERRED:
            return
        self._single_ball_seconds += scope.monotonic() - started
        self.action.logger.info(
            "inverse_crown_single ball_hold seconds=%.1f debt=%s->%s grew=%s end=%s ring=%s",
            scope.monotonic() - started,
            "unreadable" if watch.first is None else f"{watch.first:.2f}",
            "unreadable" if watch.base is None else f"{watch.base:.2f}",
            watch.grew(),
            "full" if watch.full else ("unreadable" if watch.first is None else "stalled"),
            "unreadable" if ring_lit is None else f"{ring_lit}/{_BALL_KEY_RING_BINS}",
        )
        # 读满松手才开点队友头像的窗口。头像一轮只点一次：同一轮里再读满也不重新允许，
        # 第二次点就是换人（2026-12-11 囚笼 B 区）。
        self._single_ball_released_at = scope.monotonic() if watch.full else None
        # 读满之后只等大招（阶段 ult_wait）；没读满才补普攻。
        self._single_ult_wait_since = scope.monotonic()
        self._single_stage = "ult_wait" if watch.full else "settle"

    def _single_chain_ball_hold(self) -> None:
        """箭头环刚合拢：这一拍接着按球，不回主循环等下一拍（一拍 2–4 秒，逆冕站着不动）。

        按球要一帧新的观察：截一帧重读。读不出来、帧过期或者大招键已经亮了，就把这一拍让给主循环，
        下一拍照常判断（阶段留在按球）。
        """
        scope = self.combat.input_scope
        if scope.monotonic() >= self._stationary_deadline:
            return
        image = scope.capture_frame()
        try:
            fresh = self._observe_stationary(image, allow_missing_hp=True, skip_slash=True, defer_expired=True)
        except _StationarySnapshotExpired:
            return
        if (
            fresh is None or fresh.ultimate_ready is _Signal.YES
            or fresh.resource_appearance == "full" or debt_is_full(image)
        ):
            return
        self.action.logger.info("inverse_crown_single ball_hold_chained=true")
        self._single_hold_ball(fresh, _BALL_KEY_RING_READY_LIT)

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
        """大招收尾之后：看环，没合拢就接着点普攻；轮切场景把场交给下一位。

        大招放完是新一轮：攻略原文里必杀拔刀时会重新激活队友未冷却的 QTE，两个头像重新算没点过。
        不先点开场那几下（用户 2026-12-11：大招之后不用数点了几下，接着点普攻就行）：阶段直接从按球起步，
        环没合拢这一拍就补普攻。
        """
        self._single_stage = "ball"
        self._single_ball_seconds = 0.0
        self._single_ball_released_at = None
        self._single_qte_armed = {slot: True for slot in _QTE_SLOTS}
        self._single_prepare()
        if self.inverse_crown_profile.scene == "rotation":
            # 用户 11-09 录屏战区段：大招命中约 4 秒后切骇影，再切万事，之后回逆冕。
            # 下一拍走 BaseRole.perform 的切人；切不了就回到循环接着打，下一次大招后再交。
            self.phase = self.SWITCH_PHASE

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
        """Single-target standing cycle: attacks, one held ball press, the ultimate.

        Opening attacks build orbs, then the special ball is held until the
        debt bar reads full or stops growing (2026-12-09: holding the ball
        first thing after the switch gained nothing, so the attacks come
        first). Only in the seconds right after a full-bar release is a
        teammate portrait with a lit ring tapped for its QTE (elsewhere the
        same tap swaps the teammate in, 2026-12-10); input then waits for that
        animation. Full resource plus the illuminated skill button authorizes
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
            settled = scope.monotonic() >= self._single_qte_settle_until
            if self.phase == "prepare" and settled and self._try_single_dispatch_ultimate(scope):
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
            if not settled:
                # 刚点过队友 QTE：演出结束前只接着点另一个就绪的 QTE（用户录屏两下相隔 0.2 s），
                # 大招和普攻都不发——大招按在演出里蓄不满。
                if self._single_qte_tap(snapshot):
                    self._single_prepare()
                else:
                    self._wait_without_input()
                return
            bar_full = snapshot.resource_appearance == "full" or debt_is_full(image)
            if snapshot.ultimate_ready is _Signal.YES or (
                bar_full and self._single_ball_seconds >= _SINGLE_BALL_MIN_SECONDS
            ):
                if self._single_qte_tap(snapshot):
                    self._single_prepare()
                    return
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
            self.action.logger.debug(
                "inverse_crown_single failed phase=%s stage=%s exception=%s: %s",
                failed_phase, self._single_stage, type(exc).__name__, exc,
            )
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
            and self.inverse_crown_profile.loop_active
        ):
            abyss_phase = _stationary_abyss_shape(image, geometry)
        ultimate_ready = _Signal.UNKNOWN
        if (
            phase == "prepare" and getattr(self, "phase", None) == phase
            and self.inverse_crown_profile.loop_active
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
            if hp.reason == "dead" and self.inverse_crown_profile.scene == "rotation":
                # 轮切逆冕阵亡是正常换人时机；零血帧不授权输入，也不把
                # 整场任务当脚本异常停掉。下一次观察读回队友血量或重新认人。
                return None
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
