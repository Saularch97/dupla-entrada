"""From real traffic to regression cases.

    uv run python scripts/feedback_loop.py setup              # once: score config + review queue
    uv run python scripts/feedback_loop.py select --dry-run   # what would be queued
    uv run python scripts/feedback_loop.py select             # queue it
    # review in Langfuse (Annotation Queues): human_review = correct / wrong, comment = why
    uv run python scripts/feedback_loop.py export             # wrong ones -> golden/
    uv run python scripts/feedback_loop.py replay             # current prompt on every case

`setup` and `select` write to the Langfuse project; `export` writes golden/regression_cases.jsonl
(read it before committing: it holds user questions); `replay` calls the model and costs money.
Logic and limits: `dupla_entrada/evals/regression.py`.
"""

import argparse
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dupla_entrada.config import settings
from dupla_entrada.evals.judge import RUBRIC, FaithfulnessVerdict, user_prompt
from dupla_entrada.evals.regression import (
    REVIEW_SCORE,
    SIGNAL_SCORES,
    Case,
    ScoreRow,
    build_case,
    merge_cases,
    pick_traces,
    recurred,
    synthesis_call,
)
from dupla_entrada.graph.answer import SYSTEM, Answer
from dupla_entrada.observability import langfuse_api
from dupla_entrada.rag.generate import make_llm

QUEUE = "regression-review"
CASES = Path("golden/regression_cases.jsonl")
REPORT = Path("reports/regression_replay.md")
JUDGE_MODEL = "gpt-4.1"


def pages(fetch, **filters):
    """Page-numbered endpoints (queues, queue items, score configs)."""
    page = 1
    while True:
        response = fetch(page=page, limit=100, **filters)
        yield from response.data
        if page >= response.meta.total_pages:
            return
        page += 1


def cursor_pages(fetch, **filters):
    """Cursor endpoints (scores, observations)."""
    cursor = None
    while True:
        response = fetch(cursor=cursor, limit=100, **filters)
        yield from response.data
        cursor = response.meta.cursor
        if not cursor:
            return


def find_queue(api):
    for queue in pages(api.annotation_queues.list_queues):
        if queue.name == QUEUE:
            return queue
    return None


def setup(api, _args) -> None:
    from langfuse.api import ConfigCategory, ScoreConfigDataType

    config = next(
        (c for c in pages(api.score_configs.get) if c.name == REVIEW_SCORE), None
    )
    if config is None:
        config = api.score_configs.create(
            name=REVIEW_SCORE,
            data_type=ScoreConfigDataType.CATEGORICAL,
            categories=[
                ConfigCategory(value=1, label="correct"),
                ConfigCategory(value=0, label="wrong"),
            ],
            description="Human verdict on an answer; the comment says what is wrong.",
        )
    if find_queue(api) is None:
        api.annotation_queues.create_queue(name=QUEUE, score_config_ids=[config.id])
    print(f"ready: score config {REVIEW_SCORE!r}, queue {QUEUE!r}")


def select(api, args) -> None:
    from langfuse.api import AnnotationQueueObjectType

    since = datetime.now(UTC) - timedelta(days=args.days)
    rows = []
    for score in cursor_pages(
        api.scores.get_many,
        name=",".join(SIGNAL_SCORES),
        from_timestamp=since,
        fields="subject",
    ):
        subject = score.subject
        if subject is None or subject.kind not in ("trace", "observation"):
            continue
        trace_id = subject.id if subject.kind == "trace" else subject.trace_id
        rows.append(ScoreRow(trace_id, score.name, score.value))
    picked = pick_traces(rows, args.sample, random.Random(args.seed))

    queue = find_queue(api)
    if queue is None and not args.dry_run:
        raise SystemExit("no review queue yet: run `setup` first")
    queued = (
        {
            i.object_id
            for i in pages(api.annotation_queues.list_queue_items, queue_id=queue.id)
        }
        if queue
        else set()
    )
    new = [(trace_id, why) for trace_id, why in picked if trace_id not in queued]
    for trace_id, why in new:
        print(f"{trace_id}  {why}")
        if not args.dry_run:
            api.annotation_queues.create_queue_item(
                queue.id,
                object_id=trace_id,
                object_type=AnnotationQueueObjectType.TRACE,
            )
    print(f"{len(new)} trace(s) {'would be ' if args.dry_run else ''}queued")


def read_cases() -> list[Case]:
    if not CASES.exists():
        return []
    lines = CASES.read_text("utf-8").splitlines()
    return [Case.model_validate_json(line) for line in lines if line.strip()]


def export(api, _args) -> None:
    from langfuse.api import AnnotationQueueStatus

    queue = find_queue(api)
    if queue is None:
        raise SystemExit("no review queue yet: run `setup` first")
    new = []
    for item in pages(
        api.annotation_queues.list_queue_items,
        queue_id=queue.id,
        status=AnnotationQueueStatus.COMPLETED,
    ):
        reviews = api.scores.get_many(
            name=REVIEW_SCORE, trace_id=item.object_id, fields="details"
        ).data
        if not reviews:
            print(f"{item.object_id}: completed, but no {REVIEW_SCORE} score yet")
            continue
        review = max(reviews, key=lambda score: score.updated_at)
        observations = cursor_pages(
            api.observations.get_many,
            trace_id=item.object_id,
            fields="core,basic,io",
        )
        case = build_case(
            item.object_id,
            review.value,
            review.comment,
            synthesis_call(observations),
            review.updated_at.date().isoformat(),
        )
        if case:
            new.append(case)
        elif review.value == "wrong":
            print(f"{item.object_id}: wrong, but no model call to replay (skipped)")
    existing = read_cases()
    merged = merge_cases(existing, new)
    CASES.write_text("".join(c.model_dump_json() + "\n" for c in merged), "utf-8")
    print(f"{len(merged) - len(existing)} new case(s), {len(merged)} in {CASES}")


def replay(_api, args) -> None:
    cases = read_cases()
    if not cases:
        raise SystemExit(f"no cases in {CASES}")

    def key(secret):
        return secret.get_secret_value() if secret else None

    llm = make_llm(
        settings.generation_provider,
        settings.generation_model,
        key(settings.anthropic_api_key),
        key(settings.openai_api_key),
    )
    judge = make_llm("openai", JUDGE_MODEL, None, key(settings.openai_api_key))
    lines = [
        f"# Regression replay, model `{llm.model}`, {args.runs} runs per case",
        "",
        "| case | question | checked by | error came back | inconclusive |",
        "|---|---|---|---|---|",
    ]
    total = 0
    for case in cases:
        errors = inconclusive = 0
        for _ in range(args.runs):
            answer = llm.parse(SYSTEM, case.user_prompt, Answer)
            if not answer.conclusive:
                inconclusive += 1  # not the old error, but not an answer either
                continue
            faithful = None
            if not case.forbidden:
                faithful = judge.parse(
                    RUBRIC,
                    user_prompt(case.question, [case.user_prompt], answer.answer),
                    FaithfulnessVerdict,
                ).faithful
            errors += recurred(case, answer.answer, faithful)
        total += errors
        checker = "regex" if case.forbidden else "judge"
        question = case.question.replace("|", " ")
        lines.append(
            f"| `{case.id[:12]}` | {question} | {checker} | {errors}/{args.runs} "
            f"| {inconclusive}/{args.runs} |"
        )
    REPORT.write_text("\n".join(lines) + "\n\nFonte: CVM\n", "utf-8")
    print("\n".join(lines))
    raise SystemExit(1 if total else 0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    selecting = commands.add_parser("select")
    selecting.add_argument("--days", type=int, default=14)
    selecting.add_argument("--sample", type=int, default=5)
    selecting.add_argument("--seed", type=int, default=0)
    selecting.add_argument("--dry-run", action="store_true")
    commands.add_parser("export")
    commands.add_parser("replay").add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    api = None if args.command == "replay" else langfuse_api(settings)
    handlers = {
        "setup": setup,
        "select": select,
        "export": export,
        "replay": replay,
    }
    handlers[args.command](api, args)


if __name__ == "__main__":
    main()
