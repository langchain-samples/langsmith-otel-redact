"""Set up two LangSmith projects with simple agents and online evaluators.

Usage:
    uv run scripts/setup_demo.py           # setup + run traces
    uv run scripts/setup_demo.py teardown  # clean up projects + evaluators

Flow:
1. Teardown any previous demo projects (clean slate)
2. Auto-create projects by sending an init trace via @traceable
3. Attach online evaluators (code + LLM judge)
4. Run simple agents → traces land in the correct projects
5. Evaluators score traces asynchronously
6. Use `uv run scripts/feedback_poller.py` to export scores to Prometheus
"""

import os
import random
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv()

# Use native LangSmith SDK for tracing (not OTel) so that @traceable
# can auto-create projects by sending an init trace with project_name.
os.environ["LANGSMITH_OTEL_ENABLED"] = "false"
os.environ["LANGSMITH_OTEL_ONLY"] = "false"
os.environ["LANGSMITH_TRACING"] = "true"

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tracers import LangChainTracer
from langchain_openai import ChatOpenAI
from langsmith import traceable
from opentelemetry import metrics
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
LANGSMITH_API_URL = os.getenv("LANGSMITH_API_URL", "https://api.smith.langchain.com")
LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY")

DEMO_PROJECTS = ["otel-demo-jokes", "otel-demo-qa"]

PROJECTS = {
    "otel-demo-jokes": {
        "prompt": "Tell me a short, funny joke about {topic}",
        "topics": ["programming", "python", "databases", "kubernetes", "machine learning"],
    },
    "otel-demo-qa": {
        "prompt": "Give a concise 2-sentence explanation of {topic}",
        "topics": ["REST APIs", "Docker containers", "git branching", "SQL joins", "recursion"],
    },
}

NUM_ROUNDS = 3


def auth_headers():
    return {"x-api-key": LANGSMITH_API_KEY, "Content-Type": "application/json"}


# ---------------------------------------------------------------------------
# LangSmith API helpers
# ---------------------------------------------------------------------------
def get_project_id(name: str) -> str | None:
    resp = requests.get(f"{LANGSMITH_API_URL}/sessions", headers=auth_headers(), params={"name": name}, timeout=30)
    if resp.ok:
        for p in resp.json():
            if p.get("name") == name:
                return p["id"]
    return None


def delete_project(project_id: str, name: str) -> None:
    resp = requests.delete(f"{LANGSMITH_API_URL}/sessions/{project_id}", headers=auth_headers(), timeout=30)
    if resp.status_code < 300:
        print(f"  Deleted project '{name}'")
    else:
        print(f"  Failed to delete '{name}': {resp.status_code}")


def list_evaluators(session_id: str) -> list:
    resp = requests.get(
        f"{LANGSMITH_API_URL}/api/v1/runs/rules",
        headers=auth_headers(),
        params={"session_id": session_id},
        timeout=30,
    )
    if resp.ok:
        return [e for e in resp.json() if e.get("session_id") == session_id]
    return []


def delete_evaluator(rule_id: str, name: str) -> None:
    resp = requests.delete(f"{LANGSMITH_API_URL}/runs/rules/{rule_id}", headers=auth_headers(), timeout=30)
    if resp.status_code < 300:
        print(f"    Deleted evaluator '{name}'")
    else:
        print(f"    Failed to delete evaluator '{name}': {resp.status_code}")


def create_code_evaluator(name: str, session_id: str, code: str) -> None:
    body = {
        "display_name": name,
        "session_id": session_id,
        "sampling_rate": 1.0,
        "is_enabled": True,
        "filter": "eq(is_root, true)",
        "code_evaluators": [{"code": code, "language": "python"}],
    }
    resp = requests.post(f"{LANGSMITH_API_URL}/runs/rules", headers=auth_headers(), json=body, timeout=30)
    if resp.status_code >= 300:
        print(f"    Failed to create '{name}': {resp.status_code} {resp.text[:100]}")
    else:
        print(f"    Created code evaluator '{name}'")


def create_judge_evaluator(name: str, session_id: str, prompt_messages: list, score_type: str = "boolean") -> None:
    body = {
        "display_name": name,
        "evaluator_version": 3,
        "session_id": session_id,
        "sampling_rate": 1.0,
        "is_enabled": True,
        "filter": "eq(is_root, true)",
        "evaluators": [{
            "structured": {
                "model": {
                    "lc": 1, "type": "constructor",
                    "id": ["langchain", "chat_models", "openai", "ChatOpenAI"],
                    "kwargs": {
                        "temperature": 1,
                        "model": "gpt-4o-mini",
                        "openai_api_key": {"id": ["OPENAI_API_KEY"], "lc": 1, "type": "secret"},
                    },
                },
                "schema": {
                    "title": "extract",
                    "description": "Extract evaluation score.",
                    "type": "object",
                    "properties": {
                        name: {"type": score_type, "description": f"Score for {name}"},
                        "comment": {"type": "string", "description": "Reasoning"},
                    },
                    "required": [name, "comment"],
                },
                "template_format": "mustache",
                "variable_mapping": {"input": "input", "output": "output"},
                "prompt": prompt_messages,
            }
        }],
    }
    resp = requests.post(f"{LANGSMITH_API_URL}/runs/rules", headers=auth_headers(), json=body, timeout=30)
    if resp.status_code >= 300:
        print(f"    Failed to create '{name}': {resp.status_code} {resp.text[:100]}")
    else:
        print(f"    Created LLM judge evaluator '{name}'")


def create_project_via_trace(project_name: str) -> str:
    """Auto-create a project by sending an init trace, then poll until it appears."""

    @traceable(project_name=project_name)
    def _init_trace():
        return f"Initializing project {project_name}"

    _init_trace()

    deadline = time.time() + 30
    while time.time() < deadline:
        pid = get_project_id(project_name)
        if pid:
            return pid
        time.sleep(1)
    raise RuntimeError(f"Project '{project_name}' did not appear within 30s")


# ---------------------------------------------------------------------------
# Teardown
# ---------------------------------------------------------------------------
def teardown():
    """Remove demo projects and their evaluators."""
    print("Tearing down demo projects...")
    for name in DEMO_PROJECTS:
        pid = get_project_id(name)
        if not pid:
            print(f"  Project '{name}' not found. Skipping.")
            continue
        # Delete evaluators first
        for ev in list_evaluators(pid):
            delete_evaluator(ev["id"], ev.get("display_name", "unknown"))
        delete_project(pid, name)
    print("Teardown complete.\n")


# ---------------------------------------------------------------------------
# Evaluator definitions
# ---------------------------------------------------------------------------
RESPONSE_QUALITY_CODE = '''def perform_eval(run):
    """Check that the response is non-empty and between 10-2000 chars."""
    output = run.get("outputs", {})
    content = ""
    if isinstance(output, dict):
        # LangChain chain output: {"output": {"content": "...", "type": "ai"}}
        inner = output.get("output", "")
        if isinstance(inner, dict):
            content = inner.get("content", "")
        elif isinstance(inner, str):
            content = inner
        # Fallback: check messages list
        if not content:
            messages = output.get("messages", [])
            for msg in reversed(messages):
                c = msg.get("content", "") if isinstance(msg, dict) else ""
                if c:
                    content = c
                    break
    else:
        content = str(output)
    length = len(content)
    return {"response_quality": length >= 10 and length <= 2000}
'''

HELPFULNESS_PROMPT = [
    ["system", "You are an expert evaluator. Assess whether the AI assistant's response is helpful, accurate, and well-structured."],
    ["human", "User input: {{input}}\n\nAssistant response: {{output}}\n\nIs the response helpful? Answer true or false."],
]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "teardown":
        teardown()
        sys.exit(0)

    # ---- OTel metrics (feedback counters still go through the collector) ----
    otlp_metric_exporter = OTLPMetricExporter(endpoint="http://localhost:4318/v1/metrics")
    metric_reader = PeriodicExportingMetricReader(otlp_metric_exporter, export_interval_millis=5000)
    meter_provider = MeterProvider(metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)

    meter = metrics.get_meter("langchain.feedback")
    thumbs_up_counter = meter.create_counter("langchain.feedback.thumbs_up")
    thumbs_down_counter = meter.create_counter("langchain.feedback.thumbs_down")
    feedback_total_counter = meter.create_counter("langchain.feedback.total")

    token_meter = metrics.get_meter("langchain.tokens")
    input_token_counter = token_meter.create_counter("langchain.tokens.input", unit="token")
    output_token_counter = token_meter.create_counter("langchain.tokens.output", unit="token")
    total_token_counter = token_meter.create_counter("langchain.tokens.total", unit="token")

    # ---- Step 1: Clean slate ----
    print("=" * 60)
    print("Step 1: Cleaning up previous demo projects")
    print("=" * 60)
    teardown()

    # ---- Step 2: Create projects via init trace ----
    print("=" * 60)
    print("Step 2: Creating projects (via @traceable init trace)")
    print("=" * 60)
    project_ids = {}
    for name in DEMO_PROJECTS:
        project_ids[name] = create_project_via_trace(name)
        print(f"  Created '{name}' (id={project_ids[name]})")

    # ---- Step 3: Create evaluators ----
    print("\n" + "=" * 60)
    print("Step 3: Creating online evaluators")
    print("=" * 60)
    for name, pid in project_ids.items():
        print(f"\n  [{name}]")
        create_code_evaluator("response_quality", pid, RESPONSE_QUALITY_CODE)
        create_judge_evaluator("helpfulness", pid, HELPFULNESS_PROMPT, score_type="boolean")

    # ---- Step 4: Run agents ----
    print("\n" + "=" * 60)
    print("Step 4: Running agents (traces go to LangSmith via native SDK)")
    print("=" * 60)

    model = ChatOpenAI(model="gpt-4o-mini")

    for project_name, config in PROJECTS.items():
        os.environ["LANGSMITH_PROJECT"] = project_name
        chain = ChatPromptTemplate.from_template(config["prompt"]) | model
        tracer = LangChainTracer(project_name=project_name)

        print(f"\n  [{project_name}]")
        for round_idx in range(NUM_ROUNDS):
            for i, topic in enumerate(config["topics"]):
                print(f"    Round {round_idx+1}/{NUM_ROUNDS} [{i+1}/{len(config['topics'])}] {topic}...")
                result = chain.invoke({"topic": topic}, config={"callbacks": [tracer]})
                print(f"      -> {result.content[:60]}...")

                usage = result.response_metadata.get("token_usage", {})
                attrs = {
                    "gen_ai.system": "openai",
                    "gen_ai.request.model": result.response_metadata.get("model_name", "unknown"),
                    "langsmith.metadata.LANGSMITH_PROJECT": project_name,
                }
                if usage:
                    input_token_counter.add(usage.get("prompt_tokens", 0), attrs)
                    output_token_counter.add(usage.get("completion_tokens", 0), attrs)
                    total_token_counter.add(usage.get("total_tokens", 0), attrs)

                feedback_total_counter.add(1, attrs)
                if random.random() < 0.7:
                    thumbs_up_counter.add(1, attrs)
                else:
                    thumbs_down_counter.add(1, attrs)

                time.sleep(0.5)

    # ---- Done ----
    print("\n" + "=" * 60)
    print("Step 5: Flushing traces and metrics")
    print("=" * 60)
    # Flush LangSmith SDK traces (background thread)
    from langsmith import Client
    ls_client = Client()
    ls_client.flush()
    print("  LangSmith traces flushed.")

    meter_provider.force_flush()
    meter_provider.shutdown()
    print("  OTel metrics flushed.")

    print(f"\nDone! Sent traces to {len(PROJECTS)} projects.")
    print("Online evaluators will score traces asynchronously (1-2 min).")
    print("\nNext steps:")
    print("  1. uv run main.py eval-metrics           # export evaluator scores to Prometheus")
    print("  2. http://localhost:3000                 # Grafana dashboard")
    print("  3. uv run main.py teardown               # clean up when done")
