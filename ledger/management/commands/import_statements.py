"""
Import bank statement PDFs into the ledger.

Usage:
    python manage.py import_statements samples/
    python manage.py import_statements path/to/statement.pdf [...]

Statements whose period is already imported are skipped, so re-running is safe.
A statement is rejected if its transactions do not add up to the closing balance.
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from households.models import Household
from ledger.importers import StatementParseError
from ledger.services import import_statement


class Command(BaseCommand):
    help = "Imports bank statement PDFs (files or directories) into the ledger"

    def add_arguments(self, parser):
        parser.add_argument("paths", nargs="+", type=Path, help="PDF files or directories")

    def handle(self, *args, **options):
        files = self._collect(options["paths"])
        household = Household.get_default()
        imported = skipped = failed = transactions = 0

        for path in files:
            try:
                statement = import_statement(path, household)
            except StatementParseError as e:
                failed += 1
                self.stderr.write(self.style.ERROR(f"  ✗ {path.name}: {e}"))
                continue
            if statement is None:
                skipped += 1
                self.stdout.write(f"  - {path.name}: already imported")
            else:
                imported += 1
                count = statement.transactions.count()
                transactions += count
                self.stdout.write(self.style.SUCCESS(f"  ✓ {path.name}: {count} transactions"))

        self.stdout.write(
            f"Imported {imported} statements ({transactions} transactions), "
            f"skipped {skipped}, failed {failed}."
        )
        if failed:
            raise CommandError(f"{failed} statement(s) could not be imported")

    def _collect(self, paths: list[Path]) -> list[Path]:
        files: list[Path] = []
        for path in paths:
            if path.is_dir():
                files += sorted(p for p in path.iterdir() if p.suffix.lower() == ".pdf")
            elif path.is_file():
                files.append(path)
            else:
                raise CommandError(f"{path} does not exist")
        return files
