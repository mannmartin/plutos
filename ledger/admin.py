from django import forms
from django.contrib import admin, messages
from django.db import models
from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from households.models import Household

from .categorization import apply_plan, plan_categories
from .models import Account, Category, CategorySource, Condition, Rule, Statement, Transaction

CONFLICT_EXAMPLES = 5


def recategorize(
    request: HttpRequest,
    household: Household,
    transactions: QuerySet[Transaction] | None = None,
    overwrite_manual: bool = False,
) -> None:
    """Apply the rules and report the outcome as admin messages."""
    plan = plan_categories(household, transactions)
    if plan.conflicts:
        count = len(plan.conflicts)
        examples = "; ".join(str(conflict) for conflict in plan.conflicts[:CONFLICT_EXAMPLES])
        messages.warning(
            request,
            ngettext(
                "%(count)d transaction matches more than one rule, so no categories were "
                "changed. Make the rules more specific: %(examples)s",
                "%(count)d transactions match more than one rule, so no categories were "
                "changed. Make the rules more specific: %(examples)s",
                count,
            )
            % {"count": count, "examples": examples},
        )
        return

    changed = apply_plan(plan, overwrite_manual=overwrite_manual)
    messages.success(
        request,
        ngettext(
            "Category updated for %(count)d transaction.",
            "Categories updated for %(count)d transactions.",
            changed,
        )
        % {"count": changed},
    )
    if plan.manual_overrides and not overwrite_manual:
        count = len(plan.manual_overrides)
        messages.warning(
            request,
            ngettext(
                "%(count)d manually categorised transaction matches a rule with another "
                "category and was kept. Use the action “Apply rules and overwrite manual "
                "categories” to replace it.",
                "%(count)d manually categorised transactions match a rule with another "
                "category and were kept. Use the action “Apply rules and overwrite manual "
                "categories” to replace them.",
                count,
            )
            % {"count": count},
        )


class HouseholdModelAdmin(admin.ModelAdmin):
    """Preselects the (only) household when adding an object."""

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        initial.setdefault("household", str(Household.get_default().pk))
        return initial


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ["number", "name", "bank", "owner"]
    list_filter = ["bank", "owner"]


@admin.register(Statement)
class StatementAdmin(admin.ModelAdmin):
    list_display = [
        "account",
        "number",
        "period_start",
        "period_end",
        "opening_balance",
        "closing_balance",
        "imported_at",
    ]
    list_filter = ["account"]
    date_hierarchy = "period_start"


@admin.register(Category)
class CategoryAdmin(HouseholdModelAdmin):
    list_display = ["__str__", "kind", "own_transfers", "transaction_count"]
    list_filter = ["kind"]
    search_fields = ["name", "parent__name"]
    list_select_related = ["parent"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(transaction_count=Count("transactions"))

    @admin.display(description=_("transactions"), ordering="transaction_count")
    def transaction_count(self, category):
        return category.transaction_count

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "parent":
            kwargs["queryset"] = Category.objects.select_related("parent")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class ConditionInline(admin.TabularInline):
    model = Condition
    extra = 1
    formfield_overrides = {models.TextField: {"widget": forms.Textarea(attrs={"rows": 2})}}


@admin.register(Rule)
class RuleAdmin(HouseholdModelAdmin):
    list_display = ["name", "category", "logic", "enabled", "transaction_count"]
    list_editable = ["enabled"]
    list_filter = ["enabled", "category"]
    search_fields = ["name", "conditions__value"]
    list_select_related = ["category", "category__parent"]
    inlines = [ConditionInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(transaction_count=Count("transactions"))

    @admin.display(description=_("transactions"), ordering="transaction_count")
    def transaction_count(self, rule):
        return rule.transaction_count

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "category":
            kwargs["queryset"] = Category.objects.select_related("parent")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    # Rules are re-applied after every change; conditions are saved with the related objects.
    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        recategorize(request, form.instance.household)

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        recategorize(request, obj.household)

    def delete_queryset(self, request, queryset):
        households = {rule.household for rule in queryset}
        super().delete_queryset(request, queryset)
        for household in households:
            recategorize(request, household)


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = [
        "booking_date",
        "account",
        "transaction_type",
        "counterparty_name",
        "amount",
        "fee",
        "category",
        "member",
    ]
    list_filter = ["account", "category_source", "category", "transaction_type", "member"]
    search_fields = [
        "counterparty_name",
        "counterparty_account",
        "description",
        "variable_symbol",
    ]
    date_hierarchy = "booking_date"
    list_select_related = ["account", "category", "category__parent"]
    readonly_fields = [
        "household",
        "account",
        "statement",
        "position",
        "bank_reference",
        "category_source",
        "rule",
    ]
    actions = ["apply_rules", "apply_rules_overwriting_manual"]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "category":
            kwargs["queryset"] = Category.objects.select_related("parent")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        if "category" in form.changed_data:
            obj.category_source = CategorySource.MANUAL if obj.category else ""
            obj.rule = None
        super().save_model(request, obj, form, change)

    @admin.action(description=_("Apply rules"))
    def apply_rules(self, request: HttpRequest, queryset: QuerySet[Transaction]) -> None:
        for household in Household.objects.filter(transactions__in=queryset).distinct():
            recategorize(request, household, queryset.filter(household=household))

    @admin.action(description=_("Apply rules and overwrite manual categories"))
    def apply_rules_overwriting_manual(
        self, request: HttpRequest, queryset: QuerySet[Transaction]
    ) -> None:
        for household in Household.objects.filter(transactions__in=queryset).distinct():
            recategorize(
                request, household, queryset.filter(household=household), overwrite_manual=True
            )
