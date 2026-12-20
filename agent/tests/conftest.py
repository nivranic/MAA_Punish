"""Pytest hooks for agent unit tests."""

import os

from test_support.fakes import FakeContext, make_hit, make_miss

__all__ = ["FakeContext", "make_hit", "make_miss"]

# 战斗首帧调试截图默认开启，但会额外消费一次 controller 截图帧，破坏
# 单元测试里"第几帧识别到什么"的固定契约；测试期统一关闭。
os.environ["MAA_PUNISH_BATTLE_CAPTURE"] = "0"
