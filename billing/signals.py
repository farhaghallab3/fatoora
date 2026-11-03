from django.db.models.signals import post_save
from django.dispatch import receiver

from tenants.models import Organization

from .models import Subscription
from .services import sandbox_plan


@receiver(post_save, sender=Organization, dispatch_uid="billing_default_subscription")
def create_default_subscription(sender, instance, created, raw=False, **kwargs):
    """Every new organization starts on the free Sandbox plan."""
    if created and not raw:
        Subscription.objects.get_or_create(organization=instance, defaults={"plan": sandbox_plan(), "status": Subscription.Status.ACTIVE})
