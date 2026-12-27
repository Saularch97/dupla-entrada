"""Shared test setup. Tests must never send traces to Langfuse.

Empty variables win over `.env` and over keys exported in the shell. Without this, a test that
starts the client makes every OpenTelemetry span of the run (the MCP SDK's too) go to the project.
"""

import os

os.environ["LANGFUSE_PUBLIC_KEY"] = ""
os.environ["LANGFUSE_SECRET_KEY"] = ""
