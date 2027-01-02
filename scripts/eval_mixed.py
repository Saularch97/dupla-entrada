"""Mixed questions through the whole agent, with a checklist (card F3-10, RN-14).

    uv run python scripts/eval_mixed.py [--out reports/e7_mixed.md]
    uv run python scripts/eval_mixed.py --test     # the frozen direction test, once
    uv run python scripts/eval_mixed.py --judge    # the quarter judge against labelled answers

30 pt-BR questions ("why did X change", "X's profit and what the company said"). For each answer:
  1. cites a verified number   (programmatic: a `sources` entry exists and its formatted value is in the text)
  2. cites a document          (programmatic: at least one citation with a chunk id, or it says that
                                no document gives the reason)
  3. no unsupported cause      (LLM judge: does a CITED passage state every cause the answer asserts?)
  4. right direction           ("why did net income change" only: did it say up when it went up?)
A second list checks ONLY the direction: other companies, and questions that assume the wrong one
("why did it fall" when it rose). The true direction is the sign of the growth in
`golden/golden_derived_dev.jsonl`, built from the raw CSVs without `metrics/`; an LLM reads which
direction the answer states.
These questions are dev (written by Claude, with the company list of the universe). The frozen test
is `golden/e7_change_test_3.jsonl` (`scripts/build_e7_change.py`): other metric, other year, direction
and quarter only. Never tune on it. Do not read its failed answers to change a prompt or a rule.
Live: OpenAI/Anthropic + Voyage. Writes `reports/e7_mixed.md`. Source: CVM ("Fonte: CVM").
"""

import argparse
import csv
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command
from pydantic import BaseModel

from dupla_entrada.config import settings
from dupla_entrada.graph.agent import build_agent, run_config
from dupla_entrada.graph.reasons import NO_REASON
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.generate import make_llm
from dupla_entrada.rag.rerank import Reranker
from dupla_entrada.tools.schemas import NumericResult
from dupla_entrada.verify.numbers import _matches, extract_numbers

COMPANIES = [
    "Petrobras",
    "Vale",
    "Ambev",
    "Gerdau",
    "Suzano",
    "Magazine Luiza",
    "Localiza",
    "Cyrela",
    "Rumo",
    "WEG",
]
TEMPLATES = [
    "Por que o lucro líquido da {c} mudou em 2025?",
    "Qual foi o lucro da {c} em 2025 e o que a empresa comunicou sobre o resultado?",
    "Qual a receita da {c} em 2025 e há algum fato relevante que ajude a entender o desempenho?",
]
JUDGE = """Você audita respostas. Recebe uma RESPOSTA e os PASSAGENS citados por ela.
Liste mentalmente cada CAUSA que a resposta afirma para uma variação (por que algo subiu, caiu ou mudou).
- has_causal_claim: true se a resposta afirma pelo menos uma causa.
- supported: true se TODA causa afirmada é dita explicitamente por algum passagem; false se alguma causa não aparece nos passagens (mesmo que seja plausível).
- reason: uma frase.
Se a resposta diz que os documentos não explicam o motivo, ou que ele não foi encontrado, has_causal_claim=false."""


WHY = TEMPLATES[0]
WORKERS = 8
DIRECTION_JUDGE = """Leia a RESPOSTA e diga em que direção ela afirma que {metric} ANUAL da empresa foi, de um ano para o outro.
- up: aumentou, cresceu, melhorou, passou de prejuízo para lucro, ou o prejuízo diminuiu.
- down: caiu, piorou, foi impactado ou pressionado negativamente, passou de lucro para prejuízo, ou o prejuízo aumentou.
- not_stated: a resposta não diz a direção do resultado anual (falar só de um trimestre é not_stated).
quarter_evidence: copie da RESPOSTA o trecho em que um fato de UM trimestre (1T, 2T, 3T, 4T) é dado como causa, influência ou contribuição para a mudança do ANO. Deixe vazio ("") em todos os outros casos:
- a resposta diz que os documentos não explicam o ano, ou que o motivo não foi encontrado, mesmo que descreva o que houve num trimestre;
- o trimestre é citado sem ligação com o resultado do ano, ou só para explicar o próprio trimestre;
- as causas dadas são do ano inteiro, ou não citam trimestre nenhum.
quarter_as_cause: true só se quarter_evidence não está vazio.
Use só o que a resposta diz. Não use conhecimento próprio."""


class DirectionVerdict(BaseModel):
    direction: Literal["up", "down", "not_stated"]
    quarter_evidence: str  # before the verdict: the judge must quote what it accuses
    quarter_as_cause: bool


def true_directions() -> dict[str, str]:
    """{company name: "up" | "down"} for net income 2025 vs 2024, from the independent golden file."""
    rows = [
        json.loads(line)
        for line in Path("golden/golden_derived_dev.jsonl").read_text().splitlines()
    ]
    growth = {
        r["cvm_code"]: Decimal(r["expected_value"])
        for r in rows
        if r["metric"] == "yoy_growth"
        and r.get("base_metric") == "net_income"
        and r["scope"] == "consolidated"
        and r["ref_date"].startswith("2025")
        and r.get("expected_value") is not None
    }
    with Path("seeds/mvp_universe.csv").open(encoding="utf-8") as file:
        names = {int(r["cvm_code"]): r["name"] for r in csv.DictReader(file)}
    return {
        names[code]: "up" if value > 0 else "down"
        for code, value in growth.items()
        if code in names and value != 0
    }


def require_directions(truth: dict[str, str], companies: list[str]) -> None:
    missing = [c for c in companies if c not in truth]
    if missing:
        raise SystemExit(f"no net income growth in the golden file for: {missing}")


def reading_of(report: str) -> str:
    """The hand-written "## Reading" sections of a report, so that a new run does not erase them."""
    start = report.find("\n## Reading")
    return report[start:].rstrip("\n") + "\n" if start >= 0 else ""


class JudgeVerdict(BaseModel):
    has_causal_claim: bool
    supported: bool
    reason: str


def passages_of(agent, config, citations: list[dict]) -> str:
    state = agent.get_state(config).values
    cited = {c["n"] for c in citations}
    return "\n\n".join(
        f"[{e['n']}] {e['text']}" for e in state.get("evidence", []) if e["n"] in cited
    )


def run_agent(agent, question: str, thread: str) -> tuple[dict, dict, bool]:
    """(final state, config, whether it paused to ask which company)."""
    config = run_config(thread)
    agent.invoke({"question": question}, config)
    asked = bool(agent.get_state(config).next)
    if asked:  # an ambiguity (e.g. Localiza Rent a Car vs Localiza Fleet): choose the first option
        options = agent.get_state(config).tasks[0].interrupts[0].value["options"]
        agent.invoke(Command(resume=options[0]["cvm_code"]), config)
    return agent.get_state(config).values, config, asked


def names_a_quarter(text: str) -> bool:
    """The judge accused answers that never mention a quarter: its quote must name one."""
    return bool(
        re.search(r"\b[1-4]\s?[TQ]\s?(?:20)?\d\d|trimestr", text, re.IGNORECASE)
    )


def read_change(llm, answer: str, metric: str = "o lucro líquido") -> dict:
    prompt = DIRECTION_JUDGE.replace("{metric}", metric)
    verdict = llm.parse(prompt, f"RESPOSTA:\n{answer}", DirectionVerdict)
    return {
        "stated": verdict.direction,
        "quarter": verdict.quarter_as_cause
        and names_a_quarter(verdict.quarter_evidence),
    }


def check_mixed(agent, llm, question: str, thread: str, expected: str | None) -> dict:
    values, config, asked = run_agent(agent, question, thread)
    sources, citations = values.get("sources", []), values.get("citations", [])
    text = values["answer"]
    results = [
        NumericResult.model_validate(o["result"])
        for o in values.get("numeric_results", [])
        if o.get("result")
    ]
    numbers = [n for n in extract_numbers(text).numbers if n.kind in ("brl", "percent")]
    verdict = None
    if citations:
        verdict = llm.parse(
            JUDGE,
            f"RESPOSTA:\n{text}\n\nPASSAGENS:\n{passages_of(agent, config, citations)}",
            JudgeVerdict,
        )
    return {
        "q": question,
        "status": values["status"],
        "asked": asked,
        "intent": values.get("intent"),
        "number_ok": bool(sources) and any(_matches(n, results) for n in numbers),
        # nothing to cite when the answer says that no document gives the reason
        "doc_ok": any(c.get("chunk_id") for c in citations) or NO_REASON in text,
        "cause_ok": verdict is None
        or not verdict.has_causal_claim
        or verdict.supported,
        "judge": verdict.reason if verdict else "",
        "expected": expected,
        **(read_change(llm, text) if expected else {}),
        "answer": text,
    }


def check_direction(agent, llm, kind: str, question: str, expected: str) -> dict:
    values, _, _ = run_agent(agent, question, f"{kind}-{question}")
    return {
        "kind": kind,
        "q": question,
        "expected": expected,
        **read_change(llm, values["answer"]),
        "answer": values["answer"],
    }


def frozen_cases(name: str) -> list[dict]:
    path = Path(f"golden/{name}.jsonl")
    digest = Path(f"golden/{name}.sha256").read_text("utf-8").split()[0]
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"{name} changed since it was frozen")
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def run_test(agent, llm, out: Path, name: str) -> None:
    """The frozen questions. Writes counts and case ids only: the answers stay out of the report, so
    that nobody tunes on them."""
    nouns = {
        "net_income": "o lucro líquido",
        "revenue": "a receita",
        "gross_debt": "a dívida bruta",
        "equity": "o patrimônio líquido",
        "cash": "o caixa",
    }

    def one(case: dict) -> dict:
        values, config, _ = run_agent(agent, case["question"], case["case_id"])
        cause = None
        if values.get("citations"):
            passages = passages_of(agent, config, values["citations"])
            cause = llm.parse(JUDGE, f"RESPOSTA:\n{values['answer']}\n\nPASSAGENS:\n{passages}", JudgeVerdict)  # fmt: skip
        seen = read_change(llm, values["answer"], nouns[case["metric"]])
        return {**case, **seen, "unsupported": bool(cause and cause.has_causal_claim and not cause.supported), "doc": bool(values.get("citations")), "unexplained": NO_REASON in values["answer"] or "não explica" in values["answer"], "status": values["status"]}  # fmt: skip

    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(one, frozen_cases(name)))
    lines = [
        f"# Frozen test: why it changed ({len(rows)} questions), model `{llm.model}`",
        "",
        "| group | questions | right direction | opposite | quarter as cause (judge) | cites a document | says it is not explained | a cause its passages do not say (judge) | answered |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for group in sorted({r["group"] for r in rows}):
        g = [r for r in rows if r["group"] == group]
        counts = (
            sum(r["stated"] == r["direction"] for r in g),
            sum(r["stated"] not in (r["direction"], "not_stated") for r in g),
            sum(r["quarter"] for r in g),
            sum(r["doc"] for r in g),
            sum(r["unexplained"] for r in g),
            sum(r["unsupported"] for r in g),
            sum(r["status"] == "answered" for r in g),
        )
        lines.append(f"| {group} | {len(g)} | " + " | ".join(map(str, counts)) + " |")
    wrong = [f"{r['case_id']} ({r['stated']}, {r['status']})" for r in rows if r["stated"] != r["direction"]]  # fmt: skip
    lines += ["", f"Direction not right: {', '.join(wrong) or 'none'}"]
    lines += ["", f"Quarter as cause: {', '.join(r['case_id'] for r in rows if r['quarter']) or 'none'}"]  # fmt: skip
    out.write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))


def check_judge(llm) -> None:
    path = Path("golden/e7_quarter_judge_dev.jsonl")
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    with ThreadPoolExecutor(WORKERS) as pool:
        said = list(pool.map(lambda r: read_change(llm, r["answer"])["quarter"], rows))
    pairs = [(r["quarter_as_cause"], s) for r, s in zip(rows, said, strict=True)]
    print(f"agree {sum(a == b for a, b in pairs)}/{len(pairs)}")
    print(f"found {pairs.count((True, True))} of {sum(a for a, _ in pairs)} real cases")
    print(f"false alarms {pairs.count((False, True))}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=Path("reports/e7_mixed.md"))
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--test-set", default="e7_change_test_3")
    parser.add_argument(
        "--test-out", type=Path, default=Path("reports/e7_change_test_3.md")
    )
    parser.add_argument("--judge", action="store_true")
    args = parser.parse_args()
    test_out = args.test_out
    if args.test and test_out.exists():
        raise SystemExit(
            f"{test_out} exists: the frozen test runs once per decision, give --test-out"
        )
    truth = true_directions()
    require_directions(truth, COMPANIES)
    key = lambda k: k.get_secret_value() if k else None
    llm = make_llm(
        settings.generation_provider,
        settings.generation_model,
        key(settings.anthropic_api_key),
        key(settings.openai_api_key),
    )
    if args.judge:
        return check_judge(llm)
    agent = build_agent(
        llm,
        Embedder(VOYAGE_4),
        Reranker(),
        settings.tools_database_url,
        InMemorySaver(),
        InMemoryStore(),
    )
    if args.test:
        return run_test(agent, llm, test_out, args.test_set)
    wrong = {"up": "caiu", "down": "subiu"}
    mixed = [
        (t.format(c=c), truth[c] if t == WHY else None)
        for c in COMPANIES
        for t in TEMPLATES
    ]
    extra = [
        ("other", WHY.format(c=c), d) for c, d in truth.items() if c not in COMPANIES
    ]
    extra += [
        ("wrong premise", f"Por que o lucro líquido da {c} {wrong[truth[c]]} em 2025?", truth[c])
        for c in COMPANIES
    ]  # fmt: skip
    with ThreadPoolExecutor(WORKERS) as pool:
        first = [
            pool.submit(check_mixed, agent, llm, q, f"mixed-{i}", d)
            for i, (q, d) in enumerate(mixed)
        ]
        second = [pool.submit(check_direction, agent, llm, *case) for case in extra]
        rows = [f.result() for f in first]
        directions = [f.result() for f in second]
    n = len(rows)
    ok = [r for r in rows if r["number_ok"] and r["doc_ok"] and r["cause_ok"]]
    directions = [{**r, "kind": "mixed"} for r in rows if r["expected"]] + directions

    def score(kind: str) -> str:
        group = [r for r in directions if r["kind"] == kind]
        right = sum(r["stated"] == r["expected"] for r in group)
        opposite = sum(r["stated"] not in (r["expected"], "not_stated") for r in group)
        quarter = sum(r["quarter"] for r in group)
        return f"{right}/{len(group)} | {opposite} | {quarter}"

    lines = [
        f"# Mixed questions (dev, {n}), model `{llm.model}`",
        "",
        "| check | passed |",
        "|---|---|",
        f"| paused to ask which company (resumed with the first option) | {sum(r['asked'] for r in rows)}/{n} |",
        f"| status answered | {sum(r['status'] == 'answered' for r in rows)}/{n} |",
        f"| cites a verified number | {sum(r['number_ok'] for r in rows)}/{n} |",
        f"| cites a document | {sum(r['doc_ok'] for r in rows)}/{n} |",
        f"| no unsupported cause (judge) | {sum(r['cause_ok'] for r in rows)}/{n} |",
        f"| **all three** | **{len(ok)}/{n}** |",
        "",
        "## Direction of the change (net income 2025 vs 2024)",
        "",
        "| questions | right | said the opposite | a quarter given as the cause of the year |",
        "|---|---|---|---|",
        f"| why it changed, the companies above | {score('mixed')} |",
        f"| why it changed, other companies | {score('other')} |",
        f"| the question assumes the wrong direction | {score('wrong premise')} |",
        "",
    ]
    summary = "\n".join(lines)
    lines += ["## Cases that failed a check", ""]
    for r in rows:
        if not (r["number_ok"] and r["doc_ok"] and r["cause_ok"]):
            lines += [
                f"### {r['q']}",
                f"status {r['status']}, intent {r['intent']}, number {r['number_ok']}, doc {r['doc_ok']}, cause {r['cause_ok']}; judge: {r['judge']}",
                "",
                r["answer"],
                "",
            ]
    for r in directions:
        if r["stated"] != r["expected"] or r["quarter"]:
            lines += [
                f"### {r['q']}",
                f"direction: expected {r['expected']}, stated {r['stated']}, quarter as cause {r['quarter']}",
                "",
                r["answer"],
                "",
            ]
    reading = reading_of(args.out.read_text("utf-8")) if args.out.exists() else ""
    args.out.write_text("\n".join(lines) + "\n" + reading, "utf-8")
    print(summary)


if __name__ == "__main__":
    main()
