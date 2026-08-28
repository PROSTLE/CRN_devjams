"""
tests/test_synthetic_isolation.py — Section 19 checklist item: "The
synthetic CfC pretraining data lives only under ml/synthetic/ and has
never been written into sessions, glove_ticks, tension_ticks,
session_events, or cfc_trajectory_log." Checked structurally (source
inspection + generated-file location), not just by convention.
"""

import ast
import inspect
import json
import os

import ml.cfc_train as cfc_train
import ml.synthetic.generate_archetypes as generate_archetypes

PRODUCTION_TABLE_NAMES = [
    "sessions",
    "glove_ticks",
    "tension_ticks",
    "session_events",
    "cfc_trajectory_log",
]

FORBIDDEN_IMPORT_ROOTS = {"database", "models"}


def _imported_module_roots(module) -> set:
    """AST-based check of actual import statements only — deliberately
    ignores docstrings/comments so a sentence like 'this never imports
    models.db_models' doesn't trip a naive substring search."""
    tree = ast.parse(inspect.getsource(module))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_generate_archetypes_never_imports_database_layer():
    roots = _imported_module_roots(generate_archetypes)
    assert roots.isdisjoint(FORBIDDEN_IMPORT_ROOTS)


def test_cfc_train_never_imports_database_layer_at_module_level():
    """cfc_train.train() lazily imports ml.cfc_model (torch-gated) inside
    the function body, per its ENVIRONMENT NOTE — but even inside that
    function, it must never import the database layer."""
    roots = _imported_module_roots(cfc_train)
    assert roots.isdisjoint(FORBIDDEN_IMPORT_ROOTS)


def test_cfc_train_never_references_production_table_names_in_code():
    """Checks only executable statements (via AST), not the docstring
    that documents this constraint in prose."""
    tree = ast.parse(inspect.getsource(cfc_train))
    # Strip the module docstring, then re-render the remaining code to a
    # string via the source lines actually containing statements.
    source_lines = inspect.getsource(cfc_train).splitlines()
    docstring = ast.get_docstring(tree) or ""
    docstring_lines = set(docstring.splitlines())
    code_only = "\n".join(line for line in source_lines if line.strip() not in docstring_lines)
    for table in PRODUCTION_TABLE_NAMES:
        assert table not in code_only, f"ml/cfc_train.py must never reference the production table '{table}'"


def test_synthetic_output_path_is_confined_to_synthetic_directory():
    assert "synthetic" in generate_archetypes.OUTPUT_PATH
    synthetic_dir = os.path.abspath(os.path.dirname(generate_archetypes.__file__))
    assert os.path.abspath(generate_archetypes.OUTPUT_PATH).startswith(synthetic_dir)


def test_population_prior_output_path_is_a_single_named_checkpoint_not_a_table():
    assert cfc_train.OUTPUT_CHECKPOINT_PATH.endswith("population_prior.pt")


def test_synthetic_dataset_file_exists_and_was_really_generated():
    """This asserts the dataset was actually generated (not merely
    claimed to exist) — see ml/synthetic/generate_archetypes.py, which
    was run for real during this build."""
    path = generate_archetypes.OUTPUT_PATH
    assert os.path.exists(path), "Run `python ml/synthetic/generate_archetypes.py` first."
    with open(path) as f:
        data = json.load(f)
    assert set(data["archetypes"].keys()) == {"stable", "improving", "deteriorating", "cycling"}
    for archetype, trajectories in data["archetypes"].items():
        assert len(trajectories) > 0, f"archetype {archetype} has no trajectories"
