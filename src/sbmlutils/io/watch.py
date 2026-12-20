"""Loopback-only live SBML4Humans reports for factory definitions."""

from __future__ import annotations

import secrets
from contextlib import suppress
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from types import TracebackType
from typing import TYPE_CHECKING, Self

from sbmlutils.io.exports import create_report
from sbmlutils.native import use_rust

if TYPE_CHECKING:
    from sbmlutils.factory.model import Model


def _snapshot(model: Model, started: str) -> str:
    """Serialize a private copy without introducing changes on every poll."""
    snapshot = deepcopy(model)
    for definition in (snapshot, *snapshot.model_definitions):
        if (
            definition.creators
            and definition.created is None
            and definition.modified is None
        ):
            definition.created = started
            definition.modified = [started]
    with use_rust(allow_fallback=False):
        return snapshot.get_sbml(sbml_version=2)


def _report(xml: str) -> bytes:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "model.xml"
        path.write_text(xml, encoding="utf-8")
        return create_report(path).read_bytes()


class ModelWatch:
    """A local report server started by `Model.watch()`."""

    def __init__(self, model: Model, *, open_browser: bool) -> None:
        """Serve the model at a private, randomly generated local URL."""
        import webbrowser
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from sbmlutils.factory.model import _timestamp_now

        prefix = f"/{secrets.token_urlsafe(24)}/"
        started = _timestamp_now()
        lock = Lock()
        xml = ""
        report = b""
        revision = 0

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                # The request path contains the private token.
                pass

            def do_GET(self) -> None:
                """Only serve the viewer, revision and latest rendered report."""
                if self.headers.get("Host") != host:
                    self.send_error(403)
                elif self.path == prefix:
                    self._send(200, Path(__file__).with_name("watch.html").read_bytes())
                elif self.path == prefix + "revision":
                    self._refresh()
                elif self.path == prefix + "report" and report:
                    self._send(200, report)
                else:
                    self.send_error(404)

            def _refresh(self) -> None:
                nonlocal xml, report, revision
                try:
                    with lock:
                        current = _snapshot(model, started)
                        if current != xml:
                            report = _report(current)
                            xml = current
                            revision += 1
                except Exception as error:
                    # An intermediate edit may not serialize. Retry on the next poll.
                    self._send(422, str(error).encode(), "text/plain")
                    return
                self._send(200, str(revision).encode(), "text/plain")

            def _send(self, status: int, data: bytes, mime: str = "text/html") -> None:
                self.send_response(status)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                self.send_header("Content-Type", f"{mime}; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                with suppress(BrokenPipeError, ConnectionResetError):
                    self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host = f"127.0.0.1:{self._server.server_port}"
        self.url = f"http://{host}{prefix}"
        self._thread = Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.1},
            daemon=True,
        )
        self._thread.start()
        if open_browser:
            try:
                webbrowser.open(self.url)
            except BaseException:
                self.close()
                raise

    def close(self) -> None:
        """Stop serving the report and release the listening socket."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def __enter__(self) -> Self:
        """Return the active watcher."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Stop the watcher, including when a model edit raises."""
        self.close()
