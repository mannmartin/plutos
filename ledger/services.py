"""Import parsed bank statements into the ledger."""

import hashlib
import re
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from django.core.files.uploadedfile import UploadedFile
from django.db import transaction as db_transaction
from django.utils.translation import gettext as _

from households.models import Household

from .importers import ParsedStatement, StatementParseError, parse_statement
from .models import Account, Statement, Transaction


def import_statement(path: Path, household: Household) -> Statement | None:
    """Parse and store one statement file. Returns None if it was already imported."""
    sha256 = file_sha256(path)
    if Statement.objects.filter(account__household=household, sha256=sha256).exists():
        return None  # the very same file, no need to parse it again
    try:
        parsed = parse_statement(path)
    except StatementParseError:
        raise
    except Exception as e:  # pdfplumber raises various errors for files that are not PDFs
        raise StatementParseError(_("Not a readable PDF statement.")) from e
    return save_statement(parsed, household, source_file=path.name, sha256=sha256)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@db_transaction.atomic
def save_statement(
    parsed: ParsedStatement, household: Household, source_file: str, sha256: str
) -> Statement | None:
    account, _ = Account.objects.get_or_create(
        household=household,
        number=parsed.account_number,
        defaults={"bank": parsed.bank, "name": parsed.account_name, "iban": parsed.iban},
    )
    if Statement.objects.filter(
        account=account, period_start=parsed.period_start, period_end=parsed.period_end
    ).exists():
        return None

    statement = Statement.objects.create(
        account=account,
        number=parsed.number,
        period_start=parsed.period_start,
        period_end=parsed.period_end,
        opening_balance=parsed.opening_balance,
        closing_balance=parsed.closing_balance,
        source_file=source_file,
        sha256=sha256,
    )
    Transaction.objects.bulk_create(
        Transaction(
            household=household,
            account=account,
            statement=statement,
            position=position,
            **asdict(parsed_transaction),
        )
        for position, parsed_transaction in enumerate(parsed.transactions, start=1)
    )
    return statement


@dataclass
class ImportResult:
    name: str
    statement: Statement | None = None
    error: str = ""

    @property
    def skipped(self) -> bool:
        """Already imported before (the same file or the same account and period)."""
        return self.statement is None and not self.error


def import_uploads(files: Iterable[UploadedFile], household: Household) -> list[ImportResult]:
    """Import uploaded statement PDFs. The files are only kept while they are parsed."""
    results = []
    with tempfile.TemporaryDirectory() as directory:
        for position, upload in enumerate(files):
            name = Path(upload.name or "").name or "statement.pdf"
            # A numbered folder per file, so equal names do not overwrite each other
            path = Path(directory) / str(position) / re.sub(r"[^\w. -]", "_", name)
            path.parent.mkdir()
            with path.open("wb") as destination:
                for chunk in upload.chunks():
                    destination.write(chunk)
            try:
                results.append(ImportResult(name, import_statement(path, household)))
            except StatementParseError as e:
                results.append(ImportResult(name, error=str(e)))
    return results
