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
