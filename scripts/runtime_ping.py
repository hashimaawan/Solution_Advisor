"""Feature 11: check the deployed AgentCore Runtime answers.   python scripts\\runtime_ping.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from services import runtime_client  # noqa: E402

print(runtime_client.ping())
