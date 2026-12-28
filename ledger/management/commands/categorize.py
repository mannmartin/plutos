"""
Assign categories to transactions: own account transfers first, then the rules.

Usage:
    python manage.py categorize
    python manage.py categorize --from 2026-01-01 --to 2026-03-31
    python manage.py categorize --overwrite-manual

Nothing is changed if a transaction matches more than one rule. Manually set categories are
only replaced after confirmation (or with --overwrite-manual).
"""

import datetime

from django.core.management.base import BaseCommand, CommandError

from households.models import Household
from ledger.categorization import apply_plan, plan_categories


class Command(BaseCommand):
    help = "Assigns categories to transactions using own account transfers and rules"

    def add_arguments(self, parser):
        parser.add_argument(
            "--from", dest="date_from", type=datetime.date.fromisoformat, help="YYYY-MM-DD"
        )
        parser.add_argument(
            "--to", dest="date_to", type=datetime.date.fromisoformat, help="YYYY-MM-DD"
        )
        parser.add_argument(
            "--overwrite-manual",
            action="store_true",
            help="Replace manually set categories without asking",
        )
        parser.add_argument(
            "--noinput",
            "--no-input",
            action="store_false",
            dest="interactive",
            help="Do not ask; keep manually set categories unless --overwrite-manual is given",
        )

    def handle(self, *args, **options):
        household = Household.get_default()
        transactions = household.transactions.all()
        if options["date_from"]:
            transactions = transactions.filter(booking_date__gte=options["date_from"])
        if options["date_to"]:
            transactions = transactions.filter(booking_date__lte=options["date_to"])

        plan = plan_categories(household, transactions)
        if plan.conflicts:
            for conflict in plan.conflicts:
                self.stderr.write(f"  ✗ {conflict}")
            raise CommandError(
                f"{len(plan.conflicts)} transaction(s) match more than one rule, nothing was "
                "changed. Make the rules more specific."
            )

        overwrite = options["overwrite_manual"]
        if plan.manual_overrides and not overwrite:
            self.stdout.write("These manually set categories differ from the rules:")
            for change in plan.manual_overrides:
                self.stdout.write(
                    f"  {change.transaction}: {change.transaction.category} → {change.category}"
                )
            overwrite = options["interactive"] and input(
                "Overwrite them? [y/N] "
            ).strip().lower() in ("y", "yes")

        changed = apply_plan(plan, overwrite_manual=overwrite)
        kept = 0 if overwrite else len(plan.manual_overrides)
        self.stdout.write(
            self.style.SUCCESS(
                f"Categorised: {changed} changed, {plan.unchanged} unchanged, "
                f"{kept} manual kept."
            )
        )
