-- ThinkCode PostgreSQL Schema (rebuilt from brief A2/A3/A8/A9/D3 requirements)
-- Keep in sync with app/models/entities.py and db/migrations/versions/0001_initial.py

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    display_name VARCHAR(120) NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'learner',
    level VARCHAR(32) NOT NULL DEFAULT 'beginner',
    preferred_language VARCHAR(32) NOT NULL DEFAULT 'python',
    preferred_theme VARCHAR(64) NOT NULL DEFAULT 'cars',
    preferred_hint_style VARCHAR(32) NOT NULL DEFAULT 'socratic',
    focus_mode BOOLEAN NOT NULL DEFAULT FALSE,
    consent_code_share BOOLEAN NOT NULL DEFAULT FALSE,
    is_sample_data BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS user_sessions (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS classes (
    id UUID PRIMARY KEY,
    name VARCHAR(140) NOT NULL,
    join_code VARCHAR(32) NOT NULL UNIQUE,
    instructor_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    strict_mode BOOLEAN NOT NULL DEFAULT TRUE,
    is_sample_data BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS class_enrollments (
    id UUID PRIMARY KEY,
    class_id UUID NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    learner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    consented_to_instructor_view BOOLEAN NOT NULL DEFAULT FALSE,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS themes (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    tier VARCHAR(8) NOT NULL DEFAULT 'B',
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_sample_data BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS exercises (
    id UUID PRIMARY KEY,
    slug VARCHAR(80) NOT NULL UNIQUE,
    title VARCHAR(160) NOT NULL,
    prompt TEXT NOT NULL,
    buggy_code TEXT NOT NULL,
    expected_error VARCHAR(120) NOT NULL DEFAULT '',
    test_cases_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    concept VARCHAR(64) NOT NULL,
    difficulty VARCHAR(32) NOT NULL DEFAULT 'beginner',
    is_sample_data BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS tutor_sessions (
    id UUID PRIMARY KEY,
    learner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    class_id UUID REFERENCES classes(id) ON DELETE SET NULL,
    exercise_id UUID REFERENCES exercises(id) ON DELETE SET NULL,
    language VARCHAR(32) NOT NULL DEFAULT 'python',
    level VARCHAR(32) NOT NULL DEFAULT 'beginner',
    theme_id VARCHAR(64) NOT NULL DEFAULT 'cars',
    hint_style VARCHAR(32) NOT NULL DEFAULT 'socratic',
    problem_context TEXT NOT NULL DEFAULT '',
    code_snapshot TEXT NOT NULL,
    error_text TEXT NOT NULL DEFAULT '',
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    is_sample_data BOOLEAN NOT NULL DEFAULT FALSE,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS diagnoses (
    id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES tutor_sessions(id) ON DELETE CASCADE,
    issue_category VARCHAR(64) NOT NULL,
    suspected_line INTEGER,
    suspected_location VARCHAR(160) NOT NULL DEFAULT '',
    explanation TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    reference_fix_hidden TEXT,
    reference_fix_verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS dialogue_turns (
    id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES tutor_sessions(id) ON DELETE CASCADE,
    role VARCHAR(32) NOT NULL,
    turn_type VARCHAR(32) NOT NULL DEFAULT 'hint',
    hint_level INTEGER NOT NULL DEFAULT 1,
    hint_angle VARCHAR(64) NOT NULL DEFAULT 'observation',
    content TEXT NOT NULL,
    learner_answer TEXT,
    evaluation VARCHAR(64),
    flagged_wrong BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS attempts (
    id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES tutor_sessions(id) ON DELETE CASCADE,
    code_snapshot TEXT NOT NULL,
    predicted_output TEXT,
    actual_stdout TEXT NOT NULL DEFAULT '',
    actual_stderr TEXT NOT NULL DEFAULT '',
    exit_code INTEGER,
    execution_status VARCHAR(32) NOT NULL,
    test_results_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    passed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS learning_records (
    id UUID PRIMARY KEY,
    learner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept VARCHAR(64) NOT NULL,
    mistake_pattern VARCHAR(160) NOT NULL DEFAULT '',
    attempts_count INTEGER NOT NULL DEFAULT 0,
    hints_used INTEGER NOT NULL DEFAULT 0,
    solved_count INTEGER NOT NULL DEFAULT 0,
    mastery_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    recommended_exercise_id UUID REFERENCES exercises(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bug_cards (
    id UUID PRIMARY KEY,
    learner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id UUID NOT NULL REFERENCES tutor_sessions(id) ON DELETE CASCADE,
    title VARCHAR(140) NOT NULL,
    concept VARCHAR(64) NOT NULL,
    evidence_summary TEXT NOT NULL,
    hints_used INTEGER NOT NULL DEFAULT 0,
    attempts_count INTEGER NOT NULL DEFAULT 1,
    awarded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS agent_trace (
    id UUID PRIMARY KEY,
    session_id UUID REFERENCES tutor_sessions(id) ON DELETE SET NULL,
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    step_name VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    input_summary TEXT NOT NULL DEFAULT '',
    output_summary TEXT NOT NULL DEFAULT '',
    blocked_reason TEXT,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
