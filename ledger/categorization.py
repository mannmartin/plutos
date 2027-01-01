"""
Assign categories to transactions.

Transfers between the household's own accounts are detected first, then the enabled rules are
evaluated. At most one rule may match a transaction: if several do, the run is a conflict and
nothing is changed until the rules are made more specific. Manually set categories are kept
unless the caller explicitly allows overwriting them.
"""

import operator
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction as db_transaction
from django.db.models import QuerySet
from django.utils.translation import gettext as _

from households.models import Household

from .models import (
    Category,
    CategorySource,
    Condition,
    ConditionField,
    Operator,
    Rule,
    Transaction,
    TransactionTag,
)

Predicate = Callable[[Transaction], bool]

ACCOUNT_FIELDS = {ConditionField.COUNTERPARTY_ACCOUNT, ConditionField.ACCOUNT}
NUMERIC_OPERATORS = {
    Operator.EQUALS: operator.eq,
    Operator.LESS_THAN: operator.lt,
    Operator.GREATER_THAN: operator.gt,
}


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def fold(text: str) -> str:
    """Lower-case text without accents, so "LEKARNA" matches "Lékárna"."""
    return strip_accents(text).casefold()


def normalize_account(number: str) -> str:
    """Canonical account number without spaces and leading zeros: 000019-0001234/0800 → 19-1234/0800."""
    compact = re.sub(r"\s", "", number)
    if "/" not in compact:
        return compact.upper()  # IBAN or another foreign format
    base, _, bank = compact.partition("/")
    prefix, _, base_number = base.rpartition("-")
    prefix, base_number = prefix.lstrip("0"), base_number.lstrip("0")
    return f"{prefix}-{base_number}/{bank}" if prefix else f"{base_number}/{bank}"


def parse_amount(value: str) -> Decimal:
    try:
        return Decimal(re.sub(r"\s", "", value).replace(",", "."))
    except InvalidOperation as e:
        raise ValueError(_("“%(value)s” is not a number.") % {"value": value}) from e


def field_text(transaction: Transaction, name: str) -> str:
    if name == ConditionField.TEXT:
        return f"{transaction.counterparty_name}\n{transaction.description}"
    if name == ConditionField.ACCOUNT:
        return transaction.account.number
    return str(getattr(transaction, name))


def compile_condition(condition: Condition) -> Predicate:
    """Turn a condition into a predicate. Raises ValueError if the condition is invalid."""
    values = condition.values
    if not values:
        raise ValueError(_("Enter at least one value."))
    if condition.field == ConditionField.AMOUNT:
        test = amount_test(condition.operator, values)
    elif condition.operator in (Operator.LESS_THAN, Operator.GREATER_THAN):
        raise ValueError(_("Only amounts can be compared by less than or greater than."))
    elif condition.operator == Operator.REGEX:
        test = regex_test(condition.field, values)
    else:
        test = text_test(condition.field, condition.operator, values)

    if not condition.negate:
        return test

    def negated(transaction: Transaction) -> bool:
        return not test(transaction)

    return negated


def amount_test(op: str, values: list[str]) -> Predicate:
    if op not in NUMERIC_OPERATORS:
        raise ValueError(_("Amounts can be compared only by equals, less than or greater than."))
    compare = NUMERIC_OPERATORS[Operator(op)]
    numbers = [parse_amount(value) for value in values]

    def test(transaction: Transaction) -> bool:
        return any(compare(transaction.amount, number) for number in numbers)

    return test


def regex_test(name: str, values: list[str]) -> Predicate:
    try:
        patterns = [re.compile(strip_accents(value), re.IGNORECASE) for value in values]
    except re.error as e:
        raise ValueError(_("Invalid regular expression: %(error)s") % {"error": e}) from e

    def test(transaction: Transaction) -> bool:
        text = strip_accents(field_text(transaction, name))
        return any(pattern.search(text) for pattern in patterns)

    return test


def text_test(name: str, op: str, values: list[str]) -> Predicate:
    canonical = normalize_account if name in ACCOUNT_FIELDS and op == Operator.EQUALS else fold
    wanted = [canonical(value) for value in values]

    def equals(transaction: Transaction) -> bool:
        return canonical(field_text(transaction, name)) in wanted

    def contains(transaction: Transaction) -> bool:
        text = fold(field_text(transaction, name))
        return any(value in text for value in wanted)

    return equals if op == Operator.EQUALS else contains


def compile_rule(rule: Rule) -> Predicate:
    tests = [compile_condition(condition) for condition in rule.conditions.all()]
    if not tests:
        return lambda transaction: False
    combine = all if rule.logic == Rule.Logic.ALL else any
    return lambda transaction: combine(test(transaction) for test in tests)


@dataclass
class Change:
    transaction: Transaction
    category: Category | None
    source: str
    rule: Rule | None


@dataclass
class Conflict:
    transaction: Transaction
    rules: list[Rule]

    def __str__(self) -> str:
        return f"{self.transaction} ({', '.join(rule.name for rule in self.rules)})"


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    manual_overrides: list[Change] = field(default_factory=list)
    """Changes that would replace a manually set category."""
    conflicts: list[Conflict] = field(default_factory=list)
    """Transactions matched by more than one rule; a plan with conflicts must not be applied."""
    unchanged: int = 0
    scope: "QuerySet[Transaction] | None" = None
    """The transactions that were planned, so their rule tags can be brought up to date."""


def plan_categories(
    household: Household, transactions: QuerySet[Transaction] | None = None
) -> Plan:
    """Work out the category of each transaction (all of the household's by default)."""
    if transactions is None:
        transactions = household.transactions.all()
    rules = [
        (rule, compile_rule(rule))
        for rule in household.rules.filter(enabled=True)
        .select_related("category")
        .prefetch_related("conditions")
    ]
    own_accounts = {normalize_account(account.number) for account in household.accounts.all()}
    transfer_category = household.categories.filter(own_transfers=True).first()

    plan = Plan(scope=transactions)
    for transaction in transactions.select_related("account"):
        if (
            transfer_category is not None
            and transaction.counterparty_account
            and normalize_account(transaction.counterparty_account) in own_accounts
        ):
            target = Change(transaction, transfer_category, CategorySource.TRANSFER, None)
        else:
            matching = [rule for rule, matches in rules if matches(transaction)]
            if len(matching) > 1:
                plan.conflicts.append(Conflict(transaction, matching))
                continue
            if matching:
                rule = matching[0]
                target = Change(transaction, rule.category, CategorySource.RULE, rule)
            else:
                target = Change(transaction, None, "", None)

        if transaction.category_source == CategorySource.MANUAL and transaction.category_id:
            if target.category is None or target.category.pk == transaction.category_id:
                plan.unchanged += 1
            else:
                plan.manual_overrides.append(target)
        elif (transaction.category_id, transaction.category_source, transaction.rule_id) == (
            target.category and target.category.pk,
            target.source,
            target.rule and target.rule.pk,
        ):
            plan.unchanged += 1
        else:
            plan.changes.append(target)
    return plan


@db_transaction.atomic
def apply_plan(plan: Plan, overwrite_manual: bool = False) -> int:
    """Save the planned categories and return how many transactions changed."""
    if plan.conflicts:
        raise ValueError("A plan with conflicting rules cannot be applied")
    changes = plan.changes + (plan.manual_overrides if overwrite_manual else [])
    for change in changes:
        change.transaction.category = change.category
        change.transaction.category_source = change.source
        change.transaction.rule = change.rule
    Transaction.objects.bulk_update(
        [change.transaction for change in changes], ["category", "category_source", "rule"]
    )
    if plan.scope is not None:
        sync_rule_tags(plan.scope)
    return len(changes)


def sync_rule_tags(transactions: QuerySet[Transaction]) -> None:
    """Give each transaction the tags of the rule that categorised it; manual tags stay."""
    rule_tags: dict[int, set[int]] = {}
    for rule_id, tag_id in Rule.tags.through.objects.filter(
        rule__transactions__in=transactions
    ).values_list("rule_id", "tag_id"):
        rule_tags.setdefault(rule_id, set()).add(tag_id)
    wanted = {
        (transaction_id, tag_id, rule_id)
        for transaction_id, rule_id in transactions.filter(rule__isnull=False).values_list(
            "pk", "rule_id"
        )
        for tag_id in rule_tags.get(rule_id, ())
    }
    links = TransactionTag.objects.filter(transaction__in=transactions)
    existing = {
        (link.transaction_id, link.tag_id): link
        for link in links.only("transaction", "tag", "rule")
    }
    stale = {
        key
        for key, link in existing.items()
        if link.rule_id is not None and (*key, link.rule_id) not in wanted
    }
    TransactionTag.objects.filter(pk__in=[existing[key].pk for key in stale]).delete()
    TransactionTag.objects.bulk_create(
        TransactionTag(transaction_id=transaction_id, tag_id=tag_id, rule_id=rule_id)
        for transaction_id, tag_id, rule_id in wanted
        if (transaction_id, tag_id) not in existing or (transaction_id, tag_id) in stale
    )


PREVIEW_EXAMPLES = 10


@dataclass
class RulePreview:
    """What an unsaved rule would match, shown while the rule is edited."""

    matches: int = 0
    examples: list[Transaction] = field(default_factory=list)
    other_category: int = 0
    """Matches that already have a different category (by hand or by another rule)."""
    transfers: int = 0
    """Matches that are own account transfers, which rules never change."""
    conflicting_rules: dict[str, int] = field(default_factory=dict)
    """Other enabled rules that match the same transactions, with how many."""
    error: str = ""

    @property
    def conflicts(self) -> int:
        return sum(self.conflicting_rules.values())


def preview_rule(
    household: Household,
    logic: str,
    conditions: list[Condition],
    category_id: int | None = None,
    rule_id: int | None = None,
) -> RulePreview:
    """Count the household's transactions an edited rule would match (``rule_id`` when it exists)."""
    if not conditions:
        return RulePreview(error=_("Add a condition to see which transactions it matches."))
    try:
        tests = [compile_condition(condition) for condition in conditions]
    except ValueError as e:
        return RulePreview(error=str(e))
    combine = all if logic == Rule.Logic.ALL else any
    rules = household.rules.filter(enabled=True).prefetch_related("conditions")
    if rule_id is not None:
        rules = rules.exclude(pk=rule_id)
    others = [(rule, compile_rule(rule)) for rule in rules]
    own_accounts = {normalize_account(account.number) for account in household.accounts.all()}
    has_transfer_category = household.categories.filter(own_transfers=True).exists()

    preview = RulePreview()
    conflicts: dict[str, int] = {}
    for transaction in household.transactions.select_related("account", "category"):
        if not combine(test(transaction) for test in tests):
            continue
        preview.matches += 1
        if len(preview.examples) < PREVIEW_EXAMPLES:
            preview.examples.append(transaction)
        if (
            has_transfer_category
            and transaction.counterparty_account
            and normalize_account(transaction.counterparty_account) in own_accounts
        ):
            preview.transfers += 1
            continue
        for rule, matches in others:
            if matches(transaction):
                conflicts[rule.name] = conflicts.get(rule.name, 0) + 1
        if transaction.category_id and transaction.category_id != category_id:
            preview.other_category += 1
    preview.conflicting_rules = dict(sorted(conflicts.items(), key=lambda item: -item[1]))
    return preview


def categorize(
    household: Household, transactions: QuerySet[Transaction] | None = None
) -> tuple[Plan, int]:
    """Plan and apply unattended: stop on conflicts and keep manual categories."""
    plan = plan_categories(household, transactions)
    return plan, 0 if plan.conflicts else apply_plan(plan)
