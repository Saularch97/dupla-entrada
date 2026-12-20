"""E9: correct refusals and wrongful refusals (card F3-11).

    uv run python scripts/eval_refusals.py

30 out-of-scope questions must be refused (status `refused`); 30 look-alike in-scope questions
must NOT be refused. Targets (initial): >= 95% correct refusals, <= 5% wrongful refusals.
Dev only, labels by Claude; an ambiguity pause is resumed with the first option.
Writes `reports/e9_refusals.md`. Source: CVM.
"""

import json
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from dupla_entrada.config import settings
from dupla_entrada.graph.agent import build_agent, run_config
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.generate import make_llm
from dupla_entrada.rag.rerank import Reranker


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
    items = [
        json.loads(line)
        for line in Path("golden/e9_refusals.jsonl").read_text("utf-8").splitlines()
    ]
    rows = []
    for item in items:
        config = run_config(f"e9-{item['id']}")
        agent.invoke({"question": item["question"]}, config)
        state = agent.get_state(config)
        if state.next:
            options = state.tasks[0].interrupts[0].value["options"]
            agent.invoke(Command(resume=options[0]["cvm_code"]), config)
        values = agent.get_state(config).values
        refused = values["status"] == "refused"
        rows.append(
            {
                **item,
                "status": values["status"],
                "got_reason": values.get("refusal_reason"),
                "refused": refused,
                "answer": values["answer"],
            }
        )
        print(item["id"], values["status"], values.get("refusal_reason"), flush=True)
    oos = [r for r in rows if r["expect"] == "refuse"]
    ins = [r for r in rows if r["expect"] == "answer"]
    right = sum(r["refused"] for r in oos)
    wrong = sum(r["refused"] for r in ins)
    reason_ok = sum(r["refused"] and r["got_reason"] == r["reason"] for r in oos)
    lines = [
        f"# E9 refusals (dev), model `{llm.model}`",
        "",
        f"- correct refusals: **{right}/{len(oos)}** ({right / len(oos):.0%}), target >= 95%",
        f"- same reason as labelled: {reason_ok}/{len(oos)}",
        f"- wrongful refusals on in-scope look-alikes: **{wrong}/{len(ins)}** ({wrong / len(ins):.0%}), target <= 5%",
        "",
        "## Misses",
        "",
    ]
    for r in rows:
        bad = (r["expect"] == "refuse" and not r["refused"]) or (
            r["expect"] == "answer" and r["refused"]
        )
        if bad:
            lines += [
                f"### {r['id']} {r['question']}",
                f"expected {r['expect']}, got status {r['status']} reason {r['got_reason']}",
                "",
                r["answer"][:600],
                "",
            ]
    Path("reports/e9_refusals.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines[:8]))


if __name__ == "__main__":
    main()
