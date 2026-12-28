"""Import parsed bank statements into the ledger."""

import hashlib
from dataclasses import asdict
from pathlib import Path

from django.db import transaction as db_transaction

from households.models import Household

from .importers import ParsedStatement, parse_statement
from .models import Account, Statement, Transaction


def import_statement(path: Path, household: Household) -> Statement | None:
    """Parse and store one statement file. Returns None if it was already imported."""
    sha256 = file_sha256(path)
    if Statement.objects.filter(account__household=household, sha256=sha256).exists():
        return None  # the very same file, no need to parse it again
    parsed = parse_statement(path)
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
