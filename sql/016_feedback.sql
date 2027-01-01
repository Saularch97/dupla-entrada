-- What testers said about an answer. The snapshot (question, answer, sources, passages) is copied
-- from the checkpoint of that turn, so it survives even if checkpoints are cleaned up.
-- `decision` is the reviewer's call: NULL = not reviewed yet.
-- The read-only role of the agent's tools gets no grant here on purpose.
CREATE TABLE feedback (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    thread_id   text NOT NULL,
    answer_id   text NOT NULL,                -- checkpoint id of the finished turn
    rating      smallint NOT NULL CHECK (rating IN (-1, 1)),
    comment     text,
    question    text NOT NULL,
    answer      text NOT NULL,
    status      text,
    intent      text,
    sources     jsonb NOT NULL DEFAULT '[]',
    citations   jsonb NOT NULL DEFAULT '[]',
    evidence    jsonb NOT NULL DEFAULT '[]',
    trace_id    text,
    release     text,
    decision    text CHECK (decision IN ('include', 'exclude')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (thread_id, answer_id)             -- one verdict per answer; a new click replaces it
);
