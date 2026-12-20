"""Write the graph's mermaid diagram into README.md between two markers (card F3-01).

    uv run python scripts/graph_mermaid.py

The diagram is drawn from the compiled graph, so it cannot drift from the code. Idempotent.
"""

import re
from pathlib import Path

from dupla_entrada.graph.build import mermaid

START, END = "<!-- graph:start -->", "<!-- graph:end -->"


def main() -> None:
    readme = Path("README.md")
    text = readme.read_text("utf-8")
    block = f"{START}\n```mermaid\n{mermaid().strip()}\n```\n{END}"
    if START in text:
        text = re.sub(f"{START}.*?{END}", lambda _: block, text, flags=re.DOTALL)
    else:
        text = (
            text.rstrip("\n")
            + f"\n\n## Agent graph\n\nDrawn from the code by `scripts/graph_mermaid.py` (stubs until phase 3 ends).\n\n{block}\n"
        )
    readme.write_text(text, "utf-8")


if __name__ == "__main__":
    main()
