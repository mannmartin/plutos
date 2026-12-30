from django.contrib.auth.decorators import login_required
from django.db.models import Max, Min
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _

from households.models import Household

from .periods import Period, month, parse_period, rolling, year
from .report import build_report, path_url


@login_required
def overview(request: HttpRequest) -> HttpResponse:
    household = Household.get_default()
    today = timezone.localdate()
    bounds = household.transactions.aggregate(first=Min("booking_date"), last=Max("booking_date"))
    period = parse_period(request.GET, today, bounds["first"], bounds["last"])
    report = build_report(household, period, request.GET.get("path", ""))

    def link(target: Period) -> str:
        return path_url(target, report.path)

    month_period = period if period.kind == "month" else month(bounds["last"] or today)
    year_period = period if period.kind == "year" else year((bounds["last"] or today).year)
    context = {
        "report": report,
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
