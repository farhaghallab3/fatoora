from django.apps import AppConfig


class BillingConfig(AppConfig):
    name = "billing"
    verbose_name = "Plans and usage"

    def ready(self):
        from . import signals  # noqa: F401  (every new organization gets the Sandbox plan)
