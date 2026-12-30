"""
Time ranges of the analysis view.

A range is selected by the ``range`` query parameter: ``2026-11`` (a month), ``2026`` (a year),
``last3`` / ``last12`` (rolling months ending today), ``all`` (everything imported) or ``custom``
together with ``from`` and ``to`` dates. Dates are inclusive.
"""

import calendar
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from django.utils.formats import date_format
from django.utils.translation import gettext as _

AVERAGE_MONTH_DAYS = 365.2425 / 12
TREND_MONTHS = 12


def add_months(day: date, months: int) -> date:
    """The same day ``months`` later (or earlier), clamped to the end of a shorter month."""
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def months_between(start: date, end: date) -> list[date]:
    """First days of all months from ``start`` to ``end``, both included."""
    months, current = [], start.replace(day=1)
    while current <= end:
        months.append(current)
        current = add_months(current, 1)
    return months


@dataclass(frozen=True)
class Period:
    kind: str
    """One of month, year, last3, last12, all, custom."""
    start: date
    end: date

    @property
    def key(self) -> str:
        if self.kind == "month":
            return self.start.strftime("%Y-%m")
        if self.kind == "year":
            return str(self.start.year)
        return self.kind

    @property
    def query(self) -> dict[str, str]:
        """Query parameters selecting this period."""
        if self.kind == "custom":
            return {"range": "custom", "from": self.start.isoformat(), "to": self.end.isoformat()}
        return {"range": self.key}

    @property
    def label(self) -> str:
        if self.kind == "month":
            return date_format(self.start, "YEAR_MONTH_FORMAT")
        if self.kind == "year":
            return str(self.start.year)
        if self.kind == "last3":
            return _("Last 3 months")
        if self.kind == "last12":
            return _("Last 12 months")
        if self.kind == "all":
            return _("All time")
        return self.dates

    @property
    def dates(self) -> str:
        return f"{date_format(self.start)} – {date_format(self.end)}"

    @property
    def months(self) -> float:
        """Length in average months, for monthly averages."""
        return ((self.end - self.start).days + 1) / AVERAGE_MONTH_DAYS

    def shifted(self, steps: int) -> "Period":
        """The month or year ``steps`` before (negative) or after (positive) this one."""
        months = steps * (12 if self.kind == "year" else 1)
        start = add_months(self.start, months)
        return Period(
            self.kind, start, add_months(start, 12 if self.kind == "year" else 1) - timedelta(1)
        )

    def previous(self) -> "Period | None":
        """The period of the same length just before this one, for comparison."""
        if self.kind in ("month", "year"):
            return self.shifted(-1)
        if self.kind in ("last3", "last12"):
            months = 3 if self.kind == "last3" else 12
            end = self.start - timedelta(1)
            return Period(self.kind, add_months(end, -months) + timedelta(1), end)
        if self.kind == "custom":
            length = self.end - self.start
            end = self.start - timedelta(1)
            return Period("custom", end - length, end)
        return None

    def trend_months(self) -> list[date]:
        """Months shown in the trend chart: the period itself, at least the last 12 months."""
        end = self.end.replace(day=1)
        start = min(self.start.replace(day=1), add_months(end, 1 - TREND_MONTHS))
        return months_between(start, end)


def month(day: date) -> Period:
    start = day.replace(day=1)
    return Period("month", start, month_end(start))


def year(number: int) -> Period:
    return Period("year", date(number, 1, 1), date(number, 12, 31))


def rolling(months: int, today: date) -> Period:
    return Period(f"last{months}", add_months(today, -months) + timedelta(1), today)


def parse_period(
    params: Mapping[str, str], today: date, first: date | None, last: date | None
) -> Period:
    """
    The period selected by the query parameters.

    ``first`` and ``last`` are the dates of the oldest and newest transaction. Without a valid
    selection, the month of the newest transaction is shown, so the page never opens empty.
    """
    selected = params.get("range", "")
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", selected):
        return month(date(int(selected[:4]), int(selected[5:]), 1))
    if re.fullmatch(r"\d{4}", selected) and int(selected) > 0:
        return year(int(selected))
    if selected == "last3":
        return rolling(3, today)
    if selected == "last12":
        return rolling(12, today)
    if selected == "all":
        return Period("all", first or today, last or today)
    if selected == "custom":
        try:
            start = date.fromisoformat(params.get("from", ""))
            end = date.fromisoformat(params.get("to", ""))
        except ValueError:
            pass
        else:
            return Period("custom", min(start, end), max(start, end))
    return month(last or today)
