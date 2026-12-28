"""
List the most frequent counterparties of uncategorised transactions, to write rules for.

Usage:
    python manage.py uncategorized
    python manage.py uncategorized --limit 50
"""

from django.core.management.base import BaseCommand
from django.db.models import Case, CharField, Count, F, Sum, Value, When
from django.db.models.functions import Concat

from households.models import Household


class Command(BaseCommand):
    help = "Lists the most frequent counterparties of uncategorised transactions"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=30)

    def handle(self, *args, **options):
        transactions = Household.get_default().transactions.filter(category__isnull=True)
        rows = (
            transactions.annotate(
                label=Case(
                    When(
                        counterparty_name="",
                        then=Concat(Value("["), F("transaction_type"), Value("]")),
                    ),
                    default=F("counterparty_name"),
                    output_field=CharField(),
                )
            )
            .values("label")
            .annotate(count=Count("id"), sum_amount=Sum("amount"))
            .order_by("-count", "label")
        )
        self.stdout.write(f"{transactions.count()} uncategorised transactions")
        self.stdout.write(f"{'count':>5}  {'total CZK':>12}  counterparty [or type]")
        for row in rows[: options["limit"]]:
            self.stdout.write(f"{row['count']:5}  {row['sum_amount']:12,.2f}  {row['label']}")
