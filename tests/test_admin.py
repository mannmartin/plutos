from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.urls import reverse, reverse_lazy

from ledger.admin import TransactionAdmin
from ledger.models import CategorySource, Rule, Transaction

MODELS = [
    "households_household",
    "households_member",
    "ledger_account",
    "ledger_statement",
    "ledger_transaction",
    "ledger_category",
    "ledger_rule",
    "ledger_tag",
]


@pytest.mark.integration
@pytest.mark.django_db
@pytest.mark.parametrize("model", MODELS)
def test_admin_pages_render(admin_client, transaction, member, condition, model):
    changelist = admin_client.get(reverse(f"admin:{model}_changelist"))
    assert changelist.status_code == 200
    add = admin_client.get(reverse(f"admin:{model}_add"))
    assert add.status_code in (200, 403)
    obj = {
        "households_member": member,
        "ledger_transaction": transaction,
        "ledger_category": condition.rule.category,
        "ledger_rule": condition.rule,
    }.get(model)
    if obj is not None:
        change = admin_client.get(reverse(f"admin:{model}_change", args=[obj.pk]))
        assert change.status_code == 200


@pytest.mark.integration
@pytest.mark.django_db
def test_admin_is_in_czech(admin_client, transaction):
    response = admin_client.get(reverse("admin:ledger_transaction_changelist"))
    assert "transakce" in response.content.decode().lower()
    assert "Datum zaúčtování" in response.content.decode()
    assert "Domů" in response.content.decode()  # not shadowed by the "Home" category


def rule_form(household, category, value):
    return {
        "household": household.pk,
        "name": "Groceries",
        "category": category.pk,
        "logic": "all",
        "enabled": "on",
        "recurrence": "variable",
        "conditions-TOTAL_FORMS": "1",
        "conditions-INITIAL_FORMS": "0",
        "conditions-MIN_NUM_FORMS": "0",
        "conditions-MAX_NUM_FORMS": "1000",
        "conditions-0-field": "counterparty_name",
        "conditions-0-operator": "regex",
        "conditions-0-value": value,
    }


@pytest.mark.integration
@pytest.mark.django_db
class TestCategorizationAdmin:
    def test_saving_rule_applies_it(self, admin_client, transaction_factory, category_factory):
        transaction = transaction_factory(counterparty_name="ALBERT 1234")
        category = category_factory(household=transaction.household)

        response = admin_client.post(
            reverse("admin:ledger_rule_add"),
            rule_form(transaction.household, category, "^albert"),
            follow=True,
        )

        assert response.status_code == 200
        transaction.refresh_from_db()
        assert transaction.rule == Rule.objects.get()
        assert transaction.category == category
        assert "Kategorie aktualizována u 1 transakce." in response.content.decode()

    def test_invalid_condition_is_rejected(self, admin_client, household, category_factory):
        category = category_factory(household=household)
        response = admin_client.post(
            reverse("admin:ledger_rule_add"), rule_form(household, category, "(")
        )
        assert response.status_code == 200
        assert "Neplatný regulární výraz" in response.content.decode()
        assert not Rule.objects.exists()

    def test_editing_category_marks_it_manual(self, rf, transaction, category):
        transaction.category = category
        form = SimpleNamespace(changed_data=["category"])
        TransactionAdmin(Transaction, admin.site).save_model(rf.post("/"), transaction, form, True)
        transaction.refresh_from_db()
        assert transaction.category_source == CategorySource.MANUAL

    def test_overwrite_action(self, admin_client, condition, transaction_factory, category_factory):
        household = condition.rule.household
        transaction = transaction_factory(
            statement__account__household=household,
            counterparty_name="Albert",
            category=category_factory(household=household),
            category_source=CategorySource.MANUAL,
        )
        changelist = reverse("admin:ledger_transaction_changelist")

        admin_client.post(
            changelist, {"action": "apply_rules", "_selected_action": [transaction.pk]}
        )
        transaction.refresh_from_db()
        assert transaction.category_source == CategorySource.MANUAL

        admin_client.post(
            changelist,
            {"action": "apply_rules_overwriting_manual", "_selected_action": [transaction.pk]},
        )
        transaction.refresh_from_db()
        assert transaction.category == condition.rule.category


@pytest.mark.integration
@pytest.mark.django_db
class TestManualCategorization:
    changelist = reverse_lazy("admin:ledger_transaction_changelist")

    def test_editing_category_in_list_marks_it_manual(self, admin_client, transaction, category):
        response = admin_client.post(
            self.changelist,
            {
                "form-TOTAL_FORMS": "1",
                "form-INITIAL_FORMS": "1",
                "form-0-id": transaction.pk,
                "form-0-category": category.pk,
                "_save": "Uložit",
            },
        )
        assert response.status_code == 302
        transaction.refresh_from_db()
        assert (transaction.category, transaction.category_source) == (
            category,
            CategorySource.MANUAL,
        )

    def test_set_category_asks_then_sets(self, admin_client, transaction_factory, category):
        transactions = transaction_factory.create_batch(
            2, statement__account__household=category.household
        )
        selected = {"action": "set_category", "_selected_action": [t.pk for t in transactions]}

        confirm = admin_client.post(self.changelist, selected)
        assert confirm.status_code == 200
        assert "Kategorie 2 transakcí bude nastavena ručně" in confirm.content.decode()

        admin_client.post(self.changelist, {**selected, "apply": "1", "category": category.pk})
        assert {(t.category_id, t.category_source) for t in Transaction.objects.all()} == {
            (category.pk, CategorySource.MANUAL)
        }

    def test_reset_to_rules(self, admin_client, condition, transaction_factory, category_factory):
        household = condition.rule.household
        transaction = transaction_factory(
            statement__account__household=household,
            counterparty_name="Albert",
            category=category_factory(household=household),
            category_source=CategorySource.MANUAL,
        )
        admin_client.post(
            self.changelist, {"action": "reset_to_rules", "_selected_action": [transaction.pk]}
        )
        transaction.refresh_from_db()
        assert (transaction.rule, transaction.category_source) == (condition.rule, "rule")

    def test_create_rule_from_transaction(self, admin_client, transaction_factory, category):
        transaction = transaction_factory(
            statement__account__household=category.household,
            counterparty_name="STRAVA.COM",
            category=category,
        )
        changelist = admin_client.get(self.changelist).content.decode()
        add_url = reverse("admin:ledger_rule_add") + f"?from_transaction={transaction.pk}"
        assert add_url.replace("&", "&amp;") in changelist

        form = admin_client.get(add_url).content.decode()
        assert 'name="name" value="STRAVA.COM"' in form
        assert 'name="conditions-0-value"' in form
        assert "STRAVA.COM</textarea>" in form
        assert f'<option value="{category.pk}" selected>' in form

    def test_uncategorized_button(self, admin_client, transaction_factory, category):
        transaction_factory(statement__account__household=category.household, category=category)
        transaction_factory(statement__account__household=category.household)
        content = admin_client.get(self.changelist).content.decode()
        assert '<a href="?categorized=no">Nezařazené: 1</a>' in content
        filtered = admin_client.get(self.changelist, {"categorized": "no"}).content.decode()
        assert "Zobrazit všechny transakce" in filtered

    @pytest.mark.parametrize("value, expected", [("yes", 1), ("no", 1), ("", 2)])
    def test_categorized_filter(self, admin_client, transaction_factory, category, value, expected):
        transaction_factory(statement__account__household=category.household, category=category)
        transaction_factory(statement__account__household=category.household)
        response = admin_client.get(self.changelist, {"categorized": value} if value else {})
        assert response.context["cl"].result_count == expected


@pytest.mark.integration
@pytest.mark.django_db
def test_categories_can_be_marked_essential_in_the_list(admin_client, category_factory):
    housing = category_factory(name="Bydlení")
    energy = category_factory(household=housing.household, parent=housing, name="Energie")
    url = reverse("admin:ledger_category_changelist")
    data = {
        "form-TOTAL_FORMS": "2",
        "form-INITIAL_FORMS": "2",
        "form-0-id": str(housing.pk),
        "form-0-essential": "on",
        "form-1-id": str(energy.pk),
        "_save": "Uložit",
    }

    response = admin_client.post(url, data)

    assert response.status_code == 302
    housing.refresh_from_db()
    energy.refresh_from_db()
    assert (housing.essential, energy.essential, energy.is_essential) == (True, False, True)
