"""Chunking experiment on retrieval quality (card F2-10; decision 27's hypothesis).

Run: `uv run python scripts/chunk_variants.py` -> `reports/e6_chunk_variants.md`.
Mini-corpus: the 20 labelled documents + 300 random others (seed 7), chunked five ways, each
variant in its own schema (`exp_<variant>.chunk`, same tables as production) so the normal search
code runs unchanged through `search_path`. Evaluated on the DEV content questions only.
Re-running reuses finished schemas. Embeds with Voyage (a few million tokens per new variant).
Source: CVM ("Fonte: CVM").
"""

import json
import random
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.retrieval import ContentQuestion, content_ranks, summarise
from dupla_entrada.rag.chunking import Chunk, build_chunks, fixed_window
from dupla_entrada.rag.corpus import (
    CEILING,
    chunk_ipe_document,
    list_ipe_documents,
    read_text,
    tokenizer_for,
)
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.hybrid import configure_session
from dupla_entrada.rag.index import index_chunks
from dupla_entrada.rag.rerank import Reranker

SQL_DIR = Path("sql")
REPORT = Path("reports/e6_chunk_variants.md")
TOKENIZER = "BAAI/bge-m3"  # only to count tokens, as in production
DISTRACTORS = 300
VARIANTS = {  # name -> (strategy, ceiling or window size, overlap)
    "structure_480": ("structure", CEILING, 75),  # production: copied, not re-embedded
    "structure_240": ("structure", 240, 75),
    "window_500_75": ("window", 500, 75),
    "window_250_40": ("window", 250, 40),
    "window_500_0": ("window", 500, 0),
}
COLUMNS = (
    "chunk_id, origin, ref, position, text, text_hash, tokens, metadata, "
    "embedding, embedding_model, embedded_at"
)


def variant_chunks(doc, text, tok, strategy, size, overlap) -> list[Chunk]:
    structured = chunk_ipe_document(
        doc, text, tok, size if strategy == "structure" else CEILING
    )
    if strategy == "structure" or not structured:
        return structured
    pieces = fixed_window(text, size, overlap, tok=tok)
    return build_chunks(f"ipe:{doc.sequence_no}", pieces, structured[0].meta, tok)


def schema_ready(admin, schema: str) -> bool:
    row = admin.execute("SELECT to_regclass(%s)", (f"{schema}.chunk",)).fetchone()
    if row[0] is None:
        return False
    (n,) = admin.execute(
        f"SELECT count(*) FROM {schema}.chunk WHERE embedding IS NULL"
    ).fetchone()
    return n == 0


def build_variant(admin, name, docs_text, embedder, origins) -> None:
    schema = f"exp_{name}"
    if schema_ready(admin, schema):
        print(f"{name}: ready")
        return
    admin.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    admin.commit()
    strategy, size, overlap = VARIANTS[name]
    with psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    ) as conn:
        for file in ("010_chunk.sql", "011_chunk_tsv.sql", "012_lexeme_stat.sql"):
            conn.execute((SQL_DIR / file).read_text("utf-8"))
        conn.commit()
        if name == "structure_480":
            conn.execute(
                f"INSERT INTO chunk ({COLUMNS}) SELECT {COLUMNS} FROM public.chunk WHERE origin = ANY(%s)",
                (origins,),
            )
        else:
            tok = tokenizer_for(TOKENIZER)
            chunks = [
                c
                for doc, text in docs_text
                for c in variant_chunks(doc, text, tok, strategy, size, overlap)
            ]
            embedded, _ = index_chunks(conn, chunks, embedder, VOYAGE_4.name)
            print(
                f"{name}: {len(chunks)} chunks, {embedded} embedded, {embedder.total_tokens:,} tokens billed"
            )
        conn.execute("SELECT refresh_lexeme_stat()")
        conn.execute("ANALYZE chunk")
        conn.commit()


def main() -> None:
    dev = [
        ContentQuestion(**json.loads(x))
        for x in Path("golden/e6_content_dev.jsonl").read_text("utf-8").splitlines()
    ]
    labelled = {
        json.loads(x)["sequence_no"]
        for f in ("dev", "test")
        for x in Path(f"golden/e6_content_{f}.jsonl").read_text("utf-8").splitlines()
    }
    embedder, reranker = Embedder(VOYAGE_4), Reranker()
    with psycopg.connect(settings.database_url) as admin:
        docs = list_ipe_documents(admin)
        by_seq = {d.sequence_no: d for d in docs}
        others = sorted(set(by_seq) - labelled)
        picked = sorted(labelled) + random.Random(7).sample(others, DISTRACTORS)
        origins = [f"ipe:{s}" for s in picked]
        docs_text = [
            (by_seq[s], read_text(by_seq[s].sha256)) for s in picked if s in by_seq
        ]
        docs_text = [(d, t) for d, t in docs_text if t.strip()]
        print(f"mini-corpus: {len(docs_text)} documents")
        for name in VARIANTS:
            build_variant(admin, name, docs_text, embedder, origins)
        vectors = embedder.encode([q.query for q in dev], "query")
    lines = [
        "# E6: chunking variants on a mini-corpus (F2-10)",
        "",
        (
            f"Mini-corpus: 20 labelled documents + {DISTRACTORS} random ones. {len(dev)} DEV content questions, "
            "passage-level. `structure` = by article / by paragraph with a token ceiling; `window` = fixed "
            "window of `size` tokens and `overlap`. 1 question = 2.6 points."
        ),
        "",
        "| variant | chunks | mean tokens | system | company filter | hit@1 | hit@5 | hit@20 | MRR |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name in VARIANTS:
        schema = f"exp_{name}"
        with psycopg.connect(
            settings.database_url, options=f"-c search_path={schema},public"
        ) as conn:
            configure_session(conn)
            n, mean_tokens = conn.execute(
                "SELECT count(*), avg(tokens) FROM chunk"
            ).fetchone()
            for system in ("vector", "hybrid", "rerank"):
                for use_filter in (False, True):
                    ranks = content_ranks(
                        dev, vectors, system, conn, reranker, use_filter
                    )
                    s = summarise(ranks)
                    lines.append(
                        f"| {name} | {n} | {mean_tokens:.0f} | {system} | {'yes' if use_filter else 'no'} "
                        f"| {s['hit@1']:.1%} | {s['hit@5']:.1%} | {s['hit@20']:.1%} | {s['mrr']:.3f} |"
                    )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
