import logging
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection
from django.db.models import Count, Max, Min, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import LoginForm, ParcelForm, clean_phone
from .models import DailyClimate, HourlySoilClimate, Membership, Norm, Parcel, Planting, Season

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


@login_required
@require_POST
def select_farm(request):
    farm_id = request.POST.get("farm")
    if farm_id and str(farm_id).isdigit() and Membership.objects.filter(user=request.user, farm_id=int(farm_id)).exists():
        request.session["farm_id"] = int(farm_id)
    return redirect("dashboard")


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
    farm = request.farm
    if farm is None:
        return render(request, "core/empty.html")
    parcels = Parcel.objects.filter(farm=farm)
    fields = parcels.filter(kind=Parcel.Kind.FIELD)
    seasons = Season.objects.filter(farm=farm)
    stats = {
        "parcels": parcels.count(),
        "fields": fields.count(),
        "field_decares": round(fields.aggregate(t=Sum("decare"))["t"] or 0, 2),
        "meadow_decares": round(parcels.filter(kind=Parcel.Kind.MEADOW).aggregate(t=Sum("decare"))["t"] or 0, 2),
        "meadows": parcels.filter(kind=Parcel.Kind.MEADOW).count(),
        "seasons": seasons.count(),
        "plantings": Planting.objects.filter(farm=farm).exclude(status=Planting.Status.CANCELLED).count(),
        "climate_days": DailyClimate.objects.count(),
    }
    return render(request, "core/dashboard.html", {
        "stats": stats,
        "seasons": seasons[:5],
        "window": _climate_window_summary(8),
    })


@login_required
def parcels(request):
    farm = request.farm
    if farm is None:
        return redirect("dashboard")
    qs = Parcel.objects.filter(farm=farm).select_related("block")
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
    """Create a parcel or edit an existing one (only parcels of the active farm)."""
    farm = request.farm
    if farm is None:
        return redirect("dashboard")
    parcel = get_object_or_404(Parcel, pk=pk, farm=farm) if pk else None
    if request.method == "POST":
        form = ParcelForm(request.POST, instance=parcel, farm=farm)
        if form.is_valid():
            saved = form.save(commit=False)
            saved.farm = farm
            saved.save()
            messages.success(request, f"Parsel kaydedildi: {saved.cadastral_no} · {saved.locality or '—'} ({saved.decare or 0} dönüm)")
            return redirect("parcels")
    else:
        form = ParcelForm(instance=parcel, farm=farm)
    return render(request, "core/parcel_form.html", {"form": form, "parcel": parcel})


@login_required
def order_list(request):
    farm = request.farm
    if farm is None:
        return redirect("dashboard")
    seasons = list(Season.objects.filter(farm=farm))
    selected = None
    season_id = request.GET.get("season")
    if season_id and str(season_id).isdigit():
        selected = next((s for s in seasons if s.pk == int(season_id)), None)
    if selected is None and seasons:
        selected = seasons[0]

    rows = []
    if selected is not None:
        norms = (
            Norm.objects.filter(farm=farm, season=selected)
            .select_related("season")
            .order_by("crop", "kind", "item")
        )
        for norm in norms:
            plantings = list(
                Planting.objects.filter(farm=farm, season=selected, crop=norm.crop)
                .exclude(status=Planting.Status.CANCELLED)
                .select_related("parcel")
            )
            decares = sum((p.parcel.decare or 0) for p in plantings)
            if decares <= 0:
                continue
            quantity = decares * (norm.rate_kg_da or 0)
            unit_price = norm.unit_price or Decimal("0")
            amount = (Decimal(str(quantity)) * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rows.append({
                "crop": norm.crop,
                "kind": norm.get_kind_display(),
                "item": norm.item,
                "parcel_count": len(plantings),
                "decares": round(decares, 2),
                "quantity": round(quantity, 1),
                "unit_price": norm.unit_price,
                "amount": amount,
            })
    return render(request, "core/order_list.html", {
        "seasons": seasons,
        "selected": selected,
        "rows": rows,
        "total_amount": sum((r["amount"] for r in rows), Decimal("0.00")),
    })


@login_required
def climate(request):
    farm = request.farm
    if farm is None:
        return redirect("dashboard")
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
