from datetime import date

import pytest

from analysis.periods import Period, add_months, month, parse_period, rolling, year

TODAY = date(2026, 12, 28)
FIRST, LAST = date(2025, 11, 3), date(2026, 11, 30)


def parse(**params):
    return parse_period(params, TODAY, FIRST, LAST)


@pytest.mark.unit
class TestPeriods:
    @pytest.mark.parametrize(
        "day, months, expected",
        [
            (date(2026, 1, 31), 1, date(2026, 2, 28)),
            (date(2026, 3, 15), -3, date(2025, 12, 15)),
            (date(2026, 12, 1), 1, date(2027, 1, 1)),
        ],
    )
    def test_add_months(self, day, months, expected):
        assert add_months(day, months) == expected

    @pytest.mark.parametrize(
        "params, expected",
        [
            ({"range": "2026-02"}, Period("month", date(2026, 2, 1), date(2026, 2, 28))),
            ({"range": "2025"}, Period("year", date(2025, 1, 1), date(2025, 12, 31))),
            ({"range": "last3"}, Period("last3", date(2026, 9, 29), TODAY)),
            ({"range": "last12"}, Period("last12", date(2025, 12, 29), TODAY)),
            ({"range": "all"}, Period("all", FIRST, LAST)),
            (
                {"range": "custom", "from": "2026-03-31", "to": "2026-03-01"},
                Period("custom", date(2026, 3, 1), date(2026, 3, 31)),
            ),
        ],
    )
    def test_parse(self, params, expected):
        assert parse(**params) == expected

    @pytest.mark.parametrize(
        "params",
        [{}, {"range": "2026-13"}, {"range": "nonsense"}, {"range": "custom", "from": "x"}],
    )
    def test_defaults_to_the_month_of_the_newest_transaction(self, params):
        assert parse(**params) == month(LAST)

    def test_without_transactions_defaults_to_this_month(self):
        assert parse_period({}, TODAY, None, None) == month(TODAY)

    def test_query_round_trip(self):
        for period in [
            month(LAST),
            year(2026),
            rolling(3, TODAY),
            parse(range="custom", **{"from": "2026-01-01", "to": "2026-01-10"}),
        ]:
            assert parse(**period.query) == period

    @pytest.mark.parametrize(
        "period, expected",
        [
            (month(date(2026, 1, 10)), month(date(2025, 12, 1))),
            (year(2026), year(2025)),
            (rolling(3, TODAY), Period("last3", date(2026, 6, 29), date(2026, 9, 28))),
            (
                Period("custom", date(2026, 3, 11), date(2026, 3, 20)),
                Period("custom", date(2026, 3, 1), date(2026, 3, 10)),
            ),
            (Period("all", FIRST, LAST), None),
        ],
    )
    def test_previous(self, period, expected):
        assert period.previous() == expected

    def test_shifted(self):
        assert month(date(2026, 12, 5)).shifted(1) == month(date(2027, 1, 1))
        assert year(2026).shifted(-2) == year(2024)

    def test_trend_shows_at_least_twelve_months(self):
        months = month(date(2026, 11, 1)).trend_months()
        assert (months[0], months[-1], len(months)) == (date(2025, 12, 1), date(2026, 11, 1), 12)
        assert len(Period("all", date(2024, 6, 5), LAST).trend_months()) == 30

    def test_length_in_months(self):
        assert year(2026).months == pytest.approx(12, abs=0.01)
        assert month(date(2026, 2, 1)).months < 1

    def test_labels_are_czech(self):
        assert month(date(2026, 11, 1)).label == "listopad 2026"
        assert rolling(3, TODAY).label == "Poslední 3 měsíce"
