"""Public live report behavior over loopback HTTP."""

from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from sbmlutils.factory import Creator, Model, Parameter
from sbmlutils.io import watch


def test_watch_updates_and_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only changed definitions trigger rendering, even with implicit dates."""
    opened: list[str] = []
    rendered: list[str] = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    def report(source: Path) -> Path:
        rendered.append(source.read_text(encoding="utf-8"))
        return source

    monkeypatch.setattr(watch, "create_report", report)
    model = Model(
        sid="live",
        creators=[Creator("Smith", "Jane", "jane@example.org", "Lab")],
    )
    model.add(Parameter("k", 1))
    with model.watch() as viewer:
        assert opened == [viewer.url]
        url = urlsplit(viewer.url)
        assert url.hostname == "127.0.0.1"

        def get(path: str, **headers: str) -> tuple[int, bytes]:
            connection = HTTPConnection(url.netloc, timeout=5)
            try:
                connection.request("GET", path, headers=headers)
                response = connection.getresponse()
                return response.status, response.read()
            finally:
                connection.close()

        revision = url.path + "revision"
        assert b"iframe" in get(url.path)[1]
        assert get("/revision")[0] == 404
        assert get(revision, Host="example.org")[0] == 403
        assert get(revision) == (200, b"1")
        assert get(revision) == (200, b"1")
        assert len(rendered) == 1
        assert model.created is model.modified is None
        first = get(url.path + "report")
        assert b'id="k" value="1"' in first[1]
        model.created = "unfinished"
        assert get(revision)[0] == 422
        assert get(url.path + "report") == first
        model.created = None
        model.parameter.k.value = 2
        assert get(revision) == (200, b"2")
        assert b'id="k" value="2"' in get(url.path + "report")[1]
        model.add(Parameter("rate", 3))
        assert get(revision) == (200, b"3")
        assert b'id="rate"' in get(url.path + "report")[1]
        model.parameters.pop()
        assert get(revision) == (200, b"4")
        assert b'id="rate"' not in get(url.path + "report")[1]

    viewer.close()
    with pytest.raises(ConnectionRefusedError):
        get(revision)
