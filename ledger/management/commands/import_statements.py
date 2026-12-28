"""
Import bank statement PDFs into the ledger.

Usage:
    python manage.py import_statements samples/
    python manage.py import_statements path/to/statement.pdf [...]

Statements whose period is already imported are skipped, so re-running is safe.
A statement is rejected if its transactions do not add up to the closing balance.
New transactions are categorised right away (see the categorize command).
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from households.models import Household
from ledger.categorization import categorize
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
        if imported:
            self._categorize(household)
        if failed:
            raise CommandError(f"{failed} statement(s) could not be imported")

    def _categorize(self, household: Household) -> None:
        plan, changed = categorize(household)
        if plan.conflicts:
            self.stderr.write(
                self.style.WARNING(
                    f"{len(plan.conflicts)} transaction(s) match more than one rule, no "
                    "categories were changed. Run `make categorize` for details."
                )
            )
            return
        self.stdout.write(f"Categorised {changed} transactions.")
        if plan.manual_overrides:
            self.stdout.write(
                f"{len(plan.manual_overrides)} manual categories differ from the rules and were "
                "kept. Run `make categorize` to review them."
            )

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
