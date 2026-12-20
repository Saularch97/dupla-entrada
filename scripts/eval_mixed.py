"""Mixed questions through the whole agent, with a checklist (card F3-10, RN-14).

    uv run python scripts/eval_mixed.py

30 pt-BR questions ("why did X change", "X's profit and what the company said"). For each answer:
  1. cites a verified number   (programmatic: a `sources` entry exists and its formatted value is in the text)
  2. cites a document          (programmatic: at least one citation with a chunk id)
  3. no unsupported cause      (LLM judge: does a CITED passage state every cause the answer asserts?)
The 30 questions are dev only (written by Claude, with the company list of the universe): there is
no frozen test for this eval, so a prompt change made after reading them must be said so.
Live: OpenAI/Anthropic + Voyage. Writes `reports/e7_mixed.md`. Source: CVM ("Fonte: CVM").
"""

from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command
from pydantic import BaseModel

from dupla_entrada.config import settings
from dupla_entrada.graph.agent import build_agent, run_config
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
Se a resposta diz que os documentos não explicam o motivo, has_causal_claim=false."""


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


def main() -> None:
    key = lambda k: k.get_secret_value() if k else None
    llm = make_llm(
        settings.generation_provider,
        settings.generation_model,
        key(settings.anthropic_api_key),
        key(settings.openai_api_key),
    )
    agent = build_agent(
        llm,
        Embedder(VOYAGE_4),
        Reranker(),
        settings.tools_database_url,
        InMemorySaver(),
        InMemoryStore(),
    )
    rows = []
    questions = [t.format(c=c) for c in COMPANIES for t in TEMPLATES]
    for i, question in enumerate(questions):
        config = run_config(f"mixed-{i}")
        agent.invoke({"question": question}, config)
        asked = bool(agent.get_state(config).next)
        if asked:  # an ambiguity (e.g. Localiza Rent a Car vs Localiza Fleet): choose the first option
            options = agent.get_state(config).tasks[0].interrupts[0].value["options"]
            agent.invoke(Command(resume=options[0]["cvm_code"]), config)
        values = agent.get_state(config).values
        sources, citations = values.get("sources", []), values.get("citations", [])
        text = values["answer"]
        results = [
            NumericResult.model_validate(o["result"])
            for o in values.get("numeric_results", [])
            if o.get("result")
        ]
        numbers = [
            n for n in extract_numbers(text).numbers if n.kind in ("brl", "percent")
        ]
        number_ok = bool(sources) and any(_matches(n, results) for n in numbers)
        doc_ok = any(c.get("chunk_id") for c in citations)
        verdict = None
        if citations:
            verdict = llm.parse(
                JUDGE,
                f"RESPOSTA:\n{text}\n\nPASSAGENS:\n{passages_of(agent, config, citations)}",
                JudgeVerdict,
            )
        cause_ok = verdict is None or not verdict.has_causal_claim or verdict.supported
        rows.append(
            {
                "q": question,
                "status": values["status"],
                "asked": asked,
                "intent": values.get("intent"),
                "number_ok": number_ok,
                "doc_ok": doc_ok,
                "cause_ok": cause_ok,
                "judge": verdict.reason if verdict else "",
                "answer": text,
            }
        )
        print(i, values["status"], number_ok, doc_ok, cause_ok, flush=True)
    n = len(rows)
    ok = [r for r in rows if r["number_ok"] and r["doc_ok"] and r["cause_ok"]]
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
        "## Cases that failed a check",
        "",
    ]
    for r in rows:
        if not (r["number_ok"] and r["doc_ok"] and r["cause_ok"]):
            lines += [
                f"### {r['q']}",
                f"status {r['status']}, intent {r['intent']}, number {r['number_ok']}, doc {r['doc_ok']}, cause {r['cause_ok']}; judge: {r['judge']}",
                "",
                r["answer"],
                "",
            ]
    Path("reports/e7_mixed.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines[:12]))


if __name__ == "__main__":
    main()
