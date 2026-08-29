-- docs/schema.sql — Supabase PostgreSQL DDL + Row Level Security.
--
-- This mirrors backend/models/db_models.py field-for-field (Section 5).
-- The SQLite dev schema (via SQLAlchemy) and this file must be kept in
-- sync manually until a proper migration tool (Alembic) is wired in —
-- flagging that as a Phase 2+ hardening task, not attempted here.
--
-- RLS policy shape (Section 5 / 14):
--   - patients see only their own rows
--   - clinicians see patient rows only where clinician_patient_links.active
--     = TRUE AND users.consent_clinician_access = TRUE
--   - glove_ticks follows the exact same policy shape as tension_ticks

create extension if not exists "uuid-ossp";

create table users (
    id uuid primary key default uuid_generate_v4(),
    supabase_auth_id uuid unique not null references auth.users(id),
    name text not null,
    email text unique not null,
    role text not null check (role in ('patient','clinician','admin')),

    emergency_contact_name text,
    emergency_contact_phone text,          -- E.164
    emergency_contact_relation text,

    consent_clinician_access boolean not null default false,

    cfc_hidden_state_blob bytea,
    cfc_session_count integer not null default 0,
    last_session_at timestamptz,
    population_prior_applied boolean not null default true,
    glove_enrolled boolean not null default false,

    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table clinician_patient_links (
    id uuid primary key default uuid_generate_v4(),
    clinician_id uuid not null references users(id),
    patient_id uuid not null references users(id),
    linked_at timestamptz not null default now(),
    active boolean not null default true,
    unique (clinician_id, patient_id)
);

create table sessions (
    id uuid primary key default uuid_generate_v4(),
    user_id uuid not null references users(id) on delete cascade,
    session_type text not null default 'checkin' check (session_type in ('checkin','extended','crisis_recovery')),

    started_at timestamptz not null default now(),
    ended_at timestamptz,
    duration_seconds integer,

    avg_tension_pose double precision,

    glove_connected boolean not null default false,
    avg_glove_tension double precision,
    avg_hrv_tension double precision,
    avg_clench_score double precision,
    avg_fidget_score double precision,
    avg_bpm double precision,
    avg_sdnn double precision,

    avg_merged_tension double precision,
    avg_suppression_index double precision,
    suppression_events_count integer not null default 0,

    primary_distortion text,
    distortion_severity double precision,

    cfc_input_vector jsonb,
    cfc_output double precision,
    delta_r double precision,
    delta2_r double precision,

    is_baseline_period boolean not null default false,
    crisis_triggered boolean not null default false,

    user_reflection text,
    session_metadata jsonb
);
create index ix_sessions_user_started on sessions (user_id, started_at desc);

create table session_events (
    id uuid primary key default uuid_generate_v4(),
    session_id uuid not null references sessions(id) on delete cascade,
    user_id uuid not null references users(id),
    "timestamp" timestamptz not null default now(),

    event_type text not null check (event_type in
        ('utterance','distortion','crisis_flag','tension_spike','socratic_question','suppression_event')),

    transcript text,
    utterance_duration_ms integer,

    distortion_type text,
    severity double precision,
    confidence double precision,
    evidence_quote varchar(500),
    secondary_distortion text,
    classification_status text check (classification_status in ('confirmed','uncertain','failed')),

    socratic_question text,

    tension_pose_at_event double precision,
    glove_tension_at_event double precision,
    hrv_tension_at_event double precision,
    clench_score_at_event double precision,
    fidget_score_at_event double precision,
    suppression_index_at_event double precision,

    safety_gate_check text check (safety_gate_check in
        ('passed','lexical_flag','trajectory_flag','lexical_with_suppression'))
);
create index ix_session_events_type on session_events (event_type);
create index ix_session_events_distortion on session_events (distortion_type);

create table tension_ticks (
    id uuid primary key default uuid_generate_v4(),
    session_id uuid not null references sessions(id) on delete cascade,
    user_id uuid not null references users(id),
    tick_at timestamptz not null default now(),
    tension_values double precision[],
    mean_tension double precision
);
create index ix_tension_ticks_session on tension_ticks (session_id);
create index ix_tension_ticks_tick_at on tension_ticks (tick_at);

create table glove_ticks (
    id uuid primary key default uuid_generate_v4(),
    session_id uuid not null references sessions(id) on delete cascade,
    user_id uuid not null references users(id),
    tick_at timestamptz not null default now(),

    hrv_tension double precision not null,
    fidget_score double precision not null,
    clench_score double precision not null,
    composite_glove_tension double precision not null,

    bpm integer,
    sdnn double precision,

    tension_pose_concurrent double precision,
    suppression_index_at_tick double precision
);
create index ix_glove_ticks_session on glove_ticks (session_id);
create index ix_glove_ticks_tick_at on glove_ticks (tick_at);

create table crisis_events (
    id uuid primary key default uuid_generate_v4(),
    user_id uuid not null references users(id),
    session_id uuid not null references sessions(id),
    triggered_at timestamptz not null default now(),

    trigger_type text not null check (trigger_type in ('lexical','trajectory','both','lexical_with_suppression')),
    trigger_detail jsonb,

    suppression_index_at_trigger double precision,
    suppression_active_at_trigger boolean not null default false,

    contact_name text,
    contact_phone text,
    twilio_sid text,
    twilio_status text,
    twilio_fired_at timestamptz,
    alert_message_text text,

    cancelled boolean not null default false,
    cancelled_at timestamptz,
    cancel_reason text,

    false_alarm boolean not null default false,
    resolved_at timestamptz,
    resolved_by uuid,

    last_3_delta2r double precision[],
    resilience_at_trigger double precision,
    sessions_trend_label text,

    emergency_services_alerted boolean not null default false
);

create table cfc_trajectory_log (
    id uuid primary key default uuid_generate_v4(),
    user_id uuid not null references users(id),
    session_id uuid not null references sessions(id),
    logged_at timestamptz not null default now(),

    session_number integer not null,
    resilience_score double precision not null,
    delta_r double precision,
    delta2_r double precision,
    session_gap_hours double precision,
    is_baseline boolean not null default false,
    input_vector jsonb,
    suppression_index double precision
);

create table clinical_reports (
    id uuid primary key default uuid_generate_v4(),
    clinician_id uuid not null references users(id),
    patient_id uuid not null references users(id),
    generated_at timestamptz not null default now(),

    report_from timestamptz not null,
    report_to timestamptz not null,
    session_count integer not null,
    pdf_storage_path text not null,
    report_hash text not null
);

create table pattern_summaries (
    id uuid primary key default uuid_generate_v4(),
    user_id uuid not null references users(id),
    window_start timestamptz not null,
    window_end timestamptz not null,

    top_distortion_type text,
    distortion_frequency jsonb,
    avg_severity double precision,
    session_count integer not null default 0,

    avg_suppression_index double precision,
    suppression_event_count integer not null default 0,

    computed_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------

alter table users enable row level security;
alter table sessions enable row level security;
alter table session_events enable row level security;
alter table tension_ticks enable row level security;
alter table glove_ticks enable row level security;
alter table crisis_events enable row level security;
alter table cfc_trajectory_log enable row level security;
alter table pattern_summaries enable row level security;
alter table clinician_patient_links enable row level security;

-- users: a person sees only their own profile row.
create policy users_self_select on users
    for select using (supabase_auth_id = auth.uid());
create policy users_self_update on users
    for update using (supabase_auth_id = auth.uid());
-- Provisioning. `utils/profile_utils.get_or_create_profile` INSERTs this row
-- on a new user's first authenticated request; with select/update policies
-- only, RLS refuses that insert and the first check-in fails for every new
-- account. The WITH CHECK clause is what stops a user creating a row under
-- someone else's identity.
create policy users_self_insert on users
    for insert with check (supabase_auth_id = auth.uid());

-- clinician_patient_links: visible to either party of the link.
create policy links_visible_to_parties on clinician_patient_links
    for select using (
        clinician_id in (select id from users where supabase_auth_id = auth.uid())
        or patient_id in (select id from users where supabase_auth_id = auth.uid())
    );

-- Generic pattern applied to sessions / session_events / tension_ticks /
-- glove_ticks / crisis_events / cfc_trajectory_log / pattern_summaries:
-- patients see their own rows; clinicians see rows for patients they
-- have an ACTIVE link to AND who have granted consent_clinician_access.
create policy sessions_patient_self on sessions
    for select using (
        user_id in (select id from users where supabase_auth_id = auth.uid())
    );
create policy sessions_clinician_consented on sessions
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = sessions.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );

-- glove_ticks follows the EXACT SAME policy shape as tension_ticks
-- (Section 5) — both defined identically below, just against their own table.
create policy tension_ticks_patient_self on tension_ticks
    for select using (user_id in (select id from users where supabase_auth_id = auth.uid()));
create policy tension_ticks_clinician_consented on tension_ticks
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = tension_ticks.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );

create policy glove_ticks_patient_self on glove_ticks
    for select using (user_id in (select id from users where supabase_auth_id = auth.uid()));
create policy glove_ticks_clinician_consented on glove_ticks
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = glove_ticks.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );

-- The same patient-self / clinician-consented pair, for the four
-- remaining tables. These were previously left out with a note saying they
-- "should be replicated" — but RLS enabled with NO policy is DENY ALL, not
-- "not yet configured". Every row of session_events, crisis_events,
-- cfc_trajectory_log and pattern_summaries was unreadable on Supabase:
-- through the anon key, and through a patient's own token alike. They are
-- spelled out rather than generated so that what is granted is readable in
-- the file that grants it.

create policy session_events_patient_self on session_events
    for select using (user_id in (select id from users where supabase_auth_id = auth.uid()));
create policy session_events_clinician_consented on session_events
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = session_events.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );

create policy crisis_events_patient_self on crisis_events
    for select using (user_id in (select id from users where supabase_auth_id = auth.uid()));
create policy crisis_events_clinician_consented on crisis_events
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = crisis_events.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );

create policy cfc_trajectory_log_patient_self on cfc_trajectory_log
    for select using (user_id in (select id from users where supabase_auth_id = auth.uid()));
create policy cfc_trajectory_log_clinician_consented on cfc_trajectory_log
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = cfc_trajectory_log.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );

create policy pattern_summaries_patient_self on pattern_summaries
    for select using (user_id in (select id from users where supabase_auth_id = auth.uid()));
create policy pattern_summaries_clinician_consented on pattern_summaries
    for select using (
        exists (
            select 1 from clinician_patient_links l
            join users clinician on clinician.id = l.clinician_id
            join users patient on patient.id = l.patient_id
            where clinician.supabase_auth_id = auth.uid()
              and l.patient_id = pattern_summaries.user_id
              and l.active = true
              and patient.consent_clinician_access = true
        )
    );
