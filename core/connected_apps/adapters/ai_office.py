"""Native Connected App adapter for a local AI Office FastAPI instance."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
import time
from typing import Any

from core.connected_apps.native import NativeAppAdapter, NativeAppDescriptor, NativeTool


def _schema(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


class AIOfficeAdapter(NativeAppAdapter):
    """Connect JARVIS to one locally hosted AI Office instance.

    Configure AI_OFFICE_BASE_URL (default: http://127.0.0.1:8000).
    AI Office currently has no API-key authentication; keep it bound to localhost.
    """

    descriptor = NativeAppDescriptor(
        id="ai_office",
        name="AI Office",
        description="Submit work to an AI Office, start its workflow, and inspect task results.",
        category="productivity",
        icon="building-2",
        auth_provider="none",
        scopes=("tasks:read", "tasks:write"),
    )
    tools = (
        NativeTool(
            "ai_office_health",
            "Check whether the configured AI Office server is healthy.",
            _schema({}),
        ),
        NativeTool(
            "ai_office_get_run",
            "Get the status and result summary of an AI Office workflow run.",
            _schema({"run_id": {"type": "integer", "minimum": 1}}, ("run_id",)),
        ),
        NativeTool(
            "ai_office_get_task",
            "Get an AI Office task, including its final report when available.",
            _schema({"task_id": {"type": "integer", "minimum": 1}}, ("task_id",)),
        ),
        NativeTool(
            "ai_office_get_events",
            "Get the event history for an AI Office task.",
            _schema({"task_id": {"type": "integer", "minimum": 1}}, ("task_id",)),
        ),
        NativeTool(
            "ai_office_get_children",
            "List the subtasks of an AI Office task.",
            _schema({"task_id": {"type": "integer", "minimum": 1}}, ("task_id",)),
        ),
        NativeTool(
            "ai_office_delegate_task",
            "Create a task in AI Office and enqueue its workflow in one confirmed action. Returns task_id and run_id for monitoring.",
            _schema({"request": {"type": "string", "minLength": 1, "maxLength": 12000}}, ("request",)),
            read_only=False,
            requires_confirmation=True,
        ),
        NativeTool(
            "ai_office_wait_for_result",
            "Wait up to 45 seconds for an AI Office run to finish, then return its status and task report. Repeat with the same IDs if it is still running.",
            _schema({
                "task_id": {"type": "integer", "minimum": 1},
                "run_id": {"type": "integer", "minimum": 1},
            }, ("task_id", "run_id")),
            read_only=True,
        ),
        NativeTool(
            "ai_office_submit_task",
            "Create and plan a task in AI Office without starting it. Requires user confirmation.",
            _schema({"request": {"type": "string", "minLength": 1, "maxLength": 12000}}, ("request",)),
            read_only=False,
            requires_confirmation=True,
        ),
        NativeTool(
            "ai_office_start_run",
            "Start execution of an already-created AI Office task. Requires user confirmation.",
            _schema({"task_id": {"type": "integer", "minimum": 1}}, ("task_id",)),
            read_only=False,
            requires_confirmation=True,
        ),
    )

    def _base_url(self) -> str:
        value = os.environ.get("AI_OFFICE_BASE_URL", "http://127.0.0.1:8000").strip()
        parsed = urllib.parse.urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("AI_OFFICE_BASE_URL must be a valid HTTP(S) base URL")
        return value.rstrip("/")

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None):
        if not path.startswith("/") or ".." in path.split("/"):
            raise ValueError("Invalid AI Office API path")
        url = self._base_url() + path
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json", "User-Agent": "JARVIS-AI-Office-Connector"}
        api_key = os.environ.get("AI_OFFICE_API_KEY", "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                raw = response.read(1_000_000)
                return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise PermissionError(f"AI Office authorization failed (HTTP {exc.code})") from None
            if exc.code == 404:
                raise LookupError("AI Office task or run was not found") from None
            raise RuntimeError(f"AI Office API returned HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"AI Office connection failed: {type(exc).__name__}") from None

    def execute(self, connection_id: str, tool_name: str, arguments: dict[str, Any]):
        args = dict(arguments or {})
        if tool_name == "ai_office_health":
            return self._request("GET", "/health")
        if tool_name == "ai_office_get_run":
            return self._request("GET", f"/ai/runs/{int(args['run_id'])}")
        if tool_name == "ai_office_get_task":
            return self._request("GET", f"/tasks/{int(args['task_id'])}")
        if tool_name == "ai_office_get_events":
            return self._request("GET", f"/tasks/{int(args['task_id'])}/events")
        if tool_name == "ai_office_get_children":
            return self._request("GET", f"/tasks/{int(args['task_id'])}/children")
        if tool_name == "ai_office_submit_task":
            return self._request("POST", "/ai/tasks/execute", {"request": args["request"]})
        if tool_name == "ai_office_delegate_task":
            # This is one user-confirmed side-effect: create the plan, then
            # enqueue exactly the task returned by that create request.
            planned = self._request(
                "POST", "/ai/tasks/execute", {"request": args["request"]}
            )
            main_task = planned.get("main_task") if isinstance(planned, dict) else None
            if not isinstance(main_task, dict) or not isinstance(main_task.get("id"), int):
                raise RuntimeError("AI Office returned an invalid task creation response")
            task_id = main_task["id"]
            try:
                run = self._request("POST", f"/ai/tasks/{task_id}/run", {})
            except Exception as exc:
                # The task may already exist; surface its ID to prevent blind
                # resubmission when enqueue status is uncertain.
                raise RuntimeError(
                    f"AI Office created task {task_id}, but starting its run failed: {type(exc).__name__}. Inspect this task before retrying."
                ) from None
            if not isinstance(run, dict) or not isinstance(run.get("id"), int):
                raise RuntimeError(
                    f"AI Office created task {task_id}, but returned an invalid run response. Inspect this task before retrying."
                )
            return {
                "task_id": task_id,
                "task_title": main_task.get("title", ""),
                "task_status": main_task.get("status", "unknown"),
                "run_id": run["id"],
                "run_status": run.get("status", "unknown"),
                "message": "Task created and workflow queued. Monitor this run for the final report.",
            }
        if tool_name == "ai_office_wait_for_result":
            task_id = int(args["task_id"])
            run_id = int(args["run_id"])
            deadline = time.monotonic() + 45
            terminal = {"completed", "needs_attention", "failed", "cancelled"}
            run = {}
            while True:
                run = self._request("GET", f"/ai/runs/{run_id}")
                status = str(run.get("status", "unknown")).casefold()
                if status in terminal or time.monotonic() >= deadline:
                    break
                time.sleep(3)
            task = self._request("GET", f"/tasks/{task_id}")
            return {
                "task_id": task_id,
                "run_id": run_id,
                "run_status": run.get("status", "unknown"),
                "task_status": task.get("status", "unknown"),
                "final_report": task.get("final_report"),
                "task": task,
                "message": (
                    "Workflow finished; review the final report and status."
                    if str(run.get("status", "")).casefold() in terminal
                    else "Workflow is still running. Call ai_office_wait_for_result again with the same IDs."
                ),
            }
        if tool_name == "ai_office_start_run":
            return self._request("POST", f"/ai/tasks/{int(args['task_id'])}/run", {})
        raise ValueError(f"Unknown AI Office tool: {tool_name}")

    def health_check(self, connection_id: str) -> bool:
        result = self._request("GET", "/health")
        return isinstance(result, dict) and result.get("status") == "healthy"
