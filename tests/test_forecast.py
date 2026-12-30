from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from analysis.forecast import forecaster
from ledger.models import CategorySource, Recurrence, Rule

MONTHS = range(1, 12)  # January to November 2026


@pytest.fixture
def make(household, account_factory, statement_factory, transaction_factory, category_factory):
    statement = statement_factory(account=account_factory(household=household))

    def category(name, kind="expense", **kwargs):
        return category_factory(household=household, name=name, kind=kind, **kwargs)

    def rule(name, category, recurrence, **kwargs):
        return Rule.objects.create(
            household=household, name=name, category=category, recurrence=recurrence, **kwargs
        )

    def transaction(day, amount, category=None, rule=None, **kwargs):
        return transaction_factory(
            statement=statement,
            booking_date=day,
            amount=Decimal(amount),
            category=category or (rule.category if rule else None),
            category_source=CategorySource.RULE if rule else "",
            rule=rule,
            **kwargs,
        )

    return {"category": category, "rule": rule, "transaction": transaction}


@pytest.fixture
def history(make):
    housing = make["category"]("Bydlení", essential=True)
    energy = make["category"]("Energie", parent=housing)
    groceries = make["category"]("Potraviny")
    insurance = make["category"]("Pojištění")
    salary = make["category"]("Mzda", kind="income")

    cez = make["rule"]("ČEZ", energy, Recurrence.MONTHLY)
    pay = make["rule"]("Výplata", salary, Recurrence.MONTHLY)
    policy = make["rule"](
        "Pojistka", insurance, Recurrence.YEARLY, expected_amount=Decimal("13000")
    )
    for month in MONTHS:
        make["transaction"](date(2026, month, 15), "-2000" if month < 11 else "-2500", rule=cez)
        make["transaction"](date(2026, month, 10), "50000", rule=pay)
        make["transaction"](date(2026, month, 5), "-3000", category=groceries)
    make["transaction"](date(2026, 3, 20), "-12000", rule=policy)
    make["transaction"](
        date(2026, 6, 1), "-30000", category=groceries, recurrence=Recurrence.ONE_OFF
    )
    make["transaction"](date(2026, 11, 2), "-1100")
    for month in range(7, 12):
        make["transaction"](date(2026, month, 7), "-299", counterparty_name="Netflix")
    return {"groceries": groceries, "policy": policy}


AS_OF = date(2026, 11, 15)


@pytest.mark.integration
@pytest.mark.django_db
class TestForecast:
    def test_months_follow_the_newest_data(self, household, history):
        result = forecaster(household).forecast(AS_OF)
        assert [m.month for m in result.months][:2] == [date(2026, 12, 1), date(2027, 1, 1)]
        assert len(result.months) == 12

    def test_scheduled_and_variable(self, household, history):
        december = forecaster(household).forecast(AS_OF).months[0]
        assert december.income == 50000
        # Last energy payment, not the average; the one-off is not in the average
        assert december.scheduled_expenses == 2500
        assert december.variable_expenses == 3000
        assert december.essential == 2500
        assert (december.can_save, december.left_over) == (47500, 44500)

    def test_yearly_payment_uses_expected_amount(self, household, history):
        result = forecaster(household).forecast(AS_OF)
        march = result.months[3]
        assert march.month == date(2027, 3, 1)
        assert march.scheduled_expenses == 2500 + 13000
        assert [(p.day, p.series.name, p.amount) for p in result.upcoming] == [
            (date(2027, 3, 20), "Pojistka", Decimal("-13000"))
        ]
        assert result.monthly_reserve == Decimal(13000) / 12

    def test_uncategorized_is_reported_apart(self, household, history):
        result = forecaster(household).forecast(AS_OF)
        assert float(result.uncategorized_monthly) == pytest.approx((5 * 299 + 1100) / 11)
        assert result.total("variable_expenses") == 12 * 3000

    def test_missing_payment(self, household, history, make):
        phone = make["rule"]("Telefon", history["groceries"], Recurrence.MONTHLY)
        make["transaction"](date(2026, 8, 20), "-400", rule=phone)
        result = forecaster(household).forecast(AS_OF)
        assert [(series.name, day) for series, day in result.missing] == [
            ("Telefon", date(2026, 9, 20))
        ]

    def test_transaction_override_groups_by_counterparty(self, household, make):
        for month in (1, 3, 5):
            make["transaction"](
                date(2026, month, 1),
                "-600",
                counterparty_name="Posilovna",
                category=make["category"](f"Sport {month}"),
                recurrence=Recurrence.EVERY_N_MONTHS,
                every_months=2,
            )
        result = forecaster(household).forecast(date(2026, 5, 31))
        (series,) = result.series
        assert (series.name, series.label, len(series.transactions)) == (
            "Posilovna",
            "každé 2 měsíce",
            3,
        )
        assert [p.day for p in result.upcoming][:2] == [date(2026, 7, 1), date(2026, 9, 1)]

    def test_forecast_against_actual(self, household, history):
        comparisons = forecaster(household).comparisons(AS_OF)
        assert [row.month for row in comparisons][0] == date(2026, 2, 1)
        assert comparisons[-1].month == date(2026, 10, 1)
        february = comparisons[0]
        assert (february.forecast_expenses, february.actual_expenses) == (5000, 5000)
        assert (february.forecast_income, february.actual_income) == (50000, 50000)
        march = comparisons[1]
        # The yearly insurance had never been seen before March
        assert march.expense_difference == 12000

    def test_suggestions(self, household, history):
        suggestions = forecaster(household).suggestions(AS_OF)
        netflix = next(s for s in suggestions if s.name == "Netflix")
        assert (netflix.recurrence, netflix.count, netflix.typical_amount) == (
            Recurrence.MONTHLY,
            5,
            Decimal("-299"),
        )
        assert netflix.rule is None
        # Already scheduled payments are not suggested again
        assert all(s.name not in ("ČEZ", "Výplata") for s in suggestions)


@pytest.mark.integration
@pytest.mark.django_db
class TestForecastPage:
    def test_renders(self, admin_client, household, history):
        response = admin_client.get(reverse("analysis:forecast"))
        content = response.content.decode()
        assert response.status_code == 200
        assert "Prognóza na příštích 12 měsíců" in content
        assert "Pojistka" in content
        assert "Měsíční rezerva" in content
        assert "recurrence=monthly" in content

    def test_renders_without_data(self, admin_client):
        assert admin_client.get(reverse("analysis:forecast")).status_code == 200

    def test_rule_form_is_prefilled_from_a_suggestion(self, admin_client, transaction):
        url = reverse("admin:ledger_rule_add")
        response = admin_client.get(
            url,
            {"from_transaction": transaction.pk, "recurrence": "months", "every_months": "2"},
        )
        content = response.content.decode()
        assert '<option value="months" selected>' in content
        assert 'name="every_months" value="2"' in content

    def test_mark_one_off(self, admin_client, transaction):
        admin_client.post(
            reverse("admin:ledger_transaction_changelist"),
            {"action": "mark_one_off", "_selected_action": [transaction.pk]},
        )
        transaction.refresh_from_db()
        assert transaction.recurrence == Recurrence.ONE_OFF


@pytest.mark.unit
@pytest.mark.django_db
def test_every_n_months_needs_a_number(category):
    rule = Rule(household=category.household, category=category, recurrence="months")
    with pytest.raises(ValidationError):
        rule.clean()
    rule.recurrence = Recurrence.MONTHLY
    rule.every_months = 4
    rule.clean()
    assert rule.every_months is None
