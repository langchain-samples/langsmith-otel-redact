import os
import random
import time

from dotenv import load_dotenv

load_dotenv()

# Ensure LangSmith exports traces via OTel to the collector
os.environ.setdefault("LANGSMITH_OTEL_ENABLED", "true")
os.environ.setdefault("LANGSMITH_TRACING", "true")
os.environ.setdefault("LANGSMITH_OTEL_ONLY", "true")
os.environ.setdefault("LANGSMITH_PROJECT", "langsmith-otel")

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

project_name = os.environ.get("LANGSMITH_PROJECT", "langsmith-otel")

# Traces — pass Langsmith-Project header so the collector can forward it
trace_provider = TracerProvider()
otlp_trace_exporter = OTLPSpanExporter(
    endpoint="http://localhost:4318/v1/traces",
    headers={"Langsmith-Project": project_name},
)
trace_provider.add_span_processor(BatchSpanProcessor(otlp_trace_exporter))
trace.set_tracer_provider(trace_provider)

# Metrics
otlp_metric_exporter = OTLPMetricExporter(endpoint="http://localhost:4318/v1/metrics")
metric_reader = PeriodicExportingMetricReader(otlp_metric_exporter, export_interval_millis=5000)
meter_provider = MeterProvider(metric_readers=[metric_reader])
metrics.set_meter_provider(meter_provider)

meter = metrics.get_meter("langchain.tokens")
input_token_counter = meter.create_counter(
    "langchain.tokens.input",
    description="Number of input tokens used",
    unit="token",
)
output_token_counter = meter.create_counter(
    "langchain.tokens.output",
    description="Number of output tokens used",
    unit="token",
)
total_token_counter = meter.create_counter(
    "langchain.tokens.total",
    description="Total tokens used",
    unit="token",
)

feedback_meter = metrics.get_meter("langchain.feedback")
thumbs_up_counter = feedback_meter.create_counter(
    "langchain.feedback.thumbs_up",
    description="Number of thumbs up feedback",
)
thumbs_down_counter = feedback_meter.create_counter(
    "langchain.feedback.thumbs_down",
    description="Number of thumbs down feedback",
)
feedback_total_counter = feedback_meter.create_counter(
    "langchain.feedback.total",
    description="Total feedback count",
)

prompt = ChatPromptTemplate.from_template("Tell me a joke about {topic}")
model = ChatOpenAI()
chain = prompt | model

topics = ["programming", "python", "databases", "kubernetes", "machine learning"]

for idx in range(10):
    for i, topic in enumerate(topics):
        print(f"[{i+1}/{len(topics)}] Asking about {topic}...")
        result = chain.invoke({"topic": topic})
        print(f"  → {result.content[:80]}...")

        # Extract token usage from response metadata and emit as metrics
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

        # Simulate user feedback: 70% thumbs up, 30% thumbs down
        feedback_total_counter.add(1, attrs)
        if random.random() < 0.7:
            thumbs_up_counter.add(1, attrs)
            print(f"  👍 Feedback: thumbs up")
        else:
            thumbs_down_counter.add(1, attrs)
            print(f"  👎 Feedback: thumbs down")

        time.sleep(1)

trace_provider.force_flush()
trace_provider.shutdown()
meter_provider.force_flush()
meter_provider.shutdown()
print("\nDone! View metrics at http://localhost:3000")
