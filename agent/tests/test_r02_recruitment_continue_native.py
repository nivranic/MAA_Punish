"""Zero remaining recruitment is a step boundary, not the end of R02."""

import jsonc
import pytest
from maa.custom_recognition import CustomRecognition
from maa.tasker import Tasker

from test_r01_zero_refresh_native import ROOT, Controller, load_resource
from test_support.native_lifecycle import stop_and_wait_idle


# 入口只留「厄愿潮声」：旧用例的第二个入口 `处理招募页_厄愿潮声` 已随 7.0.0 前的
# 招募链重排删掉（现在零次招募是 `招募次数0_厄愿潮声 → 下一步` 的一步边界），
# 从任务根节点进同样能覆盖「点一次就前进、不重复点淡出的按钮」。
@pytest.mark.parametrize("language", ["base", "en_US", "zh_TW", "ja_JP"])
def test_zero_recruitment_advances_once_and_resumes_adventure(tmp_path, language):
    entry = "厄愿潮声"
    zero = "招募次数0_厄愿潮声"
    title = "厄愿潮声_招募页标题"
    next_button = "下一步"
    complete = "肉鸽内部_厄愿潮声"
    state = {"page": "recruit"}
    clicks = []

    class Capture(Controller):
        def click(self, x, y):
            assert state["page"] == "recruit", "A fading next button must not be clicked twice"
            assert 1040 <= x < 1200 and 630 <= y < 690
            clicks.append((x, y))
            # 点完就翻页：招募次数0 不再命中，链回到父节点继续找 肉鸽内部。
            state["page"] = "adventure"
            return True

    class Page(CustomRecognition):
        def analyze(self, context, argv):
            page, name = state["page"], argv.node_name
            if page == "recruit":
                if name in {zero, title}:
                    return (450, 48, 380, 47)
                if name == next_button:
                    return (1040, 630, 160, 60)
            if page == "adventure" and name == complete:
                return (50, 50, 100, 50)
            return None

    resource = load_resource(tmp_path, language)
    assert resource.register_custom_recognition("R02RecruitPage", Page())
    nodes = jsonc.loads((ROOT / "resource/base/pipeline/Roguelike_2/Roguelike_2.jsonc").read_text(encoding="utf-8"))
    names = {zero, title, next_button, complete}
    names.update(item.removeprefix("[JumpBack]") for item in nodes[entry]["next"])
    overrides = {name: {
        "recognition": {"type": "Custom", "param": {"custom_recognition": "R02RecruitPage"}},
        "pre_delay": 0, "post_delay": 0, "post_wait_freezes": 0,
        "timeout": 500, "rate_limit": 1, "on_error": [],
    } for name in names}
    overrides[entry] = {"recognition": {"type": "DirectHit"}, "action": {"type": "DoNothing"},
                        "pre_delay": 0, "post_delay": 0, "timeout": 500, "rate_limit": 1, "on_error": []}
    for name in ["招募完成下一步_厄愿潮声"]:
        overrides[name] = {"pre_delay": 0, "post_delay": 0, "timeout": 500, "rate_limit": 1, "on_error": []}
    # 到达冒险页即收尾：用 DoNothing 让任务自然成功结束（StopTask 会让 job 判为
    # 「被停止」而不是成功，掩盖了「有没有走到这一步」的判断）。
    overrides[complete].update(action={"type": "DoNothing"}, next=[])
    controller, tasker = Capture(), Tasker()
    assert controller.post_connection().wait().succeeded
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task(entry, overrides).wait()
        detail = tasker.get_task_detail(job.job_id)
        visited = [tasker.get_node_detail(n).name for n in detail.node_id_list]
        assert job.succeeded, (clicks, state, visited)
        assert state["page"] == "adventure" and len(clicks) == 1, (visited, state)
        assert visited[-1] == complete
        assert "厄愿潮声_日耗尽停止" not in visited
    finally:
        stop_and_wait_idle(tasker)
