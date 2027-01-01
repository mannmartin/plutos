# Plutos - Family Accounting and Budgeting

A Django-based family accounting and budgeting application with a Rails-inspired development workflow.

Source: https://github.com/mannmartin/plutos · Roadmap: [GitHub issues](https://github.com/mannmartin/plutos/issues) · Product decisions: [DECISIONS.md](DECISIONS.md)

## Tech Stack

- **Django 5.2 LTS** - Web framework with built-in ORM (similar to ActiveRecord)
- **PostgreSQL 16** - Database
- **pytest + factory_boy** - Testing framework with factory-based test data
- **Black + Ruff + mypy** - Code formatting, linting and type checking
- **Docker Compose** - Everything runs in containers; nothing is installed on the host

## Getting Started

### Prerequisites

- Docker Desktop (or Docker Engine with the Compose plugin)
- `make`
- Optional: VS Code with the Dev Containers extension

No local Python, PostgreSQL or virtualenv is needed. Dependencies are baked into the
`plutos-dev` image from the locked `requirements-dev.txt`, so every machine runs the same versions.

### Initial Setup

```bash
git clone https://github.com/mannmartin/plutos.git
cd plutos
make build      # Build the development image
make migrate    # Create the database schema
make test       # Everything should pass
make seed       # Optional: sample users
make server     # http://localhost:8000 (admin at /admin)
```

Default credentials after seeding:
- Admin: `admin` / `admin123`
- Test user: `john` / `password123`
- Test user: `jane` / `password123`

### Importing bank statements

The easiest way is the **Import** page (http://localhost:8000/import/): drop one or more statement
PDFs onto it (or click to choose them). Each file is imported and the rules are applied right away;
the uploaded files are not kept. The page also shows which months each account already has
statements for, so gaps stand out.

From the command line, put the official PDF statements (ČSOB, Air Bank) into the git-ignored
`samples/` folder and run:

```bash
make import              # or: make import DIR=path/inside/the/project
```

Each statement is checked before it is saved: the opening balance plus all transactions must
equal the closing balance. Re-running the import skips statements that are already loaded.
`make test` also checks every PDF in `samples/` (these tests are skipped when the folder is empty).

### Categories and rules

```bash
make categories          # starter category tree (in Czech) and rules for bank transaction types
make uncategorized       # most frequent counterparties without a category: write rules for these
make categorize          # re-apply all rules (FROM=2026-01-01 TO=2026-03-31 for a date range)
```

Categories and rules are edited in the Django admin. Each category has a kind (expense, income,
savings, transfer). A rule has one or more conditions combined with AND or OR. A condition holds
when its field (counterparty, account, description, type, symbol, amount, …) matches any of its
values, one value per line; text is compared ignoring case and accents.

A transaction gets its category in this order:

1. Transfers between your own accounts go to the category marked "own account transfers".
2. Otherwise the matching rule sets the category. At most one rule may match: if several do, no
   category is changed and the conflicts are listed until the rules are made more specific.
3. A category set by hand in the admin is kept. Rules replace it only after confirmation
   (`make categorize` asks, `ARGS=--overwrite-manual` pre-confirms, and the admin has an
   "Apply rules and overwrite manual categories" action).

Rules are applied automatically after each import and whenever a rule is saved or deleted.

In the admin's transaction list you can:

- change the category directly in the list (it becomes a manual category);
- select transactions and use **Set category** for several at once, e.g. a holiday;
- use **Reset manual categories to rules** to undo manual categories;
- follow the **rule** column to the rule that set a category, or to **+ create rule**, which opens
  a new rule prefilled from that transaction;
- filter by categorisation, category source, kind, category and tag, or click
  **Uncategorised: N** at the top of the list;
- select transactions and use **Add tag** / **Remove tag**, e.g. "Christmas 2026" across gifts,
  food and decorations.

While a rule is edited, its form shows which transactions the conditions match: how many, the
newest examples, how many already have another category, and which other rules match the same
transactions (they would conflict). A rule can also add **tags** to the transactions it
categorises; they are removed again when the rule no longer categorises the transaction.

### Analysis

Open http://localhost:8000/ (sign in with your admin account). The first column shows income,
expenses, savings and what is left over for the selected time range; click a number to open its
categories in the next column, then a subcategory, down to the transactions themselves. Each
transaction links to the admin, where its category can be fixed.

- **Time ranges:** month or year (step with ‹ ›), last 3 or 12 months, all time, or custom dates.
  The opened path is kept when the range changes, and the URL can be bookmarked.
- **Counting:** a transaction counts by the sign of amount + fee, so a refund in an expense
  category is income. Savings categories are summed separately, own account transfers are left
  out, and uncategorised transactions are shown apart from the totals.
- **Extras:** share of the parent, change against the previous period of the same length,
  monthly average (ranges over 1.5 months) and a monthly trend of the selected item.
- **Tags:** pick a tag above the time ranges to see only its transactions; "All time" then covers
  the tag's whole span. The tag list in the admin links straight to each tag's analysis.
- **Essential expenses:** tick **essential** for expense categories that have to be paid every
  year (in the admin's category list; subcategories inherit it). The page then shows the essential
  expenses, i.e. the minimum income needed, and what **could be saved**: income minus essential
  expenses. Essential categories carry a badge in the expense columns.

Run `make help` for all targets. Set `PLUTOS_PORT` to use a different host port than 8000.

### Forecast

http://localhost:8000/forecast/ projects the next 12 months from the history (starting with the
month after the newest transaction).

- **Recurrence:** set it on a rule (variable, one-off, weekly, monthly, quarterly, half-yearly,
  yearly or every N months, optionally with an expected amount). A transaction can override it,
  e.g. the admin action **Mark as one-off** for a one-time purchase.
- **Scheduled payments** are projected from their last payment by their interval, with the last
  amount or the rule's expected amount; **variable** money by its monthly average per category
  over the last 12 months; **one-offs** are left out. Uncategorised money is reported apart.
- The page shows the monthly totals (income, expenses, essential expenses, what could be saved),
  the monthly reserve for payments recurring less often than monthly, upcoming payments,
  payments that did not arrive when expected, each past month's forecast against what happened,
  and suggested recurring payments with a link that creates (or opens) the rule.

### Dev Container (optional)

Open the folder in VS Code and choose "Dev Containers: Reopen in Container". It uses the same
`compose.yaml` stack, so the terminal inside VS Code is already the app container and the
commands below can be run directly.

## Development Workflow

The commands in this section run inside the app container. Either open a shell there with
`make bash` (or use the Dev Container terminal), or run a single command with
`make manage ARGS="<command>"`.

### Dependencies

Edit `requirements.in` (production) or `requirements-dev.in` (development), then run
`make lock` to regenerate the pinned `requirements*.txt` files and rebuild the image.

### Django Commands (Rails Equivalents)

```bash
# Rails: rails console
python manage.py shell          # Basic shell
python manage.py shell_plus     # Enhanced shell with models auto-imported

# Rails: rails db:migrate
python manage.py migrate

# Rails: rails db:migrate:status
python manage.py showmigrations

# Rails: rails g migration
python manage.py makemigrations

# Rails: rails db:rollback
python manage.py migrate <app_name> <migration_name>

# Rails: rails db:seed
python manage.py seed_db

# Rails: rails routes
python manage.py show_urls      # Requires django-extensions
```

### Testing with pytest

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov

# Run specific test file
pytest tests/test_example.py

# Run specific test
pytest tests/test_example.py::TestUserModel::test_create_user

# Run tests matching a pattern
pytest -k "user"

# Run only unit tests
pytest -m unit

# Run only integration tests
pytest -m integration

# Run tests in parallel
pytest -n auto

# Verbose output
pytest -v

# Stop on first failure
pytest -x
```

### Using Factory Boy (FactoryBot equivalent)

```python
# In tests/factories.py
from tests.factories import UserFactory

# Create a user
user = UserFactory()

# Create with specific attributes
user = UserFactory(username='specific_user', email='user@example.com')

# Create multiple users
users = UserFactory.create_batch(5)

# Build without saving to DB
user = UserFactory.build()

# Using with pytest fixtures (after registration in conftest.py)
def test_something(user_factory):
    user = user_factory()
```

### Code Quality

```bash
# Format code with Black
black .

# Check formatting without changing files
black --check .

# Lint with Ruff
ruff check .

# Auto-fix linting issues
ruff check --fix .

# Type checking with mypy
mypy .
```

### Database Operations

```bash
# Access database shell
python manage.py dbshell

# Create a new app (like Rails scaffolding)
python manage.py startapp <app_name>

# Make migrations for an app
python manage.py makemigrations <app_name>

# Show SQL for migrations
python manage.py sqlmigrate <app_name> <migration_number>

# Reset database (careful!)
python manage.py flush
```

## Project Structure

```
plutos/
├── .devcontainer/          # Dev Container configuration (reuses compose.yaml)
├── plutos/                 # Main project directory (like config/ in Rails)
│   ├── settings.py        # Application settings
│   ├── urls.py            # URL routing (like routes.rb)
│   └── wsgi.py            # WSGI config
├── households/             # Household and its members; seed_db command
├── ledger/                 # Accounts, statements, transactions
│   ├── importers/         # PDF statement parsers (ČSOB, Air Bank)
│   ├── services.py        # Saving parsed statements
│   └── management/commands/import_statements.py
├── locale/cs/              # Czech translations (make messages)
├── samples/                # Real bank statements, git-ignored
├── tests/                  # Tests and factories
├── compose.yaml            # Docker Compose stack (app + PostgreSQL)
├── Dockerfile              # Development image
├── Makefile                # All commands, run in Docker
├── conftest.py             # Pytest configuration
├── pytest.ini              # Pytest settings
├── pyproject.toml          # Tool configuration (black, ruff, mypy, coverage)
├── requirements*.in        # Direct dependencies (edit these)
├── requirements*.txt       # Locked dependencies (generated by make lock)
└── manage.py               # Django management script
```

## TDD Workflow

1. **Write a failing test**:
   ```python
   # tests/test_budgets.py
   import pytest
   from budgets.models import Budget
   
   @pytest.mark.django_db
   def test_budget_creation():
       budget = Budget.objects.create(
           name="Groceries",
           amount=500.00
       )
       assert budget.name == "Groceries"
       assert budget.amount == 500.00
   ```

2. **Run the test** (it should fail):
   ```bash
   pytest tests/test_budgets.py -v
   ```

3. **Implement the feature**:
   ```python
   # budgets/models.py
   from django.db import models
   
   class Budget(models.Model):
       name = models.CharField(max_length=100)
       amount = models.DecimalField(max_digits=10, decimal_places=2)
   ```

4. **Run migrations**:
   ```bash
   python manage.py makemigrations
   python manage.py migrate
   ```

5. **Run the test again** (it should pass):
   ```bash
   pytest tests/test_budgets.py -v
   ```

6. **Refactor if needed** and ensure tests still pass

## Creating a New App

```bash
# Create the app
python manage.py startapp <app_name>

# Add to INSTALLED_APPS in plutos/settings.py
INSTALLED_APPS = [
    ...
    '<app_name>',
]

# Create models, views, tests
# Run makemigrations and migrate
python manage.py makemigrations <app_name>
python manage.py migrate
```

## Useful Django Extensions Commands

```bash
# Show all URLs
python manage.py show_urls

# Generate a diagram of models
python manage.py graph_models -a -o models.png

# Shell with auto-imported models
python manage.py shell_plus

# Run development server with auto-reload
python manage.py runserver_plus
```

## Tips for Rails Developers

### Django ORM vs ActiveRecord

| Rails (ActiveRecord) | Django (ORM) |
|---------------------|--------------|
| `User.all` | `User.objects.all()` |
| `User.find(1)` | `User.objects.get(pk=1)` |
| `User.where(active: true)` | `User.objects.filter(active=True)` |
| `User.create(...)` | `User.objects.create(...)` |
| `user.update(...)` | `user.save()` after changing attributes |
| `user.destroy` | `user.delete()` |
| `validates :name, presence: true` | Field with `blank=False` or custom validation |
| `has_many :posts` | `ForeignKey` with `related_name` |

### Key Differences

- **Models**: Defined in `models.py` (not in `app/models/`)
- **Migrations**: Auto-generated with `makemigrations`, not in `db/migrate/`
- **Routes**: Defined in `urls.py` using `path()` or `re_path()`
- **Templates**: Use Django template language (not ERB)
- **Form handling**: Django Forms or ModelForms (not Rails forms)
- **Validations**: Defined in model or form classes

## Common Tasks

### Add a new model

1. Define in `app/models.py`
2. Run `python manage.py makemigrations`
3. Run `python manage.py migrate`
4. Create factory in `tests/factories.py`
5. Write tests in `tests/test_<model>.py`

### Add a new view

1. Define in `app/views.py`
2. Add URL pattern in `app/urls.py`
3. Include app URLs in `plutos/urls.py`
4. Create template in `app/templates/`
5. Write tests

## Resources

- [Django Documentation](https://docs.djangoproject.com/)
- [pytest-django Documentation](https://pytest-django.readthedocs.io/)
- [factory_boy Documentation](https://factoryboy.readthedocs.io/)
- [Django for Rails Developers](https://djangoforrubyonrails.com/)

## License

[MIT](LICENSE) © 2026 Martin Mann. Use, change and share it freely; keep the copyright notice.
