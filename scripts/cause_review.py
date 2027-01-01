"""Human review of the causes the agent gives for a change (decision 71).

    uv run python scripts/cause_review.py build             # asks the dev questions, writes the page
    uv run python scripts/cause_review.py score labels.csv  # counts the verdicts of the reviewer

The automatic judge compares an answer with its passages and missed a passage about another company
(Copel, decision 69). Here a person reads both. Only dev questions: reading the answers of a frozen set
would spend it. `build` keeps the answers that state a cause and draws 20 with a fixed seed.
"""

import csv
import json
import random
import runpy
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PAGE = Path("reports/cause_review.html")
TEMPLATE = Path("scripts/cause_review_template.html")
SIZE, SEED = 20, 71
DEBT = "Por que a dívida bruta da {c} mudou em 2024?"
CODE_SENTENCE = ("Na demonstração de resultados", "No balanço")


def cause_of(answer: str) -> str | None:
    """The part written by the model, or None when it says that the documents do not explain."""
    body = answer.split("\n\n")[0]
    return None if "não explica" in body or body.startswith("Não consegui") else body


def ask_dev_questions() -> list[dict]:
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore

    m = runpy.run_path("scripts/eval_mixed.py")
    s = m["settings"]
    openai, anthropic = (k.get_secret_value() if k else None for k in (s.openai_api_key, s.anthropic_api_key))  # fmt: skip
    llm = m["make_llm"](s.generation_provider, s.generation_model, anthropic, openai)
    agent = m["build_agent"](llm, m["Embedder"](m["VOYAGE_4"]), m["Reranker"](), s.tools_database_url, InMemorySaver(), InMemoryStore())  # fmt: skip
    with Path("seeds/mvp_universe.csv").open(encoding="utf-8") as file:
        names = {int(r["cvm_code"]): r["name"] for r in csv.DictReader(file)}
    debt = runpy.run_path("scripts/build_e7_change.py")["directions"](2024, "gross_debt")  # fmt: skip
    questions = [m["WHY"].format(c=c) for c in m["true_directions"]()]
    questions += [DEBT.format(c=names[code]) for code in names if code in debt]

    def one(question: str) -> dict:
        values, _, _ = m["run_agent"](agent, question, f"review-{question}")
        cited = {c["n"] for c in values.get("citations", [])}
        passages = [
            {k: e.get(k) for k in ("n", "label", "link", "text")}
            for e in values.get("evidence", [])
            if e["n"] in cited
        ]
        return {"question": question, "answer": values["answer"], "passages": passages}

    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(one, questions))


def build() -> None:
    answers = ask_dev_questions()
    stating = [a for a in answers if cause_of(a["answer"]) and a["passages"]]
    drawn = random.Random(SEED).sample(stating, min(SIZE, len(stating)))
    for i, item in enumerate(drawn, start=1):
        parts = item.pop("answer").split("\n\n")
        item["id"] = f"c{i:02}"
        item["cause"] = parts[0]
        item["by_code"] = next((p for p in parts if p.startswith(CODE_SENTENCE)), "")
    data = json.dumps(drawn, ensure_ascii=False).replace("</", "<\\/")
    PAGE.write_text(TEMPLATE.read_text("utf-8").replace("__DATA__", data), "utf-8")
    print(f"{len(answers)} answers, {len(stating)} state a cause, {len(drawn)} in {PAGE}")  # fmt: skip


def score(path: Path) -> None:
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    verdicts = Counter(r["verdict"] or "not reviewed" for r in rows)
    decided = sum(verdicts[v] for v in ("right", "partly", "wrong"))
    print(f"{len(rows)} answers:", dict(verdicts))
    if decided:
        print(f"right: {verdicts['right']}/{decided} of the ones decided")
    problems = Counter(r["problem"] for r in rows if r["problem"])
    print("problems:", dict(problems) or "none")
    for r in rows:
        if r["verdict"] in ("partly", "wrong"):
            print(f"- {r['id']} {r['question']} [{r['verdict']}, {r['problem'] or 'no type'}] {r['note']}")  # fmt: skip


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        build()
    elif len(sys.argv) == 3 and sys.argv[1] == "score":
        score(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
