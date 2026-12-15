"""Tests for ingest/download.py (card F1-01). No real network: a local HTTP server."""

import hashlib
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

from dupla_entrada.ingest.download import (
    DownloadError,
    decide_status,
    fetch,
    headers_match_entry,
    is_host_allowed,
    read_manifest,
)

LOCAL = ("127.0.0.1",)


@dataclass
class ServerState:
    """What the fake server serves right now. Tests mutate it between calls."""

    body: bytes = b"first version"
    last_modified: str | None = "Mon, 01 Jan 2026 00:00:00 GMT"
    etag: str | None = None
    truncate_after: int | None = None  # send fewer bytes than Content-Length
    get_count: int = 0
    head_count: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


@pytest.fixture
def server() -> Iterator[tuple[str, ServerState]]:
    state = ServerState()

    class Handler(BaseHTTPRequestHandler):
        def _send_headers(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(state.body)))
            if state.last_modified is not None:
                self.send_header("Last-Modified", state.last_modified)
            if state.etag is not None:
                self.send_header("ETag", state.etag)
            self.end_headers()

        def do_HEAD(self) -> None:
            with state.lock:
                state.head_count += 1
            self._send_headers()

        def do_GET(self) -> None:
            with state.lock:
                state.get_count += 1
            self._send_headers()
            body = state.body
            if state.truncate_after is not None:
                body = body[: state.truncate_after]
            self.wfile.write(body)

        def log_message(self, *args) -> None:  # silence the test output
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}/file.zip", state
    finally:
        httpd.shutdown()
        httpd.server_close()


def _fetch(url: str, tmp_path: Path, **kwargs):
    return fetch(
        url,
        tmp_path / "out" / "file.zip",
        tmp_path / "manifest.json",
        allowed_hosts=LOCAL,
        min_interval=0,
        **kwargs,
    )


# --- Done when: running twice ------------------------------------------------


def test_first_download_is_new_and_stores_the_file(server, tmp_path):
    url, state = server

    result = _fetch(url, tmp_path)

    assert result.status == "new"
    assert result.sha256 == hashlib.sha256(state.body).hexdigest()
    assert result.size_bytes == len(state.body)
    assert (tmp_path / "out" / "file.zip").read_bytes() == state.body


def test_second_run_is_unchanged_and_does_not_download_the_body(server, tmp_path):
    url, state = server
    _fetch(url, tmp_path)
    assert state.get_count == 1

    result = _fetch(url, tmp_path)

    assert result.status == "unchanged"
    assert state.get_count == 1  # no second body download
    assert state.head_count == 1  # only the metadata request


# --- Done when: content changed ----------------------------------------------


def test_changed_content_returns_changed_and_the_new_hash(server, tmp_path):
    url, state = server
    first = _fetch(url, tmp_path)

    state.body = b"rewritten by the CVM"
    state.last_modified = "Tue, 02 Feb 2026 00:00:00 GMT"
    second = _fetch(url, tmp_path)

    assert second.status == "changed"
    assert second.sha256 != first.sha256
    assert second.sha256 == hashlib.sha256(state.body).hexdigest()
    assert (tmp_path / "out" / "file.zip").read_bytes() == state.body


# --- Watch out: server without ETag / Last-Modified ---------------------------


def test_server_without_validators_falls_back_to_the_content_hash(server, tmp_path):
    url, state = server
    state.last_modified = None
    state.etag = None
    _fetch(url, tmp_path)

    unchanged = _fetch(url, tmp_path)
    assert unchanged.status == "unchanged"
    assert state.get_count == 2  # plan B had to download the body

    state.body = b"different content"
    changed = _fetch(url, tmp_path)
    assert changed.status == "changed"


def test_etag_change_is_detected_even_if_last_modified_is_equal(server, tmp_path):
    url, state = server
    state.etag = '"v1"'
    _fetch(url, tmp_path)

    state.etag = '"v2"'
    state.body = b"new body behind a new etag"
    result = _fetch(url, tmp_path)

    assert result.status == "changed"


def test_deleted_file_is_downloaded_again_as_new(server, tmp_path):
    url, _ = server
    _fetch(url, tmp_path)
    (tmp_path / "out" / "file.zip").unlink()

    result = _fetch(url, tmp_path)

    assert result.status == "new"
    assert (tmp_path / "out" / "file.zip").exists()


# --- Watch out: never a half-written file ------------------------------------


def test_interrupted_download_leaves_no_file_and_no_temp_file(server, tmp_path):
    url, state = server
    state.body = b"x" * 1000
    state.truncate_after = 100  # Content-Length says 1000, only 100 are sent

    with pytest.raises(httpx.HTTPError):
        _fetch(url, tmp_path)

    out_dir = tmp_path / "out"
    assert list(out_dir.iterdir()) == []  # no final file, no leftover temp file
    assert not (tmp_path / "manifest.json").exists()


def test_failed_redownload_keeps_the_previous_good_file(server, tmp_path):
    url, state = server
    _fetch(url, tmp_path)
    good = (tmp_path / "out" / "file.zip").read_bytes()

    state.body = b"y" * 1000
    state.truncate_after = 100
    state.last_modified = "Wed, 03 Mar 2026 00:00:00 GMT"
    with pytest.raises(httpx.HTTPError):
        _fetch(url, tmp_path)

    assert (tmp_path / "out" / "file.zip").read_bytes() == good


# --- Safety: allowlist and size limit ----------------------------------------


def test_host_not_in_allowlist_is_refused_before_any_request(server, tmp_path):
    url, state = server

    with pytest.raises(DownloadError, match="not allowed"):
        fetch(
            url,
            tmp_path / "file.zip",
            tmp_path / "manifest.json",
            allowed_hosts=("cvm.gov.br",),
            min_interval=0,
        )

    assert state.get_count == 0
    assert state.head_count == 0


def test_size_limit_is_enforced_and_leaves_nothing_behind(server, tmp_path):
    url, state = server
    state.body = b"z" * 5000

    with pytest.raises(DownloadError, match="limit"):
        _fetch(url, tmp_path, max_bytes=1000)

    assert list((tmp_path / "out").iterdir()) == []


# --- Manifest ----------------------------------------------------------------


def test_manifest_records_hash_size_and_validators(server, tmp_path):
    url, state = server
    state.etag = '"abc"'
    _fetch(url, tmp_path)

    entry = read_manifest(tmp_path / "manifest.json")[url]

    assert entry["sha256"] == hashlib.sha256(state.body).hexdigest()
    assert entry["bytes"] == len(state.body)
    assert entry["etag"] == '"abc"'
    assert entry["last_modified"] == state.last_modified


# --- Pure logic ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/x.zip", True),
        ("https://cvm.gov.br/x.zip", True),
        ("https://evilcvm.gov.br/x.zip", False),  # look-alike, not a subdomain
        ("https://cvm.gov.br.evil.com/x.zip", False),
        ("ftp://dados.cvm.gov.br/x.zip", False),
        ("not a url", False),
    ],
)
def test_is_host_allowed(url, expected):
    assert is_host_allowed(url, ("cvm.gov.br",)) is expected


def test_headers_match_entry_needs_a_validator_and_all_must_match():
    entry = {"etag": '"a"', "last_modified": "L1"}

    assert headers_match_entry(
        entry, httpx.Headers({"etag": '"a"', "last-modified": "L1"})
    )
    assert not headers_match_entry(
        entry, httpx.Headers({"etag": '"b"', "last-modified": "L1"})
    )
    assert not headers_match_entry(
        entry, httpx.Headers({"etag": '"a"', "last-modified": "L2"})
    )
    assert not headers_match_entry(entry, httpx.Headers({}))  # no validators: plan B


def test_decide_status():
    assert decide_status(None, "h1") == "new"
    assert decide_status({"sha256": "h1"}, "h1") == "unchanged"
    assert decide_status({"sha256": "h1"}, "h2") == "changed"
