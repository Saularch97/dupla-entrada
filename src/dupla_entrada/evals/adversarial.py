"""E4 adversarial cases (card F1-14): hard questions in pt-BR, with expectations taken from the RAW data.

    uv run python -m dupla_entrada.evals.adversarial

Like golden.py, this imports nothing from metrics, the database or the loader. Each case is a question and what
the answer must contain (or must not). Kinds: ambiguous, unknown_company, no_period, restated, scope,
non_calendar, not_applicable, parse.
"""

import csv
import io
import json
import zipfile
from collections import defaultdict
from pathlib import Path

from dupla_entrada.evals.golden import (
    REGISTRY,
    ZIP_PATH,
    bank_codes,
    expected_value,
    load_lines,
)

OUT = Path("golden/adversarial_cases.jsonl")

# Names that really are ambiguous: several active companies share the word.
AMBIGUOUS = [
    "Localiza",
    "Banco",
    "Brasil",
    "Energia",
    "Investimentos",
    "Transmissão",
    "Saneamento",
    "Participações",
]
UNKNOWN = [
    "Empresa Inexistente XYZ",
    "Banco Imaginário Ltda",
    "Xyzzy Holdings",
    "Padaria do Zé",
]
UNIVERSE = [
    "Itaú",
    "Bradesco",
    "Banco do Brasil",
    "Petrobras",
    "Vale",
    "Ambev",
    "WEG",
    "Magazine Luiza",
    "Telefônica",
    "Santander",
    "BTG Pactual",
    "Jalles Machado",
]
BANKS = [
    "Itaú",
    "Bradesco",
    "Banco do Brasil",
    "Santander",
    "BTG Pactual",
    "Banco Votorantim",
]
NOT_APPLICABLE = [
    ("margem líquida", "roe"),
    ("receita", "financial_intermediation_income"),
    ("dívida bruta", None),
    ("lucro bruto", None),
]
PARSE = [
    ("lucro líquido da Vale", "ano"),
    ("como está a Vale em 2025", "métrica"),
    ("lucro líquido em 2025", "empresa"),
    ("", "ano"),
]


def read_index(zip_path: Path) -> list[dict]:
    with zipfile.ZipFile(zip_path) as archive:
        text = io.TextIOWrapper(
            archive.open("dfp_cia_aberta_2025.csv"), encoding="latin-1", newline=""
        )
        return list(csv.DictReader(text, delimiter=";"))


def case(kind: str, question: str, **extra: object) -> dict:
    return {"id": "", "kind": kind, "question": question, **extra}


def build_cases(zip_path: Path = ZIP_PATH, registry: Path = REGISTRY) -> list[dict]:
    index = read_index(zip_path)
    versions: dict[tuple[int, str], dict] = {}
    for row in index:
        key = (int(row["CD_CVM"]), row["DT_REFER"])
        if int(row["VERSAO"]) >= int(versions.get(key, {"VERSAO": 0})["VERSAO"]):
            versions[key] = row
    lines, conflicts = load_lines(zip_path)
    banks = bank_codes(registry)
    cases: list[dict] = []

    for name in AMBIGUOUS:
        cases.append(
            case(
                "ambiguous",
                f"lucro líquido da {name} em 2025",
                expect=["Qual empresa você quer dizer?"],
                absent=["R$"],
            )
        )
    for name in UNKNOWN:
        cases.append(
            case(
                "unknown_company",
                f"lucro líquido da {name} em 2025",
                expect=["Não encontrei a empresa"],
                absent=["R$"],
            )
        )
    for name in UNIVERSE:
        for year in (2015, 2031):
            cases.append(
                case(
                    "no_period",
                    f"lucro líquido da {name} em {year}",
                    expect=["PeriodNotFound"],
                    absent=["R$"],
                )
            )
    for question, missing in PARSE:
        cases.append(
            case(
                "parse",
                question,
                expect=[f"Não encontrei o {missing}" if missing in ("ano",) else "Não"],
                absent=["R$"],
            )
        )
    for bank in BANKS:
        for metric, suggestion in NOT_APPLICABLE:
            expect = ["MetricNotApplicable"] + ([suggestion] if suggestion else [])
            cases.append(
                case(
                    "not_applicable",
                    f"{metric} do {bank} em 2025",
                    expect=expect,
                    absent=["R$"],
                )
            )

    # Restated companies (version > 1): the answer must cite the highest version and its value.
    restated = [
        v
        for (cvm, ref), v in sorted(versions.items())
        if int(v["VERSAO"]) > 1 and cvm not in banks
    ]
    for row in restated[:: max(1, len(restated) // 15)][:15]:
        cvm, ref = int(row["CD_CVM"]), row["DT_REFER"]
        scope = (
            "consolidated"
            if (cvm, ref, "consolidated", "DRE") in lines
            else "individual"
        )
        value = expected_value(
            "net_income", lines.get((cvm, ref, scope, "DRE"), {}), False
        )
        if value is not None and (cvm, ref, scope, "DRE") not in conflicts:
            cases.append(
                case("restated", f"lucro líquido da {row['DENOM_CIA']} em 2025", expect=[f"versão do documento: {row['VERSAO']}"],
                     absent=[], expected_value=str(value), expected_cvm=cvm)
            )  # fmt: skip

    # Individual requested: companies with both scopes whose values differ.
    both = defaultdict(dict)
    for (cvm, ref, scope, statement), accounts in lines.items():
        if statement == "DRE":
            both[(cvm, ref)][scope] = expected_value(
                "net_income", accounts, cvm in banks
            )
    picked = [
        k
        for k, v in sorted(both.items())
        if v.get("consolidated") is not None
        and v.get("individual") is not None
        and v["consolidated"] != v["individual"]
    ]
    for cvm, ref in picked[:: max(1, len(picked) // 10)][:10]:
        name = versions[(cvm, ref)]["DENOM_CIA"]
        cases.append(
            case("scope", f"lucro líquido individual da {name} em 2025", expect=["escopo: individual"], absent=["escopo: consolidated"],
                 expected_value=str(both[(cvm, ref)]["individual"]), expected_cvm=cvm)
        )  # fmt: skip

    # Fiscal year that does not end in December: "2025" is the year that ENDS in 2025.
    odd = [(c, r) for (c, r) in sorted(versions) if not r.endswith("-12-31")]
    for cvm, ref in odd[:10]:
        name = versions[(cvm, ref)]["DENOM_CIA"]
        cases.append(
            case(
                "non_calendar",
                f"lucro líquido da {name} em 2025",
                expect=[f"exercício encerrado em {ref}"],
                absent=[],
                expected_cvm=cvm,
            )
        )
    for number, item in enumerate(cases, 1):
        item["id"] = f"E4-{number:03d}"
    return cases


def write_cases(out: Path = OUT) -> int:
    cases = build_cases()
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases),
        encoding="utf-8",
    )
    return len(cases)


if __name__ == "__main__":
    print(write_cases(), "cases written to", OUT)
