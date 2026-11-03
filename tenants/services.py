from .models import Membership

ORGANIZATION_HEADER = "HTTP_X_ORGANIZATION_ID"


def resolve_membership(user, requested_org_id: str | None = None) -> Membership | None:
    """Pick the membership a dashboard user is acting through.

    Users who belong to several organizations choose one with the X-Organization-ID header;
    otherwise their oldest active membership is used.
    """
    memberships = Membership.objects.select_related("organization").filter(
        user=user, organization__is_active=True
    )
    if requested_org_id:
        if not str(requested_org_id).isdigit():
            return None
        return memberships.filter(organization_id=int(requested_org_id)).first()
    return memberships.order_by("created_at").first()
