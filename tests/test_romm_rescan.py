"""RomM rescan fallbacks across 4.x, 5.x and 5.4.1 task wording."""

from __future__ import annotations

from romarr.clients import Romm, RommConfig


class Response:
    def __init__(self, status: int, text: str = ""):
        self.status_code = status
        self.text = text
        self.ok = 200 <= status < 300


class Session:
    def __init__(self, routes):
        self.routes = routes
        self.calls: list[tuple[str, dict]] = []

    def post(self, url, *, json=None, headers=None, timeout=None):
        self.calls.append((url, json))
        return self.routes(url, json)


def test_rescan_falls_back_to_the_direct_scan_endpoint(monkeypatch):
    def routes(url, payload):
        if url.endswith("/api/tasks/run/scan"):
            return Response(404, "Task 'scan' not found, available tasks are "
                                 "scan_library")
        if url.endswith("/api/tasks/run/scan_library"):
            return Response(400, "Task 'scan_library' cannot be run")
        if url.endswith("/api/tasks/scan"):
            return Response(202, "")
        raise AssertionError(url)

    session = Session(routes)
    client = Romm(RommConfig(base_url="http://romm"), session=session)

    assert client.rescan("gba") is True
    method, payload = session.calls[-1]
    assert method.endswith("/api/tasks/scan")
    assert payload == {"type": "quick", "platforms": ["gba"]}


def test_a_permission_refusal_does_not_try_the_scan_endpoint():
    def routes(url, payload):
        if url.endswith("/api/tasks/run/scan"):
            return Response(403, "forbidden")
        raise AssertionError(f"unexpected fallback: {url}")

    session = Session(routes)
    client = Romm(RommConfig(base_url="http://romm"), session=session)

    assert client.rescan() is False
    assert all("/api/tasks/scan" not in url for url, _ in session.calls)
