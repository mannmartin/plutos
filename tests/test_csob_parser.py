from datetime import date
from decimal import Decimal

import pytest

from ledger.importers import StatementParseError, parse_pages
from tests.statement_layouts import Layout, csob_footer, csob_header, csob_row, csob_table_header

PERIOD = "1. 1. 2026 - 31. 1. 2026"


def statement(*rows, opening="10 000,00", closing="8 765,44", pages=None):
    layout = Layout()
    csob_header(layout, opening, closing, PERIOD, "2026/1")
    for row in rows:
        if row == "page break":
            csob_footer(layout)
            layout.new_page()
            csob_table_header(layout)
        else:
            csob_row(layout, **row)
    csob_footer(layout)
    return parse_pages(layout.pages)


TRANSFER = {
    "date": "05.01.",
    "kind": "Odchozí úhrada",
    "ident": "0101",
    "amount": "-1 234,56",
    "balance": "8 765,44",
    "name": "Jan Novák",
    "account": "19-123456789/0100",
    "symbols": ("1234567890", "0308", "42"),
}


@pytest.mark.unit
class TestCsobParser:
    def test_header(self):
        parsed = statement(TRANSFER)
        assert parsed.bank == "csob"
        assert parsed.account_number == "111111111/0300"
        assert parsed.account_name == "Testovací účet"
        assert parsed.iban == "CZ0003000000000111111111"
        assert parsed.number == "2026/1"
        assert parsed.period_start == date(2026, 1, 1)
        assert parsed.period_end == date(2026, 1, 31)
        assert parsed.opening_balance == Decimal("10000.00")
        assert parsed.closing_balance == Decimal("8765.44")

    def test_transfer(self):
        [t] = statement(TRANSFER).transactions
        assert t.booking_date == date(2026, 1, 5)
        assert t.amount == Decimal("-1234.56")
        assert t.transaction_type == "Odchozí úhrada"
        assert t.counterparty_name == "Jan Novák"
        assert t.counterparty_account == "19-123456789/0100"
        assert (t.variable_symbol, t.constant_symbol, t.specific_symbol) == (
            "1234567890",
            "0308",
            "42",
        )
        assert t.bank_reference == "2026/1/0101"

    def test_card_payment_takes_merchant_from_notes(self):
        card = {
            "date": "07.01.",
            "kind": "Transakce platební kartou",
            "ident": "0102",
            "amount": "-199,00",
            "balance": "9 801,00",
            "symbols": ("123456789", "1178", "1234567890"),
            "notes": ("Místo: STRAVA.COM", "Částka: 199.00 CZK 05.01.2026"),
        }
        [t] = statement(card, closing="9 801,00").transactions
        assert t.counterparty_name == "STRAVA.COM"
        assert t.counterparty_account == ""
        assert t.description == "Místo: STRAVA.COM\nČástka: 199.00 CZK 05.01.2026"

    def test_standing_order_number_moves_to_description(self):
        order = TRANSFER | {"kind": "Trvalý příkaz elektronicky číslo 277"}
        [t] = statement(order).transactions
        assert t.transaction_type == "Trvalý příkaz elektronicky"
        assert t.description == "Trvalý příkaz číslo 277"

    def test_notice_without_amount_is_skipped(self):
        notice = {
            "date": "10.01.",
            "kind": "Změna úrokové sazby",
            "ident": "0103",
            "amount": "",
            "balance": "",
            "notes": ("z 1,00 % p. a. na 2,00 % p. a.",),
        }
        parsed = statement(TRANSFER, notice)
        assert len(parsed.transactions) == 1

    def test_rows_on_several_pages(self):
        second = TRANSFER | {
            "date": "20.01.",
            "ident": "0104",
            "amount": "765,44",
            "balance": "9 530,88",
        }
        parsed = statement(TRANSFER, "page break", second, closing="9 530,88")
        assert [t.bank_reference for t in parsed.transactions] == ["2026/1/0101", "2026/1/0104"]

    def test_closing_balance_mismatch_is_rejected(self):
        with pytest.raises(StatementParseError, match="do not reconcile"):
            statement(TRANSFER, closing="8 000,00")

    def test_running_balance_mismatch_is_rejected(self):
        with pytest.raises(StatementParseError, match="Running balance"):
            statement(TRANSFER | {"balance": "1,00"})

    def test_row_date_outside_period_is_rejected(self):
        with pytest.raises(StatementParseError, match="outside the statement period"):
            statement(TRANSFER | {"date": "05.02."})
