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
- [ ] `ledger` app:
  - [x] Bank accounts
  - [ ] Hierarchical categories (e.g. Food → Groceries)
  - [x] Transactions: `Decimal` amount (CZK only), date, counterparty, note, optional member, bank reference ID for deduplication
- [x] Bank statement import (`make import`):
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
- [ ] Detect transfers between own accounts (ČSOB ↔ Air Bank) and exclude them from income/expense
- [ ] Rule-based auto-categorization ("counterparty contains X → category Y") with manual override
- [ ] Django admin for all models (done for households, accounts, statements, transactions)
- [ ] Factories and tests for all models (done except categories); `seed_db` creates the household and members

## 3. Analysis and UI

MVP:

- [ ] 2026 reports: monthly spending by category, income vs. expenses, per-member spending
- [ ] Report views on top of the Django admin (no separate frontend yet)

Deferred until the 2026 analysis shows they are needed:

- [ ] Trends across years
- [ ] Budgets per category with progress tracking
- [ ] Recurring transactions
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
