from django.db import transaction

from tenants.models import Membership, Organization

from .models import User


@transaction.atomic
def register_owner(*, email: str, password: str, organization_data: dict, **user_fields) -> tuple[User, Organization]:
    """Create a user, their organization, and an owner membership in one transaction."""
    user = User.objects.create_user(email=email, password=password, **user_fields)
    organization = Organization(**organization_data)
    organization.full_clean()
    organization.save()
    Membership.objects.create(user=user, organization=organization, role=Membership.Role.OWNER)
    return user, organization
