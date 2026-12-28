from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Household(models.Model):
    """A family sharing one ledger. Plutos runs a single household, but data is scoped by it."""

    name = models.CharField(_("name"), max_length=100)

    class Meta:
        verbose_name = _("household")
        verbose_name_plural = _("households")

    def __str__(self) -> str:
        return self.name

    @classmethod
    def get_default(cls) -> "Household":
        """Return the only household, creating it on first use."""
        household = cls.objects.order_by("pk").first()
        if household is None:
            household = cls.objects.create(name=str(_("Household")))
        return household


class Member(models.Model):
    """A family member. Adults log in through a linked user; children have no user."""

    household = models.ForeignKey(
        Household, on_delete=models.CASCADE, related_name="members", verbose_name=_("household")
    )
    name = models.CharField(_("name"), max_length=100)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="member",
        verbose_name=_("user"),
    )

    class Meta:
        verbose_name = _("member")
        verbose_name_plural = _("members")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name
