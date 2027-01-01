"""Review what testers rated, and pick what goes into the eval set.

    uv run python scripts/user_feedback.py list            # not reviewed yet, 👎 first
    uv run python scripts/user_feedback.py list --all
    uv run python scripts/user_feedback.py include 12      # or: exclude 12
    uv run python scripts/user_feedback.py export          # included -> golden/

It reads DATABASE_URL. For what testers of the deployed app said, point it at production:
    DATABASE_URL="$NEON_DATABASE_URL" uv run python scripts/user_feedback.py list

The exported file holds user questions (e-mails, CPFs and phones are removed, names are not):
read it before committing. Its lines are candidates for the dev set, never for a frozen test set.
"""

import argparse
import json
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.feedback import decide, included, list_feedback

CANDIDATES = Path("golden/feedback_candidates.jsonl")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--all", action="store_true")
    for name in ("include", "exclude"):
        commands.add_parser(name).add_argument("id", type=int)
    commands.add_parser("export")
    args = parser.parse_args()

    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if args.command == "list":
            rows = list_feedback(conn, pending_only=not args.all)
            for row in rows:
                thumb = "👍" if row["rating"] > 0 else "👎"
                print(
                    f"#{row['id']} {thumb} {row['created_at']:%Y-%m-%d} "
                    f"status={row['status']} decision={row['decision'] or '-'}"
                )
                print(f"   P: {row['question']}")
                print(f"   R: {row['answer']}")
                if row["comment"]:
                    print(f"   comentário: {row['comment']}")
            print(f"{len(rows)} row(s)")
        elif args.command == "export":
            cases = included(conn)
            CANDIDATES.write_text(
                "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases),
                "utf-8",
            )
            print(f"{len(cases)} case(s) in {CANDIDATES}")
        elif decide(conn, args.id, args.command):
            print(f"#{args.id}: {args.command}")
        else:
            raise SystemExit(f"no feedback #{args.id}")


if __name__ == "__main__":
    main()
