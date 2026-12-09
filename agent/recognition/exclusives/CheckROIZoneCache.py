"""
MAA_Punish
检查布局 ROI 偏移缓存是否存在、是否超过重扫档位
命中 = 需要采集缓存（本地没有可用数据，或上次扫描已过期）
作者:overflow65537
"""

from maa.context import Context
from maa.custom_recognition import CustomRecognition

from action.basics.InterfaceZone.LoadRoiZone import LoadRoiZone
from action.basics.InterfaceZone.roi_zone_controller import (
    cache_is_ready,
    cache_is_stale,
    parse_controller,
    parse_param,
    resolve_rescan,
    scan_time,
)
from logger_component import LoggerComponent


class CheckROIZoneCache(CustomRecognition):
    def __init__(self):
        super().__init__()
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger
        self._loader = LoadRoiZone()

    def analyze(
        self,
        context: Context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        params = parse_param(argv.custom_recognition_param)
        controller = parse_controller(params)
        node_data = context.get_node_data(argv.node_name) or {}
        cadence = resolve_rescan(node_data.get("attach"), params)
        if cache_is_ready(controller):
            if cache_is_stale(controller, cadence):
                self.logger.info(
                    "CheckROIZoneCache controller=%s 缓存已就绪但超过 %s 档位, 上次扫描 %s, 需要重新采集",
                    controller, cadence, scan_time(controller),
                )
                return self._need_cache(controller, "stale", cadence)
            self.logger.info("CheckROIZoneCache controller=%s 缓存已就绪, 加载偏移", controller)
            self._loader.apply_offsets(context, controller)
            return None
        self.logger.info("CheckROIZoneCache controller=%s 缓存未就绪, 需要采集", controller)
        return self._need_cache(controller, "need_cache", cadence)

    @staticmethod
    def _need_cache(controller: str, status: str, cadence: str) -> CustomRecognition.AnalyzeResult:
        return CustomRecognition.AnalyzeResult(
            box=(0, 0, 0, 0),
            detail={"status": status, "controller": controller, "rescan": cadence},
        )
