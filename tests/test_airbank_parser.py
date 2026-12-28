from datetime import date
from decimal import Decimal

import pytest

from ledger.importers import StatementParseError, parse_pages
from tests.statement_layouts import (
    Layout,
    airbank_footer,
    airbank_header,
    airbank_row,
    airbank_table_header,
)

PERIOD = "1. 1. 2026 - 31. 1. 2026"


def statement(*rows, opening="10 000,00", closing="9 000,00"):
    layout = Layout()
    airbank_header(layout, opening, closing, PERIOD, "1")
    for row in rows:
        if row == "page break":
            airbank_footer(layout)
            layout.new_page()
            airbank_table_header(layout)
        else:
            airbank_row(layout, **row)
    airbank_footer(layout)
    return parse_pages(layout.pages)


TRANSFER = {
    "booked": "05.01.2026",
    "executed": "04.01.2026",
    "kind": "Odchozí úhrada",
    "reference": "100000000001",
    "amount": "-1 000,00",
    "name": "Jan Novák",
    "account": "123456789 / 0100",
    "details": ("VS1234567890", "Nájem leden"),
}

CARD = {
    "booked": "06.01.2026",
    "executed": "05.01.2026",
    "kind": "Platba kartou",
    "reference": "100000000002",
    "amount": "-250,00",
    "name": "Jana Nováková",
    "account": "123456******7890",
    "details": ("ALBERT VAM DEKUJE", "Praha, 11000, CZE", "10,00 EUR kurz: 25,000 CZK/EUR"),
}


@pytest.mark.unit
class TestAirBankParser:
    def test_header(self):
        parsed = statement(TRANSFER)
        assert parsed.bank == "airbank"
        assert parsed.account_number == "1234567890/3030"
        assert parsed.account_name == "Testovací účet"
        assert parsed.iban == "CZ0030300000001234567890"
        assert parsed.number == "1"
        assert (parsed.period_start, parsed.period_end) == (date(2026, 1, 1), date(2026, 1, 31))
        assert parsed.opening_balance == Decimal("10000.00")

    def test_transfer(self):
        [t] = statement(TRANSFER).transactions
        assert t.booking_date == date(2026, 1, 5)
        assert t.value_date == date(2026, 1, 4)
        assert t.amount == Decimal("-1000.00")
        assert t.transaction_type == "Odchozí úhrada"
        assert t.counterparty_name == "Jan Novák"
        assert t.counterparty_account == "123456789/0100"
        assert t.variable_symbol == "1234567890"
        assert t.bank_reference == "100000000001"
        assert t.description == "VS1234567890\nNájem leden"

    def test_card_payment_uses_merchant_as_counterparty(self):
        [t] = statement(CARD, closing="9 750,00").transactions
        assert t.counterparty_name == "ALBERT VAM DEKUJE"
        assert t.card_holder == "Jana Nováková"
        assert t.card_number == "123456******7890"
        assert t.counterparty_account == ""
        assert t.description.endswith("10,00 EUR kurz: 25,000 CZK/EUR")

    def test_fee_counts_towards_balance(self):
        fee_row = {
            "booked": "31.01.2026",
            "executed": "31.01.2026",
            "kind": "Měsíční poplatek",
            "reference": "100000000003",
            "amount": "0,00",
            "fee": "-99,00",
            "details": ("Poplatek za vedení účtu",),
        }
        [t] = statement(fee_row, closing="9 901,00").transactions
        assert (t.amount, t.fee) == (Decimal("0.00"), Decimal("-99.00"))

    def test_rows_on_several_pages(self):
        parsed = statement(TRANSFER, "page break", CARD, closing="8 750,00")
        assert [t.bank_reference for t in parsed.transactions] == ["100000000001", "100000000002"]

    def test_closing_balance_mismatch_is_rejected(self):
        with pytest.raises(StatementParseError, match="do not reconcile"):
            statement(TRANSFER, closing="1,00")

    def test_missing_reference_is_rejected(self):
        with pytest.raises(StatementParseError, match="Missing transaction reference"):
            statement(TRANSFER | {"reference": ""})


@pytest.mark.unit
def test_unknown_bank_is_rejected():
    layout = Layout()
    layout.add((34, "Účet: 111111111/0800"))
    with pytest.raises(StatementParseError, match="Unsupported bank code 0800"):
        parse_pages(layout.pages)
