from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.db import models
from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from households.models import Household

from .categorization import apply_plan, plan_categories
from .models import (
    Account,
    Category,
    CategoryKind,
    CategorySource,
    Condition,
    ConditionField,
    Operator,
    Recurrence,
    Rule,
    Statement,
    Transaction,
)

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


def condition_for(transaction: Transaction) -> dict[str, str]:
    """A starting condition for a new rule that matches this transaction."""
    if transaction.counterparty_name:
        field, operator, value = (
            ConditionField.COUNTERPARTY_NAME,
            Operator.CONTAINS,
            transaction.counterparty_name,
        )
    elif transaction.counterparty_account:
        field, operator, value = (
            ConditionField.COUNTERPARTY_ACCOUNT,
            Operator.EQUALS,
            transaction.counterparty_account,
        )
    else:
        field, operator, value = (
            ConditionField.TRANSACTION_TYPE,
            Operator.EQUALS,
            transaction.transaction_type,
        )
    return {"field": field, "operator": operator, "value": value}


class CategoryListFilter(admin.RelatedFieldListFilter):
    """Category filter that loads the parent names in the same query."""

    def field_choices(self, field, request, model_admin):
        return [
            (category.pk, str(category)) for category in Category.objects.select_related("parent")
        ]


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
    list_display = [
        "__str__",
        "kind",
        "essential",
        "counts_as_essential",
        "own_transfers",
        "transaction_count",
    ]
    list_editable = ["essential"]
    list_filter = ["kind", "essential"]
    search_fields = ["name", "parent__name"]
    list_select_related = ["parent", "parent__parent"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(transaction_count=Count("transactions"))

    @admin.display(description=_("transactions"), ordering="transaction_count")
    def transaction_count(self, category):
        return category.transaction_count

    @admin.display(description=_("counts as essential"), boolean=True)
    def counts_as_essential(self, category: Category) -> bool | None:
        return category.is_essential if category.kind == CategoryKind.EXPENSE else None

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
    list_display = ["name", "category", "logic", "recurrence", "enabled", "transaction_count"]
    list_editable = ["recurrence", "enabled"]
    list_filter = ["enabled", "recurrence", ("category", CategoryListFilter)]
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

    def source_transaction(self, request) -> Transaction | None:
        """The transaction a new rule is created from (``?from_transaction=<pk>``)."""
        pk = request.GET.get("from_transaction", "")
        return Transaction.objects.filter(pk=pk).first() if pk.isdigit() else None

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        transaction = self.source_transaction(request)
        if transaction is not None:
            initial["household"] = str(transaction.household_id)
            initial["name"] = transaction.counterparty_name or transaction.transaction_type
            if transaction.category_id:
                initial["category"] = str(transaction.category_id)
        return initial

    def get_formset_kwargs(self, request, obj, inline, prefix):
        kwargs = super().get_formset_kwargs(request, obj, inline, prefix)
        transaction = self.source_transaction(request)
        if request.method == "GET" and transaction is not None:
            kwargs["initial"] = [condition_for(transaction)]
        return kwargs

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


class CategorizedFilter(admin.SimpleListFilter):
    title = _("categorised")
    parameter_name = "categorized"

    def lookups(self, request, model_admin):
        return [("yes", _("Yes")), ("no", _("No"))]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(category__isnull=False)
        if self.value() == "no":
            return queryset.filter(category__isnull=True)
        return queryset


class SetCategoryForm(forms.Form):
    def __init__(self, data, transactions: QuerySet[Transaction]):
        super().__init__(data)
        self.fields["category"] = forms.ModelChoiceField(
            Category.objects.filter(household__transactions__in=transactions)
            .distinct()
            .select_related("parent"),
            label=_("category"),
        )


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
        "rule_link",
        "member",
    ]
    list_editable = ["category"]
    list_per_page = 50
    list_filter = [
        CategorizedFilter,
        "category_source",
        "category__kind",
        "recurrence",
        ("category", CategoryListFilter),
        "account",
        "transaction_type",
        "member",
    ]
    search_fields = [
        "counterparty_name",
        "counterparty_account",
        "description",
        "variable_symbol",
    ]
    date_hierarchy = "booking_date"
    list_select_related = ["account", "category", "category__parent", "rule"]
    readonly_fields = [
        "household",
        "account",
        "statement",
        "position",
        "bank_reference",
        "category_source",
        "rule",
    ]
    actions = [
        "set_category",
        "reset_to_rules",
        "apply_rules",
        "apply_rules_overwriting_manual",
        "mark_one_off",
        "reset_recurrence",
    ]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "category":
            kwargs["queryset"] = Category.objects.select_related("parent")
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "category" and formfield is not None:
            # Evaluate the choices once, not for every row of the editable list
            formfield.choices = list(formfield.choices)  # type: ignore[arg-type]
        return formfield

    def save_model(self, request, obj, form, change):
        if "category" in form.changed_data:
            obj.category_source = CategorySource.MANUAL if obj.category else ""
            obj.rule = None
        super().save_model(request, obj, form, change)

    @admin.display(description=_("rule"), ordering="rule__name")
    def rule_link(self, transaction: Transaction) -> str:
        if transaction.rule is not None:
            url = reverse("admin:ledger_rule_change", args=[transaction.rule.pk])
            return format_html('<a href="{}">{}</a>', url, transaction.rule.name)
        if transaction.category_source == CategorySource.TRANSFER:
            return str(transaction.get_category_source_display())
        url = (
            reverse("admin:ledger_rule_add") + "?" + urlencode({"from_transaction": transaction.pk})
        )
        return format_html('<a href="{}">{}</a>', url, _("+ create rule"))

    @admin.action(description=_("Set category"))
    def set_category(self, request: HttpRequest, queryset: QuerySet[Transaction]):
        form = SetCategoryForm(request.POST if "apply" in request.POST else None, queryset)
        if form.is_valid():
            count = queryset.update(
                category=form.cleaned_data["category"],
                category_source=CategorySource.MANUAL,
                rule=None,
            )
            messages.success(
                request,
                ngettext(
                    "Category set for %(count)d transaction.",
                    "Category set for %(count)d transactions.",
                    count,
                )
                % {"count": count},
            )
            return None
        context = {
            **self.admin_site.each_context(request),
            "title": _("Set category"),
            "opts": self.model._meta,
            "form": form,
            "transactions": queryset,
            "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
        }
        return TemplateResponse(request, "admin/ledger/transaction/set_category.html", context)

    @admin.action(description=_("Reset manual categories to rules"))
    def reset_to_rules(self, request: HttpRequest, queryset: QuerySet[Transaction]) -> None:
        queryset.filter(category_source=CategorySource.MANUAL).update(
            category=None, category_source="", rule=None
        )
        self.apply_rules(request, queryset)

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

    @admin.action(description=_("Mark as one-off (left out of the forecast)"))
    def mark_one_off(self, request: HttpRequest, queryset: QuerySet[Transaction]) -> None:
        count = queryset.update(recurrence=Recurrence.ONE_OFF, every_months=None)
        messages.success(
            request,
            ngettext(
                "%(count)d transaction marked as one-off.",
                "%(count)d transactions marked as one-off.",
                count,
            )
            % {"count": count},
        )

    @admin.action(description=_("Reset recurrence to the rule"))
    def reset_recurrence(self, request: HttpRequest, queryset: QuerySet[Transaction]) -> None:
        queryset.update(recurrence="", every_months=None)
