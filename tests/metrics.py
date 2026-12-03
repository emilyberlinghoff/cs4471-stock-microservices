"""Summarize correctness and latency for verification workloads."""

import json
import math
import os
import platform
import statistics


def environment():
    return {"os": platform.platform(), "python": platform.python_version(),
            "cpu": os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor(),
            "logical_cpus": os.cpu_count()}


def report(workload, samples, elapsed, *, deadline=None, **workload_details):
    durations = sorted(duration for duration, _ in samples)
    total = len(durations)
    successful = sum(success for _, success in samples)
    metrics = {
        "workload": workload, **workload_details, "requests": total, "successful": successful,
        "failed": total - successful, "success_pct": 100 * successful / total, "elapsed_s": elapsed,
        "mean_ms": statistics.mean(durations) * 1000, "median_ms": statistics.median(durations) * 1000,
        "p95_ms": durations[math.ceil(0.95 * total) - 1] * 1000, "max_ms": durations[-1] * 1000,
        "throughput_rps": total / elapsed,
    }
    if deadline is not None:
        within = sum(duration <= deadline for duration in durations)
        metrics.update(deadline_s=deadline, within_deadline=within, within_deadline_pct=100 * within / total)
    print(json.dumps(metrics), flush=True)
    return metrics
