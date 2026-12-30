"""
Forecast of the coming months from the transaction history.

Payments with a scheduled recurrence (set on their rule or on the transaction) form series: all
transactions of one rule, or of one counterparty when marked by hand. Each series is projected
from its last payment by its interval, with the last amount or the rule's expected amount.
Everything else that is not a one-off is variable spending, forecast by its monthly average per
category over the last 12 months. Money is split into income, expenses and savings the same way
as in the analysis; transfers are left out and uncategorised money is reported separately.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from django.utils.translation import ngettext

from households.models import Household
from ledger.categorization import fold, normalize_account
from ledger.models import RECURRENCE_MONTHS, Category, CategoryKind, Recurrence, Rule, Transaction

from .periods import add_months, month_end
from .report import EXPENSE, INCOME, SAVINGS, UNCATEGORIZED, CategoryTree

HORIZON_MONTHS = 12
HISTORY_MONTHS = 12
MAX_GRACE_DAYS = 15
SUGGESTION_LIMIT = 30
MIN_SUGGESTION_PAYMENTS = 3
REGULAR_SHARE = 0.7
SCHEDULED = {
    Recurrence.WEEKLY,
    Recurrence.MONTHLY,
    Recurrence.QUARTERLY,
    Recurrence.HALF_YEARLY,
    Recurrence.YEARLY,
    Recurrence.EVERY_N_MONTHS,
}
# Typical gaps between payments in days → (recurrence, every N months)
SUGGESTED_INTERVALS = [
    (5, 9, Recurrence.WEEKLY, None),
    (25, 36, Recurrence.MONTHLY, None),
    (55, 66, Recurrence.EVERY_N_MONTHS, 2),
    (85, 97, Recurrence.QUARTERLY, None),
    (170, 195, Recurrence.HALF_YEARLY, None),
]


def bucket_of(category: Category | None, amount: Decimal) -> str | None:
    """Income, expense, savings or uncategorised; None for transfers."""
    if category is None:
        return UNCATEGORIZED
    if category.kind == CategoryKind.TRANSFER:
        return None
    if category.kind == CategoryKind.SAVINGS:
        return SAVINGS
    return INCOME if amount > 0 else EXPENSE


def value_of(bucket: str, amount: Decimal) -> Decimal:
    """Income as received, expenses and savings as positive amounts paid."""
    return amount if bucket == INCOME else -amount


def counterparty_key(transaction: Transaction) -> str:
    if transaction.counterparty_account:
        return normalize_account(transaction.counterparty_account)
    return fold(transaction.counterparty_name.strip())


def recurrence_label(recurrence: str, every_months: int | None) -> str:
    if recurrence == Recurrence.EVERY_N_MONTHS:
        months = every_months or 1
        return ngettext("every %(months)d month", "every %(months)d months", months) % {
            "months": months
        }
    return str(Recurrence(recurrence).label)


@dataclass
class Series:
    """Scheduled payments that belong together, e.g. all payments of one rule."""

    name: str
    recurrence: str
    every_months: int | None
    rule: Rule | None
    transactions: list[Transaction] = field(default_factory=list)

    @property
    def last(self) -> Transaction:
        return self.transactions[-1]

    @property
    def category(self) -> Category | None:
        return self.last.category

    @property
    def amount(self) -> Decimal:
        """Signed amount of the next payment."""
        last = self.last.total
        if self.rule is not None and self.rule.expected_amount is not None:
            expected = abs(self.rule.expected_amount)
            return expected if last > 0 else -expected
        return last

    @property
    def label(self) -> str:
        return recurrence_label(self.recurrence, self.every_months)

    @property
    def interval_months(self) -> int | None:
        if self.recurrence == Recurrence.EVERY_N_MONTHS:
            return self.every_months or 1
        return RECURRENCE_MONTHS.get(Recurrence(self.recurrence))

    def due(self, steps: int) -> date:
        """Date of the payment ``steps`` intervals after the last one."""
        if self.recurrence == Recurrence.WEEKLY:
            return self.last.booking_date + timedelta(weeks=steps)
        return add_months(self.last.booking_date, steps * (self.interval_months or 1))

    def payments(self, start: date, end: date) -> list[date]:
        dates, steps = [], 1
        while (due := self.due(steps)) <= end:
            if due >= start:
                dates.append(due)
            steps += 1
        return dates

    def missing_since(self, as_of: date) -> date | None:
        """The first expected date without a payment, once it is clearly late."""
        due = self.due(1)
        grace = min(max(3, (due - self.last.booking_date).days // 5), MAX_GRACE_DAYS)
        return due if due + timedelta(days=grace) < as_of else None


@dataclass
class Payment:
    day: date
    series: Series
    amount: Decimal


@dataclass
class MonthForecast:
    month: date
    income: Decimal = Decimal(0)
    scheduled_expenses: Decimal = Decimal(0)
    variable_expenses: Decimal = Decimal(0)
    savings: Decimal = Decimal(0)
    essential: Decimal = Decimal(0)
    payments: list[Payment] = field(default_factory=list)

    @property
    def expenses(self) -> Decimal:
        return self.scheduled_expenses + self.variable_expenses

    @property
    def left_over(self) -> Decimal:
        return self.income - self.expenses - self.savings

    @property
    def can_save(self) -> Decimal:
        return self.income - self.essential


@dataclass
class VariableAverage:
    bucket: str
    category: Category | None
    monthly: Decimal
    essential: bool


@dataclass
class Comparison:
    """Forecast of a past month made from the history before it, against what happened."""

    month: date
    forecast_income: Decimal
    actual_income: Decimal
    forecast_expenses: Decimal
    actual_expenses: Decimal

    @property
    def income_difference(self) -> Decimal:
        return self.actual_income - self.forecast_income

    @property
    def expense_difference(self) -> Decimal:
        return self.actual_expenses - self.forecast_expenses


@dataclass
class Suggestion:
    name: str
    recurrence: str
    every_months: int | None
    count: int
    typical_amount: Decimal
    last: Transaction
    rule: Rule | None
    """The rule all its payments already share, if any."""

    @property
    def label(self) -> str:
        return recurrence_label(self.recurrence, self.every_months)


@dataclass
class Forecast:
    as_of: date
    months: list[MonthForecast]
    series: list[Series]
    variable: list[VariableAverage]
    uncategorized_monthly: Decimal
    missing: list[tuple[Series, date]]

    def total(self, name: str) -> Decimal:
        return sum((getattr(month, name) for month in self.months), Decimal(0))

    @property
    def upcoming(self) -> list[Payment]:
        """Payments recurring less often than monthly: the ones that are easy to forget."""
        return [
            payment
            for month in self.months
            for payment in month.payments
            if (payment.series.interval_months or 0) > 1
        ]

    @property
    def monthly_reserve(self) -> Decimal:
        """What to put aside every month to cover the less frequent expenses."""
        expenses = sum(
            (-payment.amount for payment in self.upcoming if payment.amount < 0), Decimal(0)
        )
        return expenses / len(self.months) if self.months else Decimal(0)


def build_series(transactions: Iterable[Transaction]) -> list[Series]:
    groups: dict[tuple, Series] = {}
    for transaction in sorted(transactions, key=lambda t: (t.booking_date, t.pk)):
        recurrence, every_months = transaction.effective_recurrence
        if recurrence not in SCHEDULED:
            continue
        if transaction.rule is not None and not transaction.recurrence:
            key: tuple = ("rule", transaction.rule.pk)
            name, rule = transaction.rule.name, transaction.rule
        else:
            key = ("counterparty", counterparty_key(transaction), recurrence, every_months)
            name = transaction.counterparty_name or transaction.transaction_type
            rule = None
        series = groups.setdefault(key, Series(name, recurrence, every_months, rule))
        series.transactions.append(transaction)
    return sorted(groups.values(), key=lambda series: fold(series.name))


class Forecaster:
    def __init__(self, transactions: list[Transaction], tree: CategoryTree):
        self.transactions = sorted(transactions, key=lambda t: (t.booking_date, t.pk))
        self.tree = tree

    def until(self, as_of: date) -> list[Transaction]:
        return [t for t in self.transactions if t.booking_date <= as_of]

    def forecast(self, as_of: date, horizon: int = HORIZON_MONTHS) -> Forecast:
        start = month_end(as_of) + timedelta(1)
        months = [MonthForecast(add_months(start, step)) for step in range(horizon)]
        history = self.until(as_of)
        series = [s for s in build_series(history) if bucket_of(s.category, s.amount)]

        for month in months:
            for item in series:
                for day in item.payments(month.month, month_end(month.month)):
                    self.add(month, item.category, item.amount, scheduled=True)
                    month.payments.append(Payment(day, item, item.amount))
            month.payments.sort(key=lambda payment: payment.day)

        variable, uncategorized = self.variable(history, start)
        for month in months:
            for average in variable:
                signed = average.monthly if average.bucket == INCOME else -average.monthly
                self.add(month, average.category, signed, scheduled=False, bucket=average.bucket)

        missing = [(s, since) for s in series if (since := s.missing_since(as_of)) is not None]
        return Forecast(as_of, months, series, variable, uncategorized, missing)

    def add(
        self,
        month: MonthForecast,
        category: Category | None,
        amount: Decimal,
        scheduled: bool,
        bucket: str | None = None,
    ) -> None:
        bucket = bucket or bucket_of(category, amount)
        if bucket is None or bucket == UNCATEGORIZED:
            return
        value = value_of(bucket, amount)
        if bucket == INCOME:
            month.income += value
        elif bucket == SAVINGS:
            month.savings += value
        else:
            if scheduled:
                month.scheduled_expenses += value
            else:
                month.variable_expenses += value
            if category is not None and category.pk in self.tree.essential:
                month.essential += value

    def variable(
        self, history: list[Transaction], start: date
    ) -> tuple[list[VariableAverage], Decimal]:
        """Monthly averages of variable money per category over the last 12 months."""
        window_start = add_months(start, -HISTORY_MONTHS)
        window = [t for t in history if t.booking_date >= window_start]
        months_with_data = len({(t.booking_date.year, t.booking_date.month) for t in window})
        sums: dict[tuple[str, int | None], Decimal] = defaultdict(Decimal)
        for transaction in window:
            if transaction.effective_recurrence[0] != Recurrence.VARIABLE:
                continue
            bucket = bucket_of(transaction.category, transaction.total)
            if bucket is not None:
                sums[(bucket, transaction.category_id)] += value_of(bucket, transaction.total)
        if not months_with_data:
            return [], Decimal(0)

        uncategorized = sum(
            (value for (bucket, _pk), value in sums.items() if bucket == UNCATEGORIZED),
            Decimal(0),
        )
        averages = [
            VariableAverage(
                bucket=bucket,
                category=self.tree.categories.get(pk) if pk else None,
                monthly=value / months_with_data,
                essential=bucket == EXPENSE and pk in self.tree.essential,
            )
            for (bucket, pk), value in sums.items()
            if bucket != UNCATEGORIZED and value > 0
        ]
        averages.sort(key=lambda average: (average.bucket, -average.monthly))
        return averages, uncategorized / months_with_data

    def actual(self, month: date) -> tuple[Decimal, Decimal]:
        """Income and expenses that really happened in a month."""
        income = expenses = Decimal(0)
        for transaction in self.transactions:
            if transaction.booking_date.replace(day=1) != month:
                continue
            bucket = bucket_of(transaction.category, transaction.total)
            if bucket == INCOME:
                income += transaction.total
            elif bucket == EXPENSE:
                expenses -= transaction.total
        return income, expenses

    def comparisons(self, as_of: date) -> list[Comparison]:
        """Each complete past month forecast from the history before it."""
        if not self.transactions:
            return []
        first = self.transactions[0].booking_date.replace(day=1)
        month = add_months(as_of.replace(day=1), -HISTORY_MONTHS)
        comparisons = []
        while month_end(month) <= as_of:
            if month > first:
                predicted = self.forecast(month - timedelta(1), horizon=1).months[0]
                income, expenses = self.actual(month)
                comparisons.append(
                    Comparison(month, predicted.income, income, predicted.expenses, expenses)
                )
            month = add_months(month, 1)
        return comparisons

    def suggestions(self, as_of: date) -> list[Suggestion]:
        """Counterparties paid at regular intervals that are not marked as recurring yet."""
        groups: dict[tuple[str, bool], list[Transaction]] = defaultdict(list)
        for transaction in self.until(as_of):
            if transaction.effective_recurrence[0] != Recurrence.VARIABLE:
                continue
            if bucket_of(transaction.category, transaction.total) is None:
                continue
            key = counterparty_key(transaction)
            if key:
                groups[(key, transaction.total > 0)].append(transaction)

        suggestions = []
        for transactions in groups.values():
            days = sorted({t.booking_date for t in transactions})
            if len(days) < MIN_SUGGESTION_PAYMENTS:
                continue
            gaps = [(later - earlier).days for earlier, later in zip(days, days[1:], strict=False)]
            typical_gap = median(gaps)
            tolerance = max(3, typical_gap / 4)
            regular = sum(abs(gap - typical_gap) <= tolerance for gap in gaps) / len(gaps)
            match = next(
                (
                    (recurrence, months)
                    for low, high, recurrence, months in SUGGESTED_INTERVALS
                    if low <= typical_gap <= high
                ),
                None,
            )
            if match is None or regular < REGULAR_SHARE:
                continue
            last = transactions[-1]
            rules = {t.rule_id for t in transactions}
            suggestions.append(
                Suggestion(
                    name=last.counterparty_name or last.counterparty_account,
                    recurrence=match[0],
                    every_months=match[1],
                    count=len(transactions),
                    typical_amount=Decimal(median(t.total for t in transactions)),
                    last=last,
                    rule=last.rule if len(rules) == 1 and last.rule is not None else None,
                )
            )
        suggestions.sort(key=lambda suggestion: (-suggestion.count, fold(suggestion.name)))
        return suggestions[:SUGGESTION_LIMIT]


def forecaster(household: Household) -> Forecaster:
    transactions = list(household.transactions.select_related("category", "rule"))
    return Forecaster(transactions, CategoryTree(household.categories.all()))
