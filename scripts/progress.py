"""Print a progress bar per phase from the roadmap checkboxes in the Obsidian vault.

    uv run python scripts/progress.py [path-to-roadmap.md]

Reads `- [x] [[F1-01 ...]]` lines. Dev helper only: it does not touch the vault.
"""

import os
import re
import sys
from pathlib import Path

DEFAULT_ROADMAP = (
    "/mnt/c/Users/Saulo/Documents/mente_do_maquinista/dupla-entrada/Cards/"
    "00 - Roadmap and ground rules.md"
)
PHASE_HEADING = re.compile(r"^## (Phase \d+): (.+)$")
CARD_LINE = re.compile(r"^- \[(?P<mark>[ xX])\] \[\[(?P<card>F\d-\d+)")
BAR_WIDTH = 24


def bar(done: int, total: int) -> str:
    filled = round(BAR_WIDTH * done / total) if total else 0
    return "█" * filled + "░" * (BAR_WIDTH - filled)


def parse(text: str) -> list[tuple[str, list[tuple[str, bool]]]]:
    """Return [(phase title, [(card id, is_done), ...]), ...] in file order."""
    phases: list[tuple[str, list[tuple[str, bool]]]] = []
    for line in text.splitlines():
        if heading := PHASE_HEADING.match(line):
            phases.append((f"{heading[1]}: {heading[2]}", []))
        elif (card := CARD_LINE.match(line)) and phases:
            phases[-1][1].append((card["card"], card["mark"] != " "))
    return phases


def render(phases: list[tuple[str, list[tuple[str, bool]]]]) -> str:
    lines = []
    all_cards = [card for _, cards in phases for card in cards]
    for title, cards in phases:
        done = sum(is_done for _, is_done in cards)
        lines.append(f"{title}")
        lines.append(f"  {bar(done, len(cards))} {done:>2}/{len(cards):<2}")
    done_total = sum(is_done for _, is_done in all_cards)
    lines.append("")
    lines.append(
        f"TOTAL  {bar(done_total, len(all_cards))} {done_total}/{len(all_cards)}"
        f"  ({100 * done_total // len(all_cards)}%)"
    )
    next_card = next((card for card, is_done in all_cards if not is_done), None)
    if next_card:
        lines.append(f"Next card: {next_card}")
    return "\n".join(lines)


if __name__ == "__main__":
    roadmap = Path(
        sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ROADMAP", DEFAULT_ROADMAP)
    )
    print(render(parse(roadmap.read_text(encoding="utf-8"))))
