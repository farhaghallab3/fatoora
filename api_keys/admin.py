from django.contrib import admin

from .models import APIKey


@admin.register(APIKey)
class APIKeyAdmin(admin.ModelAdmin):
    list_display = ["name", "organization", "display_prefix", "mode", "is_active", "last_used_at", "created_at"]
    list_filter = ["mode", "is_active"]
    search_fields = ["name", "prefix", "organization__name"]
    exclude = ["hashed_key"]
    readonly_fields = ["organization", "mode", "prefix", "last_used_at", "created_at"]

    def has_add_permission(self, request):
        # Keys are created through the API so the full key can be shown to the user once.
        return False
