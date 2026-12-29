from django.urls import reverse
from django.utils import timezone


DEFAULT_THEME = "dark"


def nav(request):
    theme = request.COOKIES.get("theme")
    if theme not in ("dark", "light"):
        theme = DEFAULT_THEME

    match = getattr(request, "resolver_match", None)
    url_name = match.url_name if match else ""
    nav_items = []
    if request.user.is_authenticated:
        nav_items = [
            {
                "label": "Panel",
                "url": reverse("dashboard"),
                "active": url_name == "dashboard",
            },
            {
                "label": "Parseller",
                "url": reverse("parcels"),
                "active": url_name in {"parcels", "parcel_new", "parcel_edit"},
            },
            {
                "label": "Bloklar",
                "url": reverse("blocks"),
                "active": url_name in {"blocks", "block_new", "block_edit", "block_delete"},
            },
            {
                "label": "Ürünler",
                "url": reverse("crops"),
                "active": url_name in {"crops", "crop_new", "crop_edit"},
            },
            {
                "label": "Kayıtlar",
                "url": reverse("record_list", kwargs={"kind": "planting"}),
                "active": url_name
                in {"record_list", "record_new", "record_edit", "record_delete", "records"},
            },
            {
                "label": "Sipariş listesi",
                "url": reverse("order_list"),
                "active": url_name == "order_list",
            },
            {
                "label": "İklim",
                "url": reverse("climate"),
                "active": url_name == "climate",
            },
        ]
        if request.user.is_staff:
            nav_items.append({
                "label": "Yönetim",
                "url": reverse("admin:index"),
                "active": request.path.startswith("/admin/"),
            })

    return {
        "today": timezone.localdate(),
        "theme": theme,
        "nav_items": nav_items,
    }
