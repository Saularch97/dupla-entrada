"""Quality report of the audit-report cleaning and sectioning (card F2-04): `reports/audit_text_quality.md`.

Run: `uv run python -m dupla_entrada.rag.audit_report`
Needs `data/vocab_pt.json` (see `scripts/build_vocab.py`). Source: CVM ("Fonte: CVM").
"""

import json
import re
from collections import Counter
from pathlib import Path

from dupla_entrada.rag.audit_data import AuditReport, load_vocabulary, read_reports
from dupla_entrada.rag.audit_text import (
    LOW,
    UP,
    Vocabulary,
    clean_text,
    count_named_sections,
    sectionize,
    split_glued_regex,
    split_glued_vocab,
)

ZIP = Path("data/downloads/dfp_cia_aberta_2025.zip")
VOCAB = Path("data/vocab_pt.json")
SAMPLES = Path("golden/audit_glue_samples.json")
REPORT = Path("reports/audit_text_quality.md")
MIN_SECTIONS = 3

_CAMEL = re.compile(rf"[{LOW}][{UP}]")
_PUNCT_GLUE = re.compile(rf"[{LOW}][.;:][{UP}]")
_LOWER_TOKEN = re.compile(rf"(?<![{UP}{LOW}])[{LOW}]{{10,}}(?![{UP}{LOW}])")


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "-"


def remaining_glue(text: str, vocab: Vocabulary) -> tuple[int, int]:
    """(boundary glue the regex would still split, long lower-case tokens the vocabulary would split)."""
    boundary = len(_CAMEL.findall(text)) + len(_PUNCT_GLUE.findall(text))
    lexical = sum(
        1
        for t in _LOWER_TOKEN.findall(text)
        if t not in vocab and split_glued_vocab(t, vocab) != t
    )
    return boundary, lexical


def glue_section(reports: list[AuditReport], vocab: Vocabulary) -> list[str]:
    raws = [r.text for r in reports]
    variants = {
        "none (raw)": raws,
        "A: regex": [split_glued_regex(t) for t in raws],
        "B: vocabulary": [split_glued_vocab(t, vocab) for t in raws],
        "A + B (chosen)": [clean_text(t, vocab) for t in raws],
    }
    lines = [
        "## Glued words: approaches compared",
        "",
        f"{len(reports):,} reports. Residual = glue that a second pass would still split, over all reports.",
        "",
        "| Approach | Boundary glue left | Lower-case glue left |",
        "|---|---:|---:|",
    ]
    for name, texts in variants.items():
        b = sum(remaining_glue(t, vocab)[0] for t in texts)
        lx = sum(remaining_glue(t, vocab)[1] for t in texts)
        lines.append(f"| {name} | {b:,} | {lx:,} |")
    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))["samples"]
    lines += [
        "",
        "### Precision on 30 hand-judged changes per approach",
        "",
        "| Approach | correct | incomplete | wrong |",
        "|---|---:|---:|---:|",
    ]
    for approach in ("regex", "vocabulary"):
        c = Counter(s["label"] for s in samples if s["approach"] == approach)
        lines.append(
            f"| {approach} | {c['correct']} | {c['incomplete']} | {c['wrong']} |"
        )
    fn = {
        "regex": split_glued_regex,
        "vocabulary": lambda t: split_glued_vocab(t, vocab),
    }
    fixed = [
        f"`{s['before']}`: judged `{s['after_when_judged']}`, now `{fn[s['approach']](s['before'])}`"
        for s in samples
        if s["label"] == "wrong"
        and fn[s["approach"]](s["before"]) != s["after_when_judged"]
    ]
    lines += [
        "",
        "Wrong splits changed by a later rule (the sample was judged before it):",
        "",
    ]
    lines += [f"- {f}" for f in fixed] or ["- none"]
    return lines + [""]


def sections_section(reports: list[AuditReport]) -> list[str]:
    auditors = [r for r in reports if r.kind == "auditor_report"]
    counts: Counter[int] = Counter()
    failures = []
    for r in auditors:
        sections, fallback = sectionize(r.text)
        n = count_named_sections(sections)
        counts[n] += 1
        if n < MIN_SECTIONS:
            failures.append((r, n, fallback))
    ok = sum(v for k, v in counts.items() if k >= MIN_SECTIONS)
    lines = [
        "## Sections of the auditor's report",
        "",
        f"Reports with at least {MIN_SECTIONS} named sections: **{ok:,} of {len(auditors):,} ({_pct(ok, len(auditors))})**.",
        "",
        "| Named sections | Reports |",
        "|---:|---:|",
    ]
    lines += [f"| {k} | {v:,} |" for k, v in sorted(counts.items())]
    lines += [
        "",
        f"### The {len(failures)} reports below the threshold (window fallback used)",
        "",
    ]
    lines += [
        "| CNPJ | opinion | sections found | chars | starts with |",
        "|---|---|---:|---:|---|",
    ]
    for r, n, _ in failures:
        start = r.text[:70].replace("|", "/")
        lines.append(
            f"| {r.cnpj} | {r.opinion_type} | {n} | {len(r.text):,} | {start} |"
        )
    return lines + [""]


def overview(reports: list[AuditReport]) -> list[str]:
    by_kind = Counter(r.kind for r in reports)
    by_opinion = Counter(r.opinion_type for r in reports if r.kind == "auditor_report")
    lines = ["## What is indexed (RN-21)", "", "| Kind | Reports |", "|---|---:|"]
    lines += [f"| {k} | {v:,} |" for k, v in sorted(by_kind.items())]
    lines += [
        "",
        "`TP_RELAT_AUD` (filterable metadata, auditor's report only):",
        "",
        "| Opinion | Reports |",
        "|---|---:|",
    ]
    lines += [f"| {k} | {v:,} |" for k, v in sorted(by_opinion.items(), key=str)]
    return lines + [""]


def main() -> None:
    reports = read_reports(ZIP)
    vocab = load_vocabulary(VOCAB)
    lines = [
        "# Audit reports: cleaning and sections",
        "",
        "Fonte: CVM (ODbL), DFP 2025, file `parecer`.",
        "",
    ]
    lines += (
        overview(reports) + glue_section(reports, vocab) + sections_section(reports)
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
