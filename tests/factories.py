"""
Example factory_boy factories.

Factories provide a way to create test data easily, similar to FactoryBot in Rails.

Usage:
    # In tests
    user = UserFactory()                                    # Create a user
    user = UserFactory(username='specific')                 # Override attributes
    users = UserFactory.create_batch(5)                     # Create multiple
    user = UserFactory.build()                              # Build without saving to DB

    # With pytest-factoryboy (after registering in conftest.py)
    def test_something(user_factory):
        user = user_factory()
"""

import datetime
from decimal import Decimal

import factory
from django.contrib.auth import get_user_model
from factory.django import DjangoModelFactory

User = get_user_model()


class UserFactory(DjangoModelFactory):
    """
    Factory for creating User instances.
    """

    class Meta:
        model = User
        django_get_or_create = ("username",)

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda obj: f"{obj.username}@example.com")
    first_name = factory.Faker("first_name")
    last_name = factory.Faker("last_name")
    is_active = True
    is_staff = False
    is_superuser = False
    # Hashed on build; override with UserFactory(password='mypassword')
    password = factory.django.Password("defaultpass123")


class AdminUserFactory(UserFactory):
    """
    Factory for creating admin users.
    """

    is_staff = True
    is_superuser = True
    username = factory.Sequence(lambda n: f"admin{n}")


# Example: Additional factory for future models
# class TransactionFactory(DjangoModelFactory):
#     class Meta:
#         model = 'transactions.Transaction'
#
#     amount = factory.Faker('pydecimal', left_digits=5, right_digits=2, positive=True)
#     description = factory.Faker('sentence')
#     date = factory.Faker('date_this_year')
#     user = factory.SubFactory(UserFactory)


class HouseholdFactory(DjangoModelFactory):
    class Meta:
        model = "households.Household"

    name = factory.Sequence(lambda n: f"Household {n}")


class MemberFactory(DjangoModelFactory):
    class Meta:
        model = "households.Member"

    household = factory.SubFactory(HouseholdFactory)
    name = factory.Faker("first_name")


class AccountFactory(DjangoModelFactory):
    class Meta:
        model = "ledger.Account"

    household = factory.SubFactory(HouseholdFactory)
    bank = "csob"
    number = factory.Sequence(lambda n: f"{100000000 + n}/0300")
    name = "Běžný účet"


class StatementFactory(DjangoModelFactory):
    class Meta:
        model = "ledger.Statement"

    account = factory.SubFactory(AccountFactory)
    number = "2026/1"
    period_start = datetime.date(2026, 1, 1)
    period_end = datetime.date(2026, 1, 31)
    opening_balance = Decimal("10000.00")
    closing_balance = Decimal("10000.00")
    source_file = "statement.pdf"
    sha256 = "0" * 64


class TransactionFactory(DjangoModelFactory):
    class Meta:
        model = "ledger.Transaction"

    statement = factory.SubFactory(StatementFactory)
    account = factory.SelfAttribute("statement.account")
    household = factory.SelfAttribute("account.household")
    position = factory.Sequence(lambda n: n + 1)
    booking_date = datetime.date(2026, 1, 15)
    amount = Decimal("-100.00")
    transaction_type = "Odchozí úhrada"
    counterparty_name = factory.Faker("company")
    bank_reference = factory.Sequence(lambda n: f"REF{n}")


class CategoryFactory(DjangoModelFactory):
    class Meta:
        model = "ledger.Category"

    household = factory.SubFactory(HouseholdFactory)
    name = factory.Sequence(lambda n: f"Category {n}")
    kind = "expense"


class RuleFactory(DjangoModelFactory):
    class Meta:
        model = "ledger.Rule"

    category = factory.SubFactory(CategoryFactory)
    household = factory.SelfAttribute("category.household")
    name = factory.Sequence(lambda n: f"Rule {n}")


class ConditionFactory(DjangoModelFactory):
    class Meta:
        model = "ledger.Condition"

    rule = factory.SubFactory(RuleFactory)
    field = "counterparty_name"
    operator = "contains"
    value = "Albert"
