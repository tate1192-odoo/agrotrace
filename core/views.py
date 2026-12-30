import csv
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Min, Prefetch, ProtectedError, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import climate as climate_data
from .forms import (
    ApplicationForm, BlockForm, CostForm, CropForm, HarvestForm, LoginForm,
    NormForm, ParcelForm, PlantingForm, RegisterForm,
)
from .models import (
    Application, Block, Cost, Crop, DailyClimate, Harvest, HourlySoilClimate,
    Norm, Parcel, Planting, User, unit_label,
)

def _client_ip(request):
    """Client IP for rate limiting.

    Behind nginx/Cloudflare REMOTE_ADDR is 127.0.0.1 for everyone; only trust
    X-Forwarded-For (first hop) / X-Real-IP when BEHIND_PROXY is enabled so
    direct deployments cannot be bypassed with forged headers.
    """
    if getattr(settings, "BEHIND_PROXY", False):
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded and forwarded.split(",")[0].strip():
            return forwarded.split(",")[0].strip()[:45]
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            return real_ip[:45]
    return request.META.get("REMOTE_ADDR", "")[:45]


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    error = None
    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            phone = form.cleaned_data["phone"]
            rate_key = f"agrotrace:login:{_client_ip(request)}:{phone}"
            attempts = cache.get(rate_key, 0)
            if attempts >= 5:
                error = "Çok fazla başarısız deneme. Lütfen 15 dakika sonra tekrar deneyin."
                return render(request, "core/login.html", {
                    "form": form,
                    "error": error,
                    "next": request.POST.get("next") or request.GET.get("next", ""),
                })
            user = authenticate(request, username=phone, password=form.cleaned_data["password"])
            if user is not None:
                cache.delete(rate_key)
                login(request, user)
                next_url = request.POST.get("next") or ""
                if next_url and url_has_allowed_host_and_scheme(
                    next_url,
                    allowed_hosts={request.get_host()},
                    require_https=request.is_secure(),
                ):
                    return redirect(next_url)
                return redirect("dashboard")
            cache.set(rate_key, attempts + 1, 15 * 60)
            error = "Telefon veya şifre yanlış."
        else:
            error = "Telefon ve şifre zorunlu."
    else:
        form = LoginForm()
    return render(request, "core/login.html", {
        "form": form,
        "error": error,
        "next": request.POST.get("next") or request.GET.get("next", ""),
    })


REGISTER_RATE_LIMIT = 10  # per IP per hour
REGISTER_RATE_WINDOW = 60 * 60


def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    rate_key = f"agrotrace:signup:{_client_ip(request)}"
    error = None
    if request.method == "POST":
        attempts = cache.get(rate_key, 0)
        if attempts >= REGISTER_RATE_LIMIT:
            error = "Çok fazla kayıt denemesi yaptınız. Lütfen bir saat sonra tekrar deneyin."
            return render(request, "core/register.html", {
                "form": RegisterForm(request.POST),
                "error": error,
            }, status=429)
        cache.set(rate_key, attempts + 1, REGISTER_RATE_WINDOW)
        form = RegisterForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    user = User.objects.create_user(
                        phone=form.cleaned_data["phone"],
                        password=form.cleaned_data["password1"],
                        name=form.cleaned_data["name"],
                        is_staff=False,
                        is_superuser=False,
                        is_active=True,
                    )
            except IntegrityError:
                form.add_error("phone", "Bu telefonla kayıtlı bir hesap var. Giriş sayfasından giriş yapabilirsiniz.")
            else:
                login(request, user, backend="django.contrib.auth.backends.ModelBackend")
                messages.success(request, "Hesabınız açıldı. İlk parselinizi ekleyerek başlayabilirsiniz.")
                return redirect("dashboard")
    else:
        form = RegisterForm()
    return render(request, "core/register.html", {"form": form, "error": error})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")


def csrf_failure(request, reason=""):
    """Expired form / stale tab: an understandable page instead of a bare 403."""
    return render(request, "core/csrf.html", {"reason": reason}, status=403)


def _window_station_for(user):
    """Calibrated station matching the user's parcels (most common cell first)."""
    cells = (
        Parcel.objects.filter(user=user)
        .exclude(climate_cell="")
        .values("climate_cell")
        .annotate(total=Count("id"))
        .order_by("-total")
        .values_list("climate_cell", flat=True)
    )
    return climate_data.pick_station(cells)


@login_required
def dashboard(request):
    parcel_stats = Parcel.objects.filter(user=request.user).aggregate(
        parcels=Count("id"),
        total_decares=Sum("decare"),
    )
    plantings = Planting.objects.filter(parcel__user=request.user)
    stats = {
        "parcels": parcel_stats["parcels"],
        "total_decares": round(parcel_stats["total_decares"] or Decimal("0"), 2),
        "plantings": plantings.exclude(status=Planting.Status.CANCELLED).count(),
    }
    window_station = _window_station_for(request.user)
    window = climate_data.climate_window(window_station, 8) if window_station else []
    return render(request, "core/dashboard.html", {
        "stats": stats,
        "plantings": plantings.select_related("parcel", "parcel__locality", "crop")[:5],
        "window": window,
        "window_station": window_station,
        "window_calibration": climate_data.CALIBRATIONS.get(window_station) if window_station else None,
    })


@login_required
def parcels(request):
    qs = Parcel.objects.filter(user=request.user).select_related("block", "locality", "aspect", "water")
    return render(request, "core/parcels.html", {
        "parcels": qs,
        "total_decares": round(sum(p.decare or 0 for p in qs), 2),
    })


@login_required
def parcel_form(request, pk=None):
    """Create a parcel or edit one of the signed-in user's parcels."""
    parcel = get_object_or_404(Parcel, pk=pk, user=request.user) if pk else None
    if request.method == "POST":
        form = ParcelForm(request.POST, instance=parcel, user=request.user)
        if form.is_valid():
            saved = form.save(commit=False)
            saved.user = request.user
            saved.save()
            messages.success(request, f"Parsel kaydedildi: {saved.cadastral_no} · {saved.locality or '—'} ({_decare_text(saved.decare)} dekar)")
            return redirect("parcels")
    else:
        form = ParcelForm(instance=parcel, user=request.user)
    return render(request, "core/parcel_form.html", {"form": form, "parcel": parcel})


@login_required
def crops(request):
    qs = (
        Crop.objects.all()
        .annotate(
            planting_count=Count(
                "plantings",
                filter=Q(plantings__parcel__user=request.user),
                distinct=True,
            ),
            norm_count=Count(
                "norms",
                filter=Q(norms__user=request.user),
                distinct=True,
            ),
        )
        .order_by("name")
    )
    return render(request, "core/crop_list.html", {
        "crops": qs,
        "can_manage_crops": request.user.is_staff,
    })


@login_required
def crop_form(request, pk=None):
    if not request.user.is_staff:
        raise PermissionDenied("Ürün kataloğunu yalnızca yöneticiler düzenleyebilir.")
    crop = get_object_or_404(Crop, pk=pk) if pk else None
    if request.method == "POST":
        form = CropForm(request.POST, instance=crop, user=request.user)
        if form.is_valid():
            saved = form.save()
            messages.success(request, f"Ürün kaydedildi: {saved.name}")
            return redirect("crops")
    else:
        form = CropForm(instance=crop, user=request.user)
    return render(request, "core/crop_form.html", {"form": form, "crop": crop})


@login_required
@require_POST
def crop_delete(request, pk):
    if not request.user.is_staff:
        raise PermissionDenied("Ürün kataloğunu yalnızca yöneticiler düzenleyebilir.")
    crop = get_object_or_404(Crop, pk=pk)
    if crop.plantings.exists() or crop.norms.exists():
        messages.error(request, f"“{crop.name}” ekim veya norm kayıtlarında kullanılıyor; silinemez.")
    else:
        name = crop.name
        crop.delete()
        messages.success(request, f"Ürün silindi: {name}")
    return redirect("crops")


@login_required
def blocks(request):
    qs = (
        Block.objects.filter(user=request.user)
        .annotate(parcel_count=Count("parcels"))
        .order_by("name")
    )
    return render(request, "core/block_list.html", {"blocks": qs})


@login_required
def block_form(request, pk=None):
    block = get_object_or_404(Block, pk=pk, user=request.user) if pk else None
    if request.method == "POST":
        form = BlockForm(request.POST, instance=block, user=request.user)
        if form.is_valid():
            saved = form.save(commit=False)
            saved.user = request.user
            saved.save()
            messages.success(request, f"Blok kaydedildi: {saved.name}")
            return redirect("blocks")
    else:
        form = BlockForm(instance=block, user=request.user)
    return render(request, "core/block_form.html", {"form": form, "block": block})


@login_required
@require_POST
def block_delete(request, pk):
    block = get_object_or_404(Block, pk=pk, user=request.user)
    name = block.name
    block.delete()
    messages.success(request, f"Blok silindi: {name} (parseller bloksuz kaldı)")
    return redirect("blocks")


@login_required
def order_list(request):
    norm_years = Norm.objects.filter(user=request.user).values_list("year", flat=True)
    planting_years = Planting.objects.filter(parcel__user=request.user).values_list("year", flat=True)
    years = sorted(set(norm_years) | set(planting_years), reverse=True)
    selected = None
    year = request.GET.get("year")
    if year and str(year).isdigit() and int(year) in years:
        selected = int(year)
    if selected is None and years:
        selected = years[0]

    rows = []
    if selected is not None:
        plantings_by_crop = defaultdict(list)
        plantings = (
            Planting.objects.filter(parcel__user=request.user, year=selected)
            .exclude(status=Planting.Status.CANCELLED)
            .select_related("parcel", "crop")
        )
        for planting in plantings:
            plantings_by_crop[planting.crop_id].append(planting)

        norms = (
            Norm.objects.filter(user=request.user, year=selected)
            .select_related("crop", "product")
            .order_by("crop__name", "product__kind", "product__name", "date")
        )
        for norm in norms:
            crop_plantings = plantings_by_crop.get(norm.crop_id, [])
            decares = sum(
                (p.parcel.decare or Decimal("0") for p in crop_plantings),
                Decimal("0"),
            )
            if decares <= 0:
                continue
            quantity = decares * (norm.rate_per_da or Decimal("0"))
            unit_price = norm.unit_price or Decimal("0")
            rows.append({
                "crop": norm.crop,
                "kind": norm.product.get_kind_display(),
                "item": norm.product.name,
                "unit": unit_label(norm.unit or norm.product.default_unit),
                "parcel_count": len(crop_plantings),
                "decares": decares.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                "quantity": quantity.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP),
                "unit_price": norm.unit_price,
                "amount": (quantity * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            })
    return render(request, "core/order_list.html", {
        "years": years,
        "selected": selected,
        "rows": rows,
        "total_amount": sum((r["amount"] for r in rows), Decimal("0.00")),
    })


def _date(value):
    return value.strftime("%d.%m.%Y") if value else ""


def _unit(value):
    return unit_label(value)


RECORD_KINDS = {
    "planting": {
        "plural": "Ekimler",
        "singular": "Ekim",
        "model": Planting,
        "form": PlantingForm,
        "list": lambda user: Planting.objects.filter(parcel__user=user).select_related("parcel", "parcel__locality", "crop").prefetch_related("fertilizers").order_by("-year", "parcel__cadastral_no"),
        "lookup": lambda user: {"parcel__user": user},
        "columns": [
            ("Yıl", lambda o: o.year, True, "int"),
            ("Parsel", lambda o: f"{o.parcel.cadastral_no} · {o.parcel.locality}", False, "text"),
            ("Ürün", lambda o: o.crop, False, "text"),
            ("Dekar", lambda o: o.parcel.decare, True, "area"),
            ("Ekim Tarihi", lambda o: _date(o.planted_on), False, "text"),
            ("Hasat Tarihi", lambda o: _date(o.harvested_on), False, "text"),
            ("Durum", lambda o: o.get_status_display(), False, "text"),
        ],
    },
    "norm": {
        "plural": "Normlar",
        "singular": "Norm",
        "model": Norm,
        "form": NormForm,
        "list": lambda user: Norm.objects.filter(user=user).select_related("crop", "product").order_by("-year", "crop__name", "date", "product__kind", "product__name"),
        "lookup": lambda user: {"user": user},
        "columns": [
            ("Yıl", lambda o: o.year, True, "int"),
            ("Ürün", lambda o: o.crop, False, "text"),
            ("Tarih", lambda o: _date(o.date), False, "text"),
            ("Girdi", lambda o: o.product.name, False, "text"),
            ("Tür", lambda o: o.product.get_kind_display(), False, "text"),
            ("Miktar / Dekar", lambda o: o.rate_per_da, True, "num2"),
            ("Birim", lambda o: _unit(o.unit or o.product.default_unit), False, "text"),
            ("Fiyat", lambda o: o.unit_price, True, "money"),
            ("Not", lambda o: o.note, False, "text"),
        ],
    },
    "application": {
        "plural": "Uygulamalar",
        "singular": "Uygulama",
        "model": Application,
        "form": ApplicationForm,
        "list": lambda user: Application.objects.filter(planting__parcel__user=user).select_related("planting__parcel", "planting__parcel__locality", "planting__crop", "product").order_by("-date", "-id"),
        "lookup": lambda user: {"planting__parcel__user": user},
        "columns": [
            ("Yıl", lambda o: o.planting.year, True, "int"),
            ("Parsel", lambda o: f"{o.planting.parcel.cadastral_no} · {o.planting.parcel.locality}", False, "text"),
            ("Ürün", lambda o: o.planting.crop, False, "text"),
            ("Tarih", lambda o: _date(o.date), False, "text"),
            ("Tür", lambda o: o.product.get_kind_display(), False, "text"),
            ("Girdi", lambda o: o.product.name, False, "text"),
            ("Doz / Dekar", lambda o: o.rate_per_da, True, "num2"),
            ("Miktar", lambda o: o.quantity, True, "num2"),
            ("Birim", lambda o: _unit(o.unit or o.product.default_unit), False, "text"),
            ("Not", lambda o: o.note, False, "text"),
        ],
    },
    "harvest": {
        "plural": "Hasatlar",
        "singular": "Hasat",
        "model": Harvest,
        "form": HarvestForm,
        "list": lambda user: Harvest.objects.filter(planting__parcel__user=user).select_related("planting__parcel", "planting__parcel__locality", "planting__crop").order_by("-date", "-id"),
        "lookup": lambda user: {"planting__parcel__user": user},
        "columns": [
            ("Yıl", lambda o: o.planting.year, True, "int"),
            ("Parsel", lambda o: f"{o.planting.parcel.cadastral_no} · {o.planting.parcel.locality}", False, "text"),
            ("Ürün", lambda o: o.planting.crop, False, "text"),
            ("Tarih", lambda o: _date(o.date), False, "text"),
            ("kg/da", lambda o: o.kg_per_da, True, "num2"),
            ("Toplam kg", lambda o: o.total_kg, True, "num2"),
            ("Nem %", lambda o: o.moisture_pct, True, "num1"),
            ("TL/kg", lambda o: o.price_per_kg, True, "money"),
            ("Gelir", lambda o: o.revenue_try, True, "money"),
            ("Not", lambda o: o.note, False, "text"),
        ],
    },
    "cost": {
        "plural": "Giderler",
        "singular": "Gider",
        "model": Cost,
        "form": CostForm,
        "list": lambda user: Cost.objects.filter(planting__parcel__user=user).select_related("planting__parcel", "planting__parcel__locality", "planting__crop").order_by("-date", "-id"),
        "lookup": lambda user: {"planting__parcel__user": user},
        "columns": [
            ("Yıl", lambda o: o.planting.year, True, "int"),
            ("Parsel", lambda o: f"{o.planting.parcel.cadastral_no} · {o.planting.parcel.locality}", False, "text"),
            ("Ürün", lambda o: o.planting.crop, False, "text"),
            ("Tarih", lambda o: _date(o.date), False, "text"),
            ("Kalem", lambda o: o.item, False, "text"),
            ("Birim", lambda o: o.unit, False, "text"),
            ("Miktar", lambda o: o.quantity, True, "num2"),
            ("Fiyat", lambda o: o.unit_price, True, "money"),
            ("Tutar", lambda o: o.amount_try, True, "money"),
            ("Not", lambda o: o.note, False, "text"),
        ],
    },
}

def _kind_config(kind):
    config = RECORD_KINDS.get(kind)
    if config is None:
        raise Http404("Bilinmeyen kayıt türü")
    return config


def _save_record(config, form, user):
    with transaction.atomic():
        if config["model"] is Norm:
            obj = form.save(commit=False)
            obj.user = user
            obj.save()
        else:
            form.save()


@login_required
def record_list(request, kind):
    config = _kind_config(kind)
    columns = [
        {"label": label, "right": right, "fmt": fmt}
        for label, _, right, fmt in config["columns"]
    ]
    rows = []
    for obj in config["list"](request.user):
        cells = [
            {
                "value": getter(obj) if callable(getter) else getattr(obj, getter),
                "right": right,
                "fmt": fmt,
            }
            for _, getter, right, fmt in config["columns"]
        ]
        rows.append({"pk": obj.pk, "cells": cells})

    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="agrotrace-{kind}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow([column["label"] for column in columns])
        for row in rows:
            writer.writerow([
                "" if cell["value"] is None else cell["value"]
                for cell in row["cells"]
            ])
        return response

    return render(request, "core/record_list.html", {
        "kind": kind,
        "plural": config["plural"],
        "singular": config["singular"],
        "columns": columns,
        "rows": rows,
        "record_kinds": [
            {"kind": key, "plural": value["plural"], "singular": value["singular"]}
            for key, value in RECORD_KINDS.items()
        ],
    })


def _decare_text(value):
    if value is None:
        return ""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _planting_relation_props(form, is_new):
    parcel_decares = {
        str(parcel.pk): _decare_text(parcel.decare)
        for parcel in form.fields["parcel"].queryset
    }
    instance = form.instance
    initial_decare = ""
    if getattr(instance, "parcel_id", None):
        initial_decare = _decare_text(instance.parcel.decare)
    return {
        "parcelDecares": parcel_decares,
        "isNew": is_new,
        "currentYear": timezone.localdate().year,
        "initialYear": None if is_new else instance.year,
        "initialDecare": initial_decare,
    }


def _record_form_context(request, kind, config, form, is_new, related=None):
    return {
        "form": form,
        "kind": kind,
        "singular": config["singular"],
        "plural": config["plural"],
        "is_new": is_new,
        "crop_missing": "crop" in form.fields and not Crop.objects.exists(),
        "can_manage_crops": request.user.is_staff,
        "related": related,
        "planting_relations": _planting_relation_props(form, is_new) if kind == "planting" else None,
    }


@login_required
def record_new(request, kind):
    config = _kind_config(kind)
    instance = config["model"]()
    initial = {}
    if request.method == "GET" and kind in ("application", "harvest", "cost"):
        planting_id = request.GET.get("planting", "")
        if planting_id.isdigit():
            planting = Planting.objects.filter(
                pk=planting_id, parcel__user=request.user
            ).only("pk").first()
            if planting is not None:
                initial["planting"] = planting.pk
    if request.method == "POST":
        form = config["form"](request.POST, instance=instance, user=request.user)
        if form.is_valid():
            _save_record(config, form, request.user)
            messages.success(request, f"{config['singular']} kaydedildi.")
            return redirect("record_list", kind=kind)
    else:
        form = config["form"](instance=instance, user=request.user, initial=initial)
    return render(
        request, "core/record_form.html",
        _record_form_context(request, kind, config, form, True),
    )


@login_required
def record_edit(request, kind, pk):
    config = _kind_config(kind)
    instance = get_object_or_404(config["model"], pk=pk, **config["lookup"](request.user))
    if request.method == "POST":
        form = config["form"](request.POST, instance=instance, user=request.user)
        if form.is_valid():
            _save_record(config, form, request.user)
            messages.success(request, f"{config['singular']} güncellendi.")
            return redirect("record_list", kind=kind)
    else:
        form = config["form"](instance=instance, user=request.user)
    related = None
    if kind == "planting" and instance.pk:
        related = {
            "applications": instance.applications.select_related("product").order_by("-date", "-id"),
            "harvests": instance.harvests.order_by("-date", "-id"),
            "costs": instance.costs.order_by("-id"),
        }
    return render(
        request, "core/record_form.html",
        _record_form_context(request, kind, config, form, False, related=related),
    )


@login_required
@require_POST
def record_delete(request, kind, pk):
    config = _kind_config(kind)
    instance = get_object_or_404(config["model"], pk=pk, **config["lookup"](request.user))
    try:
        with transaction.atomic():
            instance.delete()
    except ProtectedError:
        if kind == "planting":
            counts = instance.related_counts()
            messages.error(
                request,
                "Bu ekime bağlı kayıtlar var "
                f"({counts['applications']} uygulama, {counts['harvests']} hasat, "
                f"{counts['costs']} gider); önce onları silin.",
            )
        else:
            messages.error(
                request,
                f"{config['singular']} başka kayıtlar tarafından kullanıldığı için silinemedi.",
            )
        return redirect("record_list", kind=kind)
    messages.success(request, f"{config['singular']} silindi.")
    return redirect("record_list", kind=kind)


@login_required
def records(request):
    """Old combined table URL now opens the shared record list."""
    return redirect("record_list", kind="planting")


def _api_number(value):
    return float(value) if value is not None else None


@login_required
def api_records(request):
    """Flattened yearly records (planting, application, harvest, cost) as JSON."""
    rows = []
    plantings = (
        Planting.objects.filter(parcel__user=request.user)
        .exclude(status=Planting.Status.CANCELLED)
        .select_related("parcel", "parcel__locality", "crop")
        .prefetch_related(
            Prefetch(
                "applications",
                queryset=Application.objects.select_related("product").order_by("date", "id"),
            ),
            Prefetch("harvests", queryset=Harvest.objects.order_by("date", "id")),
            Prefetch("costs", queryset=Cost.objects.order_by("date", "id")),
            "fertilizers",
        )
        .order_by("-year", "parcel__cadastral_no")
    )
    for p in plantings:
        base = {
            "year": p.year,
            "parcel": p.parcel.cadastral_no,
            "locality": p.parcel.locality.name if p.parcel.locality else "",
            "crop": p.crop.name,
        }
        rows.append({
            **base,
            "kind": "Ekim",
            "date": p.planted_on.isoformat() if p.planted_on else "",
            "item": "",
            "fertilizers": ", ".join(f.name for f in p.fertilizers.all()),
            "decare": _api_number(p.parcel.decare),
            "rate_per_da": None,
            "quantity": None,
            "unit": "",
            "amount_try": None,
            "kg_per_da": None,
            "total_kg": None,
            "moisture_pct": None,
            "status": p.get_status_display(),
            "note": p.note,
        })
        for a in p.applications.all():
            rows.append({
                **base,
                "kind": a.product.get_kind_display(),
                "date": a.date.isoformat() if a.date else "",
                "item": a.product.name,
                "decare": None,
                "rate_per_da": _api_number(a.rate_per_da),
                "quantity": _api_number(a.quantity),
                "unit": a.unit or a.product.default_unit,
                "amount_try": None,
                "kg_per_da": None,
                "total_kg": None,
                "moisture_pct": None,
                "status": "",
                "note": a.note,
            })
        for h in p.harvests.all():
            rows.append({
                **base,
                "kind": "Hasat",
                "date": h.date.isoformat() if h.date else "",
                "item": "",
                "decare": None,
                "rate_per_da": None,
                "quantity": None,
                "unit": "",
                "amount_try": _api_number(h.revenue_try),
                "kg_per_da": _api_number(h.kg_per_da),
                "total_kg": _api_number(h.total_kg),
                "moisture_pct": _api_number(h.moisture_pct),
                "status": "",
                "note": h.note,
            })
        for c in p.costs.all():
            rows.append({
                **base,
                "kind": "Maliyet",
                "date": c.date.isoformat() if c.date else "",
                "item": c.item,
                "decare": None,
                "rate_per_da": None,
                "quantity": _api_number(c.quantity),
                "unit": c.unit,
                "amount_try": _api_number(c.amount_try),
                "kg_per_da": None,
                "total_kg": None,
                "moisture_pct": None,
                "status": "",
                "note": c.note,
            })

    try:
        page = max(1, int(request.GET.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        size = int(request.GET.get("size") or request.GET.get("page_size") or 100)
    except (TypeError, ValueError):
        size = 100
    size = max(1, min(size, 500))
    total = len(rows)
    last_page = max(1, (total + size - 1) // size)
    page = min(page, last_page)
    start = (page - 1) * size
    return JsonResponse({
        "data": rows[start:start + size],
        "page": page,
        "last_page": last_page,
        "total": total,
    })


@login_required
def climate(request):
    stations = list(
        DailyClimate.objects.values("station")
        .annotate(records=Count("id"), first=Min("date"), last=Max("date"))
        .order_by("station")
    )
    station_names = [s["station"] for s in stations]
    station = request.GET.get("station", "")
    if station not in station_names:
        station = climate_data.pick_station(station_names)
        if station is None and station_names:
            station = station_names[0]
    calibration = climate_data.CALIBRATIONS.get(station)
    current = next((row for row in stations if row["station"] == station), None)
    return render(request, "core/climate.html", {
        "stations": stations,
        "station": station,
        "station_info": current,
        "hourly_count": (
            HourlySoilClimate.objects.filter(station=station).count()
            if station else 0
        ),
        "window": climate_data.climate_window(station, 15),
        "calibration": calibration,
        "calibrated_stations": list(climate_data.CALIBRATIONS),
    })
