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

from households.models import Household, Member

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
        self._create_household()

        # Accounts and transactions come from real statements: make import

        self.stdout.write(self.style.SUCCESS("Database seeded successfully!"))

    def _clear_data(self):
        """Clear all data from the database."""
        # Be careful with this in production!
        Household.objects.all().delete()
        self.stdout.write(self.style.SUCCESS("  ✓ Cleared households, accounts and transactions"))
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

    def _create_household(self):
        """Create the household with adult members (linked to users) and a child without login."""
        household = Household.get_default()
        members = [("John", "john"), ("Jane", "jane"), ("Kid", None)]
        for name, username in members:
            user = User.objects.filter(username=username).first() if username else None
            _, created = Member.objects.get_or_create(
                household=household, name=name, defaults={"user": user}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f"  ✓ Created member: {name}"))
