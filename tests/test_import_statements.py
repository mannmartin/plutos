from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command

from households.models import Household
from ledger.models import Account, Statement, Transaction
from tests.statement_layouts import Layout, csob_footer, csob_header, csob_row


def csob_pages(period="1. 1. 2026 - 31. 1. 2026", closing="9 000,00"):
    layout = Layout()
    csob_header(layout, "10 000,00", closing, period, "2026/1")
    csob_row(
        layout,
        date="05.01.",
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
def statements(tmp_path, monkeypatch):
    """Map fake PDF files to synthetic layouts instead of reading real PDFs."""
    layouts = {}

    def add(name, pages):
        path = tmp_path / name
        path.write_bytes(name.encode())
        layouts[path] = pages
        return path

    monkeypatch.setattr("ledger.importers.read_pdf", lambda path: layouts[path])
    return add


@pytest.mark.integration
@pytest.mark.django_db
class TestImportStatements:
    def test_categorizes_imported_transactions(
        self, statements, category_factory, rule_factory, condition_factory
    ):
        household = Household.get_default()
        rule = rule_factory(household=household, category=category_factory(household=household))
        condition_factory(rule=rule, value="novák")

        call_command("import_statements", str(statements("january.pdf", csob_pages())))

        assert Transaction.objects.get().rule == rule

    def test_imports_statement(self, statements):
        path = statements("january.pdf", csob_pages())
        call_command("import_statements", str(path))

        account = Account.objects.get()
        assert account.number == "111111111/0300"
        assert account.bank == "csob"
        assert account.household == Household.objects.get()
        statement = Statement.objects.get()
        assert statement.source_file == "january.pdf"
        transaction = Transaction.objects.get()
        assert transaction.amount == Decimal("-1000.00")
        assert transaction.household == account.household
        assert transaction.position == 1

    def test_reimport_is_skipped(self, statements, capsys):
        path = statements("january.pdf", csob_pages())
        call_command("import_statements", str(path))
        call_command("import_statements", str(path))

        assert Statement.objects.count() == 1
        assert Transaction.objects.count() == 1
        assert "already imported" in capsys.readouterr().out

    def test_imports_directory(self, statements, tmp_path):
        statements("january.pdf", csob_pages())
        statements(
            "february.pdf", csob_pages(period="1. 2. 2026 - 28. 2. 2026", closing="9 000,00")
        )
        (tmp_path / "notes.txt").write_text("ignored")
        with pytest.raises(CommandError):
            # February's row is dated 05.01., outside its period
            call_command("import_statements", str(tmp_path))
        assert Statement.objects.count() == 1

    def test_invalid_statement_is_not_saved(self, statements):
        path = statements("broken.pdf", csob_pages(closing="1,00"))
        with pytest.raises(CommandError, match="1 statement"):
            call_command("import_statements", str(path))
        assert not Statement.objects.exists()
        assert not Transaction.objects.exists()

    def test_missing_path(self, tmp_path):
        with pytest.raises(CommandError, match="does not exist"):
            call_command("import_statements", str(tmp_path / "missing.pdf"))


@pytest.mark.integration
@pytest.mark.django_db
def test_same_file_is_skipped_without_parsing(statements, monkeypatch):
    path = statements("january.pdf", csob_pages())
    call_command("import_statements", str(path))

    def fail(path):
        raise AssertionError("should not parse again")

    monkeypatch.setattr("ledger.importers.read_pdf", fail)
    call_command("import_statements", str(path))
    assert Statement.objects.count() == 1
