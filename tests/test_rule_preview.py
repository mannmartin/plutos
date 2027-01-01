import pytest
from django.urls import reverse

from ledger.categorization import preview_rule
from ledger.models import Condition

URL = reverse("admin:ledger_rule_preview")


def condition(value, field="counterparty_name", operator="contains"):
    return Condition(field=field, operator=operator, value=value)


@pytest.fixture
def setup(household, account_factory, statement_factory, transaction_factory, category_factory):
    account = account_factory(household=household, number="111/0300")
    statement = statement_factory(account=account)
    food = category_factory(household=household, name="Jídlo")
    other = category_factory(household=household, name="Jiné")

    def add(name, **kwargs):
        return transaction_factory(statement=statement, counterparty_name=name, **kwargs)

    add("ALBERT 1")
    add("Albert 2", category=other)
    add("Albert 3", category=food)
    add("Lidl")
    return {"food": food, "other": other, "add": add}


@pytest.mark.integration
@pytest.mark.django_db
class TestPreviewRule:
    def test_counts_matches(self, household, setup):
        preview = preview_rule(household, "all", [condition("albert")], setup["food"].pk)
        assert (preview.matches, preview.other_category, preview.conflicts) == (3, 1, 0)
        assert len(preview.examples) == 3

    def test_reports_conflicting_rules(self, household, setup, rule_factory, condition_factory):
        existing = rule_factory(household=household, category=setup["food"], name="Obchody")
        condition_factory(rule=existing, value="albert 1\nlidl")
        preview = preview_rule(household, "any", [condition("albert")])
        assert preview.conflicting_rules == {"Obchody": 1}
        # The rule being edited does not conflict with itself
        assert (
            preview_rule(household, "any", [condition("albert")], rule_id=existing.pk).conflicts
            == 0
        )

    def test_own_transfers_are_counted_apart(self, household, setup, category_factory):
        category_factory(household=household, kind="transfer", own_transfers=True)
        setup["add"]("Albert savings", counterparty_account="111/0300")
        assert preview_rule(household, "all", [condition("albert")]).transfers == 1

    def test_invalid_or_missing_conditions(self, household, setup):
        assert (
            "regulární" in preview_rule(household, "all", [condition("(", operator="regex")]).error
        )
        assert preview_rule(household, "all", []).error


@pytest.mark.integration
@pytest.mark.django_db
class TestPreviewView:
    def form(self, household, category, *conditions):
        data = {
            "household": household.pk,
            "category": category.pk,
            "logic": "all",
            "conditions-TOTAL_FORMS": str(len(conditions) + 1),
        }
        for index, (field, operator, value) in enumerate(conditions):
            data[f"conditions-{index}-field"] = field
            data[f"conditions-{index}-operator"] = operator
            data[f"conditions-{index}-value"] = value
        # The empty extra row of the inline is ignored
        data[f"conditions-{len(conditions)}-field"] = "counterparty_name"
        return data

    def test_shows_matches(self, admin_client, household, setup):
        data = self.form(household, setup["food"], ("counterparty_name", "contains", "albert"))
        content = admin_client.post(URL, data).content.decode()
        assert "Odpovídá 3 transakcím." in content
        assert "1 už má jinou kategorii" in content
        assert "Albert 2" in content

    def test_deleted_rows_are_ignored(self, admin_client, household, setup):
        data = self.form(household, setup["food"], ("counterparty_name", "contains", "albert"))
        data["conditions-0-DELETE"] = "on"
        content = admin_client.post(URL, data).content.decode()
        assert "Přidejte podmínku" in content

    def test_rule_form_has_the_preview(self, admin_client):
        content = admin_client.get(reverse("admin:ledger_rule_add")).content.decode()
        assert f'data-url="{URL}"' in content

    def test_requires_staff(self, client):
        assert client.post(URL).status_code == 302
