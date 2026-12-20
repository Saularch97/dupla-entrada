"""Chunking by hand (card F2-05, RN-22, RN-23).

Three strategies, all pure functions from text to `Piece`s (a reference and a text):

* `fixed_window`: a window of N tokens that slides by N - overlap;
* `by_paragraph`: whole paragraphs packed up to a token ceiling (sentences, then a window,
  when a single paragraph is over the ceiling);
* `by_article`: one chunk per article of the bylaws (regex `Art. N`), long articles windowed.

`build_chunks` then turns pieces into `Chunk`s with a **stable id**: a hash of
(origin, ref, position, normalised text), so running twice gives the same ids and a changed text
gives a new one.

Tokens: every function takes a `Tokenizer`. The default is a regex proxy (words and punctuation
marks); the indexer passes `HfTokenizer(model)` so that a ceiling of N is N tokens of the model
(measured: with the proxy 42% of the chunks went over the 512 limit of multilingual-e5).

Pure logic only: no files, no database. Source of the data: CVM ("Fonte: CVM").
"""

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

_TOKEN = re.compile(r"\w+|[^\w\s]")
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?;])\s+")
_ARTICLE = re.compile(
    r"(?m)^[ \t]*(Art(?:igo)?\.?\s*(\d+)\s*[ºo°]?(?:-[A-Z])?)(?=[\s.,;:–-])"
)


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------


class Tokenizer(Protocol):
    def spans(self, text: str) -> list[tuple[int, int]]:
        """`(start, end)` character offsets of every token (special tokens excluded)."""
        ...


class RegexTokenizer:
    """Proxy: words and punctuation marks. Measured on 4,312 chunks it counts about 1.18x fewer
    tokens than the XLM-R tokenizer of bge-m3 / multilingual-e5, and up to 1.8x on number tables."""

    def spans(self, text: str) -> list[tuple[int, int]]:
        return [m.span() for m in _TOKEN.finditer(text)]


class HfTokenizer:
    """The embedding model's own tokenizer, so a ceiling of N means N tokens for the model."""

    def __init__(self, model_name: str) -> None:
        from transformers import AutoTokenizer

        self._tok = AutoTokenizer.from_pretrained(model_name)
        self._tok.model_max_length = (
            10**9
        )  # we count; we do not want the truncation warning

    def spans(self, text: str) -> list[tuple[int, int]]:
        enc = self._tok(text, add_special_tokens=False, return_offsets_mapping=True)
        return [(a, b) for a, b in enc["offset_mapping"] if b > a]


REGEX = RegexTokenizer()


def token_spans(text: str, tok: Tokenizer = REGEX) -> list[tuple[int, int]]:
    return tok.spans(text)


def count_tokens(text: str, tok: Tokenizer = REGEX) -> int:
    return len(tok.spans(text))


# ---------------------------------------------------------------------------
# Pieces and chunks
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    ref: str  # where it comes from: a section name, "Art. 5", "window"
    text: str


@dataclass(frozen=True)
class ChunkMeta:
    """RN-23: carried by every chunk so a hit can be filtered, cited and linked."""

    cvm_code: int
    company: str
    category: str
    ref_date: date | None
    delivered_at: date | None
    version: int
    link: str
    doc_type: str
    opinion_type: str | None = (
        None  # audit reports only: TP_RELAT_AUD, filterable (RN-21)
    )


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    origin: str
    ref: str
    position: int
    text: str
    tokens: int
    meta: ChunkMeta | None = None


def normalize(text: str) -> str:
    """The form that is hashed: NFC and single spaces, so layout noise does not change ids."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def chunk_id(origin: str, ref: str, position: int, text: str) -> str:
    key = "\x1f".join((origin, ref, str(position), normalize(text)))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def build_chunks(
    origin: str,
    pieces: Iterable[Piece],
    meta: ChunkMeta | None = None,
    tok: Tokenizer = REGEX,
) -> list[Chunk]:
    chunks = []
    for position, piece in enumerate(p for p in pieces if p.text.strip()):
        chunks.append(
            Chunk(
                chunk_id=chunk_id(origin, piece.ref, position, piece.text),
                origin=origin,
                ref=piece.ref,
                position=position,
                text=piece.text,
                tokens=count_tokens(piece.text, tok),
                meta=meta,
            )
        )
    return chunks


# ---------------------------------------------------------------------------
# Strategy (a): fixed window with overlap
# ---------------------------------------------------------------------------


def fixed_window(
    text: str, size: int, overlap: int, ref: str = "window", tok: Tokenizer = REGEX
) -> list[Piece]:
    """Windows of `size` tokens; each starts `size - overlap` tokens after the previous one.

    The text of a window is the original slice, from the first to the last token it holds.
    """
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("need size > 0 and 0 <= overlap < size")
    spans = token_spans(text, tok)
    pieces, start = [], 0
    while start < len(spans):
        end = min(start + size, len(spans))
        pieces.append(Piece(ref, text[spans[start][0] : spans[end - 1][1]]))
        if end == len(spans):
            break
        start = end - overlap
    return pieces


# ---------------------------------------------------------------------------
# Strategy (b): paragraphs and sections with a ceiling
# ---------------------------------------------------------------------------


def _pack(units: list[str], max_tokens: int, joiner: str, tok: Tokenizer) -> list[str]:
    """Greedy: put units in the current chunk until the next one would pass the ceiling."""
    packed: list[str] = []
    current: list[str] = []
    used = 0
    for unit in units:
        n = count_tokens(unit, tok)
        if current and used + n > max_tokens:
            packed.append(joiner.join(current))
            current, used = [], 0
        current.append(unit)
        used += n
    if current:
        packed.append(joiner.join(current))
    return packed


def by_paragraph(
    text: str, max_tokens: int, ref: str = "paragraphs", tok: Tokenizer = REGEX
) -> list[Piece]:
    """Whole paragraphs up to `max_tokens`. A paragraph over the ceiling is cut by sentences,
    and a sentence over the ceiling by a plain window without overlap."""
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    units: list[str] = []
    for paragraph in (p.strip() for p in _PARAGRAPH_BREAK.split(text)):
        if not paragraph:
            continue
        if count_tokens(paragraph, tok) <= max_tokens:
            units.append(paragraph)
            continue
        for sentence in (s.strip() for s in _SENTENCE_BREAK.split(paragraph)):
            if count_tokens(sentence, tok) <= max_tokens:
                units.append(sentence)
            else:
                units += [
                    p.text for p in fixed_window(sentence, max_tokens, 0, tok=tok)
                ]
    return [Piece(ref, t) for t in _pack(units, max_tokens, "\n\n", tok)]


def by_section(
    sections: Iterable[tuple[str, str]],
    max_tokens: int,
    overlap: int,
    tok: Tokenizer = REGEX,
) -> list[Piece]:
    """Report sections (RN-22): a section that fits is one chunk, a longer one is windowed."""
    pieces: list[Piece] = []
    for name, text in sections:
        if not text.strip():
            continue
        if count_tokens(text, tok) <= max_tokens:
            pieces.append(Piece(name, text.strip()))
        else:
            pieces += fixed_window(text, max_tokens, overlap, ref=name, tok=tok)
    return pieces


# ---------------------------------------------------------------------------
# Strategy (c): bylaws by article
# ---------------------------------------------------------------------------


def article_numbers(text: str) -> list[int]:
    return [int(m.group(2)) for m in _ARTICLE.finditer(text)]


def _merge_small(
    pieces: list[Piece], min_tokens: int, max_tokens: int, tok: Tokenizer
) -> list[Piece]:
    """Join a piece under `min_tokens` with the next one while the result fits the ceiling
    ("Art. 7" + "Art. 8" -> ref "Art. 7-8"): a tiny chunk has too little context to be found."""
    merged: list[Piece] = []
    for piece in pieces:
        if merged and count_tokens(merged[-1].text, tok) < min_tokens:
            joined = merged[-1].text + "\n\n" + piece.text
            if count_tokens(joined, tok) <= max_tokens:
                first = merged[-1].ref.split("-")[0]
                last = piece.ref.removeprefix("Art. ")
                merged[-1] = Piece(
                    f"{first}-{last}" if first != piece.ref else first, joined
                )
                continue
        merged.append(piece)
    return merged


def by_article(
    text: str,
    max_tokens: int,
    overlap: int,
    min_tokens: int = 0,
    tok: Tokenizer = REGEX,
) -> list[Piece]:
    """One chunk per article. Text before the first article is the `preamble`. An article over
    the ceiling is windowed (all its windows keep the article as `ref`); one under `min_tokens`
    is joined with the next."""
    matches = list(_ARTICLE.finditer(text))
    if not matches:
        return (
            fixed_window(text, max_tokens, overlap, ref="preamble", tok=tok)
            if text.strip()
            else []
        )
    pieces: list[Piece] = []
    if text[: matches[0].start()].strip():
        pieces += fixed_window(
            text[: matches[0].start()], max_tokens, overlap, ref="preamble", tok=tok
        )
    for i, m in enumerate(matches):
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.start() : stop].strip()
        ref = f"Art. {m.group(2)}"
        if count_tokens(body, tok) <= max_tokens:
            pieces.append(Piece(ref, body))
        else:
            pieces += fixed_window(body, max_tokens, overlap, ref=ref, tok=tok)
    return _merge_small(pieces, min_tokens, max_tokens, tok) if min_tokens else pieces
