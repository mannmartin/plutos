"""
Management command to seed the database with development data.

Similar to Rails' db:seed task.

Usage:
    python manage.py seed_db
    python manage.py seed_db --clear  # Clear existing data first
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

User = get_user_model()


class Command(BaseCommand):
    help = "Seeds the database with initial development data"

    def add_arguments(self, parser):
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Clear existing data before seeding",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["clear"]:
            self.stdout.write(self.style.WARNING("Clearing existing data..."))
            self._clear_data()

        self.stdout.write(self.style.SUCCESS("Seeding database..."))

        # Create users
        self._create_users()

        # Add more seeding methods here as you build your app
        # self._create_budgets()
        # self._create_transactions()

        self.stdout.write(self.style.SUCCESS("Database seeded successfully!"))

    def _clear_data(self):
        """Clear all data from the database."""
        # Be careful with this in production!
        User.objects.all().delete()
        self.stdout.write(self.style.SUCCESS("  ✓ Cleared users"))

        # Add more clearing as needed
        # Budget.objects.all().delete()
        # Transaction.objects.all().delete()

    def _create_users(self):
        """Create sample users."""
        # Create admin user
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser(
                username="admin",
                email="admin@plutos.local",
                password="admin123",
                first_name="Admin",
                last_name="User",
            )
            self.stdout.write(self.style.SUCCESS("  ✓ Created admin user"))

        # Create regular test users
        test_users = [
            {
                "username": "john",
                "email": "john@plutos.local",
                "first_name": "John",
                "last_name": "Doe",
                "password": "password123",
            },
            {
                "username": "jane",
                "email": "jane@plutos.local",
                "first_name": "Jane",
                "last_name": "Smith",
                "password": "password123",
            },
        ]

        for user_data in test_users:
            if not User.objects.filter(username=user_data["username"]).exists():
                password = user_data.pop("password")
                user = User.objects.create_user(**user_data)
                user.set_password(password)
                user.save()
                self.stdout.write(self.style.SUCCESS(f"  ✓ Created user: {user_data['username']}"))
