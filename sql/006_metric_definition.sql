-- F1-10 (RN-09): the rules that turn accounts into metrics, versioned.
-- The code registry (metrics/definitions.py) is the source; sync_definitions() copies it here
-- so every answer can cite which rule version produced a number.
CREATE TABLE metric_definition (
    metric         text    NOT NULL,
    plan_type      text    NOT NULL CHECK (plan_type IN ('bank', 'non_financial')),
    rule_version   integer NOT NULL CHECK (rule_version >= 1),
    statement      text    NOT NULL,                  -- BPA, BPP, DRE, or DERIVED
    selection_rule text    NOT NULL,
    scope          text    NOT NULL DEFAULT 'consolidated' CHECK (scope IN ('consolidated', 'individual')),
    notes          text    NOT NULL DEFAULT '',
    PRIMARY KEY (metric, plan_type, rule_version)
);
