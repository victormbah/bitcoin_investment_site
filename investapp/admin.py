from django.contrib import admin

from .models import Account, Trade


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ["user", "cash", "btc", "cost_basis", "created_at"]
    search_fields = ["user__username"]
    raw_id_fields = ["user"]


@admin.register(Trade)
class TradeAdmin(admin.ModelAdmin):
    list_display = ["user", "side", "usd", "btc", "price", "created_at"]
    list_filter = ["side"]
    search_fields = ["user__username"]
    raw_id_fields = ["user"]
