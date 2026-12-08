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
MAA_Punish 选择角色
作者:overflow65537

attach / custom_action_param 可选 weight_mode：
- standard：滑动识别角色后按战力、属性、代数等计算权重并配队。
- exclusive（自行选择角色 / 排他）：跳过识别与权重，直接按 pick 名单查找并编入；不含试用角色。
  须在任务 JSON 的 attach 中显式设置，不会自动启用。
"""

import time
from maa.context import Context
from maa.custom_action import CustomAction
from maa.define import AndRecognitionResult, TemplateMatchResult, OCRResult, ColorMatchResult
import datetime
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
import numpy


from action.combat.capture import CombatCaptureError, capture_frame
from action.combat.config import ROLE_ACTIONS
from action.combat.core.role import format_color_label, resolve_cls_label
from action.combat.core.role_detect import attack_templates_for_cls
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_COLORS,
    TEAM_ROSTER_NODE,
    load_team_roster_from_context,
    publish_team_roster,
    role_display_name_to_cls,
    roster_from_role_selection,
)
from action.basics import role_cache_policy as cache_policy
from action.basics.roguelike3_recruitment import R03Recruitment
from logger_component import LoggerComponent


_SELECTION_MODE_TABLE: dict[str, dict] = {
    "standard": {
        "roguelike_equivalent": None,
        "scan_then_return": False,
        "default_max_try": 15,
    },
    "cache_refresh": {
        "roguelike_equivalent": None,
        "scan_then_return": True,
        "default_max_try": 15,
    },
    "roguelike_1": {
        "roguelike_equivalent": 1,
        "scan_then_return": False,
        "default_max_try": 1,
    },
    "roguelike_2": {
        "roguelike_equivalent": 2,
        "scan_then_return": False,
        "default_max_try": 1,
    },
    "roguelike_3": {
        "roguelike_equivalent": 3,
        "scan_then_return": False,
        "default_max_try": 5,
    },
    "roguelike_4": {
        "roguelike_equivalent": 4,
        "scan_then_return": False,
        "default_max_try": 1,
    },
}

# 肉鸽3 已适配矩阵头像的候选；是否可招募仍以当前页面为准。
_ROGUELIKE3_ROLE_NAMES = ["终焉", "超刻", "深痕", "深谣", "深红囚影", "启明", "誓焰"]


class RoleSelection(CustomAction):
    _CACHE_EXCLUDE_METADATA_KEYS = frozenset({"generation"})

    def __init__(self):
        super().__init__()
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger
        self._cache_prefix = ""
        self._refresh_hour = cache_policy.DEFAULT_REFRESH_HOUR
        # 角色耐力不足重选链的累计触发次数（单调递增）；
        # run() 进入时快照，发布名册时比较以判断首发认领是否已被重选链重开。
        self._cage_detour_count = 0

    def _cache_path(self) -> Path:
        return cache_policy.cache_path(self._cache_prefix)

    @classmethod
    def _cache_entry_from_metadata(cls, metadata: dict) -> dict:
        """扫描写入缓存：仅保留元素分等运行时字段，不含 generation。"""
        if not isinstance(metadata, dict):
            return {}
        return {
            k: v
            for k, v in metadata.items()
            if k not in cls._CACHE_EXCLUDE_METADATA_KEYS
        }

    @classmethod
    def _strip_generation_from_roles(cls, role: dict) -> dict:
        cleaned: dict = {}
        for name, info in role.items():
            if not isinstance(info, dict):
                cleaned[name] = info
                continue
            cleaned[name] = {
                k: v for k, v in info.items() if k not in cls._CACHE_EXCLUDE_METADATA_KEYS
            }
        return cleaned

    @staticmethod
    def _generation_from_config(role_name: str) -> int | float:
        base_name = role_name.replace("[试用]", "")
        metadata = ROLE_ACTIONS.get(base_name, {}).get("metadata", {})
        if isinstance(metadata, dict):
            return metadata.get("generation", 0)
        return 0

    @classmethod
    def _build_roguelike3_role_data(cls) -> dict:
        """肉鸽3：没有正式缓存时使用明确标记的试玩候选。"""
        role: dict = {}
        for short_name in _ROGUELIKE3_ROLE_NAMES:
            for full_name, action in ROLE_ACTIONS.items():
                if action.get("name") == short_name:
                    metadata = action.get("metadata", {})
                    if not isinstance(metadata, dict):
                        metadata = {}
                    role[full_name + "[试用]"] = {
                        **cls._cache_entry_from_metadata(metadata),
                        "power": 0,
                    }
                    break
        return role

    # 肉鸽3 当日扫描记忆（进程内，见 run() 中使用处）；键为游戏日（按刷新时刻对齐）。
    _R3_SCAN_MEMO: dict[str, dict[str, dict]] = {}

    @classmethod
    def _r3_memo_game_day(cls, refresh_hour: int) -> str:
        shifted = datetime.datetime.now() - datetime.timedelta(hours=max(0, refresh_hour))
        return shifted.date().isoformat()

    @classmethod
    def _r3_memo_today(cls, refresh_hour: int) -> dict[str, dict]:
        return cls._R3_SCAN_MEMO.get(cls._r3_memo_game_day(refresh_hour)) or {}

    @classmethod
    def _r3_memo_store(cls, scanned: dict, refresh_hour: int) -> None:
        cls._R3_SCAN_MEMO.clear()
        cls._R3_SCAN_MEMO[cls._r3_memo_game_day(refresh_hour)] = {
            name: dict(info) for name, info in scanned.items()
        }

    def _current_week(self) -> int:
        return datetime.date.today().isocalendar().week

    def _load_cache(self, update_frequency: str) -> dict | None:
        cache_path = self._cache_path()
        cache_data = cache_policy.read_cache_data(cache_path)
        freq = cache_policy.normalize_frequency(update_frequency)
        cache_prefix_source = cache_policy.resolve_cache_prefix_source(
            cache_data=cache_data
        )
        if not cache_policy.is_focus_usable(cache_data, freq):
            if cache_data is None:
                self.logger.info(
                    "角色缓存文件不存在或无法解析, cache_path=%s, cache_file=%s, "
                    "cache_prefix=%r, cache_prefix_source=%s, update_frequency=%s",
                    cache_path,
                    cache_path.name,
                    self._cache_prefix,
                    cache_prefix_source,
                    freq,
                )
            elif cache_policy.get_focus(cache_data) is None:
                self.logger.info(
                    "角色缓存 focus 缺失或为空, cache_path=%s, cache_file=%s, "
                    "cache_prefix=%r, cache_prefix_source=%s, update_frequency=%s",
                    cache_path,
                    cache_path.name,
                    self._cache_prefix,
                    cache_prefix_source,
                    freq,
                )
            else:
                self.logger.info(
                    f"角色缓存未在有效期内, update_frequency={freq!r}"
                )
            return None
        focus = cache_policy.get_focus(cache_data)
        if focus is None:
            return None
        return self._strip_generation_from_roles(focus)

    def _get_role_element_task(self, role_dict: dict, role_name: str) -> str | None:
        base_role_name = role_name.replace("[试用]", "")
        role_action = role_dict.get(base_role_name, {})
        metadata = role_action.get("metadata", {})
        if not isinstance(metadata, dict):
            return None

        element_task_map = {
            "physical": "打开物理属性",
            "fire": "打开火属性",
            "ice": "打开冰属性",
            "lightning": "打开雷属性",
            "dark": "打开暗属性",
            "nihil": "打开空属性",
        }

        matched_task = None
        matched_score = float("-inf")
        for element_key, task_name in element_task_map.items():
            score = metadata.get(element_key)
            if isinstance(score, (int, float)) and score > matched_score:
                matched_task = task_name
                matched_score = score

        return matched_task

    @staticmethod
    def _normalize_exclusive_name(name: str) -> str:
        """排他模式仅使用正式角色名，去掉可能误配的试用后缀。"""
        return name.replace("[试用]", "").strip()

    @staticmethod
    def _role_type_key(role_name: str) -> str:
        base_name = role_name.replace("[试用]", "").strip()
        role_type_value = ROLE_ACTIONS.get(base_name, {}).get("type", "")
        return str(role_type_value).lower()

    @staticmethod
    def _is_attacker_only_candidates(
        candidates: list[tuple[str, float, str, str, bool]],
    ) -> bool:
        return bool(candidates) and all(item[2] == "attacker" for item in candidates)

    def _single_attacker_team(
        self, candidates: list[tuple[str, float, str, str, bool]]
    ) -> dict:
        attackers = [c for c in candidates if c[2] == "attacker"]
        attackers.sort(key=lambda item: item[1], reverse=True)
        top = attackers[0]
        self.logger.info("角色库仅有进攻型，只编入一名角色: %s", top[0])
        return {
            "attacker": {"name": top[0], "weight": top[1]},
            "tank": {"name": None, "weight": 0},
            "support": {"name": None, "weight": 0},
        }

    def _finalize_team_selection(
        self,
        best: dict,
        candidates: list[tuple[str, float, str, str, bool]],
        *,
        need_multi: bool,
    ) -> dict:
        if need_multi and self._is_attacker_only_candidates(candidates):
            return self._single_attacker_team(candidates)
        if not need_multi:
            return {
                "attacker": best["attacker"],
                "tank": {"name": None, "weight": 0},
                "support": {"name": None, "weight": 0},
            }
        return best

    @staticmethod
    def _template_match_hits(result) -> list[TemplateMatchResult]:
        """保留通过框架筛选的同页匹配，不把低分原始候选当成角色。"""
        hits = [r for r in result.filtered_results if isinstance(r, TemplateMatchResult)]
        if hits:
            return hits
        if isinstance(result.best_result, TemplateMatchResult):
            return [result.best_result]
        return []

    def _team_from_exclusive_pick(
        self, pick: list, need_multi: bool
    ) -> dict[str, str | None]:
        names = [
            self._normalize_exclusive_name(p)
            for p in pick
            if isinstance(p, str) and p.strip()
        ]
        if not names:
            return {"attacker": None, "tank": None, "support": None}
        if not need_multi:
            return {"attacker": names[0], "tank": None, "support": None}

        if all(self._role_type_key(name) == "attacker" for name in names):
            self.logger.info("排他模式：角色库仅有进攻型，只编入一名角色: %s", names[0])
            return {"attacker": names[0], "tank": None, "support": None}

        team: dict[str, str | None] = {
            "attacker": None,
            "tank": None,
            "support": None,
        }
        for name in names:
            role_type = self._role_type_key(name)
            if role_type in team and team[role_type] is None:
                team[role_type] = name
        if team["attacker"] is None:
            team["attacker"] = names[0]
        return team

    def _publish_combat_team_roster(
        self,
        context: Context,
        attacker: str | None,
        tank: str | None,
        support: str | None,
        *,
        need_multi: bool,
        roguelike_equivalent: int | None,
        trust_attacker_claim: bool = True,
    ) -> None:
        """战前配队完成后写入战斗队伍色位，供 CombatTask 读取。

        只认领实际编入的色位，未编入的位置保留已发布值（避免幻影成员）。
        trust_attacker_claim=False 表示本 run 编入期间发生过角色耐力不足重选链：
        重选链会重开首发位并重新编入，本 run 的首发认领已失效，保留重选链
        （嵌套 run）发布的首发。
        """
        if not need_multi or roguelike_equivalent is not None:
            tank = None
            support = None
        roster = roster_from_role_selection(attacker, tank, support)
        if not trust_attacker_claim:
            roster["R"] = ""
        existing = load_team_roster_from_context(context) or {}
        merged = {
            color: roster[color] or existing.get(color, "") for color in TEAM_COLORS
        }
        publish_team_roster(context, merged)
        self.logger.info("%s attach: %s", TEAM_ROSTER_NODE, merged)

    def _consume_cage_for_role(
        self, role_name: str, update_frequency: str
    ) -> None:
        role = self._load_cache(update_frequency) or {}
        role_key = role_name if role_name in role else role_name.replace("[试用]", "")
        if role_key not in role:
            role[role_key] = {}
        role[role_key]["cage"] = 0
        self.logger.info(f"{role_key} 编入成功, 清除囚笼次数")
        self.save_cache(role, update_frequency, update_main_timestamp=False)

    def _task_node_names(self, context: Context, detail: object) -> set[str]:
        """读取子任务节点历史中的节点名，供结果判定。"""
        names: set[str] = set()
        for node_id in getattr(detail, "node_id_list", None) or []:
            node_detail = context.tasker.get_node_detail(node_id)
            if node_detail is not None:
                names.add(node_detail.name)
        return names

    def _field_role(
        self,
        context: Context,
        role_name: str,
        *,
        consume: bool,
        update_frequency: str,
    ) -> bool:
        """点击编入队伍并按子任务结果决定缓存与返回值。

        - 子任务正常完成：编入成功，按 consume 清除囚笼次数。
        - 命中“角色耐力不足”：未编入，但游戏已证实无囚笼次数——同样清除，
          避免流水线重选链再次选中同一角色形成循环。
        - 子任务未启动或未确认点击编入：结果未知，保留缓存。
        """
        detail = context.run_task("编入队伍")
        if detail is None:
            self.logger.warning(f"{role_name} 编入队伍子任务未启动, 保留囚笼次数缓存")
            return False
        node_names = self._task_node_names(context, detail)
        if "编入队伍" not in node_names:
            self.logger.warning(f"{role_name} 编入队伍未确认点击, 保留囚笼次数缓存")
            return False
        if "角色耐力不足" in node_names:
            self._cage_detour_count += 1
            self.logger.warning(
                f"{role_name} 触发角色耐力不足, 重选链已执行, 清除囚笼次数缓存"
            )
            if consume:
                self._consume_cage_for_role(role_name, update_frequency)
            return False
        if consume:
            self._consume_cage_for_role(role_name, update_frequency)
        return True

    def _open_cage_slot(self, context: Context, slot_node: str) -> bool:
        """打开黄/蓝位的选人页；未能确认进入选人界面时返回 False 由调用方跳过该位。"""
        detail = context.run_task(slot_node)
        if detail is None:
            self.logger.warning(f"{slot_node} 子任务未启动, 跳过该位")
            return False
        if "确认进入选人界面" not in self._task_node_names(context, detail):
            self.logger.warning(f"{slot_node} 未能确认进入选人界面, 跳过该位")
            return False
        return True

    def _abort_pick_not_found(
        self,
        context: Context,
        role_name: str | None,
        *,
        notified: bool = False,
    ) -> None:
        if context.tasker.stopping:
            self.logger.info("收到停止信号, 跳过未找到角色的 abort 流程")
            return
        time.sleep(0.5)
        if context.tasker.stopping:
            self.logger.info("收到停止信号, 跳过未找到角色的 abort 流程")
            return
        if not notified:
            msg = f"未找到{role_name}" if role_name else "未指定出战角色"
            self.send_msg(context, msg)
            if context.tasker.stopping:
                return
        context.run_task("返回主菜单")
        if context.tasker.stopping:
            return
        context.run_action("停止任务")

    def _run_exclusive_pick(
        self,
        context: Context,
        *,
        pick: list,
        need_multi: bool,
        cage: bool,
        roguelike_equivalent: int | None,
        update_frequency: str,
    ) -> CustomAction.RunResult:
        """排他模式：不扫描、不算权重，直接按 pick 查找角色。"""
        role_dict = ROLE_ACTIONS.copy()
        find_max_try = 16 if roguelike_equivalent is None else 5
        team = self._team_from_exclusive_pick(pick, need_multi)
        attacker_name = team["attacker"]
        tank_name = team["tank"]
        support_name = team["support"]

        display_tank = tank_name if need_multi and roguelike_equivalent is None else None
        display_support = (
            support_name if need_multi and roguelike_equivalent is None else None
        )
        self.logger.info(
            f"排他模式直接选人: pick={pick}, "
            f"队伍构成: {display_support or '无'} {attacker_name or '无'} {display_tank or '无'}"
        )
        self.send_msg(
            context,
            f"排他选人: {display_support or '无'} {attacker_name or '无'} {display_tank or '无'}",
        )

        if not attacker_name:
            self.logger.warning("排他模式 pick 为空或未解析出首发角色")
            self._abort_pick_not_found(context, None)
            return CustomAction.RunResult(success=True)

        if not self.find_role(
            context, role_dict, attacker_name, find_max_try, allow_trial=False
        ):
            self._abort_pick_not_found(context, attacker_name, notified=True)
            return CustomAction.RunResult(success=True)

        detour_base = self._cage_detour_count
        consume_cage = roguelike_equivalent is None and cage
        attacker_fielded = self._field_role(
            context,
            attacker_name,
            consume=consume_cage,
            update_frequency=update_frequency,
        )
        tank_fielded = False
        support_fielded = False

        if need_multi and roguelike_equivalent is None:
            if tank_name:
                if self._open_cage_slot(context, "打开黄色位置"):
                    if self.find_role(
                        context, role_dict, tank_name, allow_trial=False
                    ):
                        tank_fielded = self._field_role(
                            context,
                            tank_name,
                            consume=consume_cage,
                            update_frequency=update_frequency,
                        )
                    else:
                        time.sleep(0.5)
                        context.run_task("返回")

            if support_name:
                if self._open_cage_slot(context, "打开蓝色位置"):
                    if self.find_role(
                        context, role_dict, support_name, allow_trial=False
                    ):
                        support_fielded = self._field_role(
                            context,
                            support_name,
                            consume=consume_cage,
                            update_frequency=update_frequency,
                        )
                    else:
                        time.sleep(0.5)
                        context.run_task("返回")

        self._publish_combat_team_roster(
            context,
            attacker_name if attacker_fielded else None,
            tank_name if tank_fielded else None,
            support_name if support_fielded else None,
            need_multi=need_multi,
            roguelike_equivalent=roguelike_equivalent,
            trust_attacker_claim=self._cage_detour_count == detour_base,
        )
        return CustomAction.RunResult(success=True)

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        param = json.loads(argv.custom_action_param) if argv.custom_action_param else {}
        if param is None:
            param = {}

        node_data = context.get_node_data(argv.node_name) or {}
        attach: dict = node_data.get("attach", {}) or {}
        self._cache_prefix = cache_policy.resolve_cache_prefix(attach, param)
        if self._cache_prefix:
            self.logger.info(f"多账号缓存前缀: {self._cache_prefix!r}")

        selection_mode: str = (
            attach["selection_mode"]
            if "selection_mode" in attach
            else param.get("selection_mode", "standard")
        )
        need_multi: bool = (
            bool(attach["need_multi"])
            if "need_multi" in attach
            else bool(param.get("need_multi", False))
        )

        mode_cfg = _SELECTION_MODE_TABLE.get(selection_mode, _SELECTION_MODE_TABLE["standard"])
        roguelike_equivalent: int | None = mode_cfg["roguelike_equivalent"]
        scan_then_return: bool = mode_cfg["scan_then_return"]

        pick: list = attach.get("pick", []) or param.get("pick", []) or []
        cage: bool = bool(attach.get("cage", False))
        need_element: str = attach.get("need_element", "") or ""
        max_try: int = int(attach.get("max_try", mode_cfg["default_max_try"]))
        weight_mode: str = (
            attach["weight_mode"]
            if "weight_mode" in attach
            else param.get("weight_mode", "standard")
        )
        cache_data_for_freq = cache_policy.read_cache_data(self._cache_path())
        update_frequency = cache_policy.resolve_update_frequency(
            attach, param, cache_data_for_freq
        )
        # 本节点不参与刷新时刻判定，仅把当前生效值记录进缓存，
        # 供之后没有拿到该参数的运行（如 CacheRole）回退使用。
        self._refresh_hour = cache_policy.resolve_refresh_hour(
            attach, param, cache_data_for_freq
        )
        if not self._cache_prefix:
            self._cache_prefix = cache_policy.resolve_cache_prefix(
                cache_data=cache_data_for_freq
            )

        self.logger.info(
            f"开始执行配队: selection_mode={selection_mode}, roguelike_equivalent={roguelike_equivalent}, "
            f"scan_then_return={scan_then_return}, need_multi={need_multi}, "
            f"cage={cage}, need_element={need_element!r}, pick={pick}, weight_mode={weight_mode}, "
            f"max_try={max_try}, update_frequency={update_frequency}, "
            f"refresh_hour={self._refresh_hour}"
        )

        if weight_mode == "exclusive" and pick and not scan_then_return:
            self.logger.info("排他模式: 跳过角色扫描与权重计算")
            return self._run_exclusive_pick(
                context,
                pick=pick,
                need_multi=need_multi,
                cage=cage,
                roguelike_equivalent=roguelike_equivalent,
                update_frequency=update_frequency,
            )

        condition = {
            "roguelike_mode": roguelike_equivalent,
            "pick": pick,
            "cage": cage,
            "need_element": need_element,
        }
        role_dict = ROLE_ACTIONS.copy()

        role = None
        scanned_full: dict | None = None
        if roguelike_equivalent is None and not scan_then_return:
            role = self._load_cache(update_frequency)
            required_roles = 3 if need_multi else 1
            if (
                role and cage
                and sum(bool(info.get("cage", 0)) for info in role.values()) < required_roles
            ):
                self.logger.info("囚笼缓存候选不足, 从当前选人列表刷新耐力")
                role = None
            if role:
                self.logger.info(f"读取文件缓存成功 (update_frequency={update_frequency})")
        # 成员缓存只提供正式角色候选，实际版本和消耗仍在招募页核验。
        elif roguelike_equivalent == 3:
            cached_roles = self._load_cache(update_frequency) or {}
            role = {
                name: info for name, info in cached_roles.items()
                if ROLE_ACTIONS.get(name, {}).get("name") in _ROGUELIKE3_ROLE_NAMES
            }
            if role:
                self.logger.info(f"肉鸽3读取正式角色缓存, 共 {len(role)} 个")
            # 缓存为空（如 ISO 周翻转失效）时不预填试玩候选：
            # 落入下方识别扫描分支按当前招募页重建，试玩候选仅作扫描无适配候选时的末位兜底。

        if not role and roguelike_equivalent == 3:
            # 当日扫描记忆：招募页为类别筛选视图，扫描结果不落盘共享缓存
            # （会以部分表覆盖 CacheRole 全量缓存，劣化 standard/囚笼配池），
            # 仅在同进程同游戏日内复用，跨日/进程重启自然失效。
            memo = self._r3_memo_today(self._refresh_hour)
            if memo:
                scanned_full = {name: dict(info) for name, info in memo.items()}
                role = dict(scanned_full)
                self.logger.info(f"肉鸽3当日扫描记忆命中, 共 {len(role)} 个, 跳过整页重扫")

        if not role:
            self.logger.info("未读取到缓存, 开始识别")
            role = {}
            scan_count = max_try
            performed_slide_count = 0

            self.logger.info(
                f"角色识别计划滑动次数: scan_count={scan_count}, roguelike_equivalent={roguelike_equivalent}"
            )

            for _ in range(scan_count):
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=True)
                role.update(
                    self.recognize_role(
                        context,
                        role_dict,
                        cage,
                        roguelike_equivalent or 0,
                        scan_then_return,
                    )
                )
                # 停止可能发生在单页扫描中，不能把部分结果当成完整缓存。
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=True)
                image = context.tasker.controller.post_screencap().wait().get()
                check_role = context.run_recognition("检查到未解锁角色", image)
                if check_role is not None and check_role.hit:
                    self.logger.info("检测到未解锁角色, 可能已经滑到底了")
                    break
                context.run_action("滑动_选人")
                performed_slide_count += 1

            if context.tasker.stopping:
                return CustomAction.RunResult(success=True)

            if not role:
                message = "角色扫描未识别到任何角色，已保留原缓存，请检查角色列表画面及模板匹配"
                self.logger.error(message)
                self.send_msg(context, message)
                return CustomAction.RunResult(success=False)
            scanned_full = dict(role)
            if cage and not scan_then_return:
                # 只更新实际扫描到的耐力，不把选人页扫描记成成员页完整更新。
                cached = cache_policy.read_cache_data(self._cache_path())
                focus = cache_policy.get_focus(cached)
                if focus is not None:
                    for name, info in role.items():
                        focus.setdefault(name, dict(info))["cage"] = info["cage"]
                    cache_policy.write_cache_data(cached, self._cache_path())
            if roguelike_equivalent == 3:
                self._r3_memo_store(scanned_full, self._refresh_hour)

            if scan_then_return:
                for r in role.values():
                    r["cage"] = 3  # 强制设置为有次数
                self.save_cache(role, update_frequency)
                self.logger.info(f"识别完成并写入缓存, 共识别到角色数量: {len(role)}")
                return CustomAction.RunResult(success=True)

            reset_count = performed_slide_count + 1
            self.logger.info(
                f"角色识别实际滑动次数: performed_slide_count={performed_slide_count}, "
                f"reset_count={reset_count}"
            )
            for _ in range(reset_count):
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=True)
                context.run_action("反向滑动_选人")

        if roguelike_equivalent == 3:
            # 权重池必须收窄到矩阵适配候选：扫描/缓存可能含非适配角色，
            # 其模板在招募页不成立，选出即招募必然失败。
            r3_candidates = {
                name: info for name, info in role.items()
                if ROLE_ACTIONS.get(name.replace("[试用]", ""), {}).get("name")
                in _ROGUELIKE3_ROLE_NAMES
            }
            if r3_candidates:
                role = r3_candidates
                if scanned_full is not None:
                    self.logger.info(f"肉鸽3按扫描结果收窄适配候选, 共 {len(role)} 个")
            else:
                role = self._build_roguelike3_role_data()
                self.logger.info(f"肉鸽3扫描无适配候选, 降级试玩候选, 共 {len(role)} 个")

        role_weight = self.calculate_weight(role, condition)
        self.logger.info(f"根据识别结果计算权重完成, 共 {len(role_weight)} 个角色")
        effective_need_multi = need_multi and roguelike_equivalent is None
        try:
            best_team = self.select_best_team(
                role_weight, need_multi=effective_need_multi, cage=condition["cage"]
            )
        except ValueError as exc:
            message = f"{exc}; 已保留角色缓存, 本任务按失败结束"
            self.logger.error(message)
            self.send_msg(context, message)
            return CustomAction.RunResult(success=False)
        self.logger.info(f"条件: {condition}")
        self.logger.info(f"角色权重: {role_weight}")
        attacker_name = best_team.get("attacker", {}).get("name")
        tank_name = best_team.get("tank", {}).get("name")
        support_name = best_team.get("support", {}).get("name")

        # 仅在 need_multi 为 True 且 roguelike_mode 为空(None) 时显示名称，否则显示“无”
        display_tank_name = tank_name if need_multi and roguelike_equivalent is None else None
        display_support_name = support_name if need_multi and roguelike_equivalent is None else None

        self.logger.info(
            f"队伍构成: {display_support_name or '无'} {attacker_name or '无'} {display_tank_name or '无'}"
        )
        self.send_msg(
            context,
            f"队伍构成: {display_support_name or '无'} {attacker_name or '无'} {display_tank_name or '无'}",
        )
        consume_cage = roguelike_equivalent is None and cage
        detour_base = self._cage_detour_count
        attacker_fielded = False
        if roguelike_equivalent == 3:
            if need_multi:
                # R03 色位与预算独立于普通囚笼配队，不借用其空槽或名单合并。
                # 缓存只排列辅助角色，正式/试玩版本由当前招募页的战力决定。
                cached_roles = cached_roles or scanned_full or {}
                supports = ["丽芙·流光", "薇拉·瑰丽"]
                supports.sort(key=lambda name: cached_roles.get(name, {}).get("power", 0), reverse=True)
                team = R03Recruitment(self).recruit_team(
                    context, role_dict, attacker_name, supports, max_try
                ) if attacker_name else None
                if team is None or context.tasker.stopping:
                    self.logger.warning("肉鸽3色位编队未确认，不发布战斗名单")
                    return CustomAction.RunResult(success=False)
                # Equipment belongs to a color slot, not the replaced member.
                # Only this confirmed recruitment establishes the red attacker.
                if (
                    context.override_pipeline(R03Recruitment.red_equipment_patch()) is False
                    or context.tasker.stopping
                ):
                    self.logger.warning("肉鸽3装备穿戴位流程未应用，不发布战斗名单")
                    return CustomAction.RunResult(success=False)
                roster = {color: role_display_name_to_cls(name) for color, name in team.items()}
                publish_team_roster(context, roster, role_names=team)
                self.logger.info("肉鸽3实际编队 %s，%s attach: %s", team, TEAM_ROSTER_NODE, roster)
                return CustomAction.RunResult(success=True)
            attacker_fielded = bool(attacker_name) and R03Recruitment(self).recruit(
                context, role_dict, attacker_name, max_try
            )
            if not attacker_fielded:
                self.logger.warning("肉鸽3角色编入未确认，不发布战斗名单")
                return CustomAction.RunResult(success=False)
        elif attacker_name and self.find_role(
            context, role_dict, attacker_name, 16 if roguelike_equivalent is None else 5
        ):
            attacker_fielded = self._field_role(
                context,
                attacker_name,
                consume=consume_cage,
                update_frequency=update_frequency,
            )
        else:
            self._abort_pick_not_found(context, attacker_name, notified=True)
            return CustomAction.RunResult(success=True)

        tank_fielded = False
        support_fielded = False
        if need_multi and roguelike_equivalent is None:
            if tank_name:
                if self._open_cage_slot(context, "打开黄色位置"):
                    if self.find_role(context, role_dict, tank_name):
                        tank_fielded = self._field_role(
                            context,
                            tank_name,
                            consume=consume_cage,
                            update_frequency=update_frequency,
                        )
                    else:
                        time.sleep(0.5)
                        context.run_task("返回")

            if support_name:
                if self._open_cage_slot(context, "打开蓝色位置"):
                    if self.find_role(context, role_dict, support_name):
                        support_fielded = self._field_role(
                            context,
                            support_name,
                            consume=consume_cage,
                            update_frequency=update_frequency,
                        )
                    else:
                        time.sleep(0.5)
                        context.run_task("返回")

        self._publish_combat_team_roster(
            context,
            attacker_name if attacker_fielded else None,
            tank_name if tank_fielded else None,
            support_name if support_fielded else None,
            need_multi=need_multi,
            roguelike_equivalent=roguelike_equivalent,
            trust_attacker_claim=self._cage_detour_count == detour_base,
        )
        return CustomAction.RunResult(success=True)

    def find_role(
        self,
        context: Context,
        role_dict: dict,
        role_name: str,
        max_try: int = 16,
        role_element: str | None = None,
        *,
        allow_trial: bool = True,
    ) -> bool:
        _image_cache = []
        if not allow_trial:
            role_name = role_name.replace("[试用]", "")
            trial = False
        elif "[试用]" in role_name:
            role_name = role_name.replace("[试用]", "")
            trial = True
        else:
            trial = False
        if role_element is None:
            role_element = self._get_role_element_task(role_dict, role_name)
        self.logger.info(
            f"开始查找角色: {role_name}, max_try={max_try}, trial角色={trial}"
        )
        if role_element:
            self.logger.info(f"角色元素要求: {role_element}")
            context.run_task(role_element)

        for _ in range(max_try):
            image = context.tasker.controller.post_screencap().wait().get()
            _image_cache.append(image)
            pipeline_override = {
                "识别角色": {
                    "recognition": {
                        "param": {"template": role_dict[role_name]["template"]},
                    },
                }
            }
            if not trial:  # 非试用角色不识别试用标识
                pipeline_override["识别试用角色"] = {
                    "recognition": {
                        "param": {
                            "lower": [0, 0, 0],
                            "upper": [255, 255, 255],
                        },
                    }
                }
            role_reco = context.run_recognition(
                entry="找到角色",
                image=image,
                pipeline_override=pipeline_override,
            )
            if role_reco and role_reco.hit:
                self.logger.info(f"找到角色 {role_name}, 开始尝试编入队伍")
                box = role_reco.box  # type: ignore[attr-defined]
                if box is None:
                    self.logger.warning("角色 %s 识别命中但 box 为空, 继续滑动", role_name)
                    context.run_action("滑动_选人")
                    continue
                click_x = box[0] + 34
                click_y = box[1] + 40
                for _ in range(4):
                    context.tasker.controller.post_click(click_x, click_y).wait()
                    image = context.tasker.controller.post_screencap().wait().get()
                    reco = context.run_recognition("编入队伍", image)
                    time.sleep(0.2)
                    if reco and reco.hit:
                        self.logger.info(f"角色 {role_name} 编入队伍识别成功")
                        break
                return True
            context.run_action("滑动_选人")
        self.logger.info(f"未找到{role_name}")
        self.send_msg(context, f"未找到{role_name}")
        for idx, error_image in enumerate(_image_cache):
            self.save_screenshot(error_image, f"{role_name}_{idx+1}")
        return False

    def _read_member_power(
        self, context: Context, role_name: str, role_action: dict, box,
    ) -> int:
        """成员页只展示当前选中者战力，先点选并核同帧型号再取值。"""
        if context.tasker.stopping:
            return 0
        model_name = role_action.get("name")
        if not isinstance(model_name, str) or not model_name.strip() or box is None:
            return 0
        detail = context.run_task("读取成员战力", {
            "读取成员战力": {"action": {"param": {
                "target": [int(box[0] + box[2] // 2), int(box[1] + box[3] // 2)],
            }}},
            "读取成员战力_型号": {"recognition": {"param": {
                "expected": re.escape(model_name.strip()),
            }}},
        })
        if context.tasker.stopping:
            return 0
        for node_id in getattr(detail, "node_id_list", None) or []:
            node = context.tasker.get_node_detail(node_id)
            if node is None or node.name != "读取成员战力_确认" or not node.completed:
                continue
            recognition = node.recognition
            best = recognition.best_result if recognition and recognition.hit else None
            if not isinstance(best, AndRecognitionResult):
                continue
            for part in best.sub_results:
                value = part.best_result
                if (part.name == "读取成员战力_数值" and part.hit
                        and isinstance(value, OCRResult)
                        and re.fullmatch(r"[1-9]\d{0,5}", value.text)):
                    power = int(value.text)
                    self.logger.info("成员详情战力确认: %s, power=%s", role_name, power)
                    return power
        self.logger.warning("成员详情未确认型号或战力: %s，战力保留为未知", role_name)
        return 0

    def _read_cage_count(self, context: Context, image, box) -> int:
        x, y, _width, height = box
        bar_result = context.run_recognition(
            "识别囚笼耐力条",
            image,
            {"识别囚笼耐力条": {"recognition": {"param": {
                "roi": [int(x - 4), int(y + height - 4), 250, 18],
            }}}},
        )
        if bar_result and bar_result.hit and isinstance(
            bar_result.best_result, ColorMatchResult
        ):
            bar_x, _bar_y, bar_width, bar_height = bar_result.best_result.box
            count = round(bar_width / (244 / 3))
            if (
                1 <= count <= 3
                and abs(bar_width - count * 244 / 3) <= 8
                and abs(bar_x - x) <= 8
                and 3 <= bar_height <= 8
            ):
                return count

        for count in (3, 2, 1):
            node = f"识别囚笼次数{count}"
            result = context.run_recognition(
                node, image,
                {node: {"recognition": {"param": {"roi": box}}}},
            )
            if result and result.hit:
                return count
        return 0

    def recognize_role(
        self,
        context: Context,
        role_actions: dict,
        cage: bool = False,
        roguelike_mode: int = 0,
        member_details: bool = False,
    ) -> dict:

        # 对每个角色进行识别
        total_roles = len(role_actions)
        self.logger.info(
            f"开始整页角色识别, 待匹配模板数={total_roles}, "
            f"cage={cage}, roguelike_mode={roguelike_mode}"
        )
        role = {}
        image = context.tasker.controller.post_screencap().wait().get()
        #checked_count = 0
        for role_name, role_action in role_actions.items():
            """checked_count += 1
            if checked_count % 10 == 0:
                self.logger.info(
                    f"角色识别进度: {checked_count}/{total_roles}, "
                    f"当前={role_name}, 本页已识别={len(role)}"
                )"""
            if context.tasker.stopping:
                self.logger.info(
                    f"收到停止信号, 中断整页识别 "
                    #f"(进度 {checked_count}/{total_roles}, 本页已识别={len(role)})"
                )
                return role

            pipeline_override = {
                "识别角色": {
                    "recognition": {
                        "param": {"template": role_action["template"]},
                    },
                }
            }

            result = context.run_recognition(
                entry="识别角色",
                image=image,
                pipeline_override=pipeline_override,
            )

            if not (result and result.hit):
                #self.logger.debug(f"模板未命中: {role_name}")
                continue

            match_hits = self._template_match_hits(result)
            if not match_hits:
                self.logger.warning(
                    f"角色 {role_name} 识别命中但无有效模板匹配结果: "
                    f"best={type(result.best_result).__name__}"
                )
                continue

            match_count = len(match_hits)
            if match_count > 1:
                self.logger.info(
                    f"角色 {role_name} 在本页匹配到 {match_count} 个位置"
                )

            for role_reco in match_hits:
                #self.logger.debug(f"角色 {role_name} box={role_reco.box}")

                is_have_role = context.run_recognition(
                    entry="检查人物是否拥有",
                    image=image,
                    pipeline_override={
                        "检查人物是否拥有": {
                            "recognition": {"param": {"roi": role_reco.box}}
                        }
                    },
                )
                if is_have_role and is_have_role.hit:
                    self.logger.info(f"检测到未拥有角色 {role_name}, 跳过当前匹配")
                    continue

                trial_reco = context.run_recognition(
                    entry="识别试用角色",
                    image=image,
                    pipeline_override={
                        "识别试用角色": {
                            "recognition": {
                                "param": {"roi": role_reco.box},
                            },
                        }
                    },
                )
                trial = bool(trial_reco and trial_reco.hit)

                display_name = (
                    role_name + "[试用]"
                    if trial and "[试用]" not in role_name
                    else role_name
                )
                metadata = role_action.get("metadata", {})
                role[display_name] = self._cache_entry_from_metadata(metadata)

                if member_details:
                    role[display_name]["power"] = self._read_member_power(
                        context, role_name, role_action, role_reco.box,
                    )
                    if context.tasker.stopping:
                        return role
                else:
                    power_reco = context.run_recognition(
                        entry="识别战斗参数",
                        image=image,
                        pipeline_override={
                            "识别战斗参数": {
                                "recognition": {
                                    "param": {"roi": role_reco.box},
                                },
                            }
                        },
                    )

                    power_text = None
                    if (
                        power_reco
                        and power_reco.hit
                        and isinstance(power_reco.best_result, OCRResult)
                    ):
                        power_text = "".join(
                            c for c in power_reco.best_result.text if c.isdigit()
                        )
                        if power_text:
                            role[display_name]["power"] = int(power_text)
                        else:
                            power_reco_2 = context.run_recognition(
                                entry="识别战力",
                                image=image,
                            )
                            if power_reco_2 and power_reco_2.hit and isinstance(
                                power_reco_2.best_result, OCRResult
                            ):
                                power_text = "".join(
                                    c for c in power_reco_2.best_result.text if c.isdigit()
                                )
                                if power_text:
                                    role[display_name]["power"] = int(power_text)
                                else:
                                    role[display_name]["power"] = 0
                            else:
                                self.logger.warning(
                                    f"角色 {display_name} 战力识别失败 "
                                    f"(hit={power_reco_2.hit if power_reco_2 else None})"
                                )
                                role[display_name]["power"] = 0
                    else:
                        self.logger.warning(
                            f"角色 {display_name} 战力识别失败 "
                            f"(hit={power_reco.hit if power_reco else None})"
                        )

                if cage:
                    role[display_name]["cage"] = self._read_cage_count(
                        context, image, role_reco.box,
                    )

                if roguelike_mode == 1:
                    mastery_result = context.run_recognition(
                        entry="识别精通等级",
                        image=image,
                        pipeline_override={
                            "识别精通等级": {
                                "recognition": {
                                    "param": {"roi": role_reco.box},
                                }
                            }
                        },
                    )
                    role[display_name]["master_level"] = bool(
                        mastery_result and mastery_result.hit
                    )

                detail_parts = [
                    f"box={role_reco.box}",
                    f"trial={trial}",
                    f"power={role[display_name].get('power', 'N/A')}",
                    #f"战斗参数OCR={power_text if power_text is not None else 'None'}",
                ]
                if cage:
                    detail_parts.append(
                        f"cage={role[display_name].get('cage', 'N/A')}"
                    )
                if roguelike_mode == 1:
                    detail_parts.append(
                        f"master_level={role[display_name].get('master_level', 'N/A')}"
                    )
                self.logger.info(
                    f"识别到角色: {display_name}, {', '.join(detail_parts)}"
                )

        if role:
            summary = ", ".join(
                f"{name}(power={info.get('power', '?')}"
                + (f", cage={info.get('cage', '?')}" if cage else "")
                + (
                    f", master={info.get('master_level', '?')}"
                    if roguelike_mode == 1
                    else ""
                )
                + ")"
                for name, info in role.items()
            )
            self.logger.info(
                f"整页角色识别结束, 共 {len(role)} 个: {summary}"
            )
        else:
            self.logger.info(
                f"整页角色识别结束, 本页未识别到任何角色 "
                #f"(已遍历 {checked_count}/{total_roles} 个模板)"
            )
        return role

    # 计算权重
    def calculate_weight(self, role_info: dict, condition: dict) -> dict:
        """standard 模式：按战力、属性、代数、pick 加成与囚笼次数计算权重。"""
        weight = {}

        for role_name, info in role_info.items():
            # 战力
            power = info.get("power", 0)
            # 属性分数（按当前关卡 need_element）
            attribute_score = info.get(condition.get("need_element", ""), 0)
            # 代数分数：始终从 LoadSetting 读取，不依赖 role_cache
            element_score = self._generation_from_config(role_name)
            # 是否有次数
            has_count = info.get("cage", 0)
            # 肉鸽模式 0代表初始招募能量4，只需要提取是否被肉鸽选中。1代表初始招募能量3，只提取精通等级
            # 是否被选中
            if condition.get("roguelike_mode", 0) == 1:
                is_pick = role_name.replace("[试用]", "") in condition.get("pick", [])
                is_master_level_not_full = info.get("master_level", False)
            else:
                is_pick = role_name.replace("[试用]", "") in condition.get("pick", [])
                is_master_level_not_full = False

            # 精通等级是否未满

            # 权重计算
            # 1. 战力
            power_weight = power * 0.3

            # 1. 属性分数
            attribute_weight = attribute_score * 60

            # 2. 代数分数
            generation_weight = element_score * 2300

            # 3. 精通等级分数
            master_level_weight = 10000 if is_master_level_not_full else 0

            # 4. 被选中加成
            pick_bonus = 20000 if is_pick else 0

            # 5. 基础权重 = ( 属性 + 代数 + 精通) * 是否有次数
            base_weight = (
                power_weight
                + attribute_weight
                + generation_weight
                + master_level_weight
                + pick_bonus
            ) * (1 if (not condition.get("cage", False)) or has_count else 0)

            # 6. 最终权重 = 基础权重 + 选中加成
            w = base_weight

            self.logger.debug(
                f"{role_name}: 战力={power_weight}, 属性分={attribute_weight}, 代数分={generation_weight}, "
                f"精通分={master_level_weight}, 选中加成={pick_bonus}, 基础权重={base_weight}, "
                f"是否有次数={bool(1 if (not condition.get('cage', False)) or has_count else 0)}, 最终权重={w}"
            )
            weight[role_name] = w

        return weight

    def select_best_team(
        self, role_weight: dict, *, need_multi: bool = True, cage: bool = False
    ) -> dict:
        self.logger.info(
            f"开始从 {len(role_weight)} 个角色中筛选最佳队伍 (need_multi={need_multi})"
        )

        best = {
            "attacker": {"name": None, "weight": 0},
            "tank": {"name": None, "weight": 0},
            "support": {"name": None, "weight": 0},
        }
        candidates = []
        for role_name, w in role_weight.items():
            if w <= 0:
                continue
            is_trial = "[试用]" in role_name
            base_name = role_name.replace("[试用]", "")
            role_type_value = ROLE_ACTIONS.get(base_name, {}).get("type", "")
            role_type_key = str(role_type_value).lower()
            if role_type_key not in best:
                continue
            candidates.append((role_name, w, role_type_key, base_name, is_trial))

        unique_candidates = {}
        for role_name, w, role_type_key, base_name, is_trial in candidates:
            if base_name not in unique_candidates:
                unique_candidates[base_name] = (
                    role_name,
                    w,
                    role_type_key,
                    base_name,
                    is_trial,
                )
                continue
            existing = unique_candidates[base_name]
            if w > existing[1] or (w == existing[1] and is_trial and not existing[4]):
                unique_candidates[base_name] = (
                    role_name,
                    w,
                    role_type_key,
                    base_name,
                    is_trial,
                )
        candidates = list(unique_candidates.values())

        if len(candidates) < 3:
            # 段15 真机教训：cage 门控模式下候选不足 3 人意味着囚笼次数缓存已耗尽，
            # 降级残队进场必然团灭并触发 35 分钟重试循环；此时显式放弃本任务。
            if cage and need_multi:
                raise ValueError(
                    "囚笼次数门控下可用角色不足三人, 放弃本次配队: "
                    f"候选={[name for name, _w, _t, _b, _trial in candidates]}"
                )
            candidates.sort(key=lambda item: item[1], reverse=True)
            if candidates:
                best["attacker"] = {
                    "name": candidates[0][0],
                    "weight": candidates[0][1],
                }
                remaining = candidates[1:]
            else:
                remaining = []
            for role_name, w, role_type_key, _base_name, _is_trial in remaining:
                if w > best[role_type_key]["weight"]:
                    best[role_type_key] = {"name": role_name, "weight": w}

            self.logger.info(f"候选人不足三人, 使用降级策略得到队伍: {best}")
            return self._finalize_team_selection(
                best, candidates, need_multi=need_multi
            )

        support_candidates = []
        tank_candidates = []
        for role_name, w, role_type_key, _base_name, _is_trial in candidates:
            if role_type_key == "support":
                support_candidates.append((role_name, w))
            if role_type_key == "tank":
                tank_candidates.append((role_name, w))
            if w > best[role_type_key]["weight"]:
                best[role_type_key] = {"name": role_name, "weight": w}

        if not best["tank"]["name"] and len(support_candidates) >= 2:
            support_candidates.sort(key=lambda item: item[1], reverse=True)
            second_support = support_candidates[1]
            best["tank"] = {"name": second_support[0], "weight": second_support[1]}

        if not best["attacker"]["name"]:
            combined_candidates = tank_candidates + support_candidates
            exclude_names = {
                name for name in (best["tank"]["name"], best["support"]["name"]) if name
            }
            combined_candidates = [
                item for item in combined_candidates if item[0] not in exclude_names
            ]
            if combined_candidates:
                combined_candidates.sort(key=lambda item: item[1], reverse=True)
                best["attacker"] = {
                    "name": combined_candidates[0][0],
                    "weight": combined_candidates[0][1],
                }

        self.logger.info(f"筛选完成, 最终队伍: {best}")
        return self._finalize_team_selection(
            best, candidates, need_multi=need_multi
        )

    def save_screenshot(self, image: numpy.ndarray, img_type: str) -> bool:

        import struct
        import zlib
        import time

        height, width, _ = image.shape
        current_time = img_type + "_" + time.strftime("%Y-%m-%d_%H-%M-%S") + ".png"
        debug_path = os.path.join("debug", current_time)
        if not os.path.exists("debug"):
            os.makedirs("debug")

        def png_chunk(chunk_type, data):
            chunk = chunk_type + data
            return (
                struct.pack("!I", len(data))
                + chunk
                + struct.pack("!I", zlib.crc32(chunk))
            )

        # Convert BGR to RGB
        image = image[:, :, [2, 1, 0]]

        raw_data = b"".join(b"\x00" + image[i, :, :].tobytes() for i in range(height))
        ihdr = struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0)
        idat = zlib.compress(raw_data, level=9)

        with open(debug_path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            f.write(png_chunk(b"IHDR", ihdr))
            f.write(png_chunk(b"IDAT", idat))
            f.write(png_chunk(b"IEND", b""))
        return True

    def send_msg(self, context: Context, msg: str):
        msg_node = {
            "发送消息_这是程序自动生成的node所以故意写的很长来防止某一天想不开用了这个名字导致报错": {
                "focus": {"Node.Recognition.Succeeded": msg}
            }
        }
        context.run_task(
            "发送消息_这是程序自动生成的node所以故意写的很长来防止某一天想不开用了这个名字导致报错",
            pipeline_override=msg_node,
        )

    def save_cache(
        self, role: dict, update_frequency: str = "weekly", *, update_main_timestamp: bool = True
    ):
        if not role:
            self.logger.warning("角色列表为空，跳过缓存写入并保留原刷新时间")
            return
        cache_path = self._cache_path()
        role = self._strip_generation_from_roles(role)
        self.logger.info(f"正在保存缓存到 {cache_path}, 数据: {role}")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        # 保留 CacheRole 使用的字段（main_update_at / cage_update_week 等），避免被覆盖丢失。
        existing: dict = cache_policy.read_cache_data(cache_path) or {}

        now = datetime.datetime.now()
        cache_data = dict(existing)
        cache_data["last_time"] = self._current_week()
        cache_data["focus"] = role
        if update_main_timestamp:
            cache_data["main_update_at"] = now.timestamp()
        cache_data["update_frequency"] = cache_policy.normalize_frequency(
            update_frequency
        )
        cache_data["refresh_hour"] = self._refresh_hour
        cache_policy.write_cache_data(cache_data, cache_path)
        self.logger.info("缓存保存成功")


# ---------------------------------------------------------------------------
# 队伍预设页的成员读取：与选人程序并列的另一种配队方式，发布的是同一份战斗名单。
#
# 选完预设、还没点「使用」时，右侧三张成员卡按 蓝｜红｜黄 排列：小字是姓，大字是名，
# 卡底按钮是「首发」或「设为首发」。读成实名名单后，专属脚本从进战起就按色位绑定，
# 不再等场上识别。
#
# - 空卡（没有成员）的色位留空，按实际人数组队；卡上有成员但认不出名字的色位保持通用占位，
#   进战后仍由 attack_template 纠正。三张都是空卡（或根本不在预设页）时整队占位。
# - 不声明首发，与选人程序一样按红位进战。红位是空卡，或首发在蓝／黄位且开场认不出
#   （没有 attack_template）时整队退回占位：那时实名名单要么组不成队，要么会把红位成员的
#   脚本套在别人身上。
# - 名字按简体中文查 ROLE_ACTIONS；其他语言的界面认不出成员，各色位退回占位。
#
# 放在本文件而不是单开模块：调试机上只能就地覆盖 PI 里已有的文件。
# ---------------------------------------------------------------------------

# 成员卡在页面上的顺序：蓝、红、黄。
PRESET_CARD_ORDER = ("B", "R", "Y")
PRESET_NAME_NODES = {"B": "预设成员_蓝位", "R": "预设成员_红位", "Y": "预设成员_黄位"}
PRESET_STARTER_NODES = {
    "B": "预设成员_蓝位首发",
    "R": "预设成员_红位首发",
    "Y": "预设成员_黄位首发",
}

# 成员名是大号黑字，空卡这块是白底：12-07／12-08 的 15 张预设页真帧里，
# 有成员的卡暗像素 ≥ 227，空卡为 0。
PRESET_DARK_LEVEL = 80
PRESET_MEMBER_DARK_PIXELS = 60

# 点完预设行右侧成员卡要刷新：连续两次读数一致才采用，避免读到上一个预设的成员。
PRESET_MAX_READS = 4
PRESET_READ_GAP_SECONDS = 0.3
_preset_sleep = time.sleep


@dataclass
class PresetCards:
    """一次读数：认出的成员、有成员的色位、卡底读作首发的色位。"""

    names: dict[str, str | None]
    occupied: set[str]
    starters: set[str]


def resolve_preset_member(texts) -> str | None:
    """把一张成员卡的 OCR 片段认成 ROLE_ACTIONS 的键；认不出返回 None。"""
    cleaned = [text.strip() for text in texts if isinstance(text, str) and text.strip()]
    for text in cleaned:
        if text in ROLE_ACTIONS:
            return text
    for text in cleaned:
        matches = [key for key, info in ROLE_ACTIONS.items() if info.get("name") == text]
        if len(matches) == 1:
            return matches[0]
    return None


def is_preset_starter_button(texts) -> bool:
    """卡底按钮读作「首发」即该位首发；「设为首发」不算。"""
    joined = "".join(text for text in texts if isinstance(text, str))
    return "首发" in joined and "设为首发" not in joined


def preset_team_roster(cards: PresetCards) -> tuple[dict[str, str], dict[str, str]]:
    """成员卡读数 → (色位 cls, 实名)；不该按实名进战的情况整队退回通用占位。"""
    placeholder = (
        {color: GENERIC_CLS_NAME for color in TEAM_COLORS},
        {color: "" for color in TEAM_COLORS},
    )
    if "R" not in cards.occupied:
        return placeholder
    off_red = [color for color in TEAM_COLORS if color != "R" and color in cards.starters]
    if any(
        not attack_templates_for_cls(role_display_name_to_cls(cards.names.get(color)))
        for color in off_red
    ):
        return placeholder
    roster = {}
    for color in TEAM_COLORS:
        if color not in cards.occupied:
            roster[color] = ""
        elif cards.names.get(color):
            roster[color] = role_display_name_to_cls(cards.names[color])
        else:
            roster[color] = GENERIC_CLS_NAME
    return roster, {color: cards.names.get(color) or "" for color in TEAM_COLORS}


def preset_name_roi(context: Context, node: str) -> tuple[int, int, int, int] | None:
    """成员名 OCR 节点的 roi；节点上读不到时返回 None。"""
    node_data = context.get_node_data(node)
    param = ((node_data or {}).get("recognition") or {}).get("param") or {}
    roi = param.get("roi")
    if isinstance(roi, (list, tuple)) and len(roi) == 4 and all(type(value) is int for value in roi):
        return (roi[0], roi[1], roi[2], roi[3])
    return None


def preset_card_has_member(image, roi: tuple[int, int, int, int]) -> bool:
    """成员名区域里暗像素够多，说明这张卡上有成员。"""
    x, y, w, h = roi
    region = image[y:y + h, x:x + w]
    return int((region.max(axis=2) < PRESET_DARK_LEVEL).sum()) >= PRESET_MEMBER_DARK_PIXELS


def _preset_ocr_texts(context, image, node: str) -> list[str]:
    result = context.run_recognition(node, image)
    if not result or not result.hit:
        return []
    boxes = list(getattr(result, "all_results", None) or [])
    if not boxes:
        boxes = list(getattr(result, "filtered_results", None) or [])
        best = getattr(result, "best_result", None)
        if best is not None:
            boxes.append(best)
    return [box.text for box in boxes if isinstance(getattr(box, "text", None), str)]


def read_preset_cards(context: Context) -> PresetCards:
    """截一帧读三张成员卡的成员与首发；截图无效时抛 CombatCaptureError。"""
    image = capture_frame(context)
    names: dict[str, str | None] = {}
    occupied: set[str] = set()
    for color, node in PRESET_NAME_NODES.items():
        texts = _preset_ocr_texts(context, image, node)
        roi = preset_name_roi(context, node)
        # 节点上读不到 roi 时退回按有没有文字判断。
        has_member = preset_card_has_member(image, roi) if roi is not None else bool(texts)
        names[color] = resolve_preset_member(texts) if has_member else None
        if has_member:
            occupied.add(color)
    starters = {
        color for color, node in PRESET_STARTER_NODES.items()
        if color in occupied and is_preset_starter_button(_preset_ocr_texts(context, image, node))
    }
    return PresetCards(names, occupied, starters)


def read_stable_preset_cards(context: Context) -> PresetCards | None:
    """连续两次读数一致才采用；读到上限仍不一致或中途收到停止信号时返回 None。"""
    previous = None
    for _ in range(PRESET_MAX_READS):
        if context.tasker.stopping:
            return None
        current = read_preset_cards(context)
        if current == previous:
            return current
        previous = current
        _preset_sleep(PRESET_READ_GAP_SECONDS)
    return None


def describe_preset_team_roster(
    roster: dict[str, str], role_names: dict[str, str], starters: set[str], note: str = "",
) -> str:
    members = " ".join(
        f"{format_color_label(color)}={role_names.get(color) or resolve_cls_label(roster[color])}"
        for color in PRESET_CARD_ORDER
    )
    first = "、".join(format_color_label(color) for color in PRESET_CARD_ORDER if color in starters)
    text = f"预设队伍: {members} 首发={first or '未读到'}位"
    return f"{text}（{note}）" if note else text


class PresetTeamRoster(CustomAction):
    """「写入预设队伍色位」节点：读预设页三张成员卡，发布战斗名单。"""

    def __init__(self):
        super().__init__()
        # 单独的 logger 名，不和 RoleSelection 实例抢同一组 handler。
        self._logger_component = LoggerComponent(f"{__name__}.PresetTeamRoster")
        self.logger = self._logger_component.logger

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        cards = PresetCards({}, set(), set())
        note = ""
        try:
            read = read_stable_preset_cards(context)
        except CombatCaptureError as error:
            note = f"截图无效（{type(error).__name__}），保持通用占位"
        except Exception as error:
            # 回调里抛出的异常不会变成原生动作失败，会把原生 job 挂在非终态。
            note = f"读取失败（{type(error).__name__}），保持通用占位"
        else:
            if read is None:
                note = "成员卡读数不稳定或收到停止信号，保持通用占位"
            else:
                cards = read
        roster, role_names = preset_team_roster(cards)
        publish_team_roster(context, roster, role_names=role_names)
        self.logger.info("%s", describe_preset_team_roster(roster, role_names, cards.starters, note))
        self.logger.info("%s attach: %s", TEAM_ROSTER_NODE, roster)
        return CustomAction.RunResult(success=True)
