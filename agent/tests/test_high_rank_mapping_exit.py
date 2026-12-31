"""历战映射达标收尾链必须含分数详情页恢复环（缺陷③：2026-11-23 09:44 达标后 24s 三出口全 miss 致任务失败）。

识别历战分数 的 Click 会开出分数详情页（「意外点击_历战分数」恢复节点
所指的 返回+一键领取 页）；收尾链缺该恢复环时，领取/关闭/返回三出口
在详情页上全部 miss，任务在达标后反而失败。
"""
import jsonc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NODES = jsonc.loads(
    (ROOT / "resource/base/pipeline/HighRankMapping.jsonc").read_text(encoding="utf-8")
)


def test_score_exit_chain_recovers_score_details_page():
    probe_next = NODES["识别历战分数"]["next"]
    assert probe_next == ["历战_有可领奖励", "历战_奖励已领", "领取历战奖励"]
    assert NODES["历战_奖励已领"]["next"] == ["日常完成_历战映射"]
    exit_next = NODES["日常完成_历战映射"]["next"]
    # 6.x 的「领奖」动作已由 识别历战分数 → 历战_有可领奖励 → 领取历战奖励 承担，
    # 落账后的收尾链不再重复领奖，只保留详情页恢复环与最终出口。
    assert "[JumpBack]领取历战奖励" not in exit_next
    assert "[JumpBack]意外点击_历战分数" in exit_next
    # 恢复环排在最终出口之前：详情页被关掉后仍能回到领取/返回判定。
    assert exit_next.index("[JumpBack]意外点击_历战分数") < exit_next.index("返回主菜单")
    claim_next = NODES["领取历战奖励"]["next"]
    assert "[JumpBack]关闭奖励" in claim_next
    assert "历战_返回领奖页" in claim_next
    assert "日常完成_历战映射" in NODES["历战_可领提示消失"]["next"]


def test_score_probe_marks_and_routes_to_completion():
    probe = NODES["识别历战分数"]
    assert "历战_有可领奖励" in probe["next"]
    assert "历战_奖励已领" in probe["next"]
    assert NODES["历战_奖励已领"]["next"] == ["日常完成_历战映射"]
    assert NODES["日常完成_历战映射"]["action"]["param"]["custom_action"] == "DailyProgressMark"
