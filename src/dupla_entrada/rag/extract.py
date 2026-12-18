"""Text extraction from the IPE PDFs and a quality check per page (card F2-03, RN-20).

`pdftotext` / `pdfinfo` (poppler) run as child processes, so several PDFs can be extracted at
once: the work is CPU-bound and happens outside the Python interpreter.

Pure logic (counting, cleaning, classification) is kept apart from the I/O so it is testable.
Source of the data: CVM ("Fonte: CVM").
"""

import re
import subprocess
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

# Initial target (spec RN-20): measure the distribution and adjust (see the report).
MIN_USEFUL_CHARS_PER_PAGE = 300
# A document is "no_text" (probably a scan) when this share of its pages is suspect.
NO_TEXT_PAGE_SHARE = 0.9
# A line is a repeated header/footer if it shows up on at least this share of the pages.
REPEATED_LINE_SHARE = 0.5
MIN_PAGES_FOR_REPEATED = 4
MAX_HEADER_LINE_LENGTH = 100
PDF_TIMEOUT_SECONDS = 180

DocStatus = Literal["ok", "partial", "no_text", "error"]


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------


def split_pages(raw: str) -> list[str]:
    """`pdftotext` separates pages with a form feed and ends the last one with it too."""
    pages = raw.split("\f")
    if pages and pages[-1].strip() == "":
        pages.pop()
    return pages


def useful_chars(text: str) -> int:
    """Letters and digits only: spaces, dots and layout noise do not count as content."""
    return sum(1 for ch in text if ch.isalnum())


def is_suspect(text: str, threshold: int = MIN_USEFUL_CHARS_PER_PAGE) -> bool:
    return useful_chars(text) < threshold


def classify_document(
    page_texts: list[str], threshold: int = MIN_USEFUL_CHARS_PER_PAGE
) -> DocStatus:
    if not page_texts:
        return "no_text"
    suspects = sum(is_suspect(p, threshold) for p in page_texts)
    if suspects == 0:
        return "ok"
    if suspects / len(page_texts) >= NO_TEXT_PAGE_SHARE:
        return "no_text"
    return "partial"


_HYPHEN_BREAK = re.compile(r"(\w)-\n([a-zà-ÿ])")


def dehyphenate(text: str) -> str:
    """Join words split at the end of a line ("demonstra-\\nções" -> "demonstrações").

    Only when the next line starts in lower case: "Rio-\\nGrande" or "2020-\\n2021" stay as they are.
    """
    return _HYPHEN_BREAK.sub(r"\1\2", text)


def _line_key(line: str) -> str:
    """Normalise a line so that "Página 3 de 40" and "Página 4 de 40" count as the same one."""
    return re.sub(r"\d+", "#", line.strip())


def strip_repeated_lines(pages: list[str]) -> list[str]:
    """Remove short lines repeated on many pages (running headers, footers, page numbers)."""
    if len(pages) < MIN_PAGES_FOR_REPEATED:
        return pages
    seen: Counter[str] = Counter()
    for page in pages:
        keys = {_line_key(line) for line in page.splitlines() if line.strip()}
        seen.update(k for k in keys if len(k) <= MAX_HEADER_LINE_LENGTH)
    limit = REPEATED_LINE_SHARE * len(pages)
    repeated = {k for k, n in seen.items() if n >= limit}
    cleaned = []
    for page in pages:
        kept = [
            line
            for line in page.splitlines()
            if not line.strip() or _line_key(line) not in repeated
        ]
        cleaned.append("\n".join(kept))
    return cleaned


def clean_pages(pages: list[str]) -> list[str]:
    return [dehyphenate(p) for p in strip_repeated_lines(pages)]


# ---------------------------------------------------------------------------
# I/O: poppler
# ---------------------------------------------------------------------------


def page_count(pdf: Path) -> int:
    out = subprocess.run(
        ["pdfinfo", str(pdf)],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=PDF_TIMEOUT_SECONDS,
        check=True,
    ).stdout
    match = re.search(r"^Pages:\s+(\d+)", out, re.MULTILINE)
    if match is None:
        raise ValueError(f"pdfinfo gave no page count for {pdf.name}")
    return int(match.group(1))


def extract_pages(pdf: Path, layout: bool = False) -> list[str]:
    """One string per page. `layout=True` keeps the physical layout (tables stay in columns)."""
    cmd = ["pdftotext", "-enc", "UTF-8"]
    if layout:
        cmd.append("-layout")
    cmd += [str(pdf), "-"]
    raw = subprocess.run(
        cmd,
        capture_output=True,
        timeout=PDF_TIMEOUT_SECONDS,
        check=True,
    ).stdout.decode("utf-8", errors="replace")
    return split_pages(raw)


# ---------------------------------------------------------------------------
# Per-document measurement, in parallel
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DocQuality:
    path: str
    status: DocStatus
    n_pages: int
    suspect_pages: int
    chars_per_page: tuple[int, ...]  # useful characters of every page
    error: str = ""


def measure(pdf: Path, layout: bool = True) -> DocQuality:
    """Never raises: a broken PDF becomes `status="error"` so one file cannot stop a batch."""
    try:
        pages = clean_pages(extract_pages(pdf, layout=layout))
    except (subprocess.SubprocessError, ValueError, OSError) as exc:
        detail = (getattr(exc, "stderr", b"") or b"").decode("utf-8", "replace")[:120]
        return DocQuality(
            str(pdf), "error", 0, 0, (), f"{type(exc).__name__} {detail}".strip()
        )
    counts = tuple(useful_chars(p) for p in pages)
    return DocQuality(
        path=str(pdf),
        status=classify_document(pages),
        n_pages=len(pages),
        suspect_pages=sum(c < MIN_USEFUL_CHARS_PER_PAGE for c in counts),
        chars_per_page=counts,
    )


def measure_many(
    pdfs: Iterable[Path], workers: int = 8, layout: bool = True
) -> list[DocQuality]:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(partial(measure, layout=layout), pdfs, chunksize=4))
