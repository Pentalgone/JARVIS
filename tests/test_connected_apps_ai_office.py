from __future__ import annotations

import json

from core.connected_apps.adapters.ai_office import AIOfficeAdapter


class Store:
    def get_credential(self, connection_id, name):
        return ""


def test_ai_office_catalog_separates_read_and_write_tools():
    tools = {tool.name: tool for tool in AIOfficeAdapter.tools}
    assert {
        "ai_office_health",
        "ai_office_get_run",
        "ai_office_get_task",
        "ai_office_get_events",
        "ai_office_get_children",
        "ai_office_submit_task",
        "ai_office_delegate_task",
        "ai_office_wait_for_result",
        "ai_office_start_run",
    } <= set(tools)
    assert tools["ai_office_get_task"].read_only is True
    assert tools["ai_office_submit_task"].read_only is False
    assert tools["ai_office_submit_task"].requires_confirmation is True
    assert tools["ai_office_start_run"].requires_confirmation is True


def test_ai_office_health_uses_localhost_by_default(monkeypatch):
    adapter = AIOfficeAdapter(Store())
    monkeypatch.delenv("AI_OFFICE_BASE_URL", raising=False)
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return b'{"status":"healthy","server":"running"}'

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert adapter.health_check("connection-1") is True
    assert captured == {
        "url": "http://127.0.0.1:8000/health",
        "timeout": 15,
    }


def test_ai_office_submit_task_posts_request(monkeypatch):
    adapter = AIOfficeAdapter(Store())
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return b'{"id":42,"status":"pending"}'

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.method
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    result = adapter.execute(
        "connection-1", "ai_office_submit_task", {"request": "Prepare a report"}
    )
    assert result["id"] == 42
    assert captured == {
        "url": "http://127.0.0.1:8000/ai/tasks/execute",
        "method": "POST",
        "payload": {"request": "Prepare a report"},
    }


def test_ai_office_rejects_unsafe_base_url(monkeypatch):
    adapter = AIOfficeAdapter(Store())
    monkeypatch.setenv("AI_OFFICE_BASE_URL", "file:///etc/passwd")
    try:
        adapter.execute("connection-1", "ai_office_health", {})
    except ValueError as exc:
        assert "HTTP(S)" in str(exc)
    else:
        raise AssertionError("Unsafe base URL must be rejected")



def test_ai_office_can_connect_without_oauth_token(monkeypatch):
    from core.connected_apps.service import ConnectedAppsService

    class MemoryStore:
        def __init__(self):
            self.rows = {}

        def get_connection(self, cid):
            row = self.rows.get(cid)
            return dict(row) if row else None

        def upsert_connection(self, row):
            self.rows[row["id"]] = dict(row)

        def list_connections(self):
            return list(self.rows.values())

    store = MemoryStore()
    service = ConnectedAppsService(store=store)
    adapter = service._native_adapters["ai_office"]
    monkeypatch.setattr(adapter, "health_check", lambda connection_id: True)

    connection = service.connect_native("ai_office", connection_id="ai-office-local")

    assert connection["status"] == "connected"
    assert connection["auth_type"] == "none"
    assert connection["metadata"]["native"] is True



def test_ai_office_tools_are_discoverable_and_write_tools_require_confirmation(
    monkeypatch,
):
    from unittest.mock import patch

    from core.connected_apps.agent import ConnectedAppsAgent
    from core.connected_apps.service import ConnectedAppsService

    class MemoryStore:
        def __init__(self):
            self.rows = {}

        def get_connection(self, cid):
            row = self.rows.get(cid)
            return dict(row) if row else None

        def upsert_connection(self, row):
            self.rows[row["id"]] = dict(row)

        def list_connections(self):
            return list(self.rows.values())

    store = MemoryStore()
    service = ConnectedAppsService(store=store)
    adapter = service._native_adapters["ai_office"]
    monkeypatch.setattr(adapter, "health_check", lambda connection_id: True)
    calls = []
    monkeypatch.setattr(
        adapter,
        "execute",
        lambda cid, name, args: calls.append((name, args)) or {"ok": True},
    )
    connection = service.connect_native(
        "ai_office", connection_id="ai-office-agent-test"
    )
    agent = ConnectedAppsAgent(service)

    discovered = agent.find_tools(app="ai_office")
    assert len(discovered) == len(AIOfficeAdapter.tools)
    assert {item["name"] for item in discovered} >= {
        "ai_office_get_task",
        "ai_office_submit_task",
        "ai_office_start_run",
    }

    with patch(
        "core.confirm.request",
        side_effect=lambda **kwargs: "confirmation_required",
    ) as confirm:
        result = agent.execute(
            connection["id"],
            "ai_office_submit_task",
            {"request": "Prepare a short report"},
        )
    assert result == "confirmation_required"
    confirm.assert_called_once()
    assert calls == []

    # Explicit read-only auto-approval is opt-in per connection.
    store.rows[connection["id"]]["metadata"]["auto_approve_read_only"] = True
    assert agent.execute(connection["id"], "ai_office_get_task", {"task_id": 1}) == {
        "ok": True
    }
    assert calls == [("ai_office_get_task", {"task_id": 1})]



def test_ai_office_task_and_run_tools_use_existing_fastapi_routes(monkeypatch):
    adapter = AIOfficeAdapter(Store())
    captured = []

    class Response:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return self.body

    def fake_urlopen(request, timeout):
        captured.append(
            (
                request.method,
                request.full_url,
                json.loads(request.data.decode("utf-8"))
                if request.data
                else None,
            )
        )
        return Response(b'{"id":7,"status":"pending"}')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    adapter.execute("c1", "ai_office_get_run", {"run_id": 7})
    adapter.execute("c1", "ai_office_get_task", {"task_id": 12})
    adapter.execute("c1", "ai_office_get_events", {"task_id": 12})
    adapter.execute("c1", "ai_office_get_children", {"task_id": 12})
    adapter.execute("c1", "ai_office_start_run", {"task_id": 12})

    assert captured == [
        ("GET", "http://127.0.0.1:8000/ai/runs/7", None),
        ("GET", "http://127.0.0.1:8000/tasks/12", None),
        ("GET", "http://127.0.0.1:8000/tasks/12/events", None),
        ("GET", "http://127.0.0.1:8000/tasks/12/children", None),
        ("POST", "http://127.0.0.1:8000/ai/tasks/12/run", {}),
    ]


def test_ai_office_delegate_task_creates_then_enqueues_same_task(monkeypatch):
    adapter = AIOfficeAdapter(Store())
    captured = []
    responses = [
        {"main_task": {"id": 41, "title": "Research", "status": "pending"}},
        {"id": 9, "task_id": 41, "status": "pending"},
    ]

    class Response:
        def __init__(self, body):
            self.body = json.dumps(body).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return self.body

    def fake_urlopen(request, timeout):
        captured.append(
            (
                request.method,
                request.full_url,
                json.loads(request.data.decode("utf-8")) if request.data else None,
            )
        )
        return Response(responses.pop(0))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    result = adapter.execute(
        "c1", "ai_office_delegate_task", {"request": "Research the market"}
    )

    assert result == {
        "task_id": 41,
        "task_title": "Research",
        "task_status": "pending",
        "run_id": 9,
        "run_status": "pending",
        "message": "Task created and workflow queued. Monitor this run for the final report.",
    }
    assert captured == [
        (
            "POST",
            "http://127.0.0.1:8000/ai/tasks/execute",
            {"request": "Research the market"},
        ),
        ("POST", "http://127.0.0.1:8000/ai/tasks/41/run", {}),
    ]


def test_ai_office_wait_for_result_returns_final_report(monkeypatch):
    adapter = AIOfficeAdapter(Store())
    captured = []

    class Response:
        def __init__(self, body):
            self.body = json.dumps(body).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return self.body

    def fake_urlopen(request, timeout):
        captured.append(request.full_url)
        if request.full_url.endswith("/ai/runs/9"):
            return Response({"id": 9, "task_id": 41, "status": "completed"})
        return Response({"id": 41, "status": "completed", "final_report": "Report text"})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    result = adapter.execute(
        "c1", "ai_office_wait_for_result", {"task_id": 41, "run_id": 9}
    )

    assert result["run_status"] == "completed"
    assert result["task_status"] == "completed"
    assert result["final_report"] == "Report text"
    assert captured == [
        "http://127.0.0.1:8000/ai/runs/9",
        "http://127.0.0.1:8000/tasks/41",
    ]
