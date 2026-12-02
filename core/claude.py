"""Headers for calls to the Claude API (Ritu and the CIBIL report reader).

An API key made at organisation level (not inside a workspace) is only
accepted with an `anthropic-workspace-id` header saying which workspace to
use. Set ANTHROPIC_WORKSPACE_ID to that workspace's ID (Claude Console ->
Settings -> Workspaces), or use a key created inside a workspace instead.
"""
import os


def headers():
    h = {
        "x-api-key": os.environ["ANTHROPIC_API_KEY"],
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    workspace = (os.getenv("ANTHROPIC_WORKSPACE_ID") or "").strip()
    if workspace:
        h["anthropic-workspace-id"] = workspace
    return h
