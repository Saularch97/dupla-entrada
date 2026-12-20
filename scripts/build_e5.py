"""Build the E5 golden set (card F2-11). Run once; refuses to overwrite a frozen test file.

Run: `uv run python scripts/build_e5.py`. Split by company (`is_test_company`).
Source: CVM ("Fonte: CVM").
"""

import hashlib
import json
from pathlib import Path

from dupla_entrada.evals.audit_golden import build_cases
from dupla_entrada.evals.golden import is_test_company

GOLDEN = Path("golden")
ZIP = Path("data/downloads/dfp_cia_aberta_2025.zip")


def main() -> None:
    frozen = GOLDEN / "e5_test.sha256"
    if frozen.exists():
        raise SystemExit("e5_test is frozen; delete the .sha256 on purpose to rebuild")
    cases, ambiguous = build_cases(ZIP)
    for c in cases:
        c["id"] = f"a-{c['cvm_code']}-{c['year']}"
    splits = {"dev": [], "test": []}
    for c in cases:
        splits["test" if is_test_company(c["cvm_code"]) else "dev"].append(c)
    for name, rows in splits.items():
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        (GOLDEN / f"e5_{name}.jsonl").write_text(text, encoding="utf-8")
        modified = sum(r["expected"] != "unqualified" for r in rows)
        print(f"{name}: {len(rows)} cases, {modified} modified")
    digest = hashlib.sha256((GOLDEN / "e5_test.jsonl").read_bytes()).hexdigest()
    frozen.write_text(f"{digest}  e5_test.jsonl\n")
    print(f"{ambiguous} keys skipped (no unique CD_CVM)")


if __name__ == "__main__":
    main()
