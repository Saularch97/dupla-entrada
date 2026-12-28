"""Pick the "inconclusivo" threshold on DEV (card F2-12, decision 36).

Top-1 rerank score for questions the corpus answers (E6 content dev) against questions it cannot
answer (golden/e7_unanswerable_dev.jsonl). The threshold is the cut that keeps every answerable
question and refuses as many unanswerable ones as possible; the report shows both curves so the
choice is visible. Calls Voyage only (no LLM). Test is never touched.
"""

import json
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.generate import retrieve
from dupla_entrada.rag.hybrid import configure_session
from dupla_entrada.rag.rerank import Reranker


def read(path: str) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text("utf-8").splitlines() if x]


def main() -> None:
    answerable = read("golden/e6_content_dev.jsonl")
    unanswerable = read("golden/e7_unanswerable_dev.jsonl")
    embedder, reranker = Embedder(VOYAGE_4), Reranker()
    scores: dict[str, list[tuple[str, float]]] = {"answerable": [], "unanswerable": []}
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)
        for kind, rows in (("answerable", answerable), ("unanswerable", unanswerable)):
            for q in rows:
                top = retrieve(
                    conn,
                    embedder,
                    reranker,
                    q["query"],
                    Filters(cvm_code=q["cvm_code"]),
                )
                scores[kind].append((q["id"], top[0].score if top else 0.0))
    lines = [
        "# Threshold calibration (dev)",
        "",
        "| question | kind | top-1 score |",
        "|---|---|---|",
    ]
    for kind, rows in scores.items():
        lines += [
            f"| {i} | {kind} | {s:.3f} |" for i, s in sorted(rows, key=lambda r: r[1])
        ]
    a = sorted(s for _, s in scores["answerable"])
    u = sorted(s for _, s in scores["unanswerable"])
    lines += [
        "",
        f"answerable: min {a[0]:.3f}, p10 {a[len(a) // 10]:.3f}, median {a[len(a) // 2]:.3f}",
    ]
    lines += [
        f"unanswerable: median {u[len(u) // 2]:.3f}, max {u[-1]:.3f}",
        "",
        "| threshold | answerable kept | unanswerable refused |",
        "|---|---|---|",
    ]
    for t in (0.2, 0.3, 0.4, 0.5, 0.6, 0.65, 0.7):
        kept = sum(s >= t for s in a)
        refused = sum(s < t for s in u)
        lines.append(f"| {t} | {kept}/{len(a)} | {refused}/{len(u)} |")
    Path("reports/e7_threshold.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines[-14:]))


if __name__ == "__main__":
    main()
