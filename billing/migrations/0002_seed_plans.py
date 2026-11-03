from django.db import migrations

from billing.plans import DEFAULT_PLANS, SANDBOX


def seed(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    Subscription = apps.get_model("billing", "Subscription")
    Organization = apps.get_model("tenants", "Organization")
    for data in DEFAULT_PLANS:
        Plan.objects.get_or_create(code=data["code"], defaults={k: v for k, v in data.items() if k != "code"})
    sandbox = Plan.objects.get(code=SANDBOX)
    # Organizations that existed before plans did: put them on Sandbox (they can ask for an upgrade).
    for org in Organization.objects.filter(subscription__isnull=True):
        Subscription.objects.create(organization=org, plan=sandbox, status="active")


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0001_initial"),
        ("tenants", "0001_initial"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
