from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from analysis.periods import month
from analysis.report import (
    DIRECT,
    ESSENTIAL,
    EXPENSE,
    INCOME,
    SAVINGS,
    UNCATEGORIZED,
    build_report,
)
from analysis.templatetags.analysis import czk, percent

NOVEMBER = month(date(2026, 11, 1))


@pytest.fixture
def data(household, account_factory, statement_factory, transaction_factory, category_factory):
    statement = statement_factory(account=account_factory(household=household))
    food = category_factory(household=household, name="Jídlo")
    groceries = category_factory(household=household, name="Potraviny", parent=food)
    income = category_factory(household=household, name="Příjmy", kind="income")
    salary = category_factory(household=household, name="Mzda", parent=income, kind="income")
    savings = category_factory(household=household, name="Spoření", kind="savings")
    transfers = category_factory(household=household, name="Převody", kind="transfer")

    def add(amount, category=None, day=date(2026, 11, 10), **kwargs):
        return transaction_factory(
            statement=statement,
            amount=Decimal(amount),
            category=category,
            booking_date=day,
            **kwargs,
        )

    add("50000", salary)
    add("-3000", groceries)
    add("-1000", groceries, fee=Decimal("-10"))
    add("200", groceries, counterparty_name="Refund")
    add("-500", food)
    add("-5000", savings)
    add("-20000", transfers)
    add("-700")
    add("300")
    add("-2000", groceries, day=date(2026, 10, 5))
    return {"food": food, "groceries": groceries, "salary": salary, "savings": savings}


def report(household, path=""):
    return build_report(household, NOVEMBER, path)


@pytest.mark.integration
@pytest.mark.django_db
class TestReport:
    def test_totals_by_sign(self, household, data):
        result = report(household)
        income, expenses, savings = result.tiles
        assert (income.value, expenses.value, savings.value) == (50200, 4510, 5000)
        assert result.left_over.value == 40690
        assert (result.uncategorized.count, result.uncategorized_in, result.uncategorized_out) == (
            2,
            300,
            700,
        )

    def test_refund_counts_as_income_in_its_category(self, household, data):
        food, groceries = data["food"], data["groceries"]
        result = report(household, f"income/{food.pk}/{groceries.pk}")
        assert [item.key for item in result.columns[0].items] == [
            (INCOME, data["salary"].parent_id),
            (INCOME, food.pk),
        ]
        assert [t.counterparty_name for t in result.transactions.rows] == ["Refund"]

    def test_drill_down_to_transactions(self, household, data):
        food, groceries = data["food"], data["groceries"]
        result = report(household, f"expense/{food.pk}/{groceries.pk}")

        assert [column.title for column in result.columns] == ["Výdaje", "Jídlo"]
        assert [(item.key, item.value) for item in result.columns[1].items] == [
            ((EXPENSE, food.pk, groceries.pk), 4010),
            ((EXPENSE, food.pk, DIRECT), 500),
        ]
        selected = result.columns[1].items[0]
        assert selected.selected
        assert selected.share == pytest.approx(4010 / 4510 * 100)
        assert selected.width == 100
        assert result.transactions.count == 2
        assert sorted(t.total for t in result.transactions.rows) == [-3000, -1010]
        assert f"category__id__exact={groceries.pk}" in result.transactions.admin_url
        assert "amount__lte=0" in result.transactions.admin_url

    def test_transactions_assigned_to_a_parent_category(self, household, data):
        result = report(household, f"expense/{data['food'].pk}/{DIRECT}")
        assert [t.total for t in result.transactions.rows] == [-500]
        assert result.columns[1].items[1].label == "Bez podkategorie"

    def test_uncategorized_lists_transactions(self, household, data):
        result = report(household, UNCATEGORIZED)
        assert result.columns == []
        assert result.transactions.count == 2
        assert "categorized=no" in result.transactions.admin_url

    def test_comparison_with_previous_period(self, household, data):
        result = report(household, SAVINGS)
        assert result.tiles[1].change == pytest.approx(125.5)
        assert result.tiles[2].is_new
        assert result.tiles[1].share == pytest.approx(4510 / 50200 * 100)
        assert result.tiles[1].monthly is None
        # Left over was negative before, a percentage would be meaningless
        assert (result.left_over.previous, result.left_over.change) == (-2000, None)

    def test_invalid_path_is_shortened(self, household, data):
        assert report(household, "expense/999999/1").path == (EXPENSE,)
        assert report(household, "nonsense").path == ()
        assert report(household, "uncategorized/1").path == (UNCATEGORIZED,)

    def test_essential_expenses_include_subcategories(self, household, data):
        food, groceries = data["food"], data["groceries"]
        food.essential = True
        food.save()

        result = report(household, f"{ESSENTIAL}/{food.pk}/{groceries.pk}")

        assert (result.essential.value, result.can_save.value) == (4510, 50200 - 4510)
        assert result.can_save.share == pytest.approx((50200 - 4510) / 50200 * 100)
        assert result.essential.change == pytest.approx(125.5)
        assert [column.title for column in result.columns] == ["Nezbytné výdaje", "Jídlo"]
        assert result.transactions.count == 2
        # The refund is income, not a negative essential expense
        assert all(t.total < 0 for t in result.transactions.rows)

    def test_only_essential_subcategory(self, household, data):
        food, groceries = data["food"], data["groceries"]
        groceries.essential = True
        groceries.save()
        result = report(household, f"{EXPENSE}/{food.pk}")
        assert result.essential.value == 4010
        assert [(item.label, item.essential) for item in result.columns[1].items] == [
            ("Potraviny", True),
            ("Bez podkategorie", False),
        ]

    def test_without_essential_categories_everything_could_be_saved(self, household, data):
        result = report(household)
        assert (result.essential.value, result.can_save.value) == (0, 50200)

    def test_trend(self, household, data):
        trend = report(household).trend
        assert len(trend.bars) == 12
        assert [bucket for _label, bucket in trend.series] == [INCOME, EXPENSE, ESSENTIAL]
        october, november = trend.bars[-2:]
        assert [value for value, _height, _bucket in october.values] == [0, 2000, 0]
        assert [value for value, _height, _bucket in november.values] == [50200, 4510, 0]
        assert [bar.in_period for bar in trend.bars[-2:]] == [False, True]
        assert november.values[0][1] == 100

    def test_trend_of_a_category(self, household, data):
        food = data["food"]
        trend = report(household, f"expense/{food.pk}").trend
        assert trend.title == "Výdaje › Jídlo"
        assert [bar.values[0][0] for bar in trend.bars[-2:]] == [2000, 4510]


@pytest.mark.integration
@pytest.mark.django_db
class TestOverviewPage:
    def test_requires_login(self, client):
        response = client.get(reverse("analysis:overview"))
        assert response.status_code == 302
        assert response.url.startswith(reverse("admin:login"))

    def test_renders(self, admin_client, household, data):
        food = data["food"]
        response = admin_client.get(
            reverse("analysis:overview"), {"range": "2026-11", "path": f"expense/{food.pk}"}
        )
        content = response.content.decode()
        assert response.status_code == 200
        assert "listopad 2026" in content
        assert "Příjmy" in content
        assert "50\u00a0200\u00a0Kč" in content
        assert "Potraviny" in content
        assert "Nezařazeno" in content
        assert "Nezbytné výdaje" in content
        assert "Lze ušetřit" in content
        # Range links keep the opened path
        assert f"range=2026-10&amp;path=expense%2F{food.pk}" in content

    def test_renders_without_data(self, admin_client):
        response = admin_client.get(reverse("analysis:overview"))
        assert response.status_code == 200


@pytest.mark.unit
class TestFilters:
    def test_czk(self):
        assert czk(Decimal("-1234.5"), 2) == "\u22121\u00a0234,50\u00a0Kč"
        assert czk(Decimal("1234567")) == "1\u00a0234\u00a0567\u00a0Kč"
        assert czk(Decimal("-0.2")) == "0\u00a0Kč"
        assert czk(None) == ""

    def test_percent(self):
        assert percent(12.4, True) == "+12\u00a0%"
        assert percent(-3.6, True) == "\u22124\u00a0%"
        assert percent(50.0) == "50\u00a0%"
