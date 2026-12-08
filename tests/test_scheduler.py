"""Tests for the agent-scheduling simulation (simulator/)."""

import unittest

from tests.helpers import REPO_ROOT  # noqa: F401  (sets sys.path)

from generate_pipeline import Config, generate
from simulator.__main__ import fleet, run
from simulator.agent_scheduler import Simulation
from simulator.metrics import summarize
from simulator.model import Agent, AgentFailure, FailurePlan, JobFailure
from simulator.pipeline_loader import load_pipeline

RETRY = {"automatic": [{"exit_status": -1, "limit": 2}, {"exit_status": 75, "limit": 2}]}


def cmd(key, queue="q", **extra):
    return {"label": key, "key": key, "command": "x", "agents": {"queue": queue},
            "timeout_in_minutes": 10, **extra}


def simulate(steps, agents, durations=None, failures=None):
    jobs = load_pipeline({"steps": steps}, durations or {})
    return Simulation(jobs, agents, failures).run()


def job(sim, key):
    return sim.jobs[f"b0:{key}"]


class LoaderTest(unittest.TestCase):
    def test_generated_pipeline_expands_matrix_parallelism_and_groups(self):
        jobs = load_pipeline(generate(Config(branch="main", trigger_slug="x")))
        ids = [j.id.split(":", 1)[1] for j in jobs]
        self.assertEqual(len([i for i in ids if i.startswith("test-matrix(")]), 7)
        self.assertIn("tooling-tests#1", ids)
        self.assertIn("tooling-tests#2", ids)
        self.assertEqual(len(jobs), 24)
        matrix_job = next(j for j in jobs if j.id.endswith("test-matrix(cpp,unit,default)"))
        self.assertEqual(sorted(d.job_id for d in matrix_job.deps),
                         ["b0:build-cpp", "b0:build-java", "b0:build-python"])

    def test_wait_creates_barrier(self):
        jobs = load_pipeline({"steps": [cmd("a"), cmd("b"), {"wait": None}, cmd("c")]})
        c = next(j for j in jobs if j.step_key == "c")
        self.assertEqual(sorted(d.job_id for d in c.deps), ["b0:a", "b0:b"])
        self.assertFalse(any(d.allow_failure for d in c.deps))

    def test_matrix_adjustment_skip(self):
        step = cmd("m", matrix={"setup": {"x": [1, 2], "y": ["a"]},
                                "adjustments": [{"with": {"x": 2, "y": "a"}, "skip": True}]})
        self.assertEqual(len(load_pipeline({"steps": [step]})), 1)


class SchedulingTest(unittest.TestCase):
    def test_independent_jobs_run_in_parallel_on_separate_agents(self):
        sim = simulate([cmd("a"), cmd("b")], [Agent("a1", {"queue": "q"}), Agent("a2", {"queue": "q"})],
                       {"a": 10, "b": 10})
        self.assertEqual(job(sim, "a").started_at, 0)
        self.assertEqual(job(sim, "b").started_at, 0)
        self.assertNotEqual(job(sim, "a").agent, job(sim, "b").agent)
        self.assertEqual(summarize(sim)["makespan_seconds"], 10)

    def test_single_agent_serialises_and_jobs_wait(self):
        sim = simulate([cmd("a"), cmd("b")], [Agent("a1", {"queue": "q"})], {"a": 10, "b": 10})
        self.assertEqual(job(sim, "b").wait_seconds, 10)
        self.assertEqual(summarize(sim)["makespan_seconds"], 20)

    def test_queue_and_tag_matching(self):
        steps = [cmd("linux", agents={"queue": "q", "os": "linux"}), cmd("mac", agents={"queue": "q", "os": "macos"})]
        agents = [Agent("l", {"queue": "q", "os": "linux"}), Agent("m", {"queue": "q", "os": "macos"})]
        sim = simulate(steps, agents)
        self.assertEqual(job(sim, "linux").agent, "l")
        self.assertEqual(job(sim, "mac").agent, "m")

    def test_dependencies_are_respected(self):
        sim = simulate([cmd("a"), cmd("b", depends_on="a")],
                       [Agent("a1", {"queue": "q"}), Agent("a2", {"queue": "q"})], {"a": 7, "b": 3})
        self.assertEqual(job(sim, "b").started_at, 7)

    def test_concurrency_group_limit_and_fifo_order(self):
        steps = [cmd(k, concurrency_group="g", concurrency=1) for k in ("r1", "r2", "r3")]
        agents = [Agent(f"a{i}", {"queue": "q"}) for i in range(3)]
        sim = simulate(steps, agents, {"r1": 5, "r2": 5, "r3": 5})
        self.assertEqual(sim.max_in_group["g"], 1)
        starts = [job(sim, k).started_at for k in ("r1", "r2", "r3")]
        self.assertEqual(starts, [0, 5, 10])

    def test_priority_dispatches_first(self):
        steps = [cmd("low"), cmd("high", priority=5)]
        sim = simulate(steps, [Agent("a1", {"queue": "q"})], {"low": 5, "high": 5})
        self.assertEqual(job(sim, "high").started_at, 0)

    def test_block_steps_need_no_agent(self):
        steps = [{"block": "ok?", "key": "gate"}, cmd("after", depends_on="gate")]
        sim = simulate(steps, [Agent("a1", {"queue": "q"})], {"gate": 30})
        self.assertIsNone(job(sim, "gate").agent)
        self.assertEqual(job(sim, "after").started_at, 30)

    def test_simulation_is_deterministic(self):
        pipeline = generate(Config(branch="main", trigger_slug="x"))
        a, b = run(pipeline, fleet(2, 2, 1)), run(pipeline, fleet(2, 2, 1))
        self.assertEqual(a.log, b.log)

    def test_more_agents_reduce_waiting(self):
        pipeline = generate(Config(branch="main"))
        small = summarize(run(pipeline, fleet(1, 1, 1)))
        large = summarize(run(pipeline, fleet(4, 4, 1)))
        self.assertLess(large["makespan_seconds"], small["makespan_seconds"])
        self.assertLess(large["avg_wait_seconds"], small["avg_wait_seconds"])


class FailureSimulationTest(unittest.TestCase):
    def test_transient_failure_is_retried(self):
        sim = simulate([cmd("a", retry=RETRY)], [Agent("a1", {"queue": "q"})], {"a": 10},
                       FailurePlan(jobs=[JobFailure("a", 75, attempts=(1,))]))
        self.assertEqual(job(sim, "a").state, "passed")
        self.assertEqual([att["exit"] for att in job(sim, "a").attempts], [75, 0])

    def test_retry_limit_is_bounded(self):
        sim = simulate([cmd("a", retry=RETRY)], [Agent("a1", {"queue": "q"})], {"a": 10},
                       FailurePlan(jobs=[JobFailure("a", 75, attempts=(1, 2, 3, 4))]))
        self.assertEqual(job(sim, "a").state, "failed")
        self.assertEqual(len(job(sim, "a").attempts), 3)   # 1 run + limit 2

    def test_code_defect_is_not_retried_and_breaks_dependents(self):
        steps = [cmd("a", retry=RETRY), cmd("b", depends_on="a"), {"wait": None, "continue_on_failure": True},
                 cmd("report")]
        sim = simulate(steps, [Agent("a1", {"queue": "q"})], {"a": 10},
                       FailurePlan(jobs=[JobFailure("a", 3, attempts=(1, 2, 3))]))
        self.assertEqual((job(sim, "a").state, len(job(sim, "a").attempts)), ("failed", 1))
        self.assertEqual(job(sim, "b").state, "broken")
        self.assertEqual(job(sim, "report").state, "passed")

    def test_soft_fail_does_not_block_dependents(self):
        steps = [cmd("a", soft_fail=True), cmd("b", depends_on="a")]
        sim = simulate(steps, [Agent("a1", {"queue": "q"})], {}, FailurePlan(jobs=[JobFailure("a", 1)]))
        self.assertEqual(job(sim, "a").state, "soft_failed")
        self.assertEqual(job(sim, "b").state, "passed")

    def test_agent_lost_job_retried_elsewhere(self):
        agents = [Agent("a1", {"queue": "q"}), Agent("a2", {"queue": "q"})]
        steps = [cmd("long", retry=RETRY), cmd("short")]
        sim = simulate(steps, agents, {"long": 100, "short": 5},
                       FailurePlan(agents=[AgentFailure("a1", at=10)]))
        long_job = job(sim, "long")
        self.assertEqual(long_job.state, "passed")
        self.assertEqual([a["exit"] for a in long_job.attempts], [-1, 0])
        self.assertEqual(long_job.attempts[1]["agent"], "a2")

    def test_job_without_any_matching_agent_expires(self):
        sim = simulate([cmd("a", queue="missing")], [Agent("a1", {"queue": "q"})])
        self.assertEqual(job(sim, "a").state, "expired")

    def test_job_waits_for_rejoining_agent_instead_of_expiring(self):
        plan = FailurePlan(agents=[AgentFailure("a1", at=0, rejoin_at=50)])
        sim = simulate([cmd("a")], [Agent("a1", {"queue": "q"})], {"a": 5}, plan)
        self.assertEqual(job(sim, "a").state, "passed")
        self.assertEqual(job(sim, "a").started_at, 50)

    def test_timeout_cancels_job(self):
        sim = simulate([cmd("a", timeout_in_minutes=1, retry=RETRY)], [Agent("a1", {"queue": "q"})], {"a": 600})
        self.assertEqual(job(sim, "a").state, "timed_out")
        self.assertEqual(job(sim, "a").finished_at, 60)


if __name__ == "__main__":
    unittest.main()
