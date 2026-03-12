"""Poll LangSmith for online evaluator feedback and export as OTel metrics.

Supports multiple projects. By default polls all three demo projects.
Override with: LANGSMITH_POLL_PROJECTS="project1,project2" uv run feedback_poller.py
"""

import os
import time

from dotenv import load_dotenv
from langsmith import Client
from opentelemetry import metrics
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

load_dotenv()

POLL_INTERVAL = 30  # seconds
DEFAULT_PROJECTS = ["langsmith-otel", "otel-demo-jokes", "otel-demo-qa"]
PROJECT_NAMES = os.environ.get("LANGSMITH_POLL_PROJECTS", ",".join(DEFAULT_PROJECTS)).split(",")
PROJECT_NAMES = [p.strip() for p in PROJECT_NAMES if p.strip()]

# OTel Metrics setup
otlp_metric_exporter = OTLPMetricExporter(endpoint="http://localhost:4318/v1/metrics")
metric_reader = PeriodicExportingMetricReader(otlp_metric_exporter, export_interval_millis=5000)
meter_provider = MeterProvider(metric_readers=[metric_reader])
metrics.set_meter_provider(meter_provider)

meter = metrics.get_meter("langchain.feedback")
evaluator_score_gauge = meter.create_gauge(
    "langchain.feedback.evaluator_score",
    description="Online evaluator score from LangSmith",
)
evaluator_count_gauge = meter.create_gauge(
    "langchain.feedback.evaluator_count",
    description="Number of evaluations from LangSmith online evaluators",
)

ls_client = Client()


def poll_feedback(project_name: str):
    """Fetch feedback_stats from LangSmith and emit as OTel gauge metrics."""
    try:
        project = ls_client.read_project(project_name=project_name, include_stats=True)
    except Exception as e:
        print(f"  [{project_name}] Error: {e}")
        return

    feedback_stats = getattr(project, "feedback_stats", None)
    if not feedback_stats:
        print(f"  [{project_name}] No feedback stats yet")
        return

    for key, stats in feedback_stats.items():
        score = (stats.get("avg") or 0.0) if isinstance(stats, dict) else 0.0
        count = (stats.get("n") or 0) if isinstance(stats, dict) else 0

        metric_attrs = {
            "langsmith.metadata.LANGSMITH_PROJECT": project_name,
            "feedback_key": key,
        }
        evaluator_score_gauge.set(score, metric_attrs)
        evaluator_count_gauge.set(count, metric_attrs)
        print(f"  [{project_name}] {key}: score={score:.3f}, count={count}")


if __name__ == "__main__":
    print(f"Polling {len(PROJECT_NAMES)} projects every {POLL_INTERVAL}s:")
    for p in PROJECT_NAMES:
        print(f"  - {p}")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            print(f"[{time.strftime('%H:%M:%S')}] Polling feedback stats...")
            for project_name in PROJECT_NAMES:
                poll_feedback(project_name)
            print()
            time.sleep(POLL_INTERVAL)
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        meter_provider.force_flush()
        meter_provider.shutdown()
        print("Done.")
