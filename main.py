"""Entrypoint for LangSmith OTel demos.

Usage:
    uv run main.py single-project   # single-project OTel traces + metrics
    uv run main.py multi-project    # multi-project demo with evaluators
    uv run main.py teardown         # clean up multi-project demo
    uv run main.py eval-metrics     # poll evaluator scores → Prometheus
"""

import runpy
import sys

COMMANDS = {
    "single-project": ("scripts/single_project.py", "Single-project OTel traces and metrics"),
    "multi-project": ("scripts/multi_project.py", "Multi-project demo with online evaluators"),
    "teardown": ("scripts/multi_project.py", "Tear down demo projects and evaluators"),
    "eval-metrics": ("scripts/eval_metrics_exporter.py", "Poll evaluator scores to Prometheus"),
}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else None

    if not cmd or cmd in ("-h", "--help"):
        print("Usage: uv run main.py <command>\n")
        print("Commands:")
        for name, (_, desc) in COMMANDS.items():
            print(f"  {name:<16} {desc}")
        sys.exit(0)

    if cmd not in COMMANDS:
        print(f"Unknown command: {cmd}")
        print(f"Available: {', '.join(COMMANDS)}")
        sys.exit(1)

    script = COMMANDS[cmd][0]
    if cmd == "teardown":
        sys.argv = [script, "teardown"]
    else:
        sys.argv = [script] + sys.argv[2:]

    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
