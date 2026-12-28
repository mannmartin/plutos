from decimal import Decimal

from django.db import models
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

    @property
    def total(self) -> Decimal:
        """Amount including the bank fee, i.e. the effect on the account balance."""
        return self.amount + self.fee
