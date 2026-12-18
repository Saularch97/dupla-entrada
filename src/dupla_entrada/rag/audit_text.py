"""Cleaning and sectioning of the audit reports from the `parecer` CSV (card F2-04, RN-21).

Facts measured on the DFP 2025 file (spec F15, F16):
* a report is split into fragments of about 8,000 characters (`NUM_ITEM_PARECER_DECL`): join
  them in item order, with no separator, because a fragment can end in the middle of a word;
* line breaks were lost, so words are glued where a line or paragraph ended:
  `opiniãoNossa`, `relatório.Em` (regex-fixable) and, rarely, `financeirasindividuais`
  (needs a vocabulary);
* section headings are glued to the next word (`OpiniãoExaminamos`), which tells them apart
  from a mention in the body ("conforme a seção Base para opinião").

Pure logic only: no database, no files. Source of the data: CVM ("Fonte: CVM").
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

UP = "A-ZÀ-Ý"
LOW = "a-zà-ÿ"

# Words that are written with an inner capital on purpose.
PROTECTED = {"PricewaterhouseCoopers", "McKinsey", "iFood", "eSocial", "PwC"}

# ---------------------------------------------------------------------------
# Joining the fragments
# ---------------------------------------------------------------------------


def reassemble(fragments: Iterable[tuple[int, str]]) -> str:
    """`(item_no, text)` pairs in any order -> the full text (no separator: cuts fall inside words)."""
    return "".join(text for _, text in sorted(fragments, key=lambda f: f[0]))


# ---------------------------------------------------------------------------
# Approach A: regex on the boundaries
# ---------------------------------------------------------------------------

_BOUNDARIES = [
    re.compile(rf"(?<=[{LOW}])(?=[{UP}])"),  # opiniãoNossa
    re.compile(rf"(?<=[{UP}]{{2}})(?=[{UP}][{LOW}])"),  # KPMGAuditores, SPOpinião
    re.compile(rf"(?<=[{LOW}][.;:])(?=[{UP}])"),  # relatório.Em  (not "S.A.")
    re.compile(rf"(?<=[{LOW}0-9]\))(?=[{UP}])"),  # (iii)Com
    re.compile(rf"(?<=\d)(?=[{UP}][{LOW}])"),  # 2026Pricewaterhouse, F-5Adriano
]
_WORD = re.compile(r"\S+")


def split_glued_regex(text: str) -> str:
    """Insert a space at the boundaries where a line break used to be."""

    def fix(match: re.Match[str]) -> str:
        word = match.group(0)
        for name in PROTECTED:
            if name in word:
                head, _, tail = word.partition(name)
                head = split_glued_regex(head)
                tail = split_glued_regex(tail)
                if head and not head[-1].isspace():  # "daPricewaterhouseCoopers"
                    head += " "
                return head + name + tail
        for pattern in _BOUNDARIES:
            word = pattern.sub(" ", word)
        return word

    return _WORD.sub(fix, text)


# ---------------------------------------------------------------------------
# Approach B: vocabulary + best segmentation (Viterbi on unigram frequencies)
# ---------------------------------------------------------------------------

MAX_WORD = 24
# Pieces shorter than 4 letters must be real function words: the vocabulary also holds table
# fragments such as "nt" or "er" that would make any token splittable.
SHORT_WORDS = {
    "a",
    "e",
    "o",
    "é",
    "à",
    "as",
    "os",
    "de",
    "da",
    "do",
    "em",
    "na",
    "no",
    "ao",
    "um",
    "se",
    "ou",
    "das",
    "dos",
    "nas",
    "nos",
    "uma",
    "que",
    "não",
    "por",
    "com",
    "são",
    "foi",
    "ser",
    "sua",
    "seu",
    "mais",
}
# Shorter OOV tokens are names or typos more often than glue.
MIN_TOKEN_FOR_SEGMENTATION = 10
# Every piece must be a frequent word: real glue joins common words ("demonstrações financeiras"),
# a wrong split of a rare word ("sumarizados") produces rare fragments ("suma riza dos").
MIN_PIECE_COUNT = 100
_LOWER_TOKEN = re.compile(rf"(?<![{UP}{LOW}])[{LOW}]+(?![{UP}{LOW}])")


@dataclass(frozen=True)
class Vocabulary:
    counts: Mapping[str, int]
    total: int

    @classmethod
    def from_counts(cls, counts: Mapping[str, int]) -> "Vocabulary":
        return cls(counts, sum(counts.values()))

    def __contains__(self, word: str) -> bool:
        return word in self.counts

    def logp(self, word: str) -> float:
        return math.log(self.counts[word] / self.total)


def _single_letter_ok(piece: str, start: int, end: int, n: int) -> bool:
    """A glued one-letter word is `a`/`e`/`o` at the start ("econsolidadas") or `e` at the end
    ("individuaise"); anywhere else it is a wrong split ("process a mentos", "provision a")."""
    return (start == 0 and piece in "aeoéà") or (end == n and piece == "e")


def segment(token: str, vocab: Vocabulary) -> list[str] | None:
    """Best split of a lower-case token into vocabulary words, or None if there is none."""
    n = len(token)
    best: list[tuple[float, int] | None] = [None] * (n + 1)
    best[0] = (0.0, 0)
    for end in range(1, n + 1):
        for start in range(max(0, end - MAX_WORD), end):
            prev = best[start]
            piece = token[start:end]
            if prev is None or vocab.counts.get(piece, 0) < MIN_PIECE_COUNT:
                continue
            if len(piece) < 4 and piece not in SHORT_WORDS:
                continue
            if len(piece) == 1 and not _single_letter_ok(piece, start, end, n):
                continue
            score = prev[0] + vocab.logp(piece)
            if best[end] is None or score > best[end][0]:  # type: ignore[index]
                best[end] = (score, start)
    if best[n] is None:
        return None
    words, end = [], n
    while end > 0:
        start = best[end][1]  # type: ignore[index]
        words.append(token[start:end])
        end = start
    return words[::-1]


def split_glued_vocab(text: str, vocab: Vocabulary) -> str:
    """Split long all-lower-case tokens that are not words but are a concatenation of words."""

    def fix(match: re.Match[str]) -> str:
        token = match.group(0)
        if len(token) < MIN_TOKEN_FOR_SEGMENTATION or token in vocab:
            return token
        parts = segment(token, vocab)
        return " ".join(parts) if parts and len(parts) > 1 else token

    return _LOWER_TOKEN.sub(fix, text)


def clean_text(text: str, vocab: Vocabulary | None = None) -> str:
    """The chosen pipeline: regex first, then the vocabulary for what is left."""
    text = split_glued_regex(text)
    return split_glued_vocab(text, vocab) if vocab is not None else text


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

# (name, pattern). Matched on the RAW text: a heading is glued to the next word, a mention is not.
_HEADINGS: list[tuple[str, str]] = [
    (
        "basis_for_opinion",
        r"Base para (?:a )?(?:abstenção de )?[Oo]pinião(?: com ressalvas?| adversa)?",
    ),
    ("opinion", r"(?:Abstenção de )?Opinião(?: com ressalvas?| adversa)?"),
    ("key_audit_matters", r"Principais assuntos de auditoria"),
    ("emphasis", r"Ênfase(?: [a-zà-ÿ]+){0,6}"),
    (
        "going_concern",
        r"Incerteza relevante relacionada com a continuidade operacional",
    ),
    ("other_matters", r"Outros assuntos"),
    ("other_information", r"Outras informações(?: que acompanham[^.]{0,120}?)?"),
    (
        "management_responsibility",
        r"Responsabilidades? da administração e da governança[^.]{0,120}?",
    ),
    (
        "auditor_responsibility",
        r"Responsabilidades? do auditor pela auditoria[^.]{0,120}?",
    ),
]
# A heading starts with a capital letter and is followed by a capital letter, either glued
# ("OpiniãoExaminamos") or after spaces ("Opinião  Examinamos"). A mention in the body ("na
# seção Base para opinião", "“Opinião”") is excluded by what comes before it.
_HEADING_RES = [
    (name, re.compile(rf"(?<![{LOW}])({pat})(?=\s*[{UP}])")) for name, pat in _HEADINGS
]
_MENTION_BEFORE = re.compile(
    r"(?:seção|título|item|tópico|[\"“'‘(])\s*$", re.IGNORECASE
)


@dataclass(frozen=True)
class Section:
    name: str
    text: str


def find_headings(raw: str) -> list[tuple[int, int, str]]:
    """`(start, end, name)` of every heading, in order, overlaps resolved (longest first)."""
    found: list[tuple[int, int, str]] = []
    for name, pattern in _HEADING_RES:
        for m in pattern.finditer(raw):
            if not _MENTION_BEFORE.search(raw[max(0, m.start(1) - 12) : m.start(1)]):
                found.append((m.start(1), m.end(1), name))
    found.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    result: list[tuple[int, int, str]] = []
    for h in found:
        if not result or h[0] >= result[-1][1]:
            result.append(h)
    return result


def split_sections(raw: str) -> list[Section]:
    """Sections by heading. The text before the first heading is the `preamble`."""
    headings = find_headings(raw)
    if not headings:
        return []
    sections = []
    if headings[0][0] > 0:
        sections.append(Section("preamble", raw[: headings[0][0]]))
    for i, (_, end, name) in enumerate(headings):
        stop = headings[i + 1][0] if i + 1 < len(headings) else len(raw)
        sections.append(Section(name, raw[end:stop]))
    return sections


WINDOW_CHARS = 1500
WINDOW_OVERLAP = 200


def split_windows(
    text: str, size: int = WINDOW_CHARS, overlap: int = WINDOW_OVERLAP
) -> list[Section]:
    """Fallback when no headings are found: overlapping windows, cut at a space when possible."""
    if size <= overlap:
        raise ValueError("size must be larger than overlap")
    windows, start = [], 0
    while start < len(text):
        stop = min(start + size, len(text))
        if stop < len(text):
            space = text.rfind(" ", start + size // 2, stop)
            stop = space if space != -1 else stop
        windows.append(Section("window", text[start:stop]))
        if stop >= len(text):
            break
        start = stop - overlap
    return windows


def sectionize(raw: str) -> tuple[list[Section], bool]:
    """Sections of one report and whether the window fallback was used."""
    sections = [s for s in split_sections(raw) if s.name != "preamble"]
    if len({s.name for s in sections}) >= 2:
        return split_sections(raw), False
    return split_windows(raw), True


def count_named_sections(sections: list[Section]) -> int:
    return len({s.name for s in sections if s.name not in {"preamble", "window"}})


def word_counts(texts: Iterable[str]) -> Counter[str]:
    """Lower-case word frequencies (letters only), for building a vocabulary."""
    counts: Counter[str] = Counter()
    for text in texts:
        counts.update(w.lower() for w in re.findall(rf"[{UP}{LOW}]+", text))
    return counts
