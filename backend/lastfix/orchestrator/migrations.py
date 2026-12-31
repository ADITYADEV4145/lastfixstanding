from __future__ import annotations

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE projects (
        project_id TEXT PRIMARY KEY,
        owner_id TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;

    CREATE TABLE issues (
        project_id TEXT NOT NULL REFERENCES projects(project_id),
        number INTEGER NOT NULL,
        body TEXT NOT NULL,
        PRIMARY KEY (project_id, number)
    ) STRICT;

    CREATE TABLE experiments (
        experiment_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(project_id),
        state TEXT NOT NULL,
        mode TEXT NOT NULL,
        spec TEXT NOT NULL,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        last_seq INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    ) STRICT;

    CREATE TABLE approvals (
        experiment_id TEXT PRIMARY KEY REFERENCES experiments(experiment_id),
        body TEXT NOT NULL
    ) STRICT;

    CREATE TABLE run_keys (
        idempotency_key TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL UNIQUE REFERENCES experiments(experiment_id),
        created_at TEXT NOT NULL
    ) STRICT;

    CREATE TABLE timelines (
        timeline_id TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        position INTEGER NOT NULL,
        state TEXT NOT NULL,
        body TEXT NOT NULL
    ) STRICT;
    CREATE INDEX timelines_by_experiment ON timelines(experiment_id, position);

    CREATE TABLE patches (
        patch_id TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        candidate_id TEXT NOT NULL,
        body TEXT NOT NULL,
        UNIQUE (experiment_id, candidate_id)
    ) STRICT;

    CREATE TABLE agent_runs (
        agent_run_id TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        body TEXT NOT NULL
    ) STRICT;

    CREATE TABLE cases (
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        case_id TEXT NOT NULL,
        origin TEXT NOT NULL,
        body TEXT NOT NULL,
        PRIMARY KEY (experiment_id, case_id)
    ) STRICT;

    CREATE TABLE case_results (
        result_id TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        body TEXT NOT NULL
    ) STRICT;
    CREATE INDEX results_by_experiment ON case_results(experiment_id);

    CREATE TABLE decisions (
        experiment_id TEXT PRIMARY KEY REFERENCES experiments(experiment_id),
        body TEXT NOT NULL
    ) STRICT;

    CREATE TABLE events (
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        seq INTEGER NOT NULL,
        type TEXT NOT NULL,
        body TEXT NOT NULL,
        PRIMARY KEY (experiment_id, seq)
    ) STRICT;

    CREATE TABLE artifacts (
        artifact_id TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        filename TEXT NOT NULL,
        body TEXT NOT NULL,
        UNIQUE (experiment_id, filename)
    ) STRICT;

    CREATE TABLE sandboxes (
        name TEXT PRIMARY KEY,
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        role TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('planned', 'live', 'destroyed', 'orphaned')),
        ref TEXT,
        note TEXT,
        created_at TEXT NOT NULL,
        ended_at TEXT
    ) STRICT;
    CREATE INDEX sandboxes_by_experiment ON sandboxes(experiment_id);

    CREATE TABLE facts (
        experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
        name TEXT NOT NULL,
        value TEXT NOT NULL,
        PRIMARY KEY (experiment_id, name)
    ) STRICT;

    CREATE TABLE connector_evidence (
        evidence_id TEXT PRIMARY KEY,
        experiment_id TEXT REFERENCES experiments(experiment_id),
        body TEXT NOT NULL
    ) STRICT;

    CREATE TABLE failure_records (
        failure_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        experiment_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL,
        case_id TEXT NOT NULL,
        invariant TEXT NOT NULL,
        body TEXT NOT NULL,
        UNIQUE (experiment_id, candidate_id, case_id, invariant)
    ) STRICT;
    CREATE INDEX failures_by_project ON failure_records(project_id);
    """,
    """
    CREATE TABLE challenges (
        challenge_id TEXT PRIMARY KEY,
        text TEXT NOT NULL,
        name TEXT,
        at TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('waiting', 'planned', 'declined')),
        experiment_id TEXT REFERENCES experiments(experiment_id)
    ) STRICT;
    CREATE INDEX challenges_by_time ON challenges(at);
    """,
)
