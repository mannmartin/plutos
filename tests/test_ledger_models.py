from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from households.models import Household


@pytest.mark.unit
@pytest.mark.django_db
class TestModels:
    def test_default_household_is_created_once(self):
        first = Household.get_default()
        assert Household.get_default() == first
        assert Household.objects.count() == 1

    def test_transaction_total_includes_fee(self, transaction_factory):
        transaction = transaction_factory(amount=Decimal("0.00"), fee=Decimal("-99.00"))
        assert transaction.total == Decimal("-99.00")
        assert transaction.household == transaction.statement.account.household

    def test_bank_reference_is_unique_per_account(self, transaction):
        with pytest.raises(IntegrityError):
            type(transaction).objects.create(
                household=transaction.household,
                account=transaction.account,
                statement=transaction.statement,
                position=transaction.position + 1,
                booking_date=transaction.booking_date,
                amount=Decimal("1.00"),
                bank_reference=transaction.bank_reference,
            )

    def test_statement_period_is_unique_per_account(self, statement, statement_factory):
        with pytest.raises(IntegrityError):
            statement_factory(account=statement.account)

    def test_str(self, member, account, transaction):
        assert str(member) == member.name
        assert account.number in str(account)
        assert str(transaction.booking_date) in str(transaction)

    def test_essential_is_inherited(self, category_factory):
        housing = category_factory(essential=True)
        energy = category_factory(household=housing.household, parent=housing)
        assert energy.is_essential
        assert not category_factory(household=housing.household).is_essential

    def test_only_expenses_can_be_essential(self, category_factory):
        income = category_factory(kind="income", essential=True)
        with pytest.raises(ValidationError, match="Pouze kategorie výdajů"):
            income.clean()


@pytest.mark.integration
@pytest.mark.django_db
def test_seed_db_creates_household_and_members():
    from django.core.management import call_command

    call_command("seed_db")
    call_command("seed_db")  # idempotent
    household = Household.objects.get()
    assert sorted(m.name for m in household.members.all()) == ["Jane", "John", "Kid"]
    assert household.members.get(name="Kid").user is None
    john = household.members.get(name="John").user
    assert john is not None and john.username == "john"
