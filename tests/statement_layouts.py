"""
Synthetic statement layouts for parser tests.

They mimic the word positions of real ČSOB and Air Bank PDFs (x coordinates in points)
with made-up data, so tests never depend on real bank statements.
"""

from ledger.importers.base import Line, Page, Word

CHAR_WIDTH = 5


def line(top: float, *cells: tuple[float, str]) -> Line:
    """Build a line from (x, text) cells; multi-word text is laid out left to right."""
    words: list[Word] = []
    for x, text in cells:
        for part in text.split():
            words.append(Word(x, part))
            x += len(part) * CHAR_WIDTH + 2
    return Line(top, words)


class Layout:
    """Collects lines and starts a new page when asked."""

    def __init__(self) -> None:
        self.pages: list[Page] = [[]]
        self.top = 0.0

    def add(self, *cells: tuple[float, str]) -> None:
        self.top += 10
        self.pages[-1].append(line(self.top, *cells))

    def new_page(self) -> None:
        self.pages.append([])
        self.top = 0.0


# --- ČSOB --------------------------------------------------------------------


def csob_header(layout: Layout, opening: str, closing: str, period: str, number: str) -> None:
    layout.add((34, "VÝPIS Z ÚČTU"))
    layout.add((34, f"Období: {period}"))
    layout.add((34, "Účet: 111111111/0300"))
    layout.add((34, "Název účtu: Testovací účet"))
    layout.add((34, f"Č. výpisu: {number}"))
    layout.add((34, "IBAN: CZ00 0300 0000 0001 1111 1111"))
    layout.add((34, f"Počáteční zůstatek: {opening}"))
    layout.add((34, f"Konečný zůstatek: {closing}"))
    csob_table_header(layout)


def csob_table_header(layout: Layout) -> None:
    layout.add(
        (34, "Datum"),
        (63, "Označení platby"),
        (227, "Název protiúčtu"),
        (378, "Identifikace"),
        (463, "Částka"),
        (530, "Zůstatek"),
    )
    layout.add(
        (34, "Valuta"), (63, "Protiúčet Zpráva poznámka"), (227, "VS"), (306, "KS"), (362, "SS")
    )


def csob_row(
    layout: Layout,
    date: str,
    kind: str,
    ident: str,
    amount: str,
    balance: str,
    name: str = "",
    account: str = "",
    symbols: tuple[str, str, str] = ("", "", ""),
    notes: tuple[str, ...] = (),
) -> None:
    first = [(34, date), (63, kind), (401, ident), (451, amount), (523, balance)]
    if name:
        first.append((227, name))
    layout.add(*first)
    second = [(x, s) for x, s in zip((227, 298, 328), symbols, strict=True) if s]
    if account:
        second.append((63, account))
    if second:
        layout.add(*second)
    for note in notes:
        layout.add((63, note))


def csob_footer(layout: Layout) -> None:
    layout.add((34, "Československá obchodní banka, a. s."))


# --- Air Bank ----------------------------------------------------------------


def airbank_header(layout: Layout, opening: str, closing: str, period: str, number: str) -> None:
    layout.add((60, "Výpis z běžného účtu"))
    layout.add((60, "Číslo účtu: 1234567890 / 3030 Název účtu: Testovací účet"))
    layout.add((60, f"Období výpisu: {period} Datum výpisu: 1. 2. 2026"))
    layout.add((60, "Frekvence výpisu: měsíčně Měna: CZK"))
    layout.add((60, f"IBAN: CZ00 3030 0000 0012 3456 7890 Číslo výpisu: {number}"))
    layout.add((60, f"Počáteční zůstatek: {opening} Připsáno na účet: 0,00"))
    layout.add((60, f"Konečný zůstatek: {closing} Odepsáno z účtu: 0,00"))
    airbank_table_header(layout)


def airbank_table_header(layout: Layout) -> None:
    layout.add((60, "Zaúčtování"), (106, "Typ"), (184, "Název"))
    layout.add(
        (60, "Provedení"),
        (106, "Kód transakce"),
        (184, "Číslo účtu / číslo karty"),
        (323, "Detaily"),
        (482, "Částka CZK"),
        (534, "Poplatky"),
    )


def airbank_row(
    layout: Layout,
    booked: str,
    executed: str,
    kind: str,
    reference: str,
    amount: str,
    fee: str = "0,00",
    name: str = "",
    account: str = "",
    details: tuple[str, ...] = (),
) -> None:
    first = [(61, booked), (109, kind), (486, amount), (549, fee)]
    if name:
        first.append((187, name))
    if details:
        first.append((325, details[0]))
    layout.add(*first)
    second = [(61, executed), (109, reference)]
    if account:
        second.append((187, account))
    if len(details) > 1:
        second.append((325, details[1]))
    layout.add(*second)
    for detail in details[2:]:
        layout.add((325, detail))


def airbank_footer(layout: Layout) -> None:
    layout.add((60, "Pokračování na straně 2"))
