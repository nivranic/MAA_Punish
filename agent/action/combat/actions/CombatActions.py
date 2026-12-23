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
MAA_Punish 通用战斗对象
作者:HCX0426,overflow
"""

from maa.context import Context
from maa.define import (
    AndRecognitionResult,
    ColorMatchResult,
    OCRResult,
    TemplateMatchResult,
)
import time
import re
from typing import Any, Iterable

from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.capture import capture_frame
from action.combat.input_control import CombatHoldYielded, CombatInputError
from action.combat.reactive_dodge import auto_dodge
from action.combat.qte_release import click_any_release_qte
from action.combat.actions.assist_state import AssistReleaseTracker
from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.energy_vision import ENERGY_BAR_NODE, energy_bar_value
from action.combat.actions.signal_ball_layout import (
    SIGNAL_BALL_SLOT_CENTERS,
    SIGNAL_BALL_SLOT_COUNT,
    signal_ball_slot_centers,
    slot_index_from_box,
)
from action.combat.actions.signal_ball_strategy import EliminationPlan, find_elimination_target
from action.combat.timing import DEFAULT_ACTIVE_TICK, active_delay
from logger_component import LoggerComponent

# run_recognition / 截图等基础设施故障；正常「未命中」不抛这些异常。
_RECOGNITION_INFRA_ERRORS = (
    RuntimeError,
    OSError,
    ValueError,
    TypeError,
    AttributeError,
)


class CombatActions:
    """通用战斗功能"""

    SKILL_BURST_TIMEOUT = 5.0

    def __init__(
        self, context: Context, role_name: str = "", *, skip_combat_gate: bool = False
    ):
        self.context = context
        self.role_name = role_name
        self.skip_combat_gate = skip_combat_gate

        self.template = {}
        if role_name in ROLE_ACTIONS:
            self.template = ROLE_ACTIONS[role_name].get("skill_template", {})
        else:
            for role in ROLE_ACTIONS.values():
                if role_name == role["name"]:
                    self.template = role.get("skill_template", {})
                    break
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger
        self.assist_tracker = AssistReleaseTracker()
        self._frame_seq = 0

    def _combat_task(self):
        role = getattr(self, "_role", None)
        return role.combat if role is not None else None

    def _get_image(self, *, fresh: bool = False) -> Any:
        """优先复用 CombatTask.frame；fresh 或帧已失效时再截屏。"""
        combat = self._combat_task()
        scope = getattr(combat, "input_scope", None)
        if scope is not None:
            scope.assert_active()
        if (
            not fresh and combat is not None and combat.frame is not None
            and (scope is None or scope.frame_metadata is not None)
        ):
            return combat.frame
        self._frame_seq += 1
        return capture_frame(self.context, combat)

    def vision_frame(self, *, fresh: bool = False) -> Any:
        """取当前画面，供角色专属视觉判据复用，避免各自重复写截屏逻辑。

        合并上游 main 时补入（2026-12-18）：main 新增的 feral/limpidity/anabasis
        轮换都在动作层调这个方法，mine 侧只有 ``_get_image``。
        """
        return self._get_image(fresh=fresh)

    def _invalidate_frame(self) -> None:
        combat = self._combat_task()
        scope = getattr(combat, "input_scope", None)
        if scope is not None:
            scope.invalidate_frame()
        if combat is not None:
            combat.frame = None

    def _record_ball_elimination(self, count: int = 1) -> None:
        """把消球次数记入本场遥测（仅计数，不影响决策；main 的 Phase 0 语义）。"""
        combat = self._combat_task()
        if combat is not None:
            combat.telemetry.ball_eliminations += count

    def tap_primary_input(self, node_name, *, start_deadline=None, should_stop=None, same_frame_hp=None,
                          yield_on_end=False):
        """专项单次点按；同一当前帧先做共享退战观察，不附加闪避。

        yield_on_end：战斗本身结束（结算页、HUD 消失）或站场的逆冕确认过之后血量读到 0 落在点按里时，
        按 CombatHoldYielded 上抛，不停任务；与 hold_primary_input 的同名参数一致。
        """
        combat = self._combat_task()
        scope = getattr(combat, "input_scope", None)
        if scope is None:
            raise CombatInputError("专项点按需要显式启用的会话输入作用域")
        shared_observe = getattr(combat, "observe_hold_state", None)
        if not callable(shared_observe):
            raise CombatInputError("专项点按缺少会话共享退战观察入口")
        image, metadata = combat.frame, scope.frame_metadata
        if image is None or metadata is None:
            raise CombatInputError("专项点按缺少当前观察帧")

        def require_frame():
            if (
                self._combat_task() is not combat or combat.input_scope is not scope
                or self.context is not scope.context or combat.frame is not image
                or scope.frame_metadata is not metadata
            ):
                raise CombatInputError("专项点按观察帧或作用域已替换")

        def before_down():
            require_frame()
            if same_frame_hp is None:
                stopped = shared_observe(image)
            else:
                stopped = shared_observe(image, same_frame_hp=same_frame_hp)
            if stopped:
                reason = combat.out_of_combat_reason or "observation_stop"
                if yield_on_end and combat.battle_over_for_hold(reason):
                    raise CombatHoldYielded(reason)
                scope.request_stop(reason)
                raise CombatInputError("共享观察确认停止主输入")
            require_frame()
            return should_stop() if should_stop is not None else False

        return scope.tap_semantic(
            node_name, start_deadline=start_deadline, should_stop=before_down
        )

    def hold_primary_input(
        self, node_name, *, duration, observe, should_stop=None, start_deadline=None, minimum_hold=0.0,
        yield_on_end=False,
    ):
        """专项单触点主动作；观察回调须无攻击、闪避或辅助输入。

        yield_on_end：战斗本身结束（结算页、HUD 消失）时松手并抛 CombatHoldYielded，不停整条任务；
        其余停止原因照旧 request_stop。
        """
        combat = self._combat_task()
        scope = getattr(combat, "input_scope", None)
        if scope is None:
            raise CombatInputError("专项持有需要显式启用的会话输入作用域")
        shared_observe = getattr(combat, "observe_hold_state", None)
        if not callable(shared_observe):
            raise CombatInputError("专项持有缺少会话共享退战观察入口")

        def observe_frame(image):
            if shared_observe(image):
                reason = combat.out_of_combat_reason or "observation_stop"
                if yield_on_end and combat.battle_over_for_hold(reason):
                    raise CombatHoldYielded(reason)
                scope.request_stop(reason)
                raise CombatInputError("共享观察确认停止主输入")
            return observe(image)

        return scope.hold_semantic(
            node_name, duration=duration, observe=observe_frame, should_stop=should_stop,
            start_deadline=start_deadline, minimum_hold=minimum_hold,
        )

    def _run_recognition(
        self,
        label: str,
        node: str,
        image: Any,
        pipeline_override: dict | None = None,
    ) -> Any | None:
        """调用 Pipeline 识别；基础设施异常记 ERROR 堆栈并返回 None（非「未命中」）。"""
        try:
            if pipeline_override is None:
                return self.context.run_recognition(node, image)
            return self.context.run_recognition(node, image, pipeline_override)
        except _RECOGNITION_INFRA_ERRORS:
            self.logger.exception("识别异常 [%s]", label)
            return None

    def _auto_dodge(self, image=None):
        """
        自动闪避
        检测到敌方攻击预警时执行闪避操作。
        会话预检可能耗时，角色动作使用新帧；独立调用可复用传入帧。
        """
        combat = self._combat_task()
        if self.context.tasker.stopping or (
            combat is not None and combat.is_observation_protected()
        ):
            return False
        if combat is not None:
            image = self._get_image(fresh=True)
        elif image is None:
            image = self._get_image()
        return auto_dodge(
            self.context, image, combat=combat, logger=self.logger,
        )

    def down_attack(self, contact: int = 0):
        """按下攻击键（长按普攻起始）。"""
        self.context.override_pipeline(
            {"按下攻击": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("按下攻击")

    def up_attack(self, contact: int = 0):
        """松开攻击键（长按普攻结束）。"""
        self.context.override_pipeline(
            {"松开攻击": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("松开攻击")

    def sleep_with_attack(
        self, seconds: float, *, interval: float = DEFAULT_ACTIVE_TICK
    ) -> None:
        """等待期间周期性 ``attack``，避免 delay 空转。"""
        active_delay(seconds, on_tick=self.attack, tick_interval=interval)

    def attack(self):
        """
        攻击
        执行一次攻击操作。
        """
        image = None
        if not self.skip_combat_gate:
            image = self._get_image()
            result = self.context.run_recognition("战斗中", image)
            if not (result and result.hit):
                return False
        self._auto_dodge(image)
        if self.context.tasker.stopping:
            return False
        action_result = self.context.run_action("攻击")
        self._invalidate_frame()
        return action_result

    def continuous_attack(self, count: int = 10, interval: int = 100) -> bool:
        """
        连续攻击
        连续执行多次攻击操作。
        :param count: 攻击次数，默认10
        :param interval: 每次攻击间隔（毫秒），默认100
        :return: True
        """
        for _ in range(count):
            start_time = time.monotonic()
            self.attack()
            elapsed_ms = (time.monotonic() - start_time) * 1000
            remaining_ms = interval - elapsed_ms
            if remaining_ms > 0:
                time.sleep(remaining_ms / 1000)
        return True

    def attack_burst(self, count: int = 5, interval: int = 0) -> bool:
        """
        连打普攻，每次普通输入前使用新帧检查共享预警。
        战斗门只在段首检查，保留原输入次数与间隔。
        :param count: 攻击次数，默认5
        :param interval: 每次攻击间隔（毫秒），默认0（尽可能短）
        :return: True（次数用尽）/ False（战斗未命中或停止）
        """
        try:
            if self.context.tasker.stopping:
                return False
            image = None
            if not self.skip_combat_gate:
                image = self._get_image()
                if self.context.tasker.stopping:
                    return False
                result = self.context.run_recognition("战斗中", image)
                if self.context.tasker.stopping or not (result and result.hit):
                    return False
            return self._run_burst_inputs("攻击", count, interval)
        finally:
            self._invalidate_frame()

    def _run_burst_inputs(self, node: str, count: int, interval: int) -> bool:
        """保持原连打节奏；阻塞返回后的停止只取消尚未发起的输入。"""
        for _ in range(max(1, count)):
            if self.context.tasker.stopping:
                return False
            self._auto_dodge()
            if self.context.tasker.stopping:
                return False
            self.context.run_action(node)
            if self.context.tasker.stopping:
                return False
            if interval > 0:
                time.sleep(interval / 1000)
        return not self.context.tasker.stopping

    def long_press_attack(self, duration: int = 1000):
        """
        长按攻击
        按住攻击键一段时间。
        :param duration: 长按时间（毫秒），默认1000
        """
        self.context.override_pipeline(
            {"长按攻击": {"action": {"param": {"duration": duration}}}}
        )
        return self.context.run_action("长按攻击")

    def dodge(self):
        """
        闪避
        执行一次闪避操作。
        """
        return self.context.run_action("闪避")

    def long_press_dodge(self, duration: int = 1000):
        """
        长按闪避
        按住闪避键一段时间。
        :param duration: 长按时间（毫秒），默认1000
        """
        self.context.override_pipeline(
            {"长按闪避": {"action": {"param": {"duration": duration}}}}
        )
        return self.context.run_action("长按闪避")

    def long_press_dodge_until(
        self,
        status_node: str,
        *,
        timeout: float = 3.0,
        poll_interval: float = 0.05,
    ) -> bool:
        """
        长按闪避直至识别命中或超时（与 ``long_press_dodge`` 同键位，可视觉松手）。

        Pipeline 的「长按闪避」为固定时长 Swipe/LongPressKey，无法在充能条满时提前松开；
        本方法用「按下闪避 / 松开闪避」持键并轮询 ``status_node``。

        :return: True 表示 status_node 命中；False 为超时或收到停止信号
        """
        self.down_dodge()
        deadline = time.monotonic() + timeout
        hit = False
        try:
            while time.monotonic() < deadline:
                if self.context.tasker.stopping:
                    return False
                if self.check_status(status_node):
                    hit = True
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(poll_interval, remaining))
        finally:
            self.up_dodge()
        return hit

    def use_skill(self, duration: int = 0):
        """
        使用技能
        执行一次技能释放操作。
        :param duration: 技能释放后等待时间（毫秒），默认0
        """
        self.context.run_action("技能")
        time.sleep(duration / 1000)
        self._invalidate_frame()
        return True

    def use_skill_until_empty(
        self,
        *,
        timeout: float = SKILL_BURST_TIMEOUT,
        skill_delay_ms: int = 0,
        poll_interval: float = 0.05,
    ) -> bool:
        """
        持续释放大招直到能量条消失或超时。

        每轮：按技能 → 检查「技能_能量条」；能量空则结束，否则普攻（防卡死）。

        :return: True 能量已空；False 超时或收到停止信号
        """
        deadline = time.monotonic() + timeout
        presses = 0
        while time.monotonic() < deadline:
            if self.context.tasker.stopping:
                self.logger.info("大招连放中止: 收到停止信号 presses=%d", presses)
                return False
            self.use_skill(skill_delay_ms)
            presses += 1
            if not self.check_Skill_energy_bar():
                self.logger.info("大招连放结束: presses=%d", presses)
                return True
            self.attack()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(poll_interval, remaining))
        self.logger.warning(
            "大招连放超时: %.1fs presses=%d",
            timeout,
            presses,
        )
        return False

    def long_press_skill(self, time: int = 1000):
        """
        长按技能
        按住技能键一段时间。
        :param time: 长按时间（毫秒），默认1000
        """
        self.context.override_pipeline(
            {"长按技能": {"action": {"param": {"duration": time}}}}
        )
        try:
            return self.context.run_action("长按技能")
        finally:
            self._invalidate_frame()

    def down_dodge(self, contact: int = 0):
        """
        按下闪避
        按下闪避操作。
        :param contact: 触摸编号
        """
        self.context.override_pipeline(
            {"按下闪避": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("按下闪避")

    def up_dodge(self, contact: int = 0):
        """
        松开闪避
        松开闪避操作。
        :param contact: 触摸编号
        """
        self.context.override_pipeline(
            {"松开闪避": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("松开闪避")

    def plan_elimination(
        self,
        snapshot: BattleSnapshot,
        target_ball: str = "any",
        *,
        style: str = "balanced",
        ignore_slots: Iterable[int] = (),
    ) -> EliminationPlan:
        """从感知快照生成消球计划；``ignore_slots`` 里的槽位按空槽参与决策。

        形态图标会盖住某个信号球槽位（例如霁梦潜梦态的镜刃球图标压在槽 1 上），
        HSV 会把图标误判成目标色，于是目标永远指向图标所在槽位、真球消不掉。
        归一化改造把决策搬到 ``BattleSnapshot.to_plan()`` 后没有忽略位参数，
        角色侧只能自己先置空再算，故在此提供统一入口。

        :param snapshot: 本 tick 的感知快照
        :param target_ball: ``any`` 或 ``red`` / ``blue`` / ``yellow``
        :param style: 消球策略样式（``balanced`` / ``target_first`` / ``hypercompute``）
        :param ignore_slots: 0-based 槽号，按空槽处理
        """
        sequence = list(snapshot.ball_sequence)
        for slot in ignore_slots:
            if 0 <= slot < len(sequence):
                sequence[slot] = None
        if not ignore_slots:
            return snapshot.to_plan(target_ball, style=style)
        return EliminationPlan(
            find_elimination_target(sequence, target_ball, style=style)
        )

    def ball_elimination_target(
        self, target: int | EliminationPlan = 2, *, auto_dodge: bool = True,
    ) -> bool:
        """
        指定消球位置
        消除指定位置的信号球。
        传 ``plan_elimination()`` 的返回值（``EliminationPlan``）或槽号均可。
        :param target: 消球位置（1~8），默认2
        :param auto_dodge: 是否先跑一次自动闪避（长按连招里会关掉，main 的角色脚本依赖）
        """
        if isinstance(target, EliminationPlan):
            target = target.target
        target = abs(target)
        if target == 0:
            target = 2
        elif target < 1 or target > 8:
            return False
        try:
            if self.context.tasker.stopping:
                return False
            if auto_dodge:
                self._auto_dodge()
                if self.context.tasker.stopping:
                    return False
            result = self.context.run_action(f"消球{target}")
            self._record_ball_elimination()
            if result is None:
                return False
            return bool(getattr(result, "success", result))
        finally:
            self._invalidate_frame()

    def ball_elimination_burst(self, target: int = 2, count: int = 5, interval: int = 0):
        """
        连续消同一位球，每次普通输入前使用新帧检查共享预警。
        :param target: 消球位置（1~8），默认2
        :param count: 消球次数，默认5
        :param interval: 每次消球间隔（毫秒），默认0（尽可能短）
        :return: True（次数用尽）/ False（位置非法或停止）
        """
        target = abs(target)
        if target == 0:
            target = 2
        elif target < 1 or target > 8:
            return False
        try:
            if self.context.tasker.stopping:
                return False
            if self._run_burst_inputs(f"消球{target}", count, interval):
                self._record_ball_elimination(count)
                return True
            return False
        finally:
            self._invalidate_frame()

    def find_signal_ball_slot(self, color: str = "red") -> int:
        """
        查找指定颜色的信号球槽位
        返回最右侧（最新）该颜色球的槽位编号（1~8），未识别到返回 0。
        :param color: 球颜色（red|blue|yellow），默认red
        :return: int，槽位编号；识别失败或无该颜色返回 0
        """
        if color not in ("red", "blue", "yellow"):
            return 0
        image = self._get_image()
        ball_status = self._detect_signal_ball_status(image)
        if not ball_status:
            return 0
        for index in range(len(ball_status) - 1, -1, -1):
            if ball_status[index] == color:
                return index + 1
        return 0

    def long_press_ball(self, slot: int, duration: int = 3000):
        """
        长按指定槽位信号球
        长按球行指定槽位（逆冕长按红球全消的输入类别）。
        :param slot: 槽位（1~8）
        :param duration: 长按时间（毫秒），默认3000
        :return: 派发结果；槽位非法返回 False
        """
        slot = abs(slot)
        if slot < 1 or slot > SIGNAL_BALL_SLOT_COUNT:
            return False
        target = list(SIGNAL_BALL_SLOT_CENTERS[slot - 1])
        self.context.override_pipeline(
            {"长按信号球": {"action": {"param": {"target": target, "duration": duration}}}}
        )
        try:
            return self.context.run_action("长按信号球")
        finally:
            self._invalidate_frame()

    def tap_inverse_crown_special(self):
        """
        点按逆冕特殊键
        点击蓝圈特殊键（红环就绪时的点按施法入口，坐标取自实机观察）。
        """
        try:
            if self.context.tasker.stopping:
                return False
            return self.context.run_action("逆冕特殊键")
        finally:
            self._invalidate_frame()

    def trigger_qte(self, target: int = 1):
        """
        触发QTE/换人
        执行QTE或换人操作。
        :param target: QTE位置（1或2），默认1
        :return: 点击操作结果
        """
        if target not in (1, 2):
            raise ValueError("target 参数必须为 1 或 2")
        self._auto_dodge()
        result = self.context.run_action(f"qte{target}")
        self._invalidate_frame()
        return result

    def use_qte(self):
        """
        同时使用 QTE（低代码 qte1 + qte2，上方/下方 QTE 键位各触发一次）。
        每次派发前检查共享预警；受保护阶段跳过预警，保留角色自身 QTE。
        """
        try:
            for node in ("qte1", "qte2"):
                if self.context.tasker.stopping:
                    return False
                self._auto_dodge()
                if self.context.tasker.stopping:
                    return False
                result = self.context.run_action(node)
            return result
        finally:
            self._invalidate_frame()

    def use_ready_qte(self) -> bool:
        """仅点击当前帧已就绪的一个支援 QTE，避免固定队友坐标触发换人。"""
        try:
            if self.context.tasker.stopping:
                return False
            self._auto_dodge()
            if self.context.tasker.stopping:
                return False
            image = self._get_image(fresh=True)
            if self.context.tasker.stopping:
                return False
            color = click_any_release_qte(
                self.context,
                image,
                tracker=self.assist_tracker,
                frame_token=self._frame_seq,
            )
            if color is not None:
                self.logger.info("QTE 就绪点击: %s", color)
            return color is not None
        finally:
            self._invalidate_frame()

    def _role_switch(self, color: str) -> bool:
        role = getattr(self, "_role", None)
        if role is None:
            self.logger.warning("切换角色需在战斗角色脚本内调用")
            return False
        return role._switch_to_color(color)

    def switch_red(self) -> bool:
        """切换到红色位（进攻）。"""
        return self._role_switch("R")

    def switch_yellow(self) -> bool:
        """切换到黄色位（装甲）。"""
        return self._role_switch("Y")

    def switch_blue(self) -> bool:
        """切换到蓝色位（支援）。"""
        return self._role_switch("B")

    def lens_lock(self):
        """
        镜头锁定
        执行镜头锁定操作。
        """
        try:
            if self.context.tasker.stopping:
                return False
            self._auto_dodge()
            if self.context.tasker.stopping:
                return False
            return self.context.run_action("锁定视角")
        finally:
            self._invalidate_frame()

    def auxiliary_machine(self):
        """
        辅助机
        执行辅助机操作。按方案 3.4 每辅助状态机：待确认请求未决、同帧或
        冷却内不重复点；无 ready 识别，放行结果只算「请求中」。
        """
        try:
            if self.context.tasker.stopping:
                return False
            self._auto_dodge()
            if self.context.tasker.stopping:
                return False
            if not self.assist_tracker.can_request("aux", self._frame_seq):
                return False
            result = self.context.run_action("辅助机")
            if result:
                self.assist_tracker.record_request("aux", self._frame_seq)
            return result
        finally:
            self._invalidate_frame()

    def check_status(self, node: str, pipeline_override: dict | None = None, *, image: Any = None):
        """
        检查状态
        检查指定Pipeline节点状态，返回识别结果。
        :param node: Pipeline节点名
        :param pipeline_override: 节点覆盖参数
        :param image: 可选，复用已有截图
        :return: 识别结果或False
        """
        if pipeline_override is None:
            pipeline_override = {}
        if image is None:
            image = self._get_image()
        result = self._run_recognition(node, node, image, pipeline_override)
        if result and result.hit:
            return result
        return False

    def check_Skill_energy_bar(self, *, image: Any = None, fresh: bool = False) -> bool:
        """
        检查技能能量条
        检查技能能量是否足够，足够时返回True。
        :param image: 已有截图时直接用；与 fresh 同时传入时以 image 为准
        :param fresh: 为 True 时强制重新截屏，避免长按/轮询复用过期帧
        :return: bool
        """
        if image is None:
            image = self._get_image(fresh=fresh)
        energy_result = self._run_recognition("技能_能量条", "技能_能量条", image)
        return bool(energy_result and energy_result.hit)

    def _observations(self, image: Any) -> list:
        """统一的球色识别入口：mine 的槽位布局 + 三色 TemplateMatch；失败返回 []。

        合并 main 的轮切（feral/lucid_dreamer/anabasis）后，``build_snapshot`` 与
        消球决策共用这个策略点；测试也在这里注入回放序列。
        """
        try:
            return self._detect_signal_ball_status(image)
        except _RECOGNITION_INFRA_ERRORS:
            self.logger.exception("信号球识别异常")
            return []

    def build_snapshot(self, image: Any | None = None) -> BattleSnapshot:
        """从同一帧组装感知快照；策略只读快照，不重复截屏（main 的 Step 2 语义）。"""
        if image is None:
            image = self._get_image(fresh=True)
        role = getattr(self, "_role", None)
        energy_result = self._run_recognition(
            ENERGY_BAR_NODE, ENERGY_BAR_NODE, image
        )
        return BattleSnapshot(
            ball_sequence=tuple(self._observations(image)),
            ball_count=self.count_signal_balls(image=image),
            energy_ready=self.check_Skill_energy_bar(image=image),
            energy_value=energy_bar_value(energy_result),
            current_color=getattr(role, "color", "R"),
            current_cls=getattr(role, "cls_name", ""),
        )

    def _detect_signal_ball_status(self, image) -> list:
        """三色 TemplateMatch → 长度 8 的状态表；基础设施失败返回 []。"""
        centers = signal_ball_slot_centers(self.context)
        if centers is None:
            self.logger.warning("信号球布局缺失或无效，跳过本次消球识别")
            return []
        ball_status: list = [None] * SIGNAL_BALL_SLOT_COUNT
        for color in ["red", "blue", "yellow"]:
            result = self._run_recognition(
                f"识别信号球/{color}",
                "识别信号球",
                image,
                self.template.get(color, {}),
            )
            if result is None:
                return []
            has_hit = bool(result.hit)
            """self.logger.info(
                "识别到%s球: %s",
                color,
                result.filtered_results if has_hit else "无",
            )"""
            if not has_hit:
                continue
            for item in result.filtered_results:
                if not isinstance(item, TemplateMatchResult):
                    continue
                pos = slot_index_from_box(item.box, centers)
                if isinstance(pos, int) and 0 <= pos < len(ball_status):
                    ball_status[pos] = color
                else:
                    self.logger.warning("无效的位置索引: %s", pos)
        #self.logger.info("信号球状态: %s", ball_status)
        return ball_status

    def Arrange_Signal_Balls(self, target_ball: str = "any") -> int:
        """
        识别三消位置
        自动消球逻辑，返回消球目标位置。耗时大约300ms
        :param target_ball: 目标球颜色（red|blue|yellow|any）
        :return: int，正数为三消目标，负数为可促成三消，0为无效
        """
        if self.template == {}:
            self.logger.error("模板未加载")
            return 0

        image = self._get_image()
        try:
            ball_list = self._detect_signal_ball_status(image)
            target = find_elimination_target(
                ball_list, target_ball, log=self.logger
            )
            self.logger.info("最终目标球: %s", target)
            return target
        except _RECOGNITION_INFRA_ERRORS:
            self.logger.exception("消球决策异常")
            return 0

    def count_signal_balls(self, *, image: Any = None) -> int:
        """
        统计当前信号球数量
        识别当前场景信号球数量。
        :return: int，信号球数量
        """
        _signal_ball_max = 16

        def _parse_from_ocr(text: str) -> int | None:
            """
            从 OCR 文本解析当前信号球数量（0～16）。
            预期形态接近「当前/16」；分隔符常被误识，总分也可能被拆成 1 与 6。
            上述规则都未命中时：取文本前两位，能解析为 0～16 的整数则采用；
            否则再试第一位。
            """
            if not text or not str(text).strip():
                return None
            s = re.sub(r"\s+", "", str(text).strip())
            s = s.replace("丨", "|").replace("∣", "|")
            s_norm = s.replace("|", "1").replace("7", "1")

            def _from_group(m: re.Match[str]) -> int | None:
                try:
                    n = int(m.group(1))
                except (ValueError, IndexError):
                    return None
                return n if 0 <= n <= _signal_ball_max else None

            m = re.search(r"(\d{1,2})[/|\\:：.、·∕／\-_７7]+16(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})[17](16)(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})[17]6(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})\D{1,3}16(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})\D{1,3}1\s*6(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})[/|\\:：.、·∕／\-_]+16(?:\D|$)", s_norm)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            def _from_prefix(token: str) -> int | None:
                if not token.isdigit():
                    return None
                n = int(token)
                return n if 0 <= n <= _signal_ball_max else None

            if len(s) >= 2:
                two = _from_prefix(s[:2])
                if two is not None:
                    return two
            return _from_prefix(s[:1])

        if image is None:
            image = self._get_image()
        result = self.context.run_recognition("统计信号球数量", image)

        if (
            result
            and result.hit
            and isinstance(result.best_result, AndRecognitionResult)
            and len(result.best_result.sub_results) > 1
            and result.best_result.sub_results[1].hit
            and isinstance(result.best_result.sub_results[1].best_result, OCRResult)
        ):
            text = result.best_result.sub_results[1].best_result.text
            parsed = _parse_from_ocr(text)
            if parsed is not None:
                #self.logger.info(f"识别到信号球数量: {parsed}（OCR 原文: {text!r}）")
                return parsed
            self.logger.info(f"信号球 OCR 无法解析为 0～16: {text!r}")

        self.logger.info("未识别到信号球数量")
        return 0

    def get_hp_percent(self) -> int:
        """
        获取当前血量百分比
        识别当前角色血量百分比。
        :return: int，血量百分比（0~100）
        """
        image = self._get_image()
        result = self.context.run_recognition("检查血量百分比", image)

        if result and result.hit and isinstance(result.best_result, ColorMatchResult):
            hp_pixels = int(result.best_result.count)
            hp_percent = int((hp_pixels / 429) * 100)
            self.logger.info(f"当前血量百分比: {hp_percent}%")
            return min(max(hp_percent, 0), 100)
        else:
            return 0
