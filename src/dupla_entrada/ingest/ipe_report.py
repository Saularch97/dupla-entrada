"""Count report of the IPE catalog and the corpus budget (card F2-01).

Writes `reports/ipe_catalog.md` (summary) and `reports/ipe_catalog_counts.csv`
(documents per company x category x year). Same database, same files: no timestamps,
so a rerun leaves `git diff` empty.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import csv
from pathlib import Path

import psycopg

# Download time is the binding limit: one request per 1.5 s (project rule), plus transfer.
SECONDS_PER_DOCUMENT = (
    1.5 + 1.0
)  # politeness delay + assumed transfer time [hypothesis]
BYTES_PER_DOCUMENT = 165_000  # mean of the 3 sample PDFs (73 KB to 339 KB) [hypothesis]

COUNTS_SQL = """
SELECT u.cvm_code, c.legal_name, d.category, extract(year FROM d.delivered_at)::int AS year,
       count(*) AS documents
FROM v_corpus_candidate d
JOIN universe_company u USING (cvm_code)
JOIN company c USING (cvm_code)
GROUP BY 1, 2, 3, 4
ORDER BY 1, 3, 4
"""


def fetch_counts(conn: psycopg.Connection) -> list[tuple[int, str, str, int, int]]:
    return conn.execute(COUNTS_SQL).fetchall()


def funnel(conn: psycopg.Connection) -> list[tuple[str, int]]:
    def count(sql: str) -> int:
        row = conn.execute(sql).fetchone()
        assert row is not None
        return row[0]

    return [
        (
            "rows in `ipe_document` (useful categories, companies with DFP, all versions)",
            count("SELECT count(*) FROM ipe_document"),
        ),
        (
            "current versions only (`v_current_ipe_document`)",
            count("SELECT count(*) FROM v_current_ipe_document"),
        ),
        (
            "in the MVP universe, since 2024 and worth downloading (`v_corpus_candidate`)",
            count("SELECT count(*) FROM v_corpus_candidate"),
        ),
    ]


def render_markdown(
    counts: list[tuple[int, str, str, int, int]], steps: list[tuple[str, int]]
) -> str:
    total = steps[-1][1]
    hours = total * SECONDS_PER_DOCUMENT / 3600
    megabytes = total * BYTES_PER_DOCUMENT / 1_000_000
    by_category: dict[str, dict[int, int]] = {}
    by_company: dict[str, int] = {}
    for _, name, category, year, documents in counts:
        by_category.setdefault(category, {}).setdefault(year, 0)
        by_category[category][year] += documents
        by_company[name] = by_company.get(name, 0) + documents
    years = sorted({year for row in by_category.values() for year in row})

    lines = ["# IPE catalog: counts and corpus budget", "", "Fonte: CVM (ODbL).", ""]
    lines += ["## Funnel", "", "| Step | Documents |", "|---|---:|"]
    lines += [f"| {label} | {n:,} |" for label, n in steps]
    lines += ["", "## Corpus candidates by category and year", ""]
    lines += [
        "| Category | " + " | ".join(map(str, years)) + " | Total |",
        "|---|" + "---:|" * (len(years) + 1),
    ]
    for category, per_year in sorted(
        by_category.items(), key=lambda x: -sum(x[1].values())
    ):
        cells = " | ".join(f"{per_year.get(year, 0):,}" for year in years)
        lines.append(f"| {category} | {cells} | {sum(per_year.values()):,} |")
    lines += [
        "",
        "## Corpus candidates by company",
        "",
        "| Company | Documents |",
        "|---|---:|",
    ]
    lines += [
        f"| {name} | {n:,} |"
        for name, n in sorted(by_company.items(), key=lambda x: (-x[1], x[0]))
    ]
    lines += [
        "",
        "## Budget (estimates are hypotheses until F2-02 measures them)",
        "",
        f"- PDFs to download: **{total:,}**.",
        f"- Time: about {hours:.1f} h at {SECONDS_PER_DOCUMENT} s per document (1.5 s politeness delay + assumed transfer).",
        f"- Disk: about {megabytes:,.0f} MB at {BYTES_PER_DOCUMENT // 1000} KB per document.",
        "- Full counts per company, category and year: `reports/ipe_catalog_counts.csv`.",
        "",
    ]
    return "\n".join(lines)


def write_reports(conn: psycopg.Connection, directory: Path) -> None:
    counts = fetch_counts(conn)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "ipe_catalog.md").write_text(
        render_markdown(counts, funnel(conn)), encoding="utf-8"
    )
    with (directory / "ipe_catalog_counts.csv").open(
        "w", encoding="utf-8", newline=""
    ) as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["cvm_code", "company", "category", "year", "documents"])
        writer.writerows(counts)


def main() -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        write_reports(conn, Path("reports"))
    print("wrote reports/ipe_catalog.md and reports/ipe_catalog_counts.csv")


if __name__ == "__main__":
    main()
