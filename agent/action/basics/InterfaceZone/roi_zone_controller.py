"""
MAA_Punish
ROI 区偏移：控制器类型、默认 zones 与 debug 校准文件路径
"""

from pathlib import Path
import datetime as dt
import json
import math
from typing import Any

# 魔法变量：两套默认 zones（adb 为模拟器布局，win32 为 PC 客户端实测 recognized）
JOYSTICK_ZONE_RECT: list[int] = [95, 442, 183, 184]

_ADB_ZONES: tuple[tuple[str, str, list[int]], ...] = (
    ("atk_zone", "识别攻击区", [1132, 572, 124, 123]),
    ("dodge_zone", "识别闪避区", [992, 571, 124, 124]),
    ("skill_zone", "识别大招区", [853, 571, 124, 126]),
    # signal_zone 同时覆盖「信号球区位置」：校准一次即平移整套 HSV 八槽取样带。
    ("signal_zone", "识别信号球区", [414, 439, 853, 116]),
    ("corepass_zone", "识别核心被动区", [493, 602, 294, 50]),
    ("assist_zone", "识别辅助机区", [1168, 340, 92, 93]),
    ("lock_zone", "识别锁定区", [1070, 344, 81, 82]),
    ("switch_zone", "识别换人区", [1160, 110, 107, 231]),
    # 左侧控制盘（虚拟摇杆）：战斗走位和指挥局移动点击都按盘心平移。
    ("joystick_zone", "识别控制盘区", JOYSTICK_ZONE_RECT),
)

_WIN32_ZONES: tuple[tuple[str, str, list[int]], ...] = (
    ("atk_zone", "识别攻击区", [1144, 583, 101, 101]),
    ("dodge_zone", "识别闪避区", [1006, 584, 99, 99]),
    ("skill_zone", "识别大招区", [865, 584, 100, 99]),
    ("signal_zone", "识别信号球区", [567, 451, 681, 91]),
    ("corepass_zone", "识别核心被动区", [523, 607, 234, 38]),
    ("assist_zone", "识别辅助机区", [1176, 349, 76, 76]),
    ("lock_zone", "识别锁定区", [1064, 352, 64, 64]),
    ("switch_zone", "识别换人区", [1171, 136, 84, 184]),
)

# pipeline ROI 与 win32 默认布局一致，用于按区域重合归类节点
REFERENCE_ZONE_RECTS: dict[str, list[int]] = {
    zone_key: rect for zone_key, _, rect in _WIN32_ZONES
}

ZONES_BY_CONTROLLER: dict[str, tuple[tuple[str, str, list[int]], ...]] = {
    "adb": _ADB_ZONES,
    "win32": _WIN32_ZONES,
}

OFFSET_FILES: dict[str, Path] = {
    "adb": Path("debug") / "adb_zone_offset.json",
    "win32": Path("debug") / "win32_zone_offset.json",
}


def parse_controller(param: object) -> str:
    if not param:
        return "adb"
    if isinstance(param, str):
        if param in OFFSET_FILES:
            return param
        try:
            param = json.loads(param)
        except json.JSONDecodeError:
            return param.lower() if param.lower() in OFFSET_FILES else "adb"
    if isinstance(param, dict):
        for key in ("controller", "platform", "mode", "type"):
            value = param.get(key)
            if isinstance(value, str) and value in OFFSET_FILES:
                return value
    return "adb"


def offset_path(controller: str) -> Path:
    return OFFSET_FILES.get(controller, OFFSET_FILES["adb"])


def zones_for(controller: str) -> tuple[tuple[str, str, list[int]], ...]:
    return ZONES_BY_CONTROLLER.get(controller, ZONES_BY_CONTROLLER["adb"])


def parse_param(raw_param: Any) -> dict[str, Any]:
    if isinstance(raw_param, dict):
        return raw_param
    if isinstance(raw_param, str):
        try:
            parsed = json.loads(raw_param)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def _read_cache(controller: str) -> dict[str, Any] | None:
    path = offset_path(controller)
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def cache_is_ready(controller: str) -> bool:
    data = _read_cache(controller)
    if data is None:
        return False
    for key, _, _ in zones_for(controller):
        zone = data.get(key)
        if not isinstance(zone, dict) or zone.get("hit") is not True:
            return False
        offset = zone.get("offset")
        if (
            not isinstance(offset, list)
            or len(offset) != 4
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or (isinstance(value, float) and not math.isfinite(value))
                for value in offset
            )
        ):
            return False
    return True


# 采集链成功一次记一次扫描时间；档位按游戏日（05:00 翻篇）比较，与日常账本一致。
SCANNED_AT_KEY = "scanned_at"
GAME_DAY_START = dt.timedelta(hours=5)
RESCAN_CADENCES = ("daily", "weekly", "monthly", "manual", "never")
_RESCAN_ALIASES = {
    "daily": "daily", "day": "daily", "每天": "daily", "每日": "daily",
    "weekly": "weekly", "week": "weekly", "每周": "weekly",
    "monthly": "monthly", "month": "monthly", "每月": "monthly",
    "manual": "manual", "仅手动": "manual",
    "never": "never", "none": "never", "off": "never", "关闭": "never",
}


def normalize_rescan(value: Any) -> str:
    """Cadence name; anything unreadable means no automatic rescan."""
    key = value.strip().lower() if isinstance(value, str) else ""
    return _RESCAN_ALIASES.get(key, "never")


def resolve_rescan(attach: Any, params: Any) -> str:
    """The cadence on the entry node (options write attach), else on the recognition param."""
    attach = attach if isinstance(attach, dict) else {}
    params = params if isinstance(params, dict) else {}
    return normalize_rescan(attach.get("rescan", params.get("rescan")))


def scan_time(controller: str) -> dt.datetime | None:
    """When the offsets were last captured: the recorded time, else the file's mtime."""
    path = offset_path(controller)
    data = _read_cache(controller)
    recorded = (data or {}).get(SCANNED_AT_KEY)
    if isinstance(recorded, str):
        try:
            parsed = dt.datetime.fromisoformat(recorded)
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone().replace(tzinfo=None)
            return parsed
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return None


def _period_key(moment: dt.datetime, cadence: str):
    day = (moment - GAME_DAY_START).date()
    if cadence == "daily":
        return day.isoformat()
    if cadence == "weekly":
        return day.isocalendar()[:2]
    return day.year, day.month


def cache_is_stale(controller: str, cadence: Any, now: dt.datetime | None = None) -> bool:
    """A complete cache older than the cadence asks; missing or incomplete is not "stale"."""
    cadence = normalize_rescan(cadence)
    if cadence not in ("daily", "weekly", "monthly") or not cache_is_ready(controller):
        return False
    scanned = scan_time(controller)
    if scanned is None:
        return True
    now = now or dt.datetime.now()
    if scanned > now:
        # A clock that went backwards must not trigger a capture before every battle.
        return False
    return _period_key(scanned, cadence) != _period_key(now, cadence)
