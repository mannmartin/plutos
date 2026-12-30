from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from analysis.views import statement_coverage
from households.models import Household
from ledger.importers import StatementParseError
from ledger.models import Statement, Transaction
from tests.statement_layouts import Layout, csob_footer, csob_header, csob_row

URL = reverse("analysis:import")


def csob_pages(month=1, period="1. 1. 2026 - 31. 1. 2026"):
    layout = Layout()
    csob_header(layout, "10 000,00", "9 000,00", period, f"2026/{month}")
    csob_row(
        layout,
        date=f"05.{month:02d}.",
        kind="Odchozí úhrada",
        ident="0101",
        amount="-1 000,00",
        balance="9 000,00",
        name="Jan Novák",
        account="123456789/0100",
    )
    csob_footer(layout)
    return layout.pages


@pytest.fixture
def layouts(monkeypatch):
    """Parse uploaded files by name into synthetic layouts instead of reading real PDFs."""
    pages: dict[str, object] = {}

    def read_pdf(path):
        if path.name not in pages:
            raise ValueError("not a PDF")
        result = pages[path.name]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr("ledger.importers.read_pdf", read_pdf)
    return pages


def upload(*names):
    return [SimpleUploadedFile(name, name.encode(), "application/pdf") for name in names]


@pytest.mark.integration
@pytest.mark.django_db
class TestImportPage:
    def test_requires_login(self, client):
        assert client.get(URL).status_code == 302

    def test_imports_several_files(
        self, admin_client, layouts, category_factory, rule_factory, condition_factory
    ):
        household = Household.get_default()
        rule = rule_factory(household=household, category=category_factory(household=household))
        condition_factory(rule=rule, value="novák")
        layouts["january.pdf"] = csob_pages()
        layouts["february.pdf"] = csob_pages(2, "1. 2. 2026 - 28. 2. 2026")
        layouts["letter.pdf"] = StatementParseError("Not a recognized bank statement")

        response = admin_client.post(
            URL, {"files": upload("january.pdf", "february.pdf", "letter.pdf", "photo.pdf")}
        )

        content = response.content.decode()
        assert response.status_code == 200
        assert Statement.objects.count() == 2
        assert content.count("1 transakce") == 2
        assert "Not a recognized bank statement" in content
        assert "Nečitelný PDF výpis." in content
        assert "Pravidla zařadila 2 transakce." in content
        assert Transaction.objects.filter(rule=rule).count() == 2

    def test_already_imported_file_is_skipped(self, admin_client, layouts):
        layouts["january.pdf"] = csob_pages()
        admin_client.post(URL, {"files": upload("january.pdf")})
        response = admin_client.post(URL, {"files": upload("january.pdf")})
        assert "už importováno" in response.content.decode()
        assert Statement.objects.count() == 1

    def test_files_with_the_same_name(self, admin_client, layouts):
        layouts["vypis.pdf"] = csob_pages()
        response = admin_client.post(URL, {"files": upload("vypis.pdf", "vypis.pdf")})
        assert response.status_code == 200
        assert Statement.objects.count() == 1

    def test_shows_imported_months(self, admin_client, layouts):
        layouts["january.pdf"] = csob_pages()
        admin_client.post(URL, {"files": upload("january.pdf")})
        content = admin_client.get(URL).content.decode()
        assert "Importované měsíce" in content
        assert 'class="covered" title="leden 2026"' in content


@pytest.mark.integration
@pytest.mark.django_db
def test_statement_coverage(household, statement_factory):
    statement = statement_factory(
        account__household=household,
        period_start=date(2026, 1, 15),
        period_end=date(2026, 3, 14),
    )
    ((year, rows),) = statement_coverage(household, today=date(2026, 6, 10))
    account, cells = rows[0]
    assert (year, account) == (2026, statement.account)
    assert [state for _day, state in cells[:7]] == [
        "covered",
        "covered",
        "covered",
        "missing",
        "missing",
        "future",
        "future",
    ]


@pytest.mark.integration
@pytest.mark.django_db
def test_coverage_lists_accounts_without_statements(household, account_factory):
    account_factory(household=household)
    ((year, rows),) = statement_coverage(household, today=date(2026, 3, 10))
    assert year == 2026
    assert [state for _day, state in rows[0][1][:3]] == ["missing", "missing", "future"]
