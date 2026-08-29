"""
tests/test_schema_parity.py — the ORM and docs/schema.sql must describe
the same database.

WHY THIS FILE EXISTS
--------------------
`docs/schema.sql` says it "mirrors backend/models/db_models.py
field-for-field", and keeping them in sync is explicitly a manual chore
until Alembic is wired in. Manual chores drift, and this one had:

    sessions.delta_R / delta2_R
    cfc_trajectory_log.delta_R / delta2_R
    crisis_events.last_3_delta2R

PostgreSQL folds unquoted identifiers to lower case, so the DDL creates
`delta_r`. SQLAlchemy treats any identifier that is not already
all-lowercase as case-sensitive and emits it QUOTED — `"delta_R"`. Those
are two different columns to Postgres, so against Supabase every read and
write touching a resilience derivative fails with

    column "delta_R" does not exist

It was invisible in development because the dev target is SQLite, whose
column-name matching is case-insensitive: identical ORM code works there
and breaks on the production database. Nothing in the old suite compared
the two schemas, so nothing could have caught it before deployment.

These tests compare table and column names in both directions, and pin the
lower-case rule that caused the drift.
"""

import os
import re

import pytest

from models.db_models import Base

SCHEMA_SQL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "docs",
    "schema.sql",
)


def strip_sql_comments(sql: str) -> str:
    """Drop `--` line comments.

    Necessary before splitting on commas: a trailing comment such as
    `emergency_contact_phone text,   -- E.164` leaves the comment at the
    head of the NEXT comma-delimited chunk, which would then be skipped as
    a comment line and silently lose the column that follows it.
    """
    return "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())


def parse_ddl_tables(sql: str) -> dict:
    """{table_name: {column_name, ...}} from `create table` statements."""
    sql = strip_sql_comments(sql)
    tables = {}
    for match in re.finditer(
        r"create\s+table\s+(?:if\s+not\s+exists\s+)?([a-z_][a-z0-9_]*)\s*\((.*?)\n\);",
        sql,
        re.IGNORECASE | re.DOTALL,
    ):
        name, body = match.group(1), match.group(2)
        columns = set()
        depth = 0
        current = ""
        for char in body:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            if char == "," and depth == 0:
                columns.add(current)
                current = ""
            else:
                current += char
        columns.add(current)

        parsed = set()
        for raw in columns:
            line = raw.strip().splitlines()[0].strip() if raw.strip() else ""
            if not line or line.startswith("--"):
                continue
            first = line.split()[0].strip('"')
            # Skip table-level constraints, which are not columns.
            if first.lower() in {"unique", "primary", "foreign", "check", "constraint", "exclude"}:
                continue
            parsed.add(first.lower())
        tables[name.lower()] = parsed
    return tables


@pytest.fixture(scope="module")
def ddl_tables():
    assert os.path.exists(SCHEMA_SQL), f"docs/schema.sql not found at {SCHEMA_SQL}"
    with open(SCHEMA_SQL, encoding="utf-8") as f:
        tables = parse_ddl_tables(f.read())
    assert tables, "Could not parse any tables out of docs/schema.sql"
    return tables


# ---------------------------------------------------------------------------
# The regression
# ---------------------------------------------------------------------------

def test_no_orm_column_needs_quoting_on_postgres():
    """THE BUG. Any column name that is not already all-lowercase is emitted
    quoted by SQLAlchemy and will not match an unquoted DDL identifier."""
    offenders = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if column.name != column.name.lower()
    ]
    assert not offenders, (
        "These columns are mixed-case and will be emitted as quoted identifiers, "
        f"which cannot match the lower-cased names Postgres creates: {offenders}. "
        'Map them explicitly, e.g. mapped_column("delta_r", Float).'
    )


def test_derivative_columns_map_to_lowercase_but_keep_their_python_names():
    """The spec's `delta_R` naming survives in Python; only storage changes."""
    from models.db_models import CfcTrajectoryLog, CrisisEvent, Session

    assert Session.__table__.c["delta_r"] is not None
    assert Session.__table__.c["delta2_r"] is not None
    assert CfcTrajectoryLog.__table__.c["delta_r"] is not None
    assert CrisisEvent.__table__.c["last_3_delta2r"] is not None

    # The attribute a reader uses is unchanged.
    assert Session.delta_R.key == "delta_R"
    assert Session.delta_R.expression.name == "delta_r"


# ---------------------------------------------------------------------------
# Parity, both directions
# ---------------------------------------------------------------------------

def test_every_orm_table_exists_in_the_ddl(ddl_tables):
    missing = sorted(set(Base.metadata.tables) - set(ddl_tables))
    assert not missing, f"Tables in the ORM but absent from docs/schema.sql: {missing}"


def test_every_ddl_table_exists_in_the_orm(ddl_tables):
    missing = sorted(set(ddl_tables) - set(Base.metadata.tables))
    assert not missing, f"Tables in docs/schema.sql but absent from the ORM: {missing}"


@pytest.mark.parametrize("table_name", sorted(Base.metadata.tables))
def test_columns_match_for_each_table(table_name, ddl_tables):
    orm_columns = {c.name.lower() for c in Base.metadata.tables[table_name].columns}
    ddl_columns = ddl_tables.get(table_name, set())

    only_orm = sorted(orm_columns - ddl_columns)
    only_ddl = sorted(ddl_columns - orm_columns)
    assert not only_orm, f"{table_name}: in the ORM but not docs/schema.sql: {only_orm}"
    assert not only_ddl, f"{table_name}: in docs/schema.sql but not the ORM: {only_ddl}"


# ---------------------------------------------------------------------------
# Row Level Security
# ---------------------------------------------------------------------------

def test_every_rls_enabled_table_has_at_least_one_policy():
    """RLS with no policy is DENY ALL, not 'not yet configured'.

    `alter table ... enable row level security` was applied to nine tables
    while policies were written for only five. On Supabase the other four
    are not permissive-by-default — they are completely unreadable, through
    the anon key and through a user's own token alike.
    """
    with open(SCHEMA_SQL, encoding="utf-8") as f:
        sql = f.read()

    enabled = set(
        re.findall(r"alter\s+table\s+([a-z_][a-z0-9_]*)\s+enable\s+row\s+level\s+security", sql, re.I)
    )
    with_policy = set(re.findall(r"create\s+policy\s+\S+\s+on\s+([a-z_][a-z0-9_]*)", sql, re.I))

    unprotected = sorted(enabled - with_policy)
    assert not unprotected, (
        "RLS is enabled with no policy on these tables, which denies every row to "
        f"everyone: {unprotected}"
    )
