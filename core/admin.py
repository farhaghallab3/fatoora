from django.contrib import admin

from .fields import EncryptedTextField


class HideEncryptedFieldsAdmin(admin.ModelAdmin):
    """ModelAdmin that never renders EncryptedTextField values (shows only whether they are set)."""

    def get_exclude(self, request, obj=None):
        exclude = list(super().get_exclude(request, obj) or [])
        exclude += [f.name for f in self.model._meta.fields if isinstance(f, EncryptedTextField)]
        return exclude
