"""
tests/test_demo_isolation.py — demo mode must never touch real data.

Section 0.3 says synthetic data and real data are never blended. Demo
mode is the largest new surface where that rule could be broken by
accident, so it is checked structurally here (AST over actual import
statements and actual code, docstrings excluded) rather than by
convention or code review.

The same trick `test_synthetic_isolation.py` uses for `ml/cfc_train.py`
is applied to `routers/demo.py` and `services/demo_signal_service.py`:
if the DB layer is not importable from those modules, demo data has no
path into a production table at all.
"""

import ast
import inspect
import io
import tokenize

import routers.demo as demo_router
import services.demo_signal_service as demo_signal

PRODUCTION_TABLE_NAMES = [
    "sessions",
    "glove_ticks",
    "tension_ticks",
    "session_events",
    "cfc_trajectory_log",
    "crisis_events",
]

FORBIDDEN_IMPORT_ROOTS = {"database", "models"}


def _imported_module_roots(module) -> set:
    """AST-based check of real import statements only — a docstring
    sentence saying 'this never imports models.db_models' must not trip
    a naive substring search."""
    tree = ast.parse(inspect.getsource(module))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _executable_code_only(module) -> str:
    """Source with every comment and string literal removed.

    Line-matching against `ast.get_docstring` output is too fragile for
    this — it silently leaves prose behind and turns a real invariant into
    a flaky assertion. Tokenising and dropping COMMENT/STRING tokens is
    exact: what remains is only code that actually executes, so a table
    name found in it is a real reference and not a sentence about one.
    """
    src = inspect.getsource(module)
    kept = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type in (tokenize.COMMENT, tokenize.STRING):
            continue
        kept.append(tok.string)
    return " ".join(kept)


def test_demo_router_never_imports_the_database_layer():
    """The whole isolation argument rests on this one assertion."""
    assert _imported_module_roots(demo_router).isdisjoint(FORBIDDEN_IMPORT_ROOTS)


def test_demo_signal_service_never_imports_the_database_layer():
    assert _imported_module_roots(demo_signal).isdisjoint(FORBIDDEN_IMPORT_ROOTS)


def test_demo_modules_never_reference_a_production_table_name_in_code():
    for module in (demo_router, demo_signal):
        code = _executable_code_only(module)
        for table in PRODUCTION_TABLE_NAMES:
            assert table not in code, (
                f"{module.__name__} references production table '{table}' in executable code"
            )


def test_demo_router_performs_no_commit_or_add():
    """Belt-and-braces: even if a DB handle arrived some other way, there
    is no persistence call in this module to use it with."""
    code = _executable_code_only(demo_router)
    for forbidden in (".commit(", ".add(", "AsyncSessionLocal", "get_db"):
        assert forbidden not in code, f"routers/demo.py contains persistence call '{forbidden}'"


def test_every_demo_payload_is_marked_synthetic():
    """A consumer must never have to guess whether a frame is simulated."""
    from services.demo_signal_service import DemoSignalGenerator, tick_to_payload

    gen = DemoSignalGenerator(scenario="calm_baseline", seed=7)
    for _ in range(20):
        payload = tick_to_payload(gen.next_tick())
        assert payload["synthetic"] is True
        assert payload["source"] == "demo_signal_service"
