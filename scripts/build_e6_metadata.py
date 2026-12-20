"""Build the E6 metadata questions from the IPE catalog (card F2-10). Run once.

"Fatos relevantes da X em março de 2025" -> the set of current catalog documents of company X,
that category, delivered in that month, that have text indexed. The ground truth comes from the
catalog table (the CSV rows), never from the retrieval code. Split by company (`is_test_company`);
the test file is frozen by its sha256. Source: CVM ("Fonte: CVM").

Run: `uv run python scripts/build_e6_metadata.py` (refuses to overwrite a frozen test file).
"""

import hashlib
import json
import random
from collections import defaultdict
from datetime import date
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.golden import is_test_company

MONTHS = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]  # fmt: skip
TEMPLATES = {
    "Fato Relevante": "Fatos relevantes da {company} em {month} de {year}",
    "Comunicado ao Mercado": "Comunicados ao mercado da {company} em {month} de {year}",
}
PER_SPLIT = {"dev": 80, "test": 20}
MAX_DOCS = 10  # a month with more documents than this is not a useful question
SQL = """
SELECT d.cvm_code, c.legal_name, d.category, date_trunc('month', d.delivered_at)::date,
       array_agg(d.sequence_no ORDER BY d.sequence_no)
FROM v_current_ipe_document d JOIN company c USING (cvm_code)
WHERE d.category = ANY(%s)
  AND d.sequence_no IN (SELECT split_part(origin, ':', 2)::bigint FROM chunk GROUP BY origin)
GROUP BY 1, 2, 3, 4"""
GOLDEN = Path("golden")


def main() -> None:
    frozen = GOLDEN / "e6_metadata_test.sha256"
    if frozen.exists():
        raise SystemExit(
            "e6_metadata_test is frozen; delete the .sha256 on purpose to rebuild"
        )
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(SQL, (list(TEMPLATES),)).fetchall()
    pools: dict[str, list[dict]] = defaultdict(list)
    for cvm_code, company, category, month, seqs in rows:
        if len(seqs) > MAX_DOCS:
            continue
        pools["test" if is_test_company(cvm_code) else "dev"].append(
            {
                "query": TEMPLATES[category].format(
                    company=company, month=MONTHS[month.month - 1], year=month.year
                ),
                "cvm_code": cvm_code,
                "category": category,
                "delivered_from": month.isoformat(),
                "delivered_to": (
                    date(month.year + (month.month == 12), month.month % 12 + 1, 1)
                ).isoformat(),  # exclusive upper bound, converted below
                "relevant": [f"ipe:{s}" for s in seqs],
            }
        )
    rnd = random.Random(6)
    for split, n in PER_SPLIT.items():
        pool = sorted(
            pools[split],
            key=lambda q: (q["cvm_code"], q["delivered_from"], q["category"]),
        )
        chosen = rnd.sample(pool, min(n, len(pool)))
        for i, q in enumerate(chosen, start=1):
            q["id"] = f"m-{split}-{i:03d}"
            first_of_next = date.fromisoformat(q["delivered_to"])
            q["delivered_to"] = date.fromordinal(
                first_of_next.toordinal() - 1
            ).isoformat()
        path = GOLDEN / f"e6_metadata_{split}.jsonl"
        path.write_text(
            "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in chosen),
            encoding="utf-8",
        )
        print(split, len(chosen), "of", len(pool), "possible")
    digest = hashlib.sha256(
        (GOLDEN / "e6_metadata_test.jsonl").read_bytes()
    ).hexdigest()
    frozen.write_text(f"{digest}  e6_metadata_test.jsonl\n")


if __name__ == "__main__":
    main()
