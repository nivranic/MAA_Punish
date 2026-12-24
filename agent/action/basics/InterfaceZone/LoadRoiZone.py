"""
MAA_Punish
MAA_Punish 载入识别区
作者:overflow65537
"""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from logger_component import LoggerComponent

from action.basics.InterfaceZone.roi_zone_controller import (
    ZONES_BY_CONTROLLER,
    cache_is_ready,
    offset_path,
    parse_controller,
    parse_param,
)
from action.basics.InterfaceZone.ReadRoiZone import capture_roi_zones
from action.basics.InterfaceZone.hud_roi_calibration import (
    HUD_CALIBRATION_KEY,
    HudRoiCalibrationError,
    hud_overrides_from_cache,
    skill_energy_override_from_cache,
)

_ZONE_MAP_PATH = Path(__file__).with_name("combat_roi_zone_map.json")


class LoadRoiZone(CustomAction):
    _OFFSET_EXCLUDED_NODES = frozenset({"战斗中"})

    _ZONE_OFFSET_KEYS: dict[str, str] = {
        "ATK_ROI_ZONE": "atk_zone",
        "DODGE_ROI_ZONE": "dodge_zone",
        "SKILL_ROI_ZONE": "skill_zone",
        "LENS_LOCK_ROI_ZONE": "lock_zone",
        "AUXILIARY_MACHINE_ROI_ZONE": "assist_zone",
        "SINGNAL_BALL_ROI_ZONE": "signal_zone",
        "SWITCH_ROI_ZONE": "switch_zone",
        "CORE_ROI_ZONE": "corepass_zone",
        "JOYSTICK_ROI_ZONE": "joystick_zone",
    }

    def __init__(self):
        super().__init__()
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger

    def __getattr__(self, name: str) -> list[str]:
        if name in self._ZONE_OFFSET_KEYS:
            return _get_zone_lists()[name]
        raise AttributeError(name)

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        params = parse_param(argv.custom_action_param)
        controller = parse_controller(params)

        if HUD_CALIBRATION_KEY in params and (
            params.get("from_screen") is not True
            or not isinstance(params[HUD_CALIBRATION_KEY], dict)
            or type(params.get("controller")) is not str
            or params["controller"] not in ZONES_BY_CONTROLLER
            or params["controller"] != controller
        ):
            self.logger.error("HUD校准需要显式受支持controller及from_screen=true")
            return CustomAction.RunResult(success=False)

        if params.get("from_screen"):
            self.logger.info(
                "LoadRoiZone controller=%s 在布局界面读取识别区",
                controller,
            )
            capture_options = (
                {"hud_calibration": params[HUD_CALIBRATION_KEY]}
                if HUD_CALIBRATION_KEY in params else {}
            )
            if not capture_roi_zones(context, controller, **capture_options):
                return CustomAction.RunResult(success=False)

        self.apply_offsets(context, controller)
        return CustomAction.RunResult(success=True)

    def apply_offsets(self, context: Context, controller: str, *,
                      hud_screen_size: tuple[int, int] | list[int] | None = None) -> None:
        if hud_screen_size is not None and (
            type(controller) is not str or controller not in ZONES_BY_CONTROLLER
        ):
            raise HudRoiCalibrationError("hud_controller_invalid")
        offset_file = offset_path(controller)
        if not cache_is_ready(controller):
            if hud_screen_size is not None:
                raise HudRoiCalibrationError("hud_layout_cache_missing_or_incomplete")
            self.logger.warning(
                "LoadRoiZone controller=%s 偏移配置缺失或不完整 (%s), 跳过加载",
                controller,
                offset_file,
            )
            return

        self.logger.info(
            "LoadRoiZone controller=%s 读取偏移配置 (%s)",
            controller,
            offset_file,
        )

        with open(offset_file, "r", encoding="utf-8") as f:
            offset_data = json.load(f)

        # Validate explicit HUD requirements before changing any Context node.
        hud_overrides = (
            hud_overrides_from_cache(offset_data, controller, hud_screen_size)
            if hud_screen_size is not None else {}
        )
        ordinary_hud_overrides = {}
        if isinstance(offset_data.get(HUD_CALIBRATION_KEY), dict):
            try:
                size = hud_screen_size
                if size is None:
                    try:
                        image = getattr(context.tasker.controller, "cached_image", None)
                    except RuntimeError as exc:
                        raise HudRoiCalibrationError("hud_screen_geometry_unavailable") from exc
                    shape = getattr(image, "shape", ())
                    if len(shape) != 3 or shape[2] != 3:
                        raise HudRoiCalibrationError("hud_screen_geometry_unavailable")
                    size = (int(shape[1]), int(shape[0]))
                bound_hud = hud_overrides_from_cache(offset_data, controller, size)
                ordinary_hud_overrides = {
                    "检查血量": bound_hud["检查血量"],
                    **skill_energy_override_from_cache(offset_data, controller, size),
                }
            except HudRoiCalibrationError as exc:
                # Ordinary loading has always treated HUD calibration as
                # optional. Never apply stale geometry or mutate its cache.
                self.logger.warning("普通战斗血量与技能能量校准未应用: %s", exc)

        node_zone_map = _get_node_zone_map()
        resource_nodes = set(context.tasker.resource.node_list)
        overrides: dict[str, Any] = {}
        for node_name, offset_key in node_zone_map.items():
            if node_name in self._OFFSET_EXCLUDED_NODES:
                continue

            zone_offset = self._get_zone_offset(offset_data, offset_key)
            if zone_offset is None:
                continue

            overrides[node_name] = {
                "recognition": {
                    "param": {
                        "roi_offset": zone_offset,
                    }
                }
            }
            action_offsets = (
                self._action_offsets(context.get_node_data(node_name), zone_offset)
                if node_name in resource_nodes else {}
            )
            if action_offsets:
                overrides[node_name]["action"] = {"param": action_offsets}

        overrides.update(hud_overrides)
        overrides.update(ordinary_hud_overrides)

        if overrides:
            context.override_pipeline(overrides)
            self.logger.info(
                "LoadRoiZone controller=%s 本次覆盖 %d 个节点 (%s)",
                controller,
                len(overrides),
                offset_file,
            )
        else:
            self.logger.info("LoadRoiZone 本次无覆盖内容")

    @staticmethod
    def _action_offsets(node: dict | None, offset: list[int]) -> dict[str, Any]:
        """校准固定触屏目标；识别结果目标已经随 ROI 移动，不再偏移。"""
        if not isinstance(node, dict):
            return {}
        action = node.get("action", {})
        if not isinstance(action, dict):
            return {}
        param = action.get("param", {})
        if not isinstance(param, dict):
            return {}

        def fixed_target(target: Any) -> bool:
            return (
                isinstance(target, list)
                and len(target) in (2, 4)
                and all(type(value) is int for value in target)
            )

        # 动作只平移，不将布局框尺寸差变成点击点的随机范围。
        translation = [offset[0], offset[1], 0, 0]
        action_type = action.get("type")
        if action_type in {"Click", "LongPress", "TouchDown", "TouchMove"}:
            if fixed_target(param.get("target")):
                return {"target_offset": translation}
        elif action_type == "Swipe":
            result = {}
            if fixed_target(param.get("begin")):
                result["begin_offset"] = translation
            end = param.get("end")
            if fixed_target(end):
                result["end_offset"] = translation
            elif isinstance(end, list) and end:
                # 多段路径可混用固定点和识别目标，分别处理，避免二次偏移。
                result["end_offset"] = [
                    translation if fixed_target(target) else [0, 0, 0, 0]
                    for target in end
                ]
            return result
        return {}

    @staticmethod
    def _get_zone_offset(offset_data: dict, offset_key: str) -> list[int] | None:
        zone = offset_data.get(offset_key)
        if not isinstance(zone, dict):
            return None
        if not zone.get("hit"):
            return None
        offset = zone.get("offset")
        if (
            not isinstance(offset, list)
            or len(offset) != 4
            or not all(isinstance(v, (int, float)) for v in offset)
        ):
            return None
        return [int(v) for v in offset]


@lru_cache(maxsize=1)
def _load_zone_map_file() -> dict[str, Any]:
    if not _ZONE_MAP_PATH.is_file():
        raise FileNotFoundError(
            f"缺少 {_ZONE_MAP_PATH.name}，请运行 tools/gen_combat_roi_zone_map.py 生成"
        )
    with open(_ZONE_MAP_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{_ZONE_MAP_PATH.name} 格式无效")
    return data


@lru_cache(maxsize=1)
def _get_node_zone_map() -> dict[str, str]:
    raw = _load_zone_map_file().get("node_zone_map", {})
    if not isinstance(raw, dict):
        raise ValueError(f"{_ZONE_MAP_PATH.name} 缺少 node_zone_map")
    return {str(name): str(zone_key) for name, zone_key in raw.items()}


@lru_cache(maxsize=1)
def _get_zone_lists() -> dict[str, list[str]]:
    attr_by_key = {
        offset_key: attr for attr, offset_key in LoadRoiZone._ZONE_OFFSET_KEYS.items()
    }
    lists: dict[str, list[str]] = {
        attr: [] for attr in LoadRoiZone._ZONE_OFFSET_KEYS
    }
    for node_name, offset_key in sorted(_get_node_zone_map().items()):
        attr = attr_by_key.get(offset_key)
        if attr is not None:
            lists[attr].append(node_name)
    return lists
