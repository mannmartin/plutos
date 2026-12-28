from django.contrib import admin

from .models import Account, Statement, Transaction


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


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = [
        "booking_date",
        "account",
        "transaction_type",
        "counterparty_name",
        "amount",
        "fee",
        "member",
    ]
    list_filter = ["account", "transaction_type", "member"]
    search_fields = [
        "counterparty_name",
        "counterparty_account",
        "description",
        "variable_symbol",
    ]
    date_hierarchy = "booking_date"
    list_select_related = ["account"]
    readonly_fields = ["household", "account", "statement", "position", "bank_reference"]
