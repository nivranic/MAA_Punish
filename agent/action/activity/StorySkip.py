"""流光抛诸寰宇主线剧情：自动「播放剧情 → 跳过 → 确认跳过」，把章节一条条过掉。

2026-12-16 实机取证（1280×720）：主界面右上流光卡 [1150,230] → 星图总览 → 底部
「流光抛诸寰宇」卡 [720,620] → 主线页（44 流光抛诸寰宇，关卡成就 0/9、通关数量 1/30）
→ 左下播放键 [385,535] 弹出「44-x」章节面板 →「播放剧情」[925,455] 进入剧情。
剧情内右上角有「跳过」[1120,44]，点了弹确认框（章节简介 + 「继续观看」[850,608] /
「跳过剧情」[1050,608]），确认后回到章节面板，通关数量 +1，并出现下一章的播放键。

这个动作只负责第 2 步之后的循环：调用方先把游戏带到章节面板。
参数：
    play_node     识别「播放剧情」的节点名，默认「流光_播放剧情」
    skip_node     识别剧情内「跳过」的节点名，默认「流光_跳过按钮」
    confirm_node  识别确认框「跳过剧情」的节点名，默认「流光_跳过确认」
    max_chapters  最多跳过几章，默认 9（关卡成就上限）
    wait_play     点播放后等剧情加载的秒数，默认 6
    wait_skip     点跳过到弹确认框的等待秒数，默认 2
    wait_confirm  确认跳过后的等待秒数，默认 6
"""

from __future__ import annotations

import json
import time

from maa.context import Context
from maa.custom_action import CustomAction

from logger_component import LoggerComponent

logger = LoggerComponent(__name__).logger


def _center(box):
    return box.x + box.w // 2, box.y + box.h // 2


class StorySkip(CustomAction):
    """逐章跳过流光主线剧情。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        param = json.loads(argv.custom_action_param or "{}")
        play_node = param.get("play_node", "流光_播放剧情")
        skip_node = param.get("skip_node", "流光_跳过按钮")
        confirm_node = param.get("confirm_node", "流光_跳过确认")
        max_chapters = int(param.get("max_chapters", 9))
        wait_play = float(param.get("wait_play", 6))
        wait_skip = float(param.get("wait_skip", 2))
        wait_confirm = float(param.get("wait_confirm", 6))

        controller = context.tasker.controller
        finished = 0

        for index in range(max_chapters):
            if context.tasker.stopping:
                logger.info("StorySkip: 收到停止请求，已跳过 %s 章", finished)
                return CustomAction.RunResult(success=finished > 0)

            image = controller.post_screencap().wait().get()
            play = context.run_recognition(play_node, image)
            if not play.hit:
                logger.info("StorySkip: 第 %s 章找不到「播放剧情」，收手（已跳过 %s 章）", index + 1, finished)
                break

            controller.post_click(*_center(play.box)).wait()
            time.sleep(wait_play)

            image = controller.post_screencap().wait().get()
            skip = context.run_recognition(skip_node, image)
            if not skip.hit:
                logger.info("StorySkip: 第 %s 章剧情里没找到「跳过」，按已播完处理", index + 1)
                finished += 1
                continue
            controller.post_click(*_center(skip.box)).wait()
            time.sleep(wait_skip)

            image = controller.post_screencap().wait().get()
            confirm = context.run_recognition(confirm_node, image)
            if not confirm.hit:
                logger.warning("StorySkip: 第 %s 章没有出现「跳过剧情」确认框", index + 1)
                break
            controller.post_click(*_center(confirm.box)).wait()
            time.sleep(wait_confirm)
            finished += 1
            logger.info("StorySkip: 第 %s 章已跳过", index + 1)

        logger.info("StorySkip: 结束，共跳过 %s 章", finished)
        return CustomAction.RunResult(success=finished > 0)
