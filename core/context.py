from django.urls import reverse
from django.utils import timezone


DEFAULT_THEME = "light"

_ICONS = {
    "dashboard": "M3 3h7v7H3z M14 3h7v4h-7z M14 10h7v11h-7z M3 14h7v7H3z",
    "parcel": "M3 5h18v14H3z M3 10h18 M9 5v14",
    "block": "M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z",
    "crop": "M12 21v-8 M12 13c0-4 3-7 7-7 0 4-3 7-7 7z M12 13c0-3-2-5-5-5 0 3 2 5 5 5z",
    "record": "M9 4h6v3H9z M8 5H5v16h14V5h-3 M8 11h8 M8 15h6",
    "order": "M6 2h12v20l-3-2-3 2-3-2-3 2z M9 7h6 M9 11h6",
    "climate": "M6 19h11a4 4 0 0 0 0-8 6 6 0 0 0-11.6-1.5A4.5 4.5 0 0 0 6 19z",
    "admin": "M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z",
}

_PAGE_TITLES = {
    "dashboard": "Panel",
    "parcels": "Parseller",
    "parcel_new": "Yeni parsel",
    "parcel_edit": "Parsel düzenle",
    "blocks": "Bloklar",
    "block_new": "Yeni blok",
    "block_edit": "Blok düzenle",
    "crops": "Ürünler",
    "crop_new": "Yeni ürün",
    "crop_edit": "Ürün düzenle",
    "order_list": "Sipariş listesi",
    "climate": "İklim verisi",
    "records": "Kayıtlar",
}


def _icon(name):
    return _ICONS[name]


def nav(request):
    theme = request.COOKIES.get("theme")
    if theme not in ("dark", "light"):
        theme = DEFAULT_THEME

    match = getattr(request, "resolver_match", None)
    url_name = match.url_name if match else ""
    kind = match.kwargs.get("kind") if match else None
    is_records = url_name in {
        "record_list", "record_new", "record_edit", "record_delete", "records",
    }

    nav_items = []
    nav_groups = []
    page_title = _PAGE_TITLES.get(url_name, "AgroTrace")
    if url_name in {"record_list", "record_new", "record_edit", "record_delete"} and kind:
        from .views import RECORD_KINDS

        config = RECORD_KINDS.get(kind)
        if config:
            page_title = config["plural"] if url_name == "record_list" else (
                f"Yeni {config['singular'].lower()}" if url_name == "record_new" else f"{config['singular']} düzenle"
            )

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
                "active": is_records,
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

        def item(label, url, active, icon):
            return {
                "label": label,
                "url": url,
                "active": active,
                "icon": _icon(icon),
            }

        record_items = [
            ("planting", "Ekimler"),
            ("norm", "Normlar"),
            ("application", "Uygulamalar"),
            ("harvest", "Hasatlar"),
            ("cost", "Maliyetler"),
        ]
        nav_groups = [
            {
                "label": "Panel",
                "items": [
                    item("Panel", reverse("dashboard"), url_name == "dashboard", "dashboard"),
                ],
            },
            {
                "label": "Çiftlik",
                "items": [
                    item("Parseller", reverse("parcels"), url_name in {"parcels", "parcel_new", "parcel_edit"}, "parcel"),
                    item("Bloklar", reverse("blocks"), url_name in {"blocks", "block_new", "block_edit", "block_delete"}, "block"),
                    item("Ürünler", reverse("crops"), url_name in {"crops", "crop_new", "crop_edit"}, "crop"),
                ],
            },
            {
                "label": "Kayıtlar",
                "items": [
                    item(
                        label,
                        reverse("record_list", kwargs={"kind": key}),
                        (is_records and kind == key) or (url_name == "records" and key == "planting"),
                        "record",
                    )
                    for key, label in record_items
                ],
            },
            {
                "label": "Analiz",
                "items": [
                    item("Sipariş listesi", reverse("order_list"), url_name == "order_list", "order"),
                    item("İklim", reverse("climate"), url_name == "climate", "climate"),
                ],
            },
        ]
        if request.user.is_staff:
            nav_groups.append({
                "label": "Sistem",
                "items": [
                    item("Yönetim paneli", reverse("admin:index"), request.path.startswith("/admin/"), "admin"),
                ],
            })

    return {
        "today": timezone.localdate(),
        "theme": theme,
        "nav_items": nav_items,
        "nav_groups": nav_groups,
        "page_title": page_title,
    }
