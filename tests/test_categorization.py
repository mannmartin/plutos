from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from ledger.categorization import (
    apply_plan,
    categorize,
    compile_condition,
    fold,
    normalize_account,
    plan_categories,
)
from ledger.models import Account, CategorySource, Condition, Transaction

OWN_ACCOUNT = "123456789/0300"


def matches(field, operator, value, negate=False, **attributes):
    condition = Condition(field=field, operator=operator, value=value, negate=negate)
    transaction = Transaction(account=Account(number=OWN_ACCOUNT), **attributes)
    return compile_condition(condition)(transaction)


@pytest.fixture
def make_transaction(household, account_factory, statement_factory, transaction_factory):
    account = account_factory(household=household, number=OWN_ACCOUNT)
    statement = statement_factory(account=account)
    return lambda **kwargs: transaction_factory(statement=statement, **kwargs)


@pytest.fixture
def make_rule(household, category_factory, rule_factory, condition_factory):
    def make(conditions=(("counterparty_name", "contains", "Albert"),), category=None, **kwargs):
        rule = rule_factory(
            household=household,
            category=category or category_factory(household=household),
            **kwargs,
        )
        for field, operator, value, *negate in conditions:
            condition_factory(
                rule=rule, field=field, operator=operator, value=value, negate=bool(negate)
            )
        return rule

    return make


@pytest.mark.unit
class TestConditions:
    @pytest.mark.parametrize(
        "number, expected",
        [
            ("123456789/0300", "123456789/0300"),
            ("0000000123456789 / 0300", "123456789/0300"),
            ("000019-0001234/0800", "19-1234/0800"),
            ("000000-123456789/0800", "123456789/0800"),
            ("cz65 0800 0000 1920 0014 5399", "CZ6508000000192000145399"),
        ],
    )
    def test_normalize_account(self, number, expected):
        assert normalize_account(number) == expected

    def test_fold_ignores_case_and_accents(self):
        assert fold("Lékárna ŽLUŤOUČKÁ") == "lekarna zlutoucka"

    @pytest.mark.parametrize(
        "value, name, expected",
        [
            ("lékárna", "LEKARNA U NADRAZI", True),
            ("LEKARNA", "Lékárna Praha", True),
            ("Albert\nBilla", "BILLA s.r.o.", True),
            ("Albert\nBilla", "Lidl", False),
        ],
    )
    def test_contains(self, value, name, expected):
        assert matches("counterparty_name", "contains", value, counterparty_name=name) is expected

    def test_equals_compares_whole_text(self):
        kind = "Měsíční poplatek"
        assert matches("transaction_type", "equals", "měsíční POPLATEK", transaction_type=kind)
        assert not matches("transaction_type", "equals", "poplatek", transaction_type=kind)

    def test_equals_normalizes_account_numbers(self):
        value = "000000-0123456789/0800"
        assert matches(
            "counterparty_account", "equals", value, counterparty_account="123456789/0800"
        )
        assert not matches("counterparty_account", "equals", value, counterparty_account="1/0800")

    def test_own_account_field(self):
        assert matches("account", "equals", OWN_ACCOUNT)

    def test_regex(self):
        pattern = r"^bolt(?!\s*food)"
        assert matches("counterparty_name", "regex", pattern, counterparty_name="Bolt.eu")
        assert not matches("counterparty_name", "regex", pattern, counterparty_name="BOLT FOOD")

    def test_any_text_includes_description(self):
        assert matches("text", "contains", "strava", counterparty_name="", description="STRAVA.COM")

    @pytest.mark.parametrize(
        "operator, value, expected",
        [
            ("lt", "-1 000,50", True),
            ("gt", "-1000.50", False),
            ("equals", "-2000", True),
            ("lt", "-5000\n-1000", True),
        ],
    )
    def test_amount(self, operator, value, expected):
        assert matches("amount", operator, value, amount=Decimal("-2000.00")) is expected

    def test_negate(self):
        assert matches(
            "counterparty_name", "contains", "food", negate=True, counterparty_name="Bolt"
        )
        assert not matches(
            "counterparty_name", "contains", "food", negate=True, counterparty_name="Bolt Food"
        )

    @pytest.mark.parametrize(
        "field, operator, value",
        [
            ("amount", "contains", "100"),
            ("amount", "lt", "a lot"),
            ("counterparty_name", "lt", "100"),
            ("counterparty_name", "regex", "(unclosed"),
            ("counterparty_name", "contains", " \n "),
        ],
    )
    def test_invalid_condition(self, field, operator, value):
        with pytest.raises(ValidationError):
            Condition(field=field, operator=operator, value=value).clean()

    def test_str(self):
        condition = Condition(field="amount", operator="lt", value="-100\n-200", negate=True)
        assert str(condition) == "neplatí: částka je menší než -100, -200"


@pytest.mark.integration
@pytest.mark.django_db
class TestCategorize:
    def test_rule_assigns_category(self, make_transaction, make_rule, household):
        transaction = make_transaction(counterparty_name="ALBERT 1234")
        other = make_transaction(counterparty_name="Lidl")
        rule = make_rule()

        plan, changed = categorize(household)

        assert changed == 1
        transaction.refresh_from_db()
        assert transaction.category == rule.category
        assert transaction.category_source == CategorySource.RULE
        assert transaction.rule == rule
        other.refresh_from_db()
        assert other.category is None

    def test_all_conditions_must_match(self, make_transaction, make_rule, household):
        small = make_transaction(counterparty_name="Albert", amount=Decimal("-100"))
        large = make_transaction(counterparty_name="Albert", amount=Decimal("-5000"))
        make_rule(
            conditions=[
                ("counterparty_name", "contains", "Albert"),
                ("amount", "gt", "-1000"),
            ]
        )
        categorize(household)
        small.refresh_from_db()
        large.refresh_from_db()
        assert small.category is not None
        assert large.category is None

    def test_any_condition_may_match(self, make_transaction, make_rule, household):
        transaction = make_transaction(counterparty_name="Lidl", variable_symbol="42")
        make_rule(
            logic="any",
            conditions=[
                ("counterparty_name", "contains", "Albert"),
                ("variable_symbol", "equals", "42"),
            ],
        )
        categorize(household)
        transaction.refresh_from_db()
        assert transaction.category is not None

    def test_disabled_and_empty_rules_do_not_match(self, make_transaction, make_rule, household):
        make_transaction(counterparty_name="Albert")
        make_rule(enabled=False)
        make_rule(conditions=[])
        plan, changed = categorize(household)
        assert changed == 0
        assert not plan.conflicts

    def test_own_account_transfer_wins_over_rules(
        self, make_transaction, make_rule, category_factory, household
    ):
        transfers = category_factory(household=household, kind="transfer", own_transfers=True)
        transaction = make_transaction(
            counterparty_name="Albert", counterparty_account="0000123456789/0300"
        )
        make_rule()
        make_rule(conditions=[("text", "contains", "albert")])

        plan, changed = categorize(household)

        assert not plan.conflicts
        transaction.refresh_from_db()
        assert transaction.category == transfers
        assert transaction.category_source == CategorySource.TRANSFER
        assert transaction.rule is None

    def test_transfers_need_a_transfer_category(self, make_transaction, household):
        make_transaction(counterparty_account=OWN_ACCOUNT)
        assert categorize(household)[1] == 0

    def test_conflict_stops_everything(self, make_transaction, make_rule, household):
        make_transaction(counterparty_name="Albert")
        other = make_transaction(counterparty_name="Lidl")
        make_rule(name="Groceries")
        make_rule(name="Shops", conditions=[("text", "contains", "albert\nlidl")])

        plan, changed = categorize(household)

        assert changed == 0
        assert len(plan.conflicts) == 1
        assert "Groceries, Shops" in str(plan.conflicts[0])
        other.refresh_from_db()
        assert other.category is None
        with pytest.raises(ValueError):
            apply_plan(plan)

    def test_manual_category_is_kept_unless_overwritten(
        self, make_transaction, make_rule, category_factory, household
    ):
        holidays = category_factory(household=household)
        transaction = make_transaction(
            counterparty_name="Albert", category=holidays, category_source=CategorySource.MANUAL
        )
        rule = make_rule()

        plan, changed = categorize(household)
        assert changed == 0
        assert [change.transaction for change in plan.manual_overrides] == [transaction]
        transaction.refresh_from_db()
        assert transaction.category == holidays

        assert apply_plan(plan_categories(household), overwrite_manual=True) == 1
        transaction.refresh_from_db()
        assert transaction.category == rule.category
        assert transaction.category_source == CategorySource.RULE

    def test_manual_category_matching_the_rule_is_unchanged(
        self, make_transaction, make_rule, category_factory, household
    ):
        rule = make_rule()
        make_transaction(
            counterparty_name="Albert",
            category=rule.category,
            category_source=CategorySource.MANUAL,
        )
        plan = plan_categories(household)
        assert (plan.changes, plan.manual_overrides, plan.unchanged) == ([], [], 1)

    def test_rule_category_is_removed_when_rule_stops_matching(
        self, make_transaction, make_rule, household
    ):
        transaction = make_transaction(counterparty_name="Albert")
        rule = make_rule()
        categorize(household)
        rule.enabled = False
        rule.save()

        plan, changed = categorize(household)

        assert changed == 1
        transaction.refresh_from_db()
        assert (transaction.category, transaction.category_source, transaction.rule) == (
            None,
            "",
            None,
        )

    def test_second_run_changes_nothing(self, make_transaction, make_rule, household):
        make_transaction(counterparty_name="Albert")
        make_rule()
        categorize(household)
        plan, changed = categorize(household)
        assert (changed, plan.unchanged) == (0, 1)

    def test_only_given_transactions(self, make_transaction, make_rule, household):
        january = make_transaction(counterparty_name="Albert")
        make_transaction(
            counterparty_name="Albert", booking_date=january.booking_date.replace(month=2)
        )
        make_rule()
        plan, changed = categorize(household, household.transactions.filter(pk=january.pk))
        assert changed == 1
        assert household.transactions.filter(category__isnull=True).count() == 1
