"""Parser for Air Bank account statements (files named ``Vypis z uctu <account> za <MM-YYYY>.pdf``).

Each transaction starts with a line holding the booking date, transaction type, counterparty
name, details, amount and fee. The next line holds the execution date, the bank's transaction
reference, the counterparty account or card number and more details. Further lines continue
the details (e.g. the original amount and exchange rate of foreign card payments).
"""

import re
from dataclasses import dataclass, field
from datetime import date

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

BANK = "airbank"
BANK_CODE = "3030"

# Right edges (x positions in points) of the transaction table columns
DATE_END = 104
TYPE_END = 182  # transaction type; bank reference on the second line
NAME_END = 322  # counterparty name; counterparty account or card number on the second line
DETAILS_END = 478
AMOUNT_END = 528

ROW_DATE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
REFERENCE = re.compile(r"^\d{6,}$")
# Payment symbols are printed inside the details, e.g. "VS1234567890"
SYMBOL = re.compile(r"\b(VS|KS|SS):? ?(\d{1,10})\b")


@dataclass
class _Row:
    first: Line
    rest: list[Line] = field(default_factory=list)


def parse(pages: list[Page]) -> ParsedStatement:
    text = full_text(pages)
    period = search(
        rf"Období výpisu: ({HEADER_DATE_PATTERN}) - ({HEADER_DATE_PATTERN})",
        text,
        "statement period",
    )
    account = search(r"Číslo účtu: ((?:\d+-)?\d+) ?/ ?(\d{4})", text, "account number")
    statement = ParsedStatement(
        bank=BANK,
        account_number=f"{account.group(1)}/{account.group(2)}",
        account_name=search(r"Název účtu: (.+)$", text, "account name").group(1).strip(),
        iban=_iban(text),
        number=search(r"Číslo výpisu: (\d+)", text, "statement number").group(1),
        period_start=parse_header_date(period.group(1)),
        period_end=parse_header_date(period.group(2)),
        opening_balance=parse_amount(
            search(rf"Počáteční zůstatek: ({AMOUNT_PATTERN})", text, "opening balance").group(1)
        ),
        closing_balance=parse_amount(
            search(rf"Konečný zůstatek: ({AMOUNT_PATTERN})", text, "closing balance").group(1)
        ),
    )
    statement.transactions = [_parse_row(row) for row in _rows(pages)]
    statement.reconcile()
    return statement


def _iban(text: str) -> str:
    match = re.search(r"IBAN: ([A-Z]{2}\d{2}(?: ?\d{4}){5})", text)
    return match.group(1).replace(" ", "") if match else ""


def _rows(pages: list[Page]) -> list[_Row]:
    """Group the transaction table lines of all pages into rows."""
    rows: list[_Row] = []
    for page in pages:
        header = next((i for i, line in enumerate(page) if "Poplatky" in line.text.split()), None)
        if header is None:
            continue
        for line in page[header + 1 :]:
            first = line.words[0]
            if first.x0 < DATE_END:
                if not ROW_DATE.match(first.text):
                    break  # end of the table on this page (summary or footer)
                if line.column(DETAILS_END, float("inf")):
                    rows.append(_Row(line))
                    continue
            if rows:
                rows[-1].rest.append(line)
    return rows


def _parse_row(row: _Row) -> ParsedTransaction:
    first = row.first
    transaction = ParsedTransaction(
        booking_date=_date(first.words[0].text),
        amount=parse_amount(first.column(DETAILS_END, AMOUNT_END, sep="")),
        fee=parse_amount(first.column(AMOUNT_END, float("inf"), sep="") or "0,00"),
        transaction_type=first.column(DATE_END, TYPE_END),
        counterparty_name=first.column(TYPE_END, NAME_END),
    )
    details = [first.column(NAME_END, DETAILS_END)]

    for i, line in enumerate(row.rest):
        if i == 0 and ROW_DATE.match(line.words[0].text):
            transaction.value_date = _date(line.words[0].text)
            for word in line.column(DATE_END, TYPE_END).split():
                if REFERENCE.match(word):
                    transaction.bank_reference = word
                else:
                    transaction.transaction_type += f" {word}"
            account = line.column(TYPE_END, NAME_END, sep="")
            if "*" in account:
                transaction.card_number = account
            else:
                transaction.counterparty_account = account
        details.append(line.column(NAME_END, DETAILS_END))

    if transaction.card_number:
        # Card rows show the cardholder in the name column and the merchant in the details
        transaction.card_holder = transaction.counterparty_name
        transaction.counterparty_name = next((d for d in details if d), "")
    for label, value in SYMBOL.findall(" ".join(details)):
        field_name = {"VS": "variable_symbol", "KS": "constant_symbol", "SS": "specific_symbol"}[
            label
        ]
        setattr(transaction, field_name, value)

    if not transaction.bank_reference:
        raise StatementParseError(f"Missing transaction reference on {transaction.booking_date}")
    transaction.description = "\n".join(d for d in details if d)
    return transaction


def _date(text: str) -> date:
    match = ROW_DATE.match(text)
    if match is None:
        raise StatementParseError(f"Invalid date {text!r}")
    return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
