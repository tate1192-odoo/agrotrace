from django.utils import timezone


DEFAULT_THEME = "dark"


def nav(request):
    theme = request.COOKIES.get("theme")
    if theme not in ("dark", "light"):
        theme = DEFAULT_THEME
    return {
        "memberships": getattr(request, "memberships", []),
        "active_farm": getattr(request, "farm", None),
        "today": timezone.localdate(),
        "theme": theme,
    }
