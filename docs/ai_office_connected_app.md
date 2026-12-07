# AI Office Connected App

This branch adds a first-party JARVIS Native Connected App for a locally hosted AI Office.

## Configuration

Set `AI_OFFICE_BASE_URL` in the environment used to launch JARVIS. It defaults to:

```text
http://127.0.0.1:8000
```

Start AI Office locally before connecting it in JARVIS. In JARVIS, open **Settings → Connected Apps → AI Office → Connect**. The connector checks `GET /health` during connection. The AI Office card also shows connection status and provides a Disconnect action.

AI Office currently does not enforce API-key authentication in its API. Keep the service bound to localhost and do not expose it to a LAN, public IP, reverse proxy, or tunnel. The optional `AI_OFFICE_API_KEY` header is only useful after matching authentication middleware is implemented in AI Office; it does not secure the current backend by itself.

## Tools

Read-only tools (confirmation is required by default; trusted read-only automation can be enabled per connection in Connected Apps):
- `ai_office_health`
- `ai_office_get_run`
- `ai_office_get_task`
- `ai_office_get_events`
- `ai_office_get_children`

Write tools (JARVIS confirmation required):
- `ai_office_delegate_task` — creates/plans a task and queues its run in one confirmed action; returns `task_id` and `run_id`.
- `ai_office_submit_task` — creates/plans a task without starting it.
- `ai_office_start_run` — starts execution of an existing task.
- `ai_office_wait_for_result` — checks the run for up to 45 seconds and returns the task plus its final report when available. If still running, call it again with the same IDs.

Recommended JARVIS workflow:
1. Call `ai_office_delegate_task` with the user's goal.
2. Keep the returned `task_id` and `run_id`.
3. Call `ai_office_wait_for_result` until the run reaches a terminal status.
4. Present the task status and `final_report` to the user. If the run ends as `needs_attention` or `failed`, explain that rather than claiming success.

The recommended combined tool creates the task and queues its run in sequence. If queueing fails after creation, the error includes the created task ID; inspect that task before retrying. A timeout does not prove that the server did not create the task.

## Current limitations

- One AI Office instance per JARVIS configuration (selected through `AI_OFFICE_BASE_URL`).
- No cancellation, arbitrary updates, file access, or remote access is exposed.
- No idempotency key is implemented yet; duplicate submissions remain possible after ambiguous network failures.
- API authentication must be implemented in AI Office before any non-local deployment.

## Tests

Run the focused tests with:

```bash
pytest -q tests/test_connected_apps_ai_office.py
```
