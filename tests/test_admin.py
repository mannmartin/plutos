import pytest
from django.urls import reverse

MODELS = [
    "households_household",
    "households_member",
    "ledger_account",
    "ledger_statement",
    "ledger_transaction",
]


@pytest.mark.integration
@pytest.mark.django_db
@pytest.mark.parametrize("model", MODELS)
def test_admin_pages_render(admin_client, transaction, member, model):
    changelist = admin_client.get(reverse(f"admin:{model}_changelist"))
    assert changelist.status_code == 200
    obj = {"households_member": member, "ledger_transaction": transaction}.get(model)
    if obj is not None:
        change = admin_client.get(reverse(f"admin:{model}_change", args=[obj.pk]))
        assert change.status_code == 200


@pytest.mark.integration
@pytest.mark.django_db
def test_admin_is_in_czech(admin_client, transaction):
    response = admin_client.get(reverse("admin:ledger_transaction_changelist"))
    assert "transakce" in response.content.decode().lower()
    assert "Datum zaúčtování" in response.content.decode()
