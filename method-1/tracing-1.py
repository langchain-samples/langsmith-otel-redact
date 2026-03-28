"""Simple demo: LangChain traces → OTel Collector (redacts PII) → LangSmith."""

import os

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)

os.environ.setdefault("LANGSMITH_OTEL_ENABLED", "true")
os.environ.setdefault("LANGSMITH_TRACING", "true")
os.environ.setdefault("LANGSMITH_OTEL_ONLY", "true")
os.environ.setdefault("LANGSMITH_PROJECT", "langsmith-otel")

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

project_name = os.environ["LANGSMITH_PROJECT"]

provider = TracerProvider()
provider.add_span_processor(
    BatchSpanProcessor(
        OTLPSpanExporter(
            endpoint="http://localhost:4318/v1/traces",
            headers={"Langsmith-Project": project_name},
        )
    )
)
trace.set_tracer_provider(provider)

chain = ChatPromptTemplate.from_template("Tell me a joke about {topic}") | ChatOpenAI()

for topic in ["programming", "python", "databases", "kubernetes", "machine learning"]:
    print(f"Asking about {topic}...")
    result = chain.invoke({"topic": topic})
    print(f"  {result.content[:100]}\n")

provider.force_flush()
provider.shutdown()
print("Done! Traces sent through OTel collector (with PII redaction) to LangSmith.")
