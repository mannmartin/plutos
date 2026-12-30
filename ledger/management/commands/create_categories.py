"""
Create the starter category tree and rules based on the bank's transaction types.

Usage:
    python manage.py create_categories

Idempotent: existing categories and rules (matched by name) are left as they are, so edits made
in the admin survive. Names are created in the active language (Czech by default).
"""

from django.core.management.base import BaseCommand
from django.utils.functional import Promise
from django.utils.translation import pgettext_lazy

from households.models import Household
from ledger.categorization import categorize
from ledger.models import Category, CategoryKind, Condition, ConditionField, Operator, Rule

# Starter names have their own translation context, so "Home" does not clash with the admin's "Home"
OWN_ACCOUNTS = pgettext_lazy("category", "Own accounts")

STARTER_CATEGORIES: list[tuple[CategoryKind, Promise, list[Promise]]] = [
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Housing"),
        [
            pgettext_lazy("category", "Mortgage"),
            pgettext_lazy("category", "Energy"),
            pgettext_lazy("category", "Services"),
            pgettext_lazy("category", "Internet and phone"),
        ],
    ),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Food"),
        [
            pgettext_lazy("category", "Groceries"),
            pgettext_lazy("category", "Restaurants and cafés"),
        ],
    ),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Transport"),
        [
            pgettext_lazy("category", "Fuel"),
            pgettext_lazy("category", "Public transport"),
            pgettext_lazy("category", "Car"),
        ],
    ),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Health"),
        [pgettext_lazy("category", "Pharmacy"), pgettext_lazy("category", "Doctors")],
    ),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Kids"),
        [pgettext_lazy("category", "School"), pgettext_lazy("category", "Activities")],
    ),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Shopping"),
        [
            pgettext_lazy("category", "Clothes"),
            pgettext_lazy("category", "Home"),
            pgettext_lazy("category", "Electronics"),
        ],
    ),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Leisure"),
        [
            pgettext_lazy("category", "Sport"),
            pgettext_lazy("category", "Holidays"),
            pgettext_lazy("category", "Culture"),
        ],
    ),
    (CategoryKind.EXPENSE, pgettext_lazy("category", "Subscriptions"), []),
    (
        CategoryKind.EXPENSE,
        pgettext_lazy("category", "Finance"),
        [
            pgettext_lazy("category", "Bank fees"),
            pgettext_lazy("category", "Loans"),
            pgettext_lazy("category", "Insurance"),
        ],
    ),
    (CategoryKind.EXPENSE, pgettext_lazy("category", "Cash"), []),
    (CategoryKind.EXPENSE, pgettext_lazy("category", "Gifts"), []),
    (CategoryKind.EXPENSE, pgettext_lazy("category", "Other"), []),
    (
        CategoryKind.INCOME,
        pgettext_lazy("category", "Income"),
        [
            pgettext_lazy("category", "Salary"),
            pgettext_lazy("category", "Interest"),
            pgettext_lazy("category", "Rewards and cashback"),
            pgettext_lazy("category", "Other income"),
        ],
    ),
    (
        CategoryKind.SAVINGS,
        pgettext_lazy("category", "Savings"),
        [pgettext_lazy("category", "Investments"), pgettext_lazy("category", "Savings accounts")],
    ),
    (
        CategoryKind.TRANSFER,
        pgettext_lazy("category", "Transfers"),
        [OWN_ACCOUNTS, pgettext_lazy("category", "Credit card repayment")],
    ),
]

# Rule name, (parent, child) category, transaction types as printed on the statements
STARTER_RULES: list[tuple[Promise, tuple[Promise, Promise | None], list[str]]] = [
    (
        pgettext_lazy("category", "Bank fees"),
        (pgettext_lazy("category", "Finance"), pgettext_lazy("category", "Bank fees")),
        ["Měsíční poplatek"],
    ),
    (
        pgettext_lazy("category", "Interest"),
        (pgettext_lazy("category", "Income"), pgettext_lazy("category", "Interest")),
        ["Zúčtování kladných úroků"],
    ),
    (
        pgettext_lazy("category", "Rewards and cashback"),
        (pgettext_lazy("category", "Income"), pgettext_lazy("category", "Rewards and cashback")),
        ["Odměna", "Odměny za placení", "Odměna Unity"],
    ),
    (
        pgettext_lazy("category", "Cash withdrawals"),
        (pgettext_lazy("category", "Cash"), None),
        ["Výběr hotovosti"],
    ),
    (
        pgettext_lazy("category", "Mortgage"),
        (pgettext_lazy("category", "Housing"), pgettext_lazy("category", "Mortgage")),
        ["Splátka hypotéky"],
    ),
    (
        pgettext_lazy("category", "Loans"),
        (pgettext_lazy("category", "Finance"), pgettext_lazy("category", "Loans")),
        ["Splátka půjčky"],
    ),
    (
        pgettext_lazy("category", "Investments"),
        (pgettext_lazy("category", "Savings"), pgettext_lazy("category", "Investments")),
        ["Nákup podílových listů"],
    ),
    (
        pgettext_lazy("category", "Credit card repayment"),
        (
            pgettext_lazy("category", "Transfers"),
            pgettext_lazy("category", "Credit card repayment"),
        ),
        ["Splátka kreditní karty", "Splátka úvěru"],
    ),
]


class Command(BaseCommand):
    help = "Creates the starter category tree and transaction type rules"

    def handle(self, *args, **options):
        household = Household.get_default()
        has_transfer_category = household.categories.filter(own_transfers=True).exists()
        categories = rules = 0

        for kind, name, children in STARTER_CATEGORIES:
            parent, created = Category.objects.get_or_create(
                household=household, parent=None, name=str(name), defaults={"kind": kind}
            )
            categories += created
            for child in children:
                own_transfers = child is OWN_ACCOUNTS and not has_transfer_category
                _category, created = Category.objects.get_or_create(
                    household=household,
                    parent=parent,
                    name=str(child),
                    defaults={"kind": kind, "own_transfers": own_transfers},
                )
                categories += created

        for name, (parent_name, child_name), types in STARTER_RULES:
            if household.rules.filter(name=str(name)).exists():
                continue
            category = household.categories.get(parent=None, name=str(parent_name))
            if child_name is not None:
                category = category.children.get(name=str(child_name))
            rule = Rule.objects.create(household=household, name=str(name), category=category)
            Condition.objects.create(
                rule=rule,
                field=ConditionField.TRANSACTION_TYPE,
                operator=Operator.EQUALS,
                value="\n".join(types),
            )
            rules += 1

        self.stdout.write(f"Created {categories} categories and {rules} rules.")
        plan, changed = categorize(household)
        if plan.conflicts:
            self.stderr.write(
                self.style.WARNING(
                    f"{len(plan.conflicts)} transaction(s) match more than one rule, no "
                    "categories were changed. Run `make categorize` for details."
                )
            )
        else:
            self.stdout.write(self.style.SUCCESS(f"Categorised {changed} transactions."))
