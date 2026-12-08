"""Discrete-event SIMULATION of Buildkite agent scheduling.

Nothing in this package talks to Buildkite. Agents, jobs and clocks are
simulated in-process so scheduling behaviour (queues, tags, concurrency
groups, retries, agent loss, job expiry) can be explored deterministically.
"""
