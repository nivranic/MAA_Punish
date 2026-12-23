"""Native check that D14's sold-out terminal really fails the MAA job."""

from maa.tasker import Tasker

from test_daily_activity_native import MemoryController, native_resource
from test_support.native_lifecycle import stop_and_wait_idle


def test_d14_soldout_terminal_is_a_failed_job(tmp_path):
    resource = native_resource(tmp_path)
    controller = MemoryController()
    assert controller.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    try:
        job = tasker.post_task("D14本月售罄_任务失败").wait()
        assert job.failed
    finally:
        stop_and_wait_idle(tasker)
