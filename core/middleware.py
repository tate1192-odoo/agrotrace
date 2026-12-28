from .models import Membership


class ActiveFarmMiddleware:
    """Loads the signed-in user's memberships and selected farm onto the request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.farm = None
        request.memberships = []
        if request.user.is_authenticated:
            memberships = list(
                Membership.objects.filter(user=request.user)
                .select_related("farm")
                .order_by("id")  # first membership = default farm
            )
            request.memberships = memberships
            farm_id = request.session.get("farm_id")
            selected = None
            for membership in memberships:
                if str(membership.farm_id) == str(farm_id):
                    selected = membership.farm
                    break
            if selected is None and memberships:
                selected = memberships[0].farm
                request.session["farm_id"] = selected.pk
            request.farm = selected
        return self.get_response(request)
