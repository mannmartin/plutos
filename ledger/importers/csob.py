"""Parser for ČSOB account statements (files named ``<account>_<date>_<n>_MCZB.pdf``).

Each transaction starts with a line holding the booking date (without year), payment type,
counterparty name, transaction ID, amount and running balance. The next line holds the
counterparty account and the variable/constant/specific symbols, followed by free-form notes
such as ``Místo: <merchant>`` for card payments.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .base import (
    AMOUNT_PATTERN,
    HEADER_DATE_PATTERN,
    Line,
    Page,
    ParsedStatement,
    ParsedTransaction,
    StatementParseError,
    full_text,
    parse_amount,
    parse_header_date,
    search,
)

BANK = "csob"
BANK_CODE = "0300"

# Right edges (x positions in points) of the transaction table columns
DATE_END = 60
TYPE_END = 225  # payment type; counterparty account and notes on the following lines
NAME_END = 376  # counterparty name; variable/constant/specific symbols on the second line
VS_END = 290
KS_END = 322
ID_END = 440
AMOUNT_END = 505

ROW_DATE = re.compile(r"^(\d{2})\.(\d{2})\.$")
ACCOUNT = re.compile(r"^(?:\d{1,6}-)?\d{2,10}/\d{4}$")
MERCHANT_PREFIX = "Místo:"
# "Trvalý příkaz elektronicky číslo 277": keep the type, move the order number to the notes
STANDING_ORDER = re.compile(r"^(Trvalý příkaz.*?)(?: číslo)? (\d+)$")


@dataclass
class _Row:
    first: Line
    rest: list[Line] = field(default_factory=list)


def parse(pages: list[Page]) -> ParsedStatement:
    text = full_text(pages)
    period = search(
        rf"Období: ({HEADER_DATE_PATTERN}) - ({HEADER_DATE_PATTERN})", text, "statement period"
    )
    statement = ParsedStatement(
        bank=BANK,
        account_number=search(r"Účet: ((?:\d+-)?\d+/\d{4})", text, "account number").group(1),
        account_name=search(r"^Název účtu: (.+)$", text, "account name").group(1).strip(),
        iban=_iban(text),
        number=search(r"výpisu: (\d{4}/\d+)", text, "statement number").group(1),
        period_start=parse_header_date(period.group(1)),
        period_end=parse_header_date(period.group(2)),
        opening_balance=parse_amount(
            search(rf"Počáteční zůstatek: ({AMOUNT_PATTERN})", text, "opening balance").group(1)
        ),
        closing_balance=parse_amount(
            search(rf"Konečný zůstatek: ({AMOUNT_PATTERN})", text, "closing balance").group(1)
        ),
    )

    balance = statement.opening_balance
    for row in _rows(pages):
        transaction, row_balance = _parse_row(row, statement)
        if transaction is None:
            continue  # notice without a money movement, e.g. an interest rate change
        statement.transactions.append(transaction)
        balance += transaction.amount
        if row_balance is not None and balance != row_balance:
            raise StatementParseError(
                f"Running balance mismatch at transaction {len(statement.transactions)}"
            )
    statement.reconcile()
    return statement


def _iban(text: str) -> str:
    match = re.search(r"IBAN: ([A-Z]{2}\d{2}(?: ?\d{4}){5})", text)
    return match.group(1).replace(" ", "") if match else ""


def _rows(pages: list[Page]) -> list[_Row]:
    """Group the transaction table lines of all pages into rows."""
    rows: list[_Row] = []
    for page in pages:
        header = next(
            (i for i, line in enumerate(page) if "Identifikace" in line.text.split()), None
        )
        if header is None:
            continue
        # Skip both header lines
        for line in page[header + 2 :]:
            first = line.words[0]
            if first.x0 < DATE_END:
                if not ROW_DATE.match(first.text):
                    break  # end of the table on this page (summary or footer)
                rows.append(_Row(line))
            elif rows:
                rows[-1].rest.append(line)
    return rows


def _parse_row(
    row: _Row, statement: ParsedStatement
) -> tuple[ParsedTransaction | None, Decimal | None]:
    first = row.first
    amount = first.column(ID_END, AMOUNT_END, sep="")
    if not amount:
        return None, None
    balance = first.column(AMOUNT_END, float("inf"), sep="")

    match = ROW_DATE.match(first.words[0].text)
    assert match is not None
    transaction = ParsedTransaction(
        booking_date=_row_date(int(match.group(1)), int(match.group(2)), statement),
        amount=parse_amount(amount),
        transaction_type=first.column(DATE_END, TYPE_END),
        counterparty_name=first.column(TYPE_END, NAME_END),
        bank_reference=f"{statement.number}/{first.column(NAME_END, ID_END)}",
    )

    notes: list[str] = []
    standing_order = STANDING_ORDER.match(transaction.transaction_type)
    if standing_order:
        transaction.transaction_type = standing_order.group(1)
        notes.append(f"Trvalý příkaz číslo {standing_order.group(2)}")
    for i, line in enumerate(row.rest):
        left = line.column(DATE_END, TYPE_END)
        symbols = [
            line.column(TYPE_END, VS_END),
            line.column(VS_END, KS_END),
            line.column(KS_END, NAME_END),
        ]
        if (
            i == 0
            and (not left or ACCOUNT.match(left))
            and all(s.isdigit() or not s for s in symbols)
        ):
            transaction.counterparty_account = left
            (
                transaction.variable_symbol,
                transaction.constant_symbol,
                transaction.specific_symbol,
            ) = symbols
            continue
        if left.startswith(MERCHANT_PREFIX) and not transaction.counterparty_name:
            transaction.counterparty_name = left.removeprefix(MERCHANT_PREFIX).strip()
        notes.append(line.text)
    transaction.description = "\n".join(notes)
    return transaction, parse_amount(balance) if balance else None


def _row_date(day: int, month: int, statement: ParsedStatement) -> date:
    """Rows only print day and month; take the year from the statement period."""
    for year in {statement.period_start.year, statement.period_end.year}:
        candidate = date(year, month, day)
        if statement.period_start <= candidate <= statement.period_end:
            return candidate
    raise StatementParseError(f"Row date {day}.{month}. is outside the statement period")
