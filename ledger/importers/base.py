"""Shared building blocks for bank statement parsers."""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

# Amount as printed in Czech statements, e.g. "-12 345,67"
AMOUNT_PATTERN = r"-?\d{1,3}(?: \d{3})*,\d{2}"
# Date as printed in statement headers, e.g. "1. 1. 2026"
HEADER_DATE_PATTERN = r"\d{1,2}\. ?\d{1,2}\. ?\d{4}"


class StatementParseError(Exception):
    """The statement could not be parsed or does not reconcile."""


@dataclass(frozen=True)
class Word:
    x0: float
    text: str


@dataclass
class Line:
    top: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    def column(self, x_from: float, x_to: float, sep: str = " ") -> str:
        """Join the words whose left edge lies in [x_from, x_to)."""
        return sep.join(word.text for word in self.words if x_from <= word.x0 < x_to)


Page = list[Line]


@dataclass
class ParsedTransaction:
    booking_date: date
    amount: Decimal
    fee: Decimal = Decimal("0")
    value_date: date | None = None
    transaction_type: str = ""
    counterparty_name: str = ""
    counterparty_account: str = ""
    variable_symbol: str = ""
    constant_symbol: str = ""
    specific_symbol: str = ""
    card_number: str = ""
    card_holder: str = ""
    description: str = ""
    bank_reference: str = ""


@dataclass
class ParsedStatement:
    bank: str
    account_number: str
    account_name: str
    iban: str
    number: str
    period_start: date
    period_end: date
    opening_balance: Decimal
    closing_balance: Decimal
    transactions: list[ParsedTransaction] = field(default_factory=list)

    def reconcile(self) -> None:
        """Raise unless the opening balance plus all movements equals the closing balance."""
        total = sum((t.amount + t.fee for t in self.transactions), self.opening_balance)
        if total != self.closing_balance:
            raise StatementParseError(
                f"Balances do not reconcile: {len(self.transactions)} transactions "
                f"leave a difference of {total - self.closing_balance}"
            )


def full_text(pages: list[Page]) -> str:
    return "\n".join(line.text for page in pages for line in page)


def search(pattern: str, text: str, what: str) -> re.Match[str]:
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        raise StatementParseError(f"Missing {what}")
    return match


def parse_amount(text: str) -> Decimal:
    try:
        return Decimal(text.replace(" ", "").replace("\xa0", "").replace(",", "."))
    except InvalidOperation as e:
        raise StatementParseError(f"Invalid amount {text!r}") from e


def parse_header_date(text: str) -> date:
    day, month, year = (int(part) for part in re.findall(r"\d+", text))
    return date(year, month, day)
