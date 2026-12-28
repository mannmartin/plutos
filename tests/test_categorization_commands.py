import datetime
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from households.models import Household
from ledger.models import Category, CategorySource, Rule


@pytest.fixture
def household():
    return Household.get_default()


@pytest.fixture
def make_transaction(household, account_factory, statement_factory, transaction_factory):
    statement = statement_factory(account=account_factory(household=household))
    return lambda **kwargs: transaction_factory(statement=statement, **kwargs)


@pytest.fixture
def albert_rule(household, category_factory, rule_factory, condition_factory):
    rule = rule_factory(household=household, category=category_factory(household=household))
    condition_factory(rule=rule, value="Albert")
    return rule


def run(*args, **options):
    out = StringIO()
    call_command(*args, stdout=out, stderr=out, **options)
    return out.getvalue()


@pytest.mark.integration
@pytest.mark.django_db
class TestCategorizeCommand:
    def test_categorizes_date_range(self, make_transaction, albert_rule):
        january = make_transaction(counterparty_name="Albert")
        february = make_transaction(
            counterparty_name="Albert", booking_date=datetime.date(2026, 2, 3)
        )

        output = run("categorize", "--from", "2026-02-01", "--to", "2026-02-28")

        assert "1 changed" in output
        january.refresh_from_db()
        february.refresh_from_db()
        assert january.category is None
        assert february.category == albert_rule.category

    def test_conflict_fails_without_changes(
        self, make_transaction, albert_rule, rule_factory, condition_factory
    ):
        transaction = make_transaction(counterparty_name="Albert")
        other = rule_factory(household=albert_rule.household, name="Other")
        condition_factory(rule=other, field="text", value="albert")

        with pytest.raises(CommandError, match="1 transaction"):
            run("categorize")
        transaction.refresh_from_db()
        assert transaction.category is None

    @pytest.fixture
    def manual(self, make_transaction, category_factory, household, albert_rule):
        return make_transaction(
            counterparty_name="Albert",
            category=category_factory(household=household),
            category_source=CategorySource.MANUAL,
        )

    @pytest.mark.parametrize("answer, overwritten", [("y", True), ("", False)])
    def test_asks_before_overwriting_manual(
        self, manual, albert_rule, monkeypatch, answer, overwritten
    ):
        monkeypatch.setattr("builtins.input", lambda prompt: answer)
        run("categorize")
        manual.refresh_from_db()
        assert (manual.category == albert_rule.category) is overwritten

    def test_overwrite_manual_without_asking(self, manual, albert_rule, monkeypatch):
        monkeypatch.setattr("builtins.input", pytest.fail)
        run("categorize", "--overwrite-manual")
        manual.refresh_from_db()
        assert manual.category_source == CategorySource.RULE

    def test_noinput_keeps_manual(self, manual, albert_rule, monkeypatch):
        monkeypatch.setattr("builtins.input", pytest.fail)
        output = run("categorize", "--noinput")
        assert "1 manual kept" in output
        manual.refresh_from_db()
        assert manual.category_source == CategorySource.MANUAL


@pytest.mark.integration
@pytest.mark.django_db
class TestCreateCategories:
    def test_creates_czech_tree_and_type_rules(self, make_transaction):
        fee = make_transaction(transaction_type="Měsíční poplatek", amount=0)

        output = run("create_categories")

        assert "Categorised 1 transactions" in output
        groceries = Category.objects.get(name="Potraviny")
        assert str(groceries) == "Jídlo › Potraviny"
        assert Category.objects.get(own_transfers=True).name == "Vlastní účty"
        assert Category.objects.get(name="Investice").kind == "savings"
        fee.refresh_from_db()
        assert str(fee.category) == "Finance › Bankovní poplatky"

    def test_is_idempotent_and_keeps_edits(self):
        run("create_categories")
        Rule.objects.filter(name="Hypotéka").update(enabled=False)
        counts = Category.objects.count(), Rule.objects.count()

        assert "Created 0 categories and 0 rules" in run("create_categories")
        assert (Category.objects.count(), Rule.objects.count()) == counts
        assert not Rule.objects.get(name="Hypotéka").enabled


@pytest.mark.integration
@pytest.mark.django_db
def test_uncategorized_lists_frequent_counterparties(make_transaction, albert_rule):
    for _ in range(2):
        make_transaction(counterparty_name="Lidl")
    make_transaction(counterparty_name="", transaction_type="Inkaso")
    make_transaction(counterparty_name="Albert")
    run("categorize")

    lines = run("uncategorized").splitlines()

    assert lines[0] == "3 uncategorised transactions"
    assert lines[2].split() == ["2", "-200.00", "Lidl"]
    assert lines[3].endswith("[Inkaso]")
    assert len(lines) == 4
