"""
Checks the parsers against the real bank statements in the git-ignored samples/ folder.

Skipped when samples/ is empty (e.g. on CI). Test IDs are neutral so that account numbers
from the file names do not show up in test output.
"""

from functools import cache
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from households.models import Household
from ledger.categorization import plan_categories
from ledger.importers import ParsedStatement, parse_statement
from ledger.services import file_sha256, import_statement, save_statement

SAMPLES = sorted(Path(settings.BASE_DIR, "samples").glob("*.pdf"))

pytestmark = [
    pytest.mark.real_data,
    pytest.mark.skipif(not SAMPLES, reason="no real statements in samples/"),
]


@pytest.mark.parametrize("path", SAMPLES, ids=[f"statement{i}" for i in range(len(SAMPLES))])
def test_statement_parses_and_reconciles(path):
    parsed(path)


@pytest.mark.django_db
def test_all_statements_import_once():
    household = Household.get_default()
    for path in SAMPLES:
        assert save_statement(parsed(path), household, path.name, file_sha256(path))
    # Re-importing is a no-op, both for the same files and for the same periods
    assert not any(import_statement(path, household) for path in SAMPLES)
    assert not any(save_statement(parsed(path), household, path.name, "") for path in SAMPLES)

    # The starter rules never conflict (counted only, so no statement data ends up in the output)
    call_command("create_categories", stdout=StringIO(), stderr=StringIO())
    conflicts = len(plan_categories(household).conflicts)
    assert conflicts == 0


@cache
def parsed(path: Path) -> ParsedStatement:
    """Parsing PDFs is slow; parse each real statement only once per test run."""
    return parse_statement(path)
