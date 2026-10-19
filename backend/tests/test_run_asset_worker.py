import threading
import unittest
from types import SimpleNamespace

from run_asset_worker import run_bounded_jobs


class BoundedParallelWorkerTests(unittest.TestCase):
    def test_caps_parallel_jobs_and_continues_after_failure(self):
        lock = threading.Lock()
        active = 0
        peak = 0
        next_job = 0

        class Worker:
            def run_one(self, *, job_ids):
                nonlocal active, peak, next_job
                self.assert_job_scope(job_ids)
                with lock:
                    active += 1
                    peak = max(peak, active)
                    next_job += 1
                    job_id = next_job
                threading.Event().wait(0.01)
                with lock:
                    active -= 1
                return SimpleNamespace(
                    status="failed" if job_id == 2 else "completed",
                    job_id=job_id,
                )

            @staticmethod
            def assert_job_scope(job_ids):
                if job_ids != [1, 2, 3, 4]:
                    raise AssertionError("worker received the wrong job scope")

        results = run_bounded_jobs(
            [1, 2, 3, 4],
            max_jobs=4,
            concurrency=2,
            continue_on_failure=True,
            worker_factory=lambda _index: Worker(),
            on_result=lambda _result: None,
        )

        self.assertEqual(len(results), 4)
        self.assertEqual(peak, 2)
        self.assertEqual({result.job_id for result in results}, {1, 2, 3, 4})

    def test_rejects_unbounded_concurrency(self):
        with self.assertRaisesRegex(ValueError, "concurrency"):
            run_bounded_jobs(
                [1], max_jobs=1, concurrency=2, continue_on_failure=False,
                worker_factory=lambda _index: None,
                on_result=lambda _result: None,
            )


if __name__ == "__main__":
    unittest.main()
