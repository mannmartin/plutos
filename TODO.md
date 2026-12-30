# TODO

Roadmap for continuing Plutos development. Check items off as they are done.

**Goal (MVP):** analyse the family's 2026 finances from real bank statements and learn which
features are actually needed along the way. Anything not required for that is deferred.

## 1. Fix the foundation

- [x] Add `pytest-factoryboy` to `requirements-dev.txt` (imported in `conftest.py`, tests fail without it) — or remove the import
- [x] Fix devcontainer path mismatch: `docker-compose.yml` mounts to `/workspaces`, `devcontainer.json` uses `workspaceFolder: /workspace`
- [x] Delete `mypy.ini` so the `[tool.mypy]` config and django-stubs plugin in `pyproject.toml` take effect
- [x] Upgrade Django 5.0 (end of support) to 5.2 LTS and refresh other dependency pins
- [x] Load `debug_toolbar` only in development (not when `DEBUG=False` or during tests)
- [x] Remove the redundant `django_db_setup` override in `conftest.py` (pytest-django already migrates)
- [x] Set `TIME_ZONE = 'Europe/Prague'`, `LANGUAGE_CODE = 'cs'` (wrap UI strings in `gettext`), currency CZK
- [x] Make the initial commit and settle on the branch name (`main`)
- [x] Run everything in Docker (`compose.yaml` + `Makefile`), lock dependencies with pip-tools
- [x] Verify `pytest`, `ruff check .`, `black --check .` and `mypy .` all pass

## 2. Core domain model

- [x] `households` app: household and its members (multiple family members share one ledger)
  - [x] Single household in practice, but every domain model has a `household` FK
  - [x] `Member` with optional link to `User` (adults log in; kids are members without a login)
- [x] `ledger` app:
  - [x] Bank accounts
  - [x] Hierarchical categories (e.g. Food → Groceries) with a kind: expense, income, savings, transfer
  - [x] Transactions: `Decimal` amount (CZK only), date, counterparty, note, optional member, bank reference ID for deduplication
- [x] Bank statement import (`make import`, or drag and drop on the Import page with a table of imported months):
  - [x] PDF statement parser (`pdfplumber`, text layer; banks only issue official statements as PDF)
  - [x] ČSOB parser (`*_MCZB.pdf`): 2-line rows, date without year (take it from the statement period),
        3–4 digit per-statement ID, running balance per row; covers current, savings and credit card accounts
  - [x] Air Bank parser (`Vypis z uctu … .pdf`): 2-line rows, booking + execution date, 12-digit
        transaction reference, signed fee column (balance = start + Σ amount + Σ fee), FX info line
  - [x] Reject a statement unless start balance + Σ transactions == end balance (and ČSOB running balance matches)
  - [x] Idempotent re-import (no duplicates): Air Bank → reference number; ČSOB → account + statement no. + ID
  - [x] Tests use synthetic statement text/PDFs only; real statements live in git-ignored `samples/`
  - [ ] Load full-year 2026 statements (missing: one ČSOB account Sep–Nov, two ČSOB accounts Jan–Oct, December everywhere)
  - [ ] Later / optional: bank API (PSD2) integration
- [x] Detect transfers between own accounts (ČSOB ↔ Air Bank) and exclude them from income/expense
- [x] Rule-based auto-categorization (step 2): conditions combined with AND/OR, multiple values per
      condition, stop on conflicting rules, manual categories kept unless confirmed, date ranges
      (`make categories`, `make categorize`, `make uncategorized`)
- [ ] Write merchant rules for the most frequent counterparties (starter set covers 224 of 1,474)
- [x] Manual categorization in the admin (step 3): category editable in the list, bulk
      "Set category", "Reset manual categories to rules", filters, "+ create rule" from a transaction
- [ ] Transaction list: an obvious "uncategorised" filter (today it hides as "categorised → No"
      in the admin's filter sidebar; consider a clearer label or a one-click link)
- [ ] Rule form: before saving, show how many transactions match the conditions (and how many of
      them are already categorised or match another rule), updated while the conditions are edited
- [x] Django admin for all models
- [x] Factories and tests for all models; `seed_db` creates the household and members

## 3. Analysis and UI

MVP:

- [x] Drill-down analysis page (step 4): income, expenses, savings and left over → categories →
      subcategories → transactions, predefined time ranges, change vs. previous period, share,
      monthly average, monthly trend
- [x] Essential expense categories: minimum income needed and what could be saved
- [ ] Mark the essential categories in the admin
- [x] Forecast for the next 12 months (step 5): recurrence on rules and transactions, scheduled
      payments projected from history, variable averages, monthly reserve, missing payments,
      forecast against actual, suggested recurring payments
- [ ] Mark recurring payments on the rules (start from the suggestions on the forecast page)
- [ ] Editable budgets per category, pre-filled from the forecast (actual vs. budget)
- [ ] Per-member spending (needs members on transactions or the account owner; deferred, see step 4 decisions)
- [ ] Tags across categories (e.g. "Christmas 2026" on gifts, food and decorations):
  - [ ] Tags on transactions (several per transaction), set by hand or in bulk in the admin
  - [ ] Tags on rules, added to every transaction the rule matches
  - [ ] Filter by tag in the transaction list and the analysis; a tag's view shows its total
        and how it splits into categories

Deferred until the 2026 analysis shows they are needed:

- [ ] Trends across years
- [ ] Budget alerts
- [ ] Dedicated frontend (HTMX + templates vs. DRF + SPA)
- [ ] Multi-currency
- [ ] Deployment / hosting

## Decisions (2026-12-27)

- **Banks:** ČSOB and Air Bank → import official PDF statements (no CSV available); bank API later if ever.
- **Households:** single household, but every model carries a `household` FK (cheap future-proofing).
- **Members:** each adult has a login; kids are members without a `User`.
- **Frontend:** Django admin plus a few report views for now; decide later.
- **Language:** Czech UI (`cs`), strings translation-ready; code and docs stay in English.
- **Currency:** CZK only.
- **Hosting:** undecided; local development only for now.
- **Scope:** minimal valuable product driven by the 2026 analysis.

## Decisions (2026-12-28, step 2)

- **Category kinds:** expense, income, savings, transfer; transfers are left out of reports.
- **Rules:** several conditions combined with AND or OR; a condition lists alternative values.
- **Conflicts:** at most one rule may match a transaction; otherwise nothing changes and the
  conflicts are reported.
- **Manual categories:** never overwritten without confirmation (prompt, `--overwrite-manual`,
  or the admin overwrite action).
- **When:** automatically after import and rule changes, plus `make categorize` for a date range.
- **Own account transfers:** detected automatically by account number, before the rules.
- **Starter set:** category tree plus rules for the banks' transaction types.

## Decisions (2026-12-28, step 4)

- **Where:** a page of its own at `/` (login through the admin), not inside the admin.
- **Shape:** columns opening to the right (Finder style); stacked on phones.
- **Top numbers:** income, expenses, savings and left over (income − expenses − savings).
- **Uncategorised:** a separate number, not included in the totals; it lists its transactions.
- **Time ranges:** month and year with arrows, last 3 / 12 months, all time, custom from–to.
- **Extras:** transactions at the deepest level, monthly trend, change vs. previous period,
  share of parent, monthly average.
- **Filter:** none for now (whole household).
- **Refunds:** by sign: money in is income, money out is an expense, whatever the category kind.
- **Essential expenses:** a flag on expense categories, inherited by subcategories. The analysis
  shows essential expenses (minimum income needed) and income − essential ("could be saved").

## Decisions (2026-12-30, step 5)

- **Recurrence:** stored on rules, with an optional override per transaction; a series is a rule's
  transactions, or a counterparty's when marked by hand.
- **Options:** variable, one-off, weekly, monthly, quarterly, half-yearly, yearly, every N months.
- **Variable money:** monthly average per category over the last 12 months (one-offs excluded).
- **Amount:** the last payment, unless the rule has an expected amount.
- **Output:** next 12 months month by month, upcoming payments, monthly reserve, missing payment
  warnings, forecast against actual.
- **Income:** forecast the same way as expenses.
- **Suggestions:** listed with a link to create the rule; nothing is marked automatically.
- **Budgets:** later, built on the forecast.
