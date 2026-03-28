# langsmith-otel-redact

Demonstrates using an OpenTelemetry Collector as a gateway between your LangChain/LangGraph application and LangSmith, enabling PII redaction of traces before they leave your infrastructure.

## Architecture

![Architecture Diagram](diagram.png)

The OTEL Collector sits between your application and LangSmith, acting as a gateway that:
1. **Receives** OTLP/HTTP traces from your application on `:4318`
2. **Redacts** PII (email, phone, SSN, credit card) from `gen_ai.prompt` and `gen_ai.completion` attributes
3. **Exports** sanitized traces to the LangSmith API via OTLP/HTTP

## Methods

Two example methods are provided, both using the same collector gateway architecture:

### Method 1 — Simple Chain (`method-1/`)

A basic LangChain prompt + LLM chain with explicit OTEL instrumentation in Python code (manual `TracerProvider` and `BatchSpanProcessor` setup).

### Method 2 — Agent with Tools (`method-2/`)

A LangChain agent with `@tool`-decorated functions, using environment-variable-driven OTEL configuration (`OTEL_EXPORTER_OTLP_ENDPOINT`).

## Prerequisites

- [uv](https://docs.astral.sh/uv/)
- [Docker](https://docs.docker.com/get-docker/) and Docker Compose
- An OpenAI API key
- A LangSmith API key

## Setup

Set the following environment variables:

```
LANGSMITH_OTEL_ENABLED="true"
LANGSMITH_TRACING="true"
LANGSMITH_OTEL_ONLY="true"
LANGSMITH_API_KEY="<your-langsmith-api-key>"
LANGSMITH_PROJECT="<your-langsmith-project>"
OPENAI_API_KEY="<your-openai-api-key>"
```

The `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` variables are passed through to the OTEL Collector container via docker-compose, where they are used in the export headers when forwarding traces to LangSmith.

## Running

### Start the collector

From either `method-1/` or `method-2/`:

```sh
docker compose up
```

### Install dependencies

```sh
uv sync
```

### Run the application

```sh
# Method 1
uv run method-1/tracing-1.py

# Method 2
uv run method-2/tracing-2.py
```

Traces are sent via OTLP/HTTP to the collector, which redacts PII and forwards the sanitized traces to LangSmith.
