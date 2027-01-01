from decimal import Decimal

import pytest
from django.urls import reverse

from analysis.periods import year
from analysis.report import EXPENSE, build_report
from ledger.categorization import categorize
from ledger.models import CategorySource, Tag, TransactionTag


@pytest.fixture
def make(household, account_factory, statement_factory, transaction_factory, category_factory):
    statement = statement_factory(account=account_factory(household=household))
    return {
        "transaction": lambda name, **kwargs: transaction_factory(
            statement=statement, counterparty_name=name, **kwargs
        ),
        "category": lambda name: category_factory(household=household, name=name),
        "tag": lambda name: Tag.objects.create(household=household, name=name),
    }


@pytest.fixture
def tagged_rule(household, make, rule_factory, condition_factory):
    rule = rule_factory(household=household, category=make["category"]("Dárky"))
    condition_factory(rule=rule, value="hračky")
    christmas = make["tag"]("Vánoce 2026")
    rule.tags.add(christmas)
    return rule, christmas


def tags_of(transaction):
    return sorted((link.tag.name, link.rule_id) for link in transaction.tag_links.all())


@pytest.mark.integration
@pytest.mark.django_db
class TestRuleTags:
    def test_rule_adds_its_tags(self, household, make, tagged_rule):
        rule, christmas = tagged_rule
        toys = make["transaction"]("Hračky Praha")
        make["transaction"]("Lidl")
        categorize(household)
        assert tags_of(toys) == [("Vánoce 2026", rule.pk)]
        assert TransactionTag.objects.count() == 1

    def test_manual_tags_stay(self, household, make, tagged_rule):
        toys = make["transaction"]("Hračky Praha")
        holiday = make["tag"]("Dovolená")
        TransactionTag.objects.create(transaction=toys, tag=holiday)
        categorize(household)
        assert [name for name, _rule in tags_of(toys)] == ["Dovolená", "Vánoce 2026"]

    def test_removed_when_the_rule_no_longer_has_the_tag(self, household, make, tagged_rule):
        rule, christmas = tagged_rule
        toys = make["transaction"]("Hračky Praha")
        categorize(household)
        rule.tags.remove(christmas)
        categorize(household)
        assert tags_of(toys) == []

    def test_manual_category_gets_no_rule_tags(self, household, make, tagged_rule):
        toys = make["transaction"](
            "Hračky Praha", category=make["category"]("Jiné"), category_source=CategorySource.MANUAL
        )
        categorize(household)
        assert tags_of(toys) == []

    def test_manual_tag_is_not_duplicated(self, household, make, tagged_rule):
        _rule, christmas = tagged_rule
        toys = make["transaction"]("Hračky Praha")
        TransactionTag.objects.create(transaction=toys, tag=christmas)
        categorize(household)
        assert tags_of(toys) == [("Vánoce 2026", None)]


@pytest.mark.integration
@pytest.mark.django_db
class TestTagActions:
    changelist = reverse("admin:ledger_transaction_changelist")

    def test_add_new_tag(self, admin_client, household, make):
        first, second = make["transaction"]("A"), make["transaction"]("B")
        data = {"action": "add_tag", "_selected_action": [first.pk, second.pk]}
        page = admin_client.post(self.changelist, data).content.decode()
        assert "2 vybrané transakce" in page

        admin_client.post(self.changelist, {**data, "apply": "1", "new_tag": "Vánoce 2026"})
        tag = Tag.objects.get(name="Vánoce 2026")
        assert tag.transactions.count() == 2

    def test_add_existing_tag_twice(self, admin_client, household, make):
        transaction = make["transaction"]("A")
        tag = make["tag"]("Vánoce 2026")
        data = {"action": "add_tag", "_selected_action": [transaction.pk], "apply": "1"}
        admin_client.post(self.changelist, {**data, "tag": tag.pk})
        admin_client.post(self.changelist, {**data, "tag": tag.pk})
        assert tag.transactions.count() == 1

    def test_remove_tag(self, admin_client, household, make):
        transaction = make["transaction"]("A")
        tag = make["tag"]("Vánoce 2026")
        TransactionTag.objects.create(transaction=transaction, tag=tag)
        admin_client.post(
            self.changelist,
            {
                "action": "remove_tag",
                "_selected_action": [transaction.pk],
                "apply": "1",
                "tag": tag.pk,
            },
        )
        assert tag.transactions.count() == 0

    def test_filter_and_column(self, admin_client, household, make):
        tagged, _other = make["transaction"]("A"), make["transaction"]("B")
        tag = make["tag"]("Vánoce 2026")
        TransactionTag.objects.create(transaction=tagged, tag=tag)
        response = admin_client.get(self.changelist, {"tags__id__exact": tag.pk})
        assert response.context["cl"].result_count == 1
        assert "Vánoce 2026" in response.content.decode()


@pytest.mark.integration
@pytest.mark.django_db
class TestTagAnalysis:
    def test_report_is_limited_to_the_tag(self, admin_client, household, make):
        gifts, food = make["category"]("Dárky"), make["category"]("Jídlo")
        tag = make["tag"]("Vánoce 2026")
        for name, category, amount in [("Hračky", gifts, "-1000"), ("Kapr", food, "-300")]:
            transaction = make["transaction"](name, category=category, amount=Decimal(amount))
            TransactionTag.objects.create(transaction=transaction, tag=tag)
        make["transaction"]("Lidl", category=food, amount=Decimal("-5000"))

        report = build_report(household, year(2026), EXPENSE, tag)

        assert report.tiles[1].value == 1300
        assert [(item.label, item.value) for item in report.columns[0].items] == [
            ("Dárky", 1000),
            ("Jídlo", 300),
        ]
        assert f"tag={tag.pk}" in report.columns[0].items[0].url

    def test_page(self, admin_client, household, make):
        tag = make["tag"]("Vánoce 2026")
        transaction = make["transaction"]("Hračky", category=make["category"]("Dárky"))
        TransactionTag.objects.create(transaction=transaction, tag=tag)
        content = admin_client.get(
            reverse("analysis:overview"), {"range": "all", "tag": tag.pk}
        ).content.decode()
        assert "<h1>Vánoce 2026 · Celé období" in content
        assert f'<option value="{tag.pk}" selected>' in content
        assert "Zrušit filtr štítku" in content

    def test_tag_admin_links_to_the_analysis(self, admin_client, household, make):
        tag = make["tag"]("Vánoce 2026")
        content = admin_client.get(reverse("admin:ledger_tag_changelist")).content.decode()
        assert f"?range=all&amp;tag={tag.pk}" in content
