"""
Pytest configuration and shared fixtures.

This file is automatically loaded by pytest and provides:
- factory_boy factories registered as fixtures (pytest-factoryboy)
- Common fixtures for testing
"""

import pytest
from pytest_factoryboy import register

from tests.factories import (
    AccountFactory,
    CategoryFactory,
    ConditionFactory,
    HouseholdFactory,
    MemberFactory,
    RuleFactory,
    StatementFactory,
    TransactionFactory,
    UserFactory,
)

# Registered factories provide `<model>_factory` and `<model>` fixtures,
# e.g. `user_factory` and `user`.
register(UserFactory)
register(HouseholdFactory)
register(MemberFactory)
register(AccountFactory)
register(StatementFactory)
register(TransactionFactory)
register(CategoryFactory)
register(RuleFactory)
register(ConditionFactory)


@pytest.fixture
def authenticated_user(db):
    """
    Create and return an authenticated user.
    Example fixture - adjust based on your user model.
    """
    from django.contrib.auth import get_user_model

    User = get_user_model()
    user = User.objects.create_user(
        username="testuser", email="test@example.com", password="testpass123"
    )
    return user


@pytest.fixture
def admin_user(db):
    """
    Create and return an admin user.
    """
    from django.contrib.auth import get_user_model

    User = get_user_model()
    user = User.objects.create_superuser(
        username="admin", email="admin@example.com", password="adminpass123"
    )
    return user
