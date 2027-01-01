from datetime import date
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.db.models import Max, Min
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from households.models import Household
from ledger.categorization import categorize
from ledger.models import Statement
from ledger.services import import_uploads

from .forecast import forecaster
from .periods import Period, add_months, month, month_end, parse_period, rolling, year
from .report import build_report, path_url


@login_required
def overview(request: HttpRequest) -> HttpResponse:
    household = Household.get_default()
    today = timezone.localdate()
    tags = list(household.tags.all())
    tag = next((tag for tag in tags if str(tag.pk) == request.GET.get("tag")), None)
    # With a tag, "all time" is the time span of its transactions
    scope = household.transactions.filter(tag_links__tag=tag) if tag else household.transactions
    bounds = scope.aggregate(first=Min("booking_date"), last=Max("booking_date"))
    period = parse_period(request.GET, today, bounds["first"], bounds["last"])
    report = build_report(household, period, request.GET.get("path", ""), tag)

    def link(target: Period) -> str:
        return path_url(target, report.path, tag)

    month_period = period if period.kind == "month" else month(bounds["last"] or today)
    year_period = period if period.kind == "year" else year((bounds["last"] or today).year)
    context = {
        "report": report,
        "tags": tags,
        "clear_tag_url": path_url(period, report.path),
        "month": {
            "label": month_period.label,
            "url": link(month_period),
            "previous": link(month_period.shifted(-1)),
            "next": link(month_period.shifted(1)),
            "active": period.kind == "month",
        },
        "year": {
            "label": year_period.label,
            "url": link(year_period),
            "previous": link(year_period.shifted(-1)),
            "next": link(year_period.shifted(1)),
            "active": period.kind == "year",
        },
        "presets": [
            (_("Last 3 months"), link(rolling(3, today)), period.kind == "last3"),
            (_("Last 12 months"), link(rolling(12, today)), period.kind == "last12"),
            (
                _("All time"),
                link(Period("all", bounds["first"] or today, bounds["last"] or today)),
                period.kind == "all",
            ),
        ],
    }
    return render(request, "analysis/overview.html", context)


@login_required
def forecast(request: HttpRequest) -> HttpResponse:
    household = Household.get_default()
    engine = forecaster(household)
    as_of = max((t.booking_date for t in engine.transactions), default=timezone.localdate())
    result = engine.forecast(as_of)

    months = result.months
    largest = max(
        (value for m in months for value in (m.income, m.expenses, m.essential)),
        default=0,
    )

    def height(value):
        return float(value / largest * 100) if largest > 0 and value > 0 else 0

    bars = [
        {
            "month": m,
            "income": height(m.income),
            "scheduled": height(m.scheduled_expenses),
            "variable": height(m.variable_expenses),
            "expenses": height(m.expenses),
            "essential": height(m.essential),
        }
        for m in months
    ]
    count = len(months) or 1
    totals = [
        (_("Income"), "income", result.total("income")),
        (_("Expenses"), "expense", result.total("expenses")),
        (_("Savings"), "savings", result.total("savings")),
        (_("Left over"), "left_over", result.total("left_over")),
        (_("Essential expenses"), "essential", result.total("essential")),
        (_("Could be saved"), "can_save", result.total("can_save")),
    ]
    suggestions = []
    for suggestion in engine.suggestions(as_of):
        if suggestion.rule is not None:
            url = reverse("admin:ledger_rule_change", args=[suggestion.rule.pk])
        else:
            params = {"from_transaction": suggestion.last.pk, "recurrence": suggestion.recurrence}
            if suggestion.every_months:
                params["every_months"] = suggestion.every_months
            url = reverse("admin:ledger_rule_add") + "?" + urlencode(params)
        suggestions.append((suggestion, url))

    context = {
        "forecast": result,
        "bars": bars,
        "totals": [(label, bucket, total, total / count) for label, bucket, total in totals],
        "reserve": result.monthly_reserve,
        "comparisons": engine.comparisons(as_of),
        "suggestions": suggestions,
    }
    return render(request, "analysis/forecast.html", context)


def statement_coverage(household: Household, today: date) -> list[tuple[int, list[tuple]]]:
    """Per year and account, whether each month has an imported statement."""
    accounts = sorted(household.accounts.all(), key=str)
    if not accounts:
        return []
    statements = list(Statement.objects.filter(account__household=household))
    covered: dict[int, set[date]] = {account.pk: set() for account in accounts}
    for statement in statements:
        current = statement.period_start.replace(day=1)
        while current <= statement.period_end:
            covered[statement.account_id].add(current)
            current = add_months(current, 1)

    first = min((s.period_start.year for s in statements), default=today.year)
    last = max((s.period_end.year for s in statements), default=today.year)
    years = []
    for number in range(last, first - 1, -1):
        rows = []
        for account in accounts:
            cells = []
            for month_number in range(1, 13):
                first_day = date(number, month_number, 1)
                if first_day in covered[account.pk]:
                    state = "covered"
                elif month_end(first_day) >= today:
                    state = "future"
                else:
                    state = "missing"
                cells.append((first_day, state))
            rows.append((account, cells))
        years.append((number, rows))
    return years


@login_required
def import_statements(request: HttpRequest) -> HttpResponse:
    household = Household.get_default()
    results, categorized = [], None
    if request.method == "POST":
        results = import_uploads(request.FILES.getlist("files"), household)
        if any(result.statement for result in results):
            plan, changed = categorize(household)
            categorized = {
                "changed": changed,
                "conflicts": len(plan.conflicts),
                "manual": len(plan.manual_overrides),
            }
    context = {
        "results": results,
        "categorized": categorized,
        "coverage": statement_coverage(household, timezone.localdate()),
    }
    return render(request, "analysis/import.html", context)
