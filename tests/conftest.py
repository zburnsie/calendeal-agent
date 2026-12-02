"""Shared test setup."""
import os

# Tests never send LangSmith traces, even if a teammate's shell or .env turns tracing on.
# Set before any test imports app code (load_dotenv doesn't override an existing variable).
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
