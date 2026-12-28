"""Bank statement importers: turn statement PDFs into ``ParsedStatement`` objects."""

import re
from collections.abc import Callable
from pathlib import Path

from . import airbank, csob
from .base import Page, ParsedStatement, ParsedTransaction, StatementParseError, full_text
from .pdf import read_pdf

PARSERS: dict[str, Callable[[list[Page]], ParsedStatement]] = {
    csob.BANK_CODE: csob.parse,
    airbank.BANK_CODE: airbank.parse,
}

__all__ = [
    "ParsedStatement",
    "ParsedTransaction",
    "StatementParseError",
    "parse_pages",
    "parse_statement",
]


def parse_statement(path: Path) -> ParsedStatement:
    return parse_pages(read_pdf(path))


def parse_pages(pages: list[Page]) -> ParsedStatement:
    """Pick the parser by the bank code of the statement's own account number."""
    match = re.search(r"(?:Účet|Číslo účtu): (?:\d+-)?\d+ ?/ ?(\d{4})", full_text(pages))
    if match is None:
        raise StatementParseError("Not a recognized bank statement")
    parser = PARSERS.get(match.group(1))
    if parser is None:
        raise StatementParseError(f"Unsupported bank code {match.group(1)}")
    return parser(pages)
