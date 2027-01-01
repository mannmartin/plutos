from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Coalesce
from django.utils.translation import gettext_lazy as _

from households.models import Household, Member


class Bank(models.TextChoices):
    CSOB = "csob", "ČSOB"
    AIR_BANK = "airbank", "Air Bank"


class Account(models.Model):
    """A bank account; created automatically when its first statement is imported."""

    household = models.ForeignKey(
        Household, on_delete=models.CASCADE, related_name="accounts", verbose_name=_("household")
    )
    bank = models.CharField(_("bank"), max_length=20, choices=Bank.choices)
    number = models.CharField(_("account number"), max_length=30)
    name = models.CharField(_("name"), max_length=100, blank=True)
    iban = models.CharField("IBAN", max_length=34, blank=True)
    owner = models.ForeignKey(
        Member,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accounts",
        verbose_name=_("owner"),
    )

    class Meta:
        verbose_name = _("account")
        verbose_name_plural = _("accounts")
        ordering = ["bank", "number"]
        constraints = [
            models.UniqueConstraint(fields=["household", "number"], name="unique_account_number")
        ]

    def __str__(self) -> str:
        return f"{self.name or self.get_bank_display()} ({self.number})"


class Statement(models.Model):
    """One imported bank statement; at most one per account and period."""

    account = models.ForeignKey(
        Account, on_delete=models.CASCADE, related_name="statements", verbose_name=_("account")
    )
    number = models.CharField(_("statement number"), max_length=20)
    period_start = models.DateField(_("period start"))
    period_end = models.DateField(_("period end"))
    opening_balance = models.DecimalField(_("opening balance"), max_digits=12, decimal_places=2)
    closing_balance = models.DecimalField(_("closing balance"), max_digits=12, decimal_places=2)
    source_file = models.CharField(_("source file"), max_length=255)
    sha256 = models.CharField(_("SHA-256"), max_length=64)
    imported_at = models.DateTimeField(_("imported at"), auto_now_add=True)

    class Meta:
        verbose_name = _("statement")
        verbose_name_plural = _("statements")
        ordering = ["account", "-period_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "period_start", "period_end"], name="unique_statement_period"
            )
        ]

    def __str__(self) -> str:
        return f"{self.account} {self.period_start:%Y-%m}"


class CategoryKind(models.TextChoices):
    EXPENSE = "expense", _("expense")
    INCOME = "income", _("income")
    SAVINGS = "savings", _("savings")
    TRANSFER = "transfer", _("transfer")


class Category(models.Model):
    """A node in the household's category tree, e.g. Food › Groceries."""

    household = models.ForeignKey(
        Household, on_delete=models.CASCADE, related_name="categories", verbose_name=_("household")
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
        verbose_name=_("parent category"),
    )
    name = models.CharField(_("name"), max_length=100)
    kind = models.CharField(
        _("kind"),
        max_length=20,
        choices=CategoryKind.choices,
        default=CategoryKind.EXPENSE,
        help_text=_("Reports add up categories by kind; transfers are left out."),
    )
    own_transfers = models.BooleanField(
        _("own account transfers"),
        default=False,
        help_text=_("Assigned automatically to transfers between the household's own accounts."),
    )
    essential = models.BooleanField(
        _("essential"),
        default=False,
        help_text=_(
            "Expenses that have to be paid every year, such as housing, energy, groceries or "
            "insurance. Their sum is the minimum income the household needs. Subcategories of "
            "an essential category are essential too."
        ),
    )

    class Meta:
        verbose_name = _("category")
        verbose_name_plural = _("categories")
        # Children follow their parent (two levels deep in practice)
        ordering = [
            Coalesce(F("parent__name"), F("name")).asc(),
            F("parent").asc(nulls_first=True),
            "name",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["household", "parent", "name"],
                nulls_distinct=False,
                name="unique_category_name",
            ),
            models.UniqueConstraint(
                fields=["household"],
                condition=Q(own_transfers=True),
                name="unique_own_transfers_category",
                violation_error_message=_("Only one category can hold own account transfers."),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.parent} › {self.name}" if self.parent_id else self.name

    @property
    def is_essential(self) -> bool:
        """Essential itself or through one of its ancestors."""
        return self.essential or (self.parent is not None and self.parent.is_essential)

    def clean(self) -> None:
        if self.essential and self.kind != CategoryKind.EXPENSE:
            raise ValidationError({"essential": _("Only expense categories can be essential.")})
        if self.parent is None:
            return
        if self.parent.household_id != self.household_id:
            raise ValidationError({"parent": _("The parent belongs to another household.")})
        if self.parent.kind != self.kind:
            raise ValidationError({"kind": _("A category must have the same kind as its parent.")})
        ancestor: Category | None = self.parent
        while ancestor is not None:
            if ancestor.pk == self.pk:
                raise ValidationError({"parent": _("A category cannot be its own ancestor.")})
            ancestor = ancestor.parent


class Tag(models.Model):
    """A label across categories, e.g. "Christmas 2026" on gifts, food and decorations."""

    household = models.ForeignKey(
        Household, on_delete=models.CASCADE, related_name="tags", verbose_name=_("household")
    )
    name = models.CharField(_("name"), max_length=100)

    class Meta:
        verbose_name = _("tag")
        verbose_name_plural = _("tags")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["household", "name"], name="unique_tag_name")
        ]

    def __str__(self) -> str:
        return self.name


class Recurrence(models.TextChoices):
    """How often a payment recurs; the forecast projects the scheduled ones."""

    VARIABLE = "variable", _("variable")
    ONE_OFF = "one_off", _("one-off")
    WEEKLY = "weekly", _("weekly")
    MONTHLY = "monthly", _("monthly")
    QUARTERLY = "quarterly", _("quarterly")
    HALF_YEARLY = "half_yearly", _("half-yearly")
    YEARLY = "yearly", _("yearly")
    EVERY_N_MONTHS = "months", _("every N months")


RECURRENCE_MONTHS = {
    Recurrence.MONTHLY: 1,
    Recurrence.QUARTERLY: 3,
    Recurrence.HALF_YEARLY: 6,
    Recurrence.YEARLY: 12,
}


def every_months_field() -> models.PositiveSmallIntegerField:
    return models.PositiveSmallIntegerField(
        _("every … months"),
        null=True,
        blank=True,
        help_text=_("Only for “every N months”."),
    )


def clean_recurrence(instance: "Rule | Transaction") -> None:
    if instance.recurrence != Recurrence.EVERY_N_MONTHS:
        instance.every_months = None
    elif not instance.every_months:
        raise ValidationError({"every_months": _("Enter after how many months it recurs.")})


class Rule(models.Model):
    """Assigns its category to every transaction that matches its conditions."""

    class Logic(models.TextChoices):
        ALL = "all", _("all conditions (AND)")
        ANY = "any", _("any condition (OR)")

    household = models.ForeignKey(
        Household, on_delete=models.CASCADE, related_name="rules", verbose_name=_("household")
    )
    name = models.CharField(_("name"), max_length=100)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="rules", verbose_name=_("category")
    )
    logic = models.CharField(_("match"), max_length=3, choices=Logic.choices, default=Logic.ALL)
    enabled = models.BooleanField(_("enabled"), default=True)
    recurrence = models.CharField(
        _("recurrence"),
        max_length=20,
        choices=Recurrence.choices,
        default=Recurrence.VARIABLE,
        help_text=_(
            "Scheduled payments are projected into the forecast from their last date; variable "
            "ones by their monthly average; one-offs are left out."
        ),
    )
    every_months = every_months_field()
    expected_amount = models.DecimalField(
        _("expected amount"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Amount of the next payment, without a sign. Empty: the last amount paid."),
    )
    tags = models.ManyToManyField(
        Tag,
        blank=True,
        related_name="rules",
        verbose_name=_("tags"),
        help_text=_("Added to every transaction this rule categorises."),
    )

    class Meta:
        verbose_name = _("rule")
        verbose_name_plural = _("rules")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["household", "name"], name="unique_rule_name")
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        clean_recurrence(self)


class ConditionField(models.TextChoices):
    TEXT = "text", _("any text (counterparty or description)")
    COUNTERPARTY_NAME = "counterparty_name", _("counterparty")
    COUNTERPARTY_ACCOUNT = "counterparty_account", _("counterparty account")
    DESCRIPTION = "description", _("description")
    TRANSACTION_TYPE = "transaction_type", _("type")
    VARIABLE_SYMBOL = "variable_symbol", _("variable symbol")
    CARD_HOLDER = "card_holder", _("card holder")
    ACCOUNT = "account", _("account")
    AMOUNT = "amount", _("amount")


class Operator(models.TextChoices):
    CONTAINS = "contains", _("contains")
    EQUALS = "equals", _("equals")
    REGEX = "regex", _("matches regular expression")
    LESS_THAN = "lt", _("is less than")
    GREATER_THAN = "gt", _("is greater than")


class Condition(models.Model):
    """One test of a rule, e.g. "counterparty contains Albert"."""

    rule = models.ForeignKey(
        Rule, on_delete=models.CASCADE, related_name="conditions", verbose_name=_("rule")
    )
    field = models.CharField(_("field"), max_length=30, choices=ConditionField.choices)
    operator = models.CharField(
        _("operator"), max_length=10, choices=Operator.choices, default=Operator.CONTAINS
    )
    value = models.TextField(
        _("value"),
        help_text=_(
            "One value per line; the condition holds if any of them matches. "
            "Text is compared ignoring case and accents; expenses have negative amounts."
        ),
    )
    negate = models.BooleanField(_("not"), default=False)

    class Meta:
        verbose_name = _("condition")
        verbose_name_plural = _("conditions")
        ordering = ["pk"]

    def __str__(self) -> str:
        text = f"{self.get_field_display()} {self.get_operator_display()} {', '.join(self.values)}"
        return _("not: %(condition)s") % {"condition": text} if self.negate else text

    @property
    def values(self) -> list[str]:
        return [line.strip() for line in self.value.splitlines() if line.strip()]

    def clean(self) -> None:
        from .categorization import compile_condition

        try:
            compile_condition(self)
        except ValueError as e:
            raise ValidationError({"value": str(e)}) from e


class CategorySource(models.TextChoices):
    RULE = "rule", _("rule")
    MANUAL = "manual", _("manual")
    TRANSFER = "transfer", _("own account transfer")


class Transaction(models.Model):
    """A single movement on an account, as printed on the bank statement."""

    household = models.ForeignKey(
        Household,
        on_delete=models.CASCADE,
        related_name="transactions",
        verbose_name=_("household"),
    )
    account = models.ForeignKey(
        Account, on_delete=models.CASCADE, related_name="transactions", verbose_name=_("account")
    )
    statement = models.ForeignKey(
        Statement,
        on_delete=models.CASCADE,
        related_name="transactions",
        verbose_name=_("statement"),
    )
    position = models.PositiveIntegerField(_("position"))
    booking_date = models.DateField(_("booking date"))
    value_date = models.DateField(_("value date"), null=True, blank=True)
    amount = models.DecimalField(_("amount"), max_digits=12, decimal_places=2)
    fee = models.DecimalField(_("fee"), max_digits=12, decimal_places=2, default=Decimal("0"))
    transaction_type = models.CharField(_("type"), max_length=100, blank=True)
    counterparty_name = models.CharField(_("counterparty"), max_length=255, blank=True)
    counterparty_account = models.CharField(_("counterparty account"), max_length=40, blank=True)
    variable_symbol = models.CharField(_("variable symbol"), max_length=10, blank=True)
    constant_symbol = models.CharField(_("constant symbol"), max_length=10, blank=True)
    specific_symbol = models.CharField(_("specific symbol"), max_length=10, blank=True)
    card_number = models.CharField(_("card number"), max_length=30, blank=True)
    card_holder = models.CharField(_("card holder"), max_length=100, blank=True)
    description = models.TextField(_("description"), blank=True)
    bank_reference = models.CharField(_("bank reference"), max_length=40)
    member = models.ForeignKey(
        Member,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name=_("member"),
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name=_("category"),
    )
    category_source = models.CharField(
        _("category source"), max_length=10, choices=CategorySource.choices, blank=True
    )
    rule = models.ForeignKey(
        Rule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name=_("rule"),
    )
    recurrence = models.CharField(
        _("recurrence"),
        max_length=20,
        choices=Recurrence.choices,
        blank=True,
        help_text=_("Empty: as set on the rule (variable without a rule)."),
    )
    every_months = every_months_field()
    tags: models.ManyToManyField = models.ManyToManyField(
        Tag,
        through="TransactionTag",
        blank=True,
        related_name="transactions",
        verbose_name=_("tags"),
    )

    class Meta:
        verbose_name = _("transaction")
        verbose_name_plural = _("transactions")
        ordering = ["-booking_date", "statement", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "bank_reference"], name="unique_bank_reference"
            ),
            models.UniqueConstraint(fields=["statement", "position"], name="unique_position"),
        ]
        indexes = [models.Index(fields=["household", "booking_date"])]

    def __str__(self) -> str:
        return f"{self.booking_date} {self.amount} {self.counterparty_name}"

    def clean(self) -> None:
        clean_recurrence(self)

    @property
    def effective_recurrence(self) -> tuple[str, int | None]:
        """The recurrence set on the transaction, else on its rule, else variable."""
        if self.recurrence:
            return self.recurrence, self.every_months
        if self.rule is not None:
            return self.rule.recurrence, self.rule.every_months
        return Recurrence.VARIABLE, None

    @property
    def total(self) -> Decimal:
        """Amount including the bank fee, i.e. the effect on the account balance."""
        return self.amount + self.fee


class TransactionTag(models.Model):
    """A tag on a transaction, set by hand or by the rule that categorised it."""

    transaction = models.ForeignKey(
        Transaction,
        on_delete=models.CASCADE,
        related_name="tag_links",
        verbose_name=_("transaction"),
    )
    tag = models.ForeignKey(
        Tag, on_delete=models.CASCADE, related_name="transaction_links", verbose_name=_("tag")
    )
    rule = models.ForeignKey(
        Rule,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="tag_links",
        verbose_name=_("added by rule"),
    )

    class Meta:
        verbose_name = _("tag")
        verbose_name_plural = _("tags")
        constraints = [
            models.UniqueConstraint(fields=["transaction", "tag"], name="unique_transaction_tag")
        ]

    def __str__(self) -> str:
        return str(self.tag)
