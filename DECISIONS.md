# Decisions

Product decisions made along the way. Open work is tracked in [GitHub issues](https://github.com/mannmartin/plutos/issues).

**Goal (MVP):** analyse the family's 2026 finances from real bank statements and learn which
features are actually needed along the way. Anything not required for that is deferred.

## 2026-12-27

- **Banks:** ČSOB and Air Bank → import official PDF statements (no CSV available); bank API later if ever.
- **Households:** single household, but every model carries a `household` FK (cheap future-proofing).
- **Members:** each adult has a login; kids are members without a `User`.
- **Frontend:** Django admin plus a few report views for now; decide later.
- **Language:** Czech UI (`cs`), strings translation-ready; code and docs stay in English.
- **Currency:** CZK only.
- **Hosting:** undecided; local development only for now.
- **Scope:** minimal valuable product driven by the 2026 analysis.

## 2026-12-28: step 2

- **Category kinds:** expense, income, savings, transfer; transfers are left out of reports.
- **Rules:** several conditions combined with AND or OR; a condition lists alternative values.
- **Conflicts:** at most one rule may match a transaction; otherwise nothing changes and the
  conflicts are reported.
- **Manual categories:** never overwritten without confirmation (prompt, `--overwrite-manual`,
  or the admin overwrite action).
- **When:** automatically after import and rule changes, plus `make categorize` for a date range.
- **Own account transfers:** detected automatically by account number, before the rules.
- **Starter set:** category tree plus rules for the banks' transaction types.

## 2026-12-28: step 4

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

## 2026-12-30: step 5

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
