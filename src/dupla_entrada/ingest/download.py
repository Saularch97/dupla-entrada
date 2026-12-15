"""Idempotent download of CVM ZIP files (card F1-01, rule RN-16).

`fetch` downloads a URL to a local file and reports whether it is `new`,
`unchanged` or `changed` compared with the last run. A local JSON manifest
remembers what was downloaded (it becomes the `ingest_run` table in F1-03).

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import httpx

Status = Literal["new", "unchanged", "changed"]

ALLOWED_HOSTS = ("cvm.gov.br",)
MAX_BYTES = 200 * 1024 * 1024  # 200 MiB: far above any DFP ZIP, still a safety net
MIN_INTERVAL_SECONDS = 1.5  # politeness delay between requests to the same source
CHUNK_SIZE = 64 * 1024


class DownloadError(Exception):
    """The download was refused or failed. Never swallowed silently."""


@dataclass(frozen=True)
class FetchResult:
    status: Status
    sha256: str
    last_modified: str | None
    size_bytes: int


# ---------------------------------------------------------------------------
# Pure logic (no network, no disk): testable on its own
# ---------------------------------------------------------------------------


def is_host_allowed(url: str, allowed_hosts: tuple[str, ...]) -> bool:
    """True if the URL host is one of the allowed hosts or a subdomain of one."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(
        host == allowed or host.endswith(f".{allowed}") for allowed in allowed_hosts
    )


def headers_match_entry(entry: dict, headers: httpx.Headers) -> bool:
    """Plan A: the server metadata equals what we stored, so the body is the same.

    Needs at least one validator (ETag or Last-Modified) from the server. If the
    server sends neither, this returns False and the caller falls back to
    plan B (download and compare the hash of the content).
    """
    etag = headers.get("etag")
    last_modified = headers.get("last-modified")
    if etag is None and last_modified is None:
        return False
    etag_ok = etag is None or etag == entry.get("etag")
    last_modified_ok = last_modified is None or last_modified == entry.get(
        "last_modified"
    )
    return etag_ok and last_modified_ok


def decide_status(previous: dict | None, new_sha256: str) -> Status:
    """Compare the hash of the downloaded body with the manifest entry."""
    if previous is None:
        return "new"
    if previous["sha256"] == new_sha256:
        return "unchanged"
    return "changed"


# ---------------------------------------------------------------------------
# Manifest (local JSON, written atomically)
# ---------------------------------------------------------------------------


def read_manifest(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def write_manifest(path: Path, manifest: dict[str, dict]) -> None:
    _atomic_write_text(path, json.dumps(manifest, indent=2, sort_keys=True))


# ---------------------------------------------------------------------------
# Network and disk
# ---------------------------------------------------------------------------

_last_request_at: float | None = None


def _wait_for_turn(min_interval: float) -> None:
    """Sleep so that two requests are at least `min_interval` seconds apart."""
    global _last_request_at
    if _last_request_at is not None:
        remaining = min_interval - (time.monotonic() - _last_request_at)
        if remaining > 0:
            time.sleep(remaining)
    _last_request_at = time.monotonic()


def _head(client: httpx.Client, url: str, min_interval: float) -> httpx.Headers | None:
    """Metadata request. None if the server does not support HEAD."""
    _wait_for_turn(min_interval)
    response = client.head(url)
    if response.status_code != 200:
        return None
    return response.headers


def _download_to_temp(
    client: httpx.Client, url: str, dest: Path, max_bytes: int, min_interval: float
) -> tuple[Path, str, int, httpx.Headers]:
    """Stream the body to a temp file next to `dest`, hashing while writing."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.")
    tmp_path = Path(tmp_name)
    try:
        _wait_for_turn(min_interval)
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise DownloadError(f"GET {url} returned {response.status_code}")
            declared = response.headers.get("content-length")
            if declared is not None and int(declared) > max_bytes:
                raise DownloadError(f"{url} is {declared} bytes, limit is {max_bytes}")
            with os.fdopen(fd, "wb") as tmp:
                for chunk in response.iter_bytes(CHUNK_SIZE):
                    size += len(chunk)
                    if size > max_bytes:
                        raise DownloadError(
                            f"{url} exceeded the {max_bytes} bytes limit"
                        )
                    digest.update(chunk)
                    tmp.write(chunk)
            return tmp_path, digest.hexdigest(), size, response.headers
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def fetch(
    url: str,
    dest: Path,
    manifest_path: Path,
    *,
    allowed_hosts: tuple[str, ...] = ALLOWED_HOSTS,
    max_bytes: int = MAX_BYTES,
    min_interval: float = MIN_INTERVAL_SECONDS,
    client: httpx.Client | None = None,
) -> FetchResult:
    """Download `url` to `dest` unless it is already up to date.

    Idempotent: running twice with an unchanged server returns `unchanged`
    and the second run does not download the body (a HEAD request is enough
    when the server sends ETag or Last-Modified).
    """
    if not is_host_allowed(url, allowed_hosts):
        raise DownloadError(f"host not allowed for {url}; allowed: {allowed_hosts}")

    manifest = read_manifest(manifest_path)
    previous = manifest.get(url)
    if previous is not None and not dest.exists():
        previous = None  # the file was deleted: treat it as a new download

    owns_client = client is None
    http = client or httpx.Client(timeout=30.0)  # redirects stay off: no host escape
    try:
        # Plan A: metadata only. Skip the body if nothing changed.
        if previous is not None:
            headers = _head(http, url, min_interval)
            if headers is not None and headers_match_entry(previous, headers):
                return FetchResult(
                    "unchanged",
                    previous["sha256"],
                    previous.get("last_modified"),
                    previous["bytes"],
                )

        # Plan B: download and compare the hash of the content.
        tmp_path, sha256, size, headers = _download_to_temp(
            http, url, dest, max_bytes, min_interval
        )
    finally:
        if owns_client:
            http.close()

    status = decide_status(previous, sha256)
    if status == "unchanged":
        tmp_path.unlink(missing_ok=True)  # same content, keep the file we have
    else:
        os.replace(tmp_path, dest)  # atomic: never a half-written file at `dest`

    entry = {
        "sha256": sha256,
        "bytes": size,
        "last_modified": headers.get("last-modified"),
        "etag": headers.get("etag"),
    }
    manifest[url] = entry
    write_manifest(manifest_path, manifest)
    return FetchResult(status, sha256, entry["last_modified"], size)
