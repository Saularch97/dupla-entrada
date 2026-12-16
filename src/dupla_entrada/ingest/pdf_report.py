"""State report of the PDF download (card F2-02): `reports/ipe_download.md`.

Counts only the corpus candidates (`v_corpus_candidate`). Source: CVM ("Fonte: CVM").
"""

from pathlib import Path

import psycopg

STATES = ("pending", "ok", "suspect", "not_pdf", "error")

SCOPE = "sequence_no IN (SELECT sequence_no FROM v_corpus_candidate)"


def render(conn: psycopg.Connection) -> str:
    def rows(sql: str):
        return conn.execute(sql).fetchall()

    by_state = dict(
        rows(
            f"SELECT download_status, count(*) FROM ipe_document WHERE {SCOPE} GROUP BY 1"
        )
    )
    total = sum(by_state.values())
    sizes = rows(
        f"""SELECT count(*), coalesce(sum(size_bytes), 0)::bigint, coalesce(avg(size_bytes), 0)::bigint,
                   coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY size_bytes), 0)::bigint,
                   coalesce(percentile_cont(0.95) WITHIN GROUP (ORDER BY size_bytes), 0)::bigint,
                   coalesce(max(size_bytes), 0)
            FROM ipe_document WHERE {SCOPE} AND size_bytes IS NOT NULL"""
    )[0]
    unique_files = rows(
        f"SELECT count(DISTINCT sha256) FROM ipe_document WHERE {SCOPE} AND sha256 IS NOT NULL"
    )[0][0]
    attempts = rows(
        f"SELECT attempts, count(*) FROM ipe_document WHERE {SCOPE} AND attempts > 0 GROUP BY 1 ORDER BY 1"
    )
    by_category = rows(
        f"""SELECT category, download_status, count(*) FROM ipe_document
            WHERE {SCOPE} GROUP BY 1, 2 ORDER BY 1, 2"""
    )
    problems = rows(
        f"""SELECT sequence_no, download_status, attempts, left(coalesce(last_error, ''), 90)
            FROM ipe_document WHERE {SCOPE} AND download_status IN ('suspect', 'not_pdf', 'error')
            ORDER BY download_status, sequence_no LIMIT 15"""
    )

    lines = ["# IPE PDF download: state report", "", "Fonte: CVM (ODbL).", ""]
    lines += ["## States", "", "| State | Documents |", "|---|---:|"]
    lines += [f"| {state} | {by_state.get(state, 0):,} |" for state in STATES]
    lines += [f"| **total** | **{total:,}** |", ""]
    n, total_bytes, mean, median, p95, biggest = sizes
    lines += ["## Size (documents with a stored file)", ""]
    lines += [
        f"- Files stored: {n:,} documents, {unique_files:,} distinct files (content-addressed: identical PDFs share one file).",
        (
            f"- Total {total_bytes / 1e6:,.0f} MB; mean {mean / 1e3:,.0f} KB, "
            f"median {median / 1e3:,.0f} KB, p95 {p95 / 1e3:,.0f} KB, max {biggest / 1e6:,.1f} MB."
        ),
        "",
        "## Attempts per document (1 = first try worked)",
        "",
        "| Attempts | Documents |",
        "|---:|---:|",
    ]
    lines += [f"| {a} | {c:,} |" for a, c in attempts]
    lines += [
        "",
        "## By category",
        "",
        "| Category | State | Documents |",
        "|---|---|---:|",
    ]
    lines += [f"| {c} | {s} | {n:,} |" for c, s, n in by_category]
    lines += ["", "## First non-ok documents", ""]
    if problems:
        lines += ["| sequence_no | state | attempts | detail |", "|---:|---|---:|---|"]
        lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in problems]
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def main() -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        text = render(conn)
    Path("reports").mkdir(exist_ok=True)
    Path("reports/ipe_download.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
