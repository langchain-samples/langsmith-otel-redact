"""Simple demo: LangChain agent traces → OTel Collector (redacts PII) → LangSmith."""

import os

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)

os.environ.setdefault("LANGSMITH_OTEL_ENABLED", "true")
os.environ.setdefault("LANGSMITH_TRACING", "true")
os.environ.setdefault("LANGSMITH_OTEL_ONLY", "true")
os.environ.setdefault("LANGSMITH_PROJECT", "langsmith-otel")
os.environ.setdefault("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")

from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI


@tool
def tell_joke(topic: str) -> str:
    llm = ChatOpenAI()
    response = llm.invoke(f"Tell me a short, funny joke about {topic}.")
    return response.content


agent = create_agent(
    model=ChatOpenAI(),
    tools=[tell_joke],
    system_prompt="You are a comedy assistant. When the user asks for jokes, use the tell_joke tool for each topic.",
)

topics = ["programming", "python", "databases", "kubernetes", "machine learning"]

result = agent.invoke(
    {"messages": [{"role": "user", "content": f"Tell me jokes about these topics: {', '.join(topics)}"}]}
)

print(result["messages"][-1].content)
