"""
Example test file demonstrating TDD workflow.

This shows how to:
- Use pytest fixtures
- Use factory_boy for test data
- Write unit and integration tests
- Use pytest markers

Run tests with:
    pytest                          # Run all tests
    pytest -v                       # Verbose output
    pytest -k "test_name"          # Run specific test
    pytest -m unit                 # Run only unit tests
    pytest --cov                   # Run with coverage
"""

import pytest
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.mark.unit
@pytest.mark.django_db
class TestUserModel:
    """
    Unit tests for the User model.
    Uses pytest class-based organization similar to RSpec describe blocks.
    """

    def test_create_user(self):
        """Test creating a regular user."""
        user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123"
        )
        assert user.username == "testuser"
        assert user.email == "test@example.com"
        assert user.check_password("testpass123")
        assert not user.is_staff
        assert not user.is_superuser

    def test_create_superuser(self):
        """Test creating a superuser."""
        admin = User.objects.create_superuser(
            username="admin", email="admin@example.com", password="adminpass123"
        )
        assert admin.is_staff
        assert admin.is_superuser


@pytest.mark.integration
@pytest.mark.django_db
class TestUserAuthentication:
    """
    Integration tests for user authentication.
    """

    def test_user_login(self, client, authenticated_user):
        """Test user can log in."""
        response = client.post("/admin/login/", {"username": "testuser", "password": "testpass123"})
        # Adjust assertion based on your actual login flow
        assert response.status_code in [200, 302]


# Example of using fixtures from conftest.py
@pytest.mark.django_db
def test_authenticated_user_fixture(authenticated_user):
    """Test the authenticated_user fixture."""
    assert authenticated_user.username == "testuser"
    assert User.objects.filter(username="testuser").exists()


@pytest.mark.django_db
def test_admin_user_fixture(admin_user):
    """Test the admin_user fixture."""
    assert admin_user.is_staff
    assert admin_user.is_superuser
