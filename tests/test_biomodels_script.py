"""Offline tests of the curated BioModels maintenance script."""

import runpy
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import Mock, call

import httpx2
import pytest
from pymetadata.webservices import webservice
from pymetadata.webservices.webservice import create_client

from scripts import biomodels


class _Service:
    """Answer the requests of the shared client in turn, the last answer repeats."""

    def __init__(self, *answers: tuple[dict[str, object], int]) -> None:
        """Store the JSON payloads and their status codes."""
        self.answers = answers
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        """Answer the next request."""
        self.requests.append(request)
        payload, status = self.answers[min(len(self.requests), len(self.answers)) - 1]
        return httpx2.Response(status, json=payload)


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[_Service], None]]:
    """Let the shared client answer with a service and its retries not wait."""
    clients: list[httpx2.Client] = []
    monkeypatch.setattr(webservice.time, "sleep", lambda _seconds: None)

    def install(service: _Service) -> None:
        client = create_client(transport=httpx2.MockTransport(service))
        clients.append(client)
        monkeypatch.setattr(webservice, "_CLIENT", client)

    yield install
    for client in clients:
        client.close()


def test_search_paginates_and_sorts(serve: Callable[[_Service], None]) -> None:
    """All pages use the curated query and the shared retrying client."""
    ids = [f"BIOMD{i:010d}" for i in range(101)]
    service = _Service(
        ({"matches": len(ids)}, 200),
        ({"models": [{"id": model_id} for model_id in reversed(ids[1:])]}, 200),
        ({"models": [{"id": ids[0]}]}, 200),
    )
    serve(service)

    assert biomodels.query_curated_biomodels() == ids
    assert [
        (request.url.params["numResults"], request.url.params.get("offset"))
        for request in service.requests
    ] == [("1", None), ("100", "0"), ("100", "100")]
    assert all(
        request.url.params["query"] == 'curationstatus:"Manually curated"'
        for request in service.requests
    )


def test_search_reports_http_failure_on_a_later_page(
    serve: Callable[[_Service], None], capsys: pytest.CaptureFixture[str]
) -> None:
    """A partial result cannot appear as a complete search."""
    serve(
        _Service(
            ({"matches": 101}, 200),
            ({"models": [{"id": "BIOMD0000000001"}]}, 200),
            ({}, 503),
        )
    )

    assert biomodels.main(["search"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "503" in captured.err


def test_refresh_caches_archives_and_creates_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The first refresh creates the fixture directory and later calls reuse it."""
    model_id = "BIOMD0000000001"
    output_dir = tmp_path / "new" / "fixtures"
    monkeypatch.setattr(
        biomodels, "query_curated_biomodels", Mock(return_value=[model_id])
    )

    def fake_download(
        identifier: str, directory: Path, *, output_format: str
    ) -> list[str]:
        assert directory.is_dir()
        assert output_format == "omex"
        (directory / f"{identifier}.omex").touch()
        return ["model.xml"]

    download = Mock(side_effect=fake_download)
    monkeypatch.setattr(biomodels, "download_biomodel_sbml", download)

    argv = ["refresh", "--output-dir", str(output_dir)]
    assert biomodels.main(argv) == 0
    assert biomodels.main(argv) == 0
    assert biomodels.main([*argv, "--no-cache"]) == 0
    expected = call(model_id, output_dir, output_format="omex")
    assert download.call_args_list == [expected, expected]


@pytest.mark.parametrize(
    "failure",
    [httpx2.HTTPError("503 Service Unavailable"), []],
    ids=["http", "no-sbml"],
)
def test_refresh_reports_failure(
    failure: httpx2.HTTPError | list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An HTTP error or missing SBML entries fails the explicit refresh."""
    monkeypatch.setattr(
        biomodels, "query_curated_biomodels", Mock(return_value=["BIOMD0000000001"])
    )
    download = (
        Mock(side_effect=failure)
        if isinstance(failure, httpx2.HTTPError)
        else Mock(return_value=failure)
    )
    monkeypatch.setattr(biomodels, "download_biomodel_sbml", download)

    assert biomodels.main(["refresh", "--output-dir", str(tmp_path)]) == 1
    assert "BioModels refresh failed" in capsys.readouterr().err


def test_refresh_validates_ids_before_cache_lookup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A path to an existing archive outside the directory is never a cache hit."""
    (tmp_path / "outside.omex").touch()
    download = Mock()
    monkeypatch.setattr(biomodels, "download_biomodel_sbml", download)

    with pytest.raises(ValueError, match="Invalid BioModels identifier"):
        biomodels.create_biomodels_testfiles(["../outside"], tmp_path / "fixtures")
    download.assert_not_called()


def test_import_and_no_command_do_not_touch_network_or_disk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Importing or invoking the CLI without a command does no maintenance."""
    get_client = Mock()
    monkeypatch.setattr("pymetadata.webservices.webservice.get_client", get_client)
    monkeypatch.chdir(tmp_path)
    module = runpy.run_path(biomodels.__file__)
    with pytest.raises(SystemExit) as exc:
        module["main"]([])

    assert exc.value.code == 2
    get_client.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_search_command_is_read_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The search prints one identifier per line and never runs a refresh."""
    ids = ["BIOMD0000000001", "BIOMD0000000002"]
    monkeypatch.setattr(biomodels, "query_curated_biomodels", Mock(return_value=ids))
    refresh = Mock()
    monkeypatch.setattr(biomodels, "create_biomodels_testfiles", refresh)

    assert biomodels.main(["search"]) == 0
    assert capsys.readouterr().out.splitlines() == ids
    refresh.assert_not_called()


def test_refresh_defaults_to_the_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The default fixture location belongs to the checkout containing the script."""
    monkeypatch.setattr(
        biomodels, "__file__", str(tmp_path / "scripts" / "biomodels.py")
    )
    search = Mock()
    monkeypatch.setattr(biomodels, "query_curated_biomodels", search)
    refresh = Mock()
    monkeypatch.setattr(biomodels, "create_biomodels_testfiles", refresh)
    fixtures = tmp_path / "src" / "sbmlutils" / "resources" / "models" / "biomodels"
    expected = tuple(f"BIOMD{i:010d}" for i in range(1, 100))

    assert biomodels.main(["refresh"]) == 0
    assert biomodels.main(["refresh", "--output-dir", str(fixtures)]) == 0
    assert refresh.call_args_list == [call(expected, fixtures, caching=True)] * 2
    search.assert_not_called()
