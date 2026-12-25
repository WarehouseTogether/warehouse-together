import os
import sys
import tempfile
import textwrap
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from Scheduler.simple_scheduler import SimpleScheduler


class SimpleSchedulerTest(unittest.TestCase):
    def test_resume_resets_next_run_time(self):
        scheduler = SimpleScheduler()
        scheduler.add_job(
            id="resume-job",
            func="Scheduler.tasks.generate_replenishments_task:generate_replenishments",
            seconds=60,
        )

        scheduler.pause_job("resume-job")
        job = scheduler.get_jobs()[0]
        job.next_run_time = datetime.utcnow() - timedelta(seconds=30)

        before_resume = datetime.utcnow()
        scheduler.resume_job("resume-job")

        self.assertGreaterEqual(job.next_run_time, before_resume + timedelta(seconds=59))

    def test_long_running_job_does_not_overlap(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            module_path = temp_path / "temp_scheduler_job.py"
            counter_path = temp_path / "counter.txt"
            module_path.write_text(
                textwrap.dedent(
                    """
                    import os
                    import time
                    from pathlib import Path

                    def slow_job():
                        counter_path = Path(os.environ["SCHED_TEST_COUNTER"])
                        current = int(counter_path.read_text() or "0") if counter_path.exists() else 0
                        counter_path.write_text(str(current + 1))
                        time.sleep(0.2)
                    """
                ),
                encoding="utf-8",
            )

            sys.path.insert(0, temp_dir)
            os.environ["SCHED_TEST_COUNTER"] = str(counter_path)
            try:
                scheduler = SimpleScheduler(poll_interval=0.02)
                job = scheduler.add_job(
                    id="slow-job",
                    func="temp_scheduler_job:slow_job",
                    seconds=60,
                )
                job.next_run_time = datetime.utcnow()

                with patch("Scheduler.settings_manager.SchedulerSettingsManager", return_value=object()):
                    scheduler.start()
                    time.sleep(0.35)
                    scheduler.shutdown()

                self.assertEqual(counter_path.read_text(encoding="utf-8"), "1")
            finally:
                os.environ.pop("SCHED_TEST_COUNTER", None)
                sys.path.remove(temp_dir)
                sys.modules.pop("temp_scheduler_job", None)

    def test_job_waits_full_interval_after_completion(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            module_path = temp_path / "temp_scheduler_delay_job.py"
            counter_path = temp_path / "counter.txt"
            module_path.write_text(
                textwrap.dedent(
                    """
                    import os
                    import time
                    from pathlib import Path

                    def slow_job():
                        counter_path = Path(os.environ["SCHED_TEST_COUNTER"])
                        current = int(counter_path.read_text() or "0") if counter_path.exists() else 0
                        counter_path.write_text(str(current + 1))
                        time.sleep(1.2)
                    """
                ),
                encoding="utf-8",
            )

            sys.path.insert(0, temp_dir)
            os.environ["SCHED_TEST_COUNTER"] = str(counter_path)
            try:
                scheduler = SimpleScheduler(poll_interval=0.02)
                job = scheduler.add_job(
                    id="delay-job",
                    func="temp_scheduler_delay_job:slow_job",
                    seconds=1,
                )
                job.next_run_time = datetime.utcnow()

                with patch("Scheduler.settings_manager.SchedulerSettingsManager", return_value=object()):
                    scheduler.start()
                    time.sleep(2.0)
                    scheduler.shutdown()

                self.assertEqual(counter_path.read_text(encoding="utf-8"), "1")
            finally:
                os.environ.pop("SCHED_TEST_COUNTER", None)
                sys.path.remove(temp_dir)
                sys.modules.pop("temp_scheduler_delay_job", None)

    def test_config_jobs_reload_settings_manager_before_execution(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            module_path = temp_path / "temp_scheduler_config_job.py"
            output_path = temp_path / "output.txt"
            module_path.write_text(
                textwrap.dedent(
                    """
                    import os
                    from pathlib import Path

                    def config_job(config=None):
                        Path(os.environ["SCHED_TEST_OUTPUT"]).write_text(str(config), encoding="utf-8")
                    """
                ),
                encoding="utf-8",
            )

            sys.path.insert(0, temp_dir)
            os.environ["SCHED_TEST_OUTPUT"] = str(output_path)
            try:
                scheduler = SimpleScheduler()
                job = scheduler.add_job(
                    id="config-job",
                    func="temp_scheduler_config_job:config_job",
                    seconds=60,
                )

                with patch("Scheduler.simple_scheduler.importlib.reload", side_effect=lambda module: module) as reload_mock:
                    with patch("Scheduler.settings_manager.SchedulerSettingsManager", return_value="fresh-settings"):
                        scheduler._execute_job(job)

                self.assertEqual(output_path.read_text(encoding="utf-8"), "fresh-settings")
                reloaded_modules = [call.args[0].__name__ for call in reload_mock.call_args_list]
                self.assertIn("temp_scheduler_config_job", reloaded_modules)
                self.assertIn("Scheduler.settings_manager", reloaded_modules)
            finally:
                os.environ.pop("SCHED_TEST_OUTPUT", None)
                sys.path.remove(temp_dir)
                sys.modules.pop("temp_scheduler_config_job", None)


if __name__ == "__main__":
    unittest.main()


def test_run_now_reports_exception_and_structured_failure(monkeypatch):
    import pytest
    from types import SimpleNamespace
    from Scheduler.simple_scheduler import SimpleScheduler

    scheduler = SimpleScheduler()
    job = scheduler.add_job(id="sample", func="example:task", seconds=30)
    module = SimpleNamespace(task=lambda: {"success": False, "error": "unavailable"})
    monkeypatch.setattr("Scheduler.simple_scheduler.importlib.import_module", lambda _: module)
    monkeypatch.setattr("Scheduler.simple_scheduler.importlib.reload", lambda mod: mod)
    with pytest.raises(RuntimeError, match="failed"):
        scheduler.run_job(job.id)
    module.task = lambda: 1 / 0
    scheduler._run_job_once(job)
    assert job.consecutive_failures == 2 and job.last_success is None
    module.task = lambda: {"success": True}
    scheduler.run_job(job.id)
    assert job.consecutive_failures == 0 and job.last_success and not job.running


def test_bounded_history_survives_restart_without_task_payloads(tmp_path, monkeypatch):
    from Scheduler.simple_scheduler import SimpleScheduler

    path = tmp_path / "history.json"
    scheduler = SimpleScheduler(history_path=path)
    job = scheduler.add_job("check", "tasks:check", 60)
    monkeypatch.setattr(scheduler, "_execute_job", lambda _job: {"issues": 3, "secret": "hidden"})
    for _ in range(21):
        scheduler.run_job(job.id)

    def fail(_job):
        raise ValueError("private failure detail")

    monkeypatch.setattr(scheduler, "_execute_job", fail)
    scheduler._run_job_once(job)
    restored = SimpleScheduler(history_path=path).add_job("check", "tasks:check", 60)
    assert len(restored.history) == 20
    assert restored.history[0]["error"] == "ValueError"
    assert restored.history[1]["summary"] == {"issues": 3}
    assert restored.history[1]["manual"]
    assert restored.last_success == job.last_success
    assert restored.consecutive_failures == 1
    assert "private" not in path.read_text() and "hidden" not in path.read_text()


def test_runs_that_find_nothing_do_not_push_real_runs_out_of_the_history(monkeypatch):
    from Scheduler.simple_scheduler import SimpleScheduler

    scheduler = SimpleScheduler()
    job = scheduler.add_job("cluster", "tasks:cluster", 5)
    for processed in [2, *[0] * 30, 1, *[0] * 30]:
        monkeypatch.setattr(scheduler, "_execute_job", lambda _job, n=processed: {"waves_processed": n})
        scheduler._run_job_once(job)
    assert [run["summary"]["waves_processed"] for run in job.history] == [0, 1, 0, 2]


def test_history_follows_rename_and_is_removed_when_job_is_deleted(tmp_path, monkeypatch):
    from Scheduler.simple_scheduler import SimpleScheduler

    path = tmp_path / "runs.json"
    scheduler = SimpleScheduler(history_path=path)
    scheduler.add_job("one", "tasks:check", 60)
    monkeypatch.setattr(scheduler, "_execute_job", lambda _job: None)
    scheduler.run_job("one")
    scheduler.rename_job("one", "two")
    restarted = SimpleScheduler(history_path=path)
    assert restarted.add_job("two", "tasks:check", 60).history
    assert not restarted.add_job("one", "tasks:check", 60).history
    restarted.remove_job("two")
    assert not SimpleScheduler(history_path=path).add_job("two", "tasks:check", 60).history


def test_restart_reports_interrupted_execution_without_assuming_completion(tmp_path, monkeypatch):
    from Scheduler.simple_scheduler import SimpleScheduler

    path = tmp_path / "runs.json"
    scheduler = SimpleScheduler(history_path=path)
    scheduler.add_job("job", "tasks:check", 60)

    def inspect_checkpoint(_job):
        restored = SimpleScheduler(history_path=path).add_job("job", "tasks:check", 60)
        assert restored.history[0]["error"] == "Interrupted · outcome unknown"
        assert restored.consecutive_failures == 1
        assert not restored.running

    monkeypatch.setattr(scheduler, "_execute_job", inspect_checkpoint)
    scheduler.run_job("job")
    finished = SimpleScheduler(history_path=path).add_job("job", "tasks:check", 60)
    assert len(finished.history) == 1 and not finished.history[0]["error"]
