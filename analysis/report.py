"""
Income, expenses and savings of a period, broken down along the category tree.

Every transaction counts by the sign of its balance change (amount + fee): money coming in is
income and money going out is an expense, whatever the kind of its category. Savings categories
are the exception and are summed on their own (money put aside is positive). Transfers between
own accounts are left out, and uncategorised transactions are reported separately so they do not
distort the totals.

Expenses in essential categories are also summed as essential expenses: the minimum income the
household needs. Income minus essential expenses is what could be saved at most.

Nodes of the breakdown are addressed by keys: ``("expense",)`` is all expenses,
``("expense", 5)`` the expenses in category 5, ``("expense", 5, 12)`` its subcategory 12 and
``("expense", 5, "-")`` the expenses assigned to category 5 itself rather than a subcategory.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from django.db.models import BooleanField, Case, Count, F, QuerySet, Sum, Value, When
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from households.models import Household
from ledger.models import Category, CategoryKind, Tag, Transaction

from .periods import Period, month_end

INCOME, EXPENSE, SAVINGS, UNCATEGORIZED, LEFT_OVER = (
    "income",
    "expense",
    "savings",
    "uncategorized",
    "left_over",
)
ESSENTIAL, CAN_SAVE = "essential", "can_save"
DIRECT = "-"
TRANSACTION_LIMIT = 100
MIN_MONTHS_FOR_AVERAGE = 1.5

Key = tuple[str | int, ...]


@dataclass
class Total:
    value: Decimal = Decimal(0)
    count: int = 0


Summary = dict[Key, Total]


class CategoryTree:
    def __init__(self, categories: Iterable[Category]):
        self.categories = {category.pk: category for category in categories}
        self.with_children = {
            category.parent_id for category in self.categories.values() if category.parent_id
        }
        self.essential = {
            pk
            for pk in self.categories
            if any(self.categories[ancestor].essential for ancestor in self.chain(pk))
        }

    def chain(self, pk: int) -> list[int]:
        """The category and its ancestors, root first."""
        chain: list[int] = []
        current: int | None = pk
        while current is not None and current not in chain:
            chain.insert(0, current)
            current = self.categories[current].parent_id
        return chain


def grouped(transactions: QuerySet[Transaction], **expressions: Any) -> QuerySet:
    """Sums and counts of the transactions per category and direction (and ``expressions``)."""
    return (
        transactions.annotate(
            balance_change=F("amount") + F("fee"),
            positive=Case(
                When(balance_change__gt=0, then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
        .values("category_id", "positive", **expressions)
        .annotate(sum_total=Sum("balance_change"), count=Count("pk"))
        .order_by()
    )


def summarize(rows: Iterable[Mapping[str, Any]], tree: CategoryTree) -> Summary:
    """Roll the grouped rows up into totals for every node of the breakdown."""
    summary: Summary = defaultdict(Total)
    for row in rows:
        signed, count = row["sum_total"], row["count"]
        direction = INCOME if row["positive"] else EXPENSE
        category = tree.categories.get(row["category_id"])
        additions: list[tuple[Key, Decimal]]
        if category is None:
            additions = [((UNCATEGORIZED,), signed), ((UNCATEGORIZED, direction), abs(signed))]
        elif category.kind == CategoryKind.TRANSFER:
            continue
        else:
            bucket = SAVINGS if category.kind == CategoryKind.SAVINGS else direction
            value = signed if bucket == INCOME else -signed
            chain = tree.chain(category.pk)
            keys: list[Key] = [(bucket, *chain[:depth]) for depth in range(len(chain) + 1)]
            if category.pk in tree.with_children:
                keys.append((bucket, *chain, DIRECT))
            if bucket == EXPENSE and category.pk in tree.essential:
                keys += [(ESSENTIAL, *key[1:]) for key in keys]
            additions = [(key, value) for key in keys]
        for key, value in additions:
            summary[key].value += value
            summary[key].count += count
    return dict(summary)


def children(summary: Summary, parent: Key) -> list[Key]:
    keys = [key for key in summary if len(key) == len(parent) + 1 and key[: len(parent)] == parent]
    return sorted(keys, key=lambda key: (key[-1] == DIRECT, -summary[key].value))


def parse_path(text: str, summary: Summary) -> Key:
    """The longest valid prefix of a ``expense/5/12`` path that exists in this period."""
    key: Key = ()
    for segment in text.split("/"):
        if key and key[0] == UNCATEGORIZED:
            break
        part: str | int = int(segment) if key and segment.isdigit() else segment
        if (*key, part) not in summary:
            break
        key = (*key, part)
    return key


@dataclass
class Item:
    key: Key
    label: str
    value: Decimal
    count: int = 0
    previous: Decimal | None = None
    """Value in the previous period; None when there is nothing to compare with."""
    parent_value: Decimal | None = None
    months: float = 1
    url: str = ""
    selected: bool = False
    width: float = 0
    """Bar length in percent of the largest item of the column."""
    essential: bool = False
    """An essential expense category (shown with a badge)."""

    @property
    def bucket(self) -> str:
        return str(self.key[0])

    @property
    def change(self) -> float | None:
        """Change against the previous period in percent; None unless the previous value was positive."""
        if not self.previous or self.previous < 0:
            return None
        return float((self.value - self.previous) / abs(self.previous) * 100)

    @property
    def is_new(self) -> bool:
        return self.previous == 0 and self.value != 0

    @property
    def share(self) -> float | None:
        """Share of the parent node in percent."""
        if not self.parent_value or self.parent_value <= 0:
            return None
        return float(self.value / self.parent_value * 100)

    @property
    def monthly(self) -> Decimal | None:
        if self.months < MIN_MONTHS_FOR_AVERAGE:
            return None
        return self.value / Decimal(self.months)


@dataclass
class Column:
    title: str
    items: list[Item]


@dataclass
class TransactionList:
    title: str
    rows: list[Transaction]
    count: int
    admin_url: str


@dataclass
class Bar:
    month: date
    label: str
    values: list[tuple[Decimal, float, str]]
    """Value, height in percent and bucket (for the colour) of each series."""
    in_period: bool


@dataclass
class Trend:
    title: str
    series: list[tuple[str, str]]
    """Label and bucket (for the colour) of each series."""
    bars: list[Bar] = field(default_factory=list)


@dataclass
class Report:
    period: Period
    path: Key
    tiles: list[Item]
    left_over: Item
    essential: Item
    can_save: Item
    uncategorized: Item
    uncategorized_in: Decimal
    uncategorized_out: Decimal
    columns: list[Column]
    transactions: TransactionList | None
    trend: Trend
    tag: Tag | None = None

    def url(self, key: Key) -> str:
        return path_url(self.period, key, self.tag)


def path_url(period: Period, key: Key, tag: Tag | None = None) -> str:
    params = dict(period.query)
    if key:
        params["path"] = "/".join(str(part) for part in key)
    if tag is not None:
        params["tag"] = str(tag.pk)
    return "?" + urlencode(params)


class ReportBuilder:
    def __init__(self, household: Household, period: Period, path: str, tag: Tag | None = None):
        self.household = household
        self.tag = tag
        self.period = period
        self.previous_period = period.previous()
        self.tree = CategoryTree(household.categories.all())
        self.current = self.summary(period)
        self.previous = self.summary(self.previous_period) if self.previous_period else None
        self.path = parse_path(path, self.current)

    def transactions(self, start: date, end: date) -> QuerySet[Transaction]:
        transactions = self.household.transactions.filter(booking_date__range=(start, end))
        if self.tag is not None:
            transactions = transactions.filter(tag_links__tag=self.tag)
        return transactions

    def summary(self, period: Period) -> Summary:
        return summarize(grouped(self.transactions(period.start, period.end)), self.tree)

    def label(self, key: Key) -> str:
        last = key[-1]
        if len(key) == 1:
            return {
                INCOME: _("Income"),
                EXPENSE: _("Expenses"),
                SAVINGS: _("Savings"),
                ESSENTIAL: _("Essential expenses"),
                UNCATEGORIZED: _("Uncategorised"),
            }[str(last)]
        if last == DIRECT:
            return _("Without subcategory")
        return self.tree.categories[int(last)].name

    def value(self, summary: Summary | None, key: Key) -> Decimal | None:
        if summary is None:
            return None
        return summary.get(key, Total()).value

    def item(self, key: Key, parent_value: Decimal | None = None) -> Item:
        total = self.current.get(key, Total())
        return Item(
            key=key,
            label=self.label(key),
            value=total.value,
            count=total.count,
            previous=self.value(self.previous, key),
            parent_value=parent_value,
            months=self.period.months,
            url=path_url(self.period, key, self.tag),
            selected=self.path[: len(key)] == key,
            essential=key[0] == EXPENSE
            and isinstance(key[-1], int)
            and key[-1] in self.tree.essential,
        )

    def build(self) -> Report:
        income = self.item((INCOME,))
        tiles = [
            income,
            self.item((EXPENSE,), parent_value=income.value),
            self.item((SAVINGS,), parent_value=income.value),
        ]
        income_value, expense_value, savings_value = (tile.value for tile in tiles)
        left_over = Item(
            key=(LEFT_OVER,),
            label=_("Left over"),
            value=income_value - expense_value - savings_value,
            previous=self.left_over(self.previous),
            months=self.period.months,
        )
        essential = self.item((ESSENTIAL,), parent_value=income_value)
        can_save = Item(
            key=(CAN_SAVE,),
            label=_("Could be saved"),
            value=income_value - essential.value,
            previous=self.can_save(self.previous),
            parent_value=income_value,
            months=self.period.months,
        )
        columns, transactions = self.columns()
        return Report(
            period=self.period,
            path=self.path,
            tiles=tiles,
            left_over=left_over,
            essential=essential,
            can_save=can_save,
            uncategorized=self.item((UNCATEGORIZED,)),
            uncategorized_in=self.current.get((UNCATEGORIZED, INCOME), Total()).value,
            uncategorized_out=self.current.get((UNCATEGORIZED, EXPENSE), Total()).value,
            columns=columns,
            transactions=transactions,
            trend=self.trend(),
            tag=self.tag,
        )

    def left_over(self, summary: Summary | None) -> Decimal | None:
        if summary is None:
            return None
        income, expenses, savings = (
            summary.get((bucket,), Total()).value for bucket in (INCOME, EXPENSE, SAVINGS)
        )
        return income - expenses - savings

    def can_save(self, summary: Summary | None) -> Decimal | None:
        if summary is None:
            return None
        income, essential = (
            summary.get((bucket,), Total()).value for bucket in (INCOME, ESSENTIAL)
        )
        return income - essential

    def columns(self) -> tuple[list[Column], TransactionList | None]:
        """One column per opened node; a node without children lists its transactions."""
        columns: list[Column] = []
        for depth in range(1, len(self.path) + 1):
            parent = self.path[:depth]
            keys = [] if parent[0] == UNCATEGORIZED else children(self.current, parent)
            if not keys:
                return columns, self.transaction_list(parent)
            parent_value = self.current[parent].value
            items = [self.item(key, parent_value) for key in keys]
            largest = max((item.value for item in items), default=Decimal(0))
            for item in items:
                item.width = (
                    float(item.value / largest * 100) if largest > 0 and item.value > 0 else 0
                )
            columns.append(Column(self.label(parent), items))
        return columns, None

    def transaction_list(self, key: Key) -> TransactionList:
        queryset = self.transactions(self.period.start, self.period.end).annotate(
            balance_change=F("amount") + F("fee")
        )
        admin_filter = {
            "booking_date__gte": self.period.start.isoformat(),
            "booking_date__lte": self.period.end.isoformat(),
        }
        if self.tag is not None:
            admin_filter["tags__id__exact"] = str(self.tag.pk)
        if key[0] == UNCATEGORIZED:
            queryset = queryset.filter(category=None)
            admin_filter["categorized"] = "no"
        else:
            category = key[-2] if key[-1] == DIRECT else key[-1]
            queryset = queryset.filter(category_id=category)
            admin_filter["category__id__exact"] = str(category)
            if key[0] == INCOME:
                queryset = queryset.filter(balance_change__gt=0)
                admin_filter["amount__gt"] = "0"
            elif key[0] in (EXPENSE, ESSENTIAL):
                queryset = queryset.filter(balance_change__lte=0)
                admin_filter["amount__lte"] = "0"
        title = " › ".join(self.label(key[:depth]) for depth in range(1, len(key) + 1))
        return TransactionList(
            title=title,
            rows=list(
                queryset.select_related("account").order_by("-booking_date", "-pk")[
                    :TRANSACTION_LIMIT
                ]
            ),
            count=queryset.count(),
            admin_url=reverse("admin:ledger_transaction_changelist")
            + "?"
            + urlencode(admin_filter),
        )

    def trend(self) -> Trend:
        """Monthly values of the selected node (income against expenses when none is selected)."""
        if not self.path or self.path[0] == UNCATEGORIZED:
            prefix: Key = self.path
            title = self.label(self.path) if self.path else _("Income and expenses")
            series = [
                (_("Income"), INCOME, (*prefix, INCOME)),
                (_("Expenses"), EXPENSE, (*prefix, EXPENSE)),
            ]
            if not self.path:
                series.append((_("Essential expenses"), ESSENTIAL, (ESSENTIAL,)))
        else:
            title = " › ".join(
                self.label(self.path[:depth]) for depth in range(1, len(self.path) + 1)
            )
            series = [(title, str(self.path[0]), self.path)]

        months = self.period.trend_months()
        rows_by_month: dict[date, list[Mapping[str, Any]]] = defaultdict(list)
        rows = grouped(
            self.transactions(months[0], month_end(months[-1])),
            month=TruncMonth("booking_date"),
        )
        for row in rows:
            rows_by_month[row["month"]].append(row)

        values = []
        for first_day in months:
            summary = summarize(rows_by_month[first_day], self.tree)
            values.append([summary.get(key, Total()).value for _label, _bucket, key in series])
        largest = max((value for month_values in values for value in month_values), default=0)

        bars = [
            Bar(
                month=first_day,
                label=date_format(first_day, "n/y"),
                values=[
                    (
                        value,
                        float(value / largest * 100) if largest > 0 and value > 0 else 0,
                        bucket,
                    )
                    for value, (_label, bucket, _key) in zip(month_values, series, strict=True)
                ],
                in_period=self.period.start <= month_end(first_day)
                and first_day <= self.period.end,
            )
            for first_day, month_values in zip(months, values, strict=True)
        ]
        return Trend(
            title=title, series=[(label, bucket) for label, bucket, _key in series], bars=bars
        )


def build_report(
    household: Household, period: Period, path: str = "", tag: Tag | None = None
) -> Report:
    return ReportBuilder(household, period, path, tag).build()
