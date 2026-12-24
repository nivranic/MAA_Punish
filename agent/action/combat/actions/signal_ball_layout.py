"""信号球槽位几何：两套共存的布局来源。

上游 main 以 Pipeline「信号球区位置」的有效 ROI 推导八槽（HSV 主路径与模板兜底
共用），见 :class:`SignalBallSlots` / :func:`slots_from_roi`。

mine 的 TemplateMatch 识别与逆冕/遗忘等角色布局仍以固定八槽中心为基准，读取
当前 Context 中「识别信号球」的 ``roi_offset`` 平移 dx/dy，见
:func:`signal_ball_slot_centers`。:func:`slot_index_from_box` 同时接受这两种槽位
表示，调用方只认自己传入的那一套，避免跨布局误映射。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SIGNAL_BALL_SLOT_COUNT = 8
SIGNAL_BALL_ROI_NODE = "信号球区位置"

# 标准布局的 8 槽中心；mine 的 TemplateMatch box 映射与角色布局都用这一套为基准。
SIGNAL_BALL_SLOT_CENTERS: tuple[tuple[int, int], ...] = (
    (1220, 500),  # 1
    (1111, 500),  # 2
    (1003, 500),  # 3
    (894, 500),  # 4
    (786, 500),  # 5
    (677, 500),  # 6
    (569, 500),  # 7
    (460, 500),  # 8
)


@dataclass(frozen=True)
class SignalBallSlots:
    """一帧球栏的槽位几何。槽号 0 为屏幕最右，与决策层一致。"""

    bounds: tuple[int, int, int, int]
    centers: tuple[tuple[int, int], ...]
    radius: int


def slots_from_roi(
    roi: Any, count: int = SIGNAL_BALL_SLOT_COUNT
) -> SignalBallSlots:
    """从整排取样带 ROI（MaaFramework ``Rect`` 或四元组）推导等距槽心与圆窗半径。

    ROI 高 h 给出单槽窗口直径，宽 w 覆盖最左窗左缘到最右窗右缘。
    例如标准布局 ``[436, 476, 809, 49]`` 推出半径 24、
    节距 760/7≈108.57，取整后槽心与旧手工表逐槽一致。
    """
    if count <= 0:
        raise ValueError(f"无效槽数: {count}")
    try:
        if isinstance(roi, (str, bytes)):
            raise ValueError
        # Rect 可迭代但没有 __len__，直接解包四个分量，不依赖 len()。
        x, y, w, h = (round(float(v)) for v in roi)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"无效信号球 ROI: {roi!r}") from None
    if w <= 0 or h <= 0:
        raise ValueError(f"无效信号球 ROI: {roi!r}")

    radius = (h - 1) // 2
    span = w - 1 - 2 * radius
    if radius <= 0 or (count > 1 and span <= 0):
        raise ValueError(f"信号球 ROI 容不下 {count} 个槽: {roi!r}")

    right_cx = x + w - 1 - radius
    cy = y + radius
    pitch = span / (count - 1) if count > 1 else 0.0
    centers = tuple((round(right_cx - idx * pitch), cy) for idx in range(count))
    return SignalBallSlots(bounds=(x, y, w, h), centers=centers, radius=radius)


def signal_ball_slot_centers(context: Any) -> tuple[tuple[int, int], ...] | None:
    """读取本 Context 的识别偏移；缺失/坏节点拒绝映射，不复用其它运行的校准。

    有效节点未写 roi_offset 时沿用框架零偏移默认值。这里只平移 dx/dy；
    offset 的宽高变化仍由识别 ROI 消费，不代表八槽间距已完成缩放校准。
    """
    node = context.get_node_data("识别信号球")
    if not isinstance(node, dict):
        return None
    recognition = node.get("recognition")
    if not isinstance(recognition, dict):
        return None
    param = recognition.get("param")
    if not isinstance(param, dict):
        return None
    offset = param.get("roi_offset", [0, 0, 0, 0])
    if (
        not isinstance(offset, list)
        or len(offset) != 4
        or any(type(value) is not int for value in offset)
    ):
        return None
    dx, dy = offset[:2]
    return tuple((x + dx, y + dy) for x, y in SIGNAL_BALL_SLOT_CENTERS)


def slot_index_from_box(
    box: Any,
    slots: SignalBallSlots | tuple[tuple[int, int], ...],
) -> int:
    """识别 box 落在哪一号槽（0~7）；无匹配或解析失败返回 -1。

    ``slots`` 可以是上游 ROI 推导的 :class:`SignalBallSlots`，也可以是 mine 的
    八槽中心元组（已按当前 Context 校准偏移平移）。
    """
    centers = slots.centers if isinstance(slots, SignalBallSlots) else slots
    try:
        x, y, w, h = box
        for idx, (px, py) in enumerate(centers):
            if x <= px <= x + w and y <= py <= y + h:
                return idx
        return -1
    except (TypeError, ValueError):
        return -1
