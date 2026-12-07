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
