import logging
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection
from django.db.models import Count, Max, Min, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import LoginForm, ParcelForm, clean_phone
from .models import DailyClimate, HourlySoilClimate, Norm, Parcel, Planting

logger = logging.getLogger(__name__)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    error = None
    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            phone = clean_phone(form.cleaned_data["phone"])
            user = authenticate(request, username=phone, password=form.cleaned_data["password"])
            if user is not None:
                login(request, user)
                next_url = request.POST.get("next") or ""
                if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                    return redirect(next_url)
                return redirect("dashboard")
            error = "Telefon veya şifre yanlış. Telefonu 5XX XXX XX XX gibi, şifreyi küçük harflerle yaz."
        else:
            error = "Telefon ve şifre zorunlu."
    else:
        form = LoginForm()
    return render(request, "core/login.html", {
        "form": form,
        "error": error,
        "next": request.POST.get("next") or request.GET.get("next", ""),
    })


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")


def csrf_failure(request, reason=""):
    """Expired form / stale tab: an understandable page instead of a bare 403."""
    return render(request, "core/csrf.html", {"reason": reason}, status=403)


def _climate_window_summary(limit=8):
    """Last N harvest years from the v_climate_window view (merkez station, calibrated)."""
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT year, rain_mm, kg_da_equivalent, spring_mm, autumn_mm, winter_mm, early_summer_mm, gdd5_apr_jun, hot_days "
                "FROM v_climate_window ORDER BY year DESC LIMIT %s",
                [limit],
            )
            columns = [c[0] for c in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]
    except DatabaseError:
        logger.exception("v_climate_window could not be read")
        return []


@login_required
def dashboard(request):
    parcels = Parcel.objects.filter(user=request.user)
    fields = parcels.filter(kind=Parcel.Kind.FIELD)
    plantings = Planting.objects.filter(parcel__user=request.user)
    stats = {
        "parcels": parcels.count(),
        "fields": fields.count(),
        "field_decares": round(fields.aggregate(t=Sum("decare"))["t"] or 0, 2),
        "meadow_decares": round(parcels.filter(kind=Parcel.Kind.MEADOW).aggregate(t=Sum("decare"))["t"] or 0, 2),
        "meadows": parcels.filter(kind=Parcel.Kind.MEADOW).count(),
        "plantings": plantings.exclude(status=Planting.Status.CANCELLED).count(),
    }
    return render(request, "core/dashboard.html", {
        "stats": stats,
        "plantings": plantings.select_related("parcel")[:5],
        "window": _climate_window_summary(8),
    })


@login_required
def parcels(request):
    qs = Parcel.objects.filter(user=request.user).select_related("block")
    kind = request.GET.get("kind")
    if kind in dict(Parcel.Kind.choices):
        qs = qs.filter(kind=kind)
    return render(request, "core/parcels.html", {
        "parcels": qs,
        "kind": kind or "",
        "kinds": Parcel.Kind.choices,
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
            messages.success(request, f"Parsel kaydedildi: {saved.cadastral_no} · {saved.locality or '—'} ({saved.decare or 0} dönüm)")
            return redirect("parcels")
    else:
        form = ParcelForm(instance=parcel, user=request.user)
    return render(request, "core/parcel_form.html", {"form": form, "parcel": parcel})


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
            .select_related("parcel")
        )
        for planting in plantings:
            plantings_by_crop[planting.crop].append(planting)

        norms = Norm.objects.filter(user=request.user, year=selected).order_by("crop", "kind", "item")
        for norm in norms:
            crop_plantings = plantings_by_crop.get(norm.crop, [])
            decares = sum(
                p.decare if p.decare is not None else (p.parcel.decare or 0)
                for p in crop_plantings
            )
            if decares <= 0:
                continue
            quantity = decares * (norm.rate_kg_da or 0)
            unit_price = norm.unit_price or Decimal("0")
            amount = (Decimal(str(quantity)) * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rows.append({
                "crop": norm.crop,
                "kind": norm.get_kind_display(),
                "item": norm.item,
                "parcel_count": len(crop_plantings),
                "decares": round(decares, 2),
                "quantity": round(quantity, 1),
                "unit_price": norm.unit_price,
                "amount": amount,
            })
    return render(request, "core/order_list.html", {
        "years": years,
        "selected": selected,
        "rows": rows,
        "total_amount": sum((r["amount"] for r in rows), Decimal("0.00")),
    })


@login_required
def records(request):
    return render(request, "core/records.html")


@login_required
def api_records(request):
    """Flattened yearly records (planting, application, harvest, cost) as JSON for the table."""
    rows = []
    plantings = (
        Planting.objects.filter(parcel__user=request.user)
        .select_related("parcel")
        .prefetch_related("applications", "harvests", "costs")
        .order_by("-year", "parcel__cadastral_no")
    )
    for p in plantings:
        base = {
            "year": p.year,
            "parcel": p.parcel.cadastral_no,
            "locality": p.parcel.locality,
            "crop": p.crop,
        }
        rows.append({
            **base,
            "kind": "Ekim",
            "date": p.planted_on.isoformat() if p.planted_on else "",
            "item": p.variety,
            "decare": p.decare if p.decare is not None else p.parcel.decare,
            "rate_kg_da": None,
            "quantity_kg": None,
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
                "kind": a.get_kind_display(),
                "date": a.date.isoformat() if a.date else "",
                "item": a.item,
                "decare": None,
                "rate_kg_da": a.rate_kg_da,
                "quantity_kg": a.quantity_kg,
                "amount_try": float(a.amount_try) if a.amount_try is not None else None,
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
                "rate_kg_da": None,
                "quantity_kg": None,
                "amount_try": float(h.revenue_try) if h.revenue_try is not None else None,
                "kg_per_da": h.kg_per_da,
                "total_kg": h.total_kg,
                "moisture_pct": h.moisture_pct,
                "status": "",
                "note": h.note,
            })
        for c in p.costs.all():
            rows.append({
                **base,
                "kind": "Maliyet",
                "date": "",
                "item": c.item,
                "decare": None,
                "rate_kg_da": None,
                "quantity_kg": c.quantity,
                "amount_try": float(c.amount_try) if c.amount_try is not None else None,
                "kg_per_da": None,
                "total_kg": None,
                "moisture_pct": None,
                "status": "",
                "note": c.note,
            })
    return JsonResponse({"data": rows})


@login_required
def climate(request):
    stations = list(
        DailyClimate.objects.values("station")
        .annotate(records=Count("id"), first=Min("date"), last=Max("date"))
        .order_by("station")
    )
    return render(request, "core/climate.html", {
        "stations": stations,
        "hourly_count": HourlySoilClimate.objects.count(),
        "window": _climate_window_summary(15),
    })
