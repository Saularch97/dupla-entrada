"""Tester feedback on answers: saved to Postgres, reviewed later for the eval set.

    POST /feedback -> build_feedback (the checkpoint of that turn) -> save
    scripts/user_feedback.py -> list_feedback / decide / included -> golden/

E-mails, CPFs and phone numbers are removed before saving (names are not detected). The checkpoint
of the conversation still holds the question as typed.

Access: whoever holds a `thread_id` and an `answer_id` can rate that answer or replace the verdict.
Both are random and only sent to the person who asked, which is enough for a demo.

A saved row is only a CANDIDATE. It holds what the agent answered, which is not ground truth: the
expected value of a numeric case comes from the independent script or a manual check.
"""

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from dupla_entrada.evals.regression import redact


class Feedback(BaseModel):
    thread_id: str
    answer_id: str
    rating: int  # 1 = useful, -1 = wrong or not useful
    comment: str | None = None
    question: str
    answer: str
    status: str | None = None
    intent: str | None = None
    sources: list[dict] = []
    citations: list[dict] = []
    evidence: list[dict] = []
    trace_id: str | None = None
    release: str | None = None


def build_feedback(
    values: dict[str, Any],
    thread_id: str,
    answer_id: str,
    rating: int,
    comment: str | None = None,
    trace_id: str | None = None,
    release: str | None = None,
) -> Feedback:
    """The row for one click. `values` is the graph state of the rated turn."""
    return Feedback(
        thread_id=thread_id,
        answer_id=answer_id,
        rating=rating,
        comment=redact((comment or "").strip()) or None,
        question=redact(values["question"]),
        answer=redact(values["answer"]),
        status=values.get("status"),
        intent=values.get("intent"),
        sources=values.get("sources") or [],
        citations=values.get("citations") or [],
        evidence=values.get("evidence") or [],
        trace_id=trace_id,
        release=release,
    )


# A changed rating or comment is new information, so it goes back to "not reviewed".
UPSERT = """
INSERT INTO feedback (thread_id, answer_id, rating, comment, question, answer, status, intent,
                      sources, citations, evidence, trace_id, release)
VALUES (%(thread_id)s, %(answer_id)s, %(rating)s, %(comment)s, %(question)s, %(answer)s,
        %(status)s, %(intent)s, %(sources)s, %(citations)s, %(evidence)s, %(trace_id)s,
        %(release)s)
ON CONFLICT (thread_id, answer_id) DO UPDATE SET
    rating = excluded.rating,
    comment = excluded.comment,
    trace_id = coalesce(excluded.trace_id, feedback.trace_id),
    decision = CASE
        WHEN (feedback.rating, feedback.comment) IS DISTINCT FROM (excluded.rating, excluded.comment)
        THEN NULL ELSE feedback.decision END,
    updated_at = now()
"""


def save(conn: psycopg.Connection, feedback: Feedback) -> None:
    row = feedback.model_dump()
    for column in ("sources", "citations", "evidence"):
        row[column] = Jsonb(row[column])
    conn.execute(UPSERT, row)


def list_feedback(conn: psycopg.Connection, pending_only: bool = True) -> list[dict]:
    """Bad ratings first, then the newest."""
    where = "WHERE decision IS NULL" if pending_only else ""
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"SELECT * FROM feedback {where} ORDER BY rating, created_at DESC"
        ).fetchall()


def decide(conn: psycopg.Connection, feedback_id: int, decision: str) -> bool:
    """False when there is no such row."""
    cursor = conn.execute(
        "UPDATE feedback SET decision = %s, updated_at = now() WHERE id = %s",
        (decision, feedback_id),
    )
    return cursor.rowcount == 1


def candidate(row: dict) -> dict:
    """An included row as a line of the candidates file, with no expected answer: the reviewer writes
    it from an independent source. Redacted again, since this file goes to git."""
    return {
        "id": f"feedback-{row['id']}",
        "question": redact(row["question"]),
        "agent_answer": redact(row["answer"]),
        "rating": row["rating"],
        "comment": redact(row["comment"] or ""),
        "status": row["status"],
        "intent": row["intent"],
        "release": row["release"],
        "created_at": row["created_at"].date().isoformat(),
    }


def included(conn: psycopg.Connection) -> list[dict]:
    rows = list_feedback(conn, pending_only=False)
    chosen = sorted(
        (r for r in rows if r["decision"] == "include"), key=lambda r: r["id"]
    )
    return [candidate(r) for r in chosen]
