"""
tests/test_pdf_disclaimers.py — Section 19: "The clinical PDF's two
disclaimer sentences (Section 13) are reproduced verbatim." Checked
against the literal text from the source document, and checked that
pdf_service.py references config.settings rather than a second,
independently-typed copy that could drift.
"""

import inspect

from config import settings
import services.pdf_service as pdf_service

EXPECTED_SUPPRESSION_DISCLAIMER = (
    "Suppression events are cross-modal physiological observations. Not clinical diagnostic signals."
)
EXPECTED_AI_DISCLAIMER = "AI-assisted classification, not clinical diagnosis."


def test_disclaimer_text_matches_source_document_verbatim():
    assert settings.PDF_DISCLAIMER_SUPPRESSION == EXPECTED_SUPPRESSION_DISCLAIMER
    assert settings.PDF_DISCLAIMER_AI == EXPECTED_AI_DISCLAIMER


def test_pdf_service_sources_disclaimers_from_config_not_a_hardcoded_duplicate():
    """The disclaimer strings should appear in pdf_service.py source only
    via `settings.PDF_DISCLAIMER_*` references — not retyped inline,
    which would risk silent drift from the config source of truth."""
    source = inspect.getsource(pdf_service)
    assert EXPECTED_SUPPRESSION_DISCLAIMER not in source, (
        "Disclaimer text appears to be hardcoded in pdf_service.py instead of sourced from config.settings"
    )
    assert EXPECTED_AI_DISCLAIMER not in source
    assert "PDF_DISCLAIMER_SUPPRESSION" in source
    assert "PDF_DISCLAIMER_AI" in source
