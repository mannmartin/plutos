"""
Create the starter category tree and rules based on the bank's transaction types.

Usage:
    python manage.py create_categories

Idempotent: existing categories and rules (matched by name) are left as they are, so edits made
in the admin survive. Names are created in the active language (Czech by default).
"""

from django.core.management.base import BaseCommand
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

from households.models import Household
from ledger.categorization import categorize
from ledger.models import Category, CategoryKind, Condition, ConditionField, Operator, Rule

OWN_ACCOUNTS = _("Own accounts")

STARTER_CATEGORIES: list[tuple[CategoryKind, Promise, list[Promise]]] = [
    (
        CategoryKind.EXPENSE,
        _("Housing"),
        [_("Mortgage"), _("Energy"), _("Services"), _("Internet and phone")],
    ),
    (CategoryKind.EXPENSE, _("Food"), [_("Groceries"), _("Restaurants and cafés")]),
    (CategoryKind.EXPENSE, _("Transport"), [_("Fuel"), _("Public transport"), _("Car")]),
    (CategoryKind.EXPENSE, _("Health"), [_("Pharmacy"), _("Doctors")]),
    (CategoryKind.EXPENSE, _("Kids"), [_("School"), _("Activities")]),
    (CategoryKind.EXPENSE, _("Shopping"), [_("Clothes"), _("Home"), _("Electronics")]),
    (CategoryKind.EXPENSE, _("Leisure"), [_("Sport"), _("Holidays"), _("Culture")]),
    (CategoryKind.EXPENSE, _("Subscriptions"), []),
    (CategoryKind.EXPENSE, _("Finance"), [_("Bank fees"), _("Loans"), _("Insurance")]),
    (CategoryKind.EXPENSE, _("Cash"), []),
    (CategoryKind.EXPENSE, _("Gifts"), []),
    (CategoryKind.EXPENSE, _("Other"), []),
    (
        CategoryKind.INCOME,
        _("Income"),
        [_("Salary"), _("Interest"), _("Rewards and cashback"), _("Other income")],
    ),
    (CategoryKind.SAVINGS, _("Savings"), [_("Investments"), _("Savings accounts")]),
    (CategoryKind.TRANSFER, _("Transfers"), [OWN_ACCOUNTS, _("Credit card repayment")]),
]

# Rule name, (parent, child) category, transaction types as printed on the statements
STARTER_RULES: list[tuple[Promise, tuple[Promise, Promise | None], list[str]]] = [
    (_("Bank fees"), (_("Finance"), _("Bank fees")), ["Měsíční poplatek"]),
    (_("Interest"), (_("Income"), _("Interest")), ["Zúčtování kladných úroků"]),
    (
        _("Rewards and cashback"),
        (_("Income"), _("Rewards and cashback")),
        ["Odměna", "Odměny za placení", "Odměna Unity"],
    ),
    (_("Cash withdrawals"), (_("Cash"), None), ["Výběr hotovosti"]),
    (_("Mortgage"), (_("Housing"), _("Mortgage")), ["Splátka hypotéky"]),
    (_("Loans"), (_("Finance"), _("Loans")), ["Splátka půjčky"]),
    (_("Investments"), (_("Savings"), _("Investments")), ["Nákup podílových listů"]),
    (
        _("Credit card repayment"),
        (_("Transfers"), _("Credit card repayment")),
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
