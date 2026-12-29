import secrets
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import (
    Application, Aspect, Block, Cost, Crop, DailyClimate, Document, Fertilizer,
    Harvest, InputItem, Locality, Measurement, Norm, Parcel, Planting, User,
    WaterSource,
)

DEFAULT_YEAR = 2026

DEMO_USERS = (
    {
        "phone": "5550000000",
        "name": "Demo Yönetici",
        "email": "admin@agrotrace.local",
        "is_staff": True,
        "is_superuser": True,
        "role": "Yönetici",
    },
    {
        "phone": "5550000001",
        "name": "Demo Kullanıcı",
        "email": "kullanici@agrotrace.local",
        "is_staff": False,
        "is_superuser": False,
        "role": "Standart kullanıcı",
    },
)

# Shared crop/fertilizer names stay in sync with the admin catalogues.
DEMO_DATASETS = {
    "5550000000": {
        "aspect": "Kuzeybatı",
        "locality_field": "Pazarsu",
        "locality_meadow": "Köyaltı",
        "block": "Pazarsu",
        "block_direction": "kuzeydoğu",
        "water": "Pazarsu çayı",
        "parcels": (
            {
                "cadastral_no": "900/1",
                "locality": "field",
                "kind": Parcel.Kind.FIELD,
                "decare": "20.00",
                "elevation_m": 1680,
                "slope_pct": 1.2,
                "lat": 39.10,
                "lon": 35.80,
                "water_distance_m": 420,
                "note": "Sulu tarla",
            },
            {
                "cadastral_no": "900/2",
                "locality": "field",
                "kind": Parcel.Kind.FIELD,
                "decare": "20.00",
                "elevation_m": 1682,
                "slope_pct": 1.5,
                "lat": 39.11,
                "lon": 35.81,
                "water_distance_m": 510,
                "note": "Kıraç tarla",
            },
            {
                "cadastral_no": "900/3",
                "locality": "meadow",
                "kind": Parcel.Kind.MEADOW,
                "decare": "10.00",
                "elevation_m": 1690,
                "slope_pct": 2.8,
                "lat": 39.12,
                "lon": 35.79,
                "water_distance_m": 380,
                "note": "Çayır",
            },
        ),
        "crops": (
            {
                "name": "nohut",
                "parcel": "900/1",
                "planted_on": (4, 5),
                "harvested_on": (8, 10),
                "fertilizers": ("DAP", "Amonyum sülfat"),
                "norms": (
                    {"item": "tohum", "kind": Norm.Kind.SEED, "rate": "12", "price": "100", "unit": "kg", "date": (4, 5)},
                    {"item": "DAP", "kind": Norm.Kind.FERTILIZER, "rate": "10", "price": "20", "unit": "kg", "date": (4, 5)},
                    {"item": "Amonyum sülfat", "kind": Norm.Kind.FERTILIZER, "rate": "15", "price": "15", "unit": "kg", "date": (5, 20)},
                ),
                "applications": (
                    {"item": "DAP", "kind": Application.Kind.FERTILIZER, "rate": "10", "date": (4, 5)},
                    {"item": "Amonyum sülfat", "kind": Application.Kind.FERTILIZER, "rate": "15", "date": (5, 20)},
                ),
                "harvest": {"kg_per_da": "180", "moisture_pct": 12.0, "price_per_kg": "32", "note": "Kuru hasat"},
            },
            {
                "name": "buğday",
                "parcel": "900/2",
                "planted_on": (3, 1),
                "harvested_on": (7, 20),
                "fertilizers": ("DAP", "Üre"),
                "norms": (
                    {"item": "tohum", "kind": Norm.Kind.SEED, "rate": "20", "price": "75", "unit": "kg", "date": (3, 1)},
                    {"item": "DAP", "kind": Norm.Kind.FERTILIZER, "rate": "15", "price": "20", "unit": "kg", "date": (3, 1)},
                    {"item": "Üre", "kind": Norm.Kind.FERTILIZER, "rate": "20", "price": "25", "unit": "kg", "date": (4, 10)},
                    {"item": "Çapa", "kind": Norm.Kind.LABOR, "rate": "1", "price": "325", "unit": "da", "date": (4, 20)},
                ),
                "applications": (
                    {"item": "DAP", "kind": Application.Kind.FERTILIZER, "rate": "15", "date": (3, 1)},
                    {"item": "Üre", "kind": Application.Kind.FERTILIZER, "rate": "20", "date": (4, 10)},
                    {"item": "Çapa", "kind": Application.Kind.LABOR, "rate": "1", "date": (4, 20)},
                ),
                "harvest": {"kg_per_da": "420", "moisture_pct": 11.5, "price_per_kg": "12", "note": "Kuru hasat"},
            },
        ),
    },
    "5550000001": {
        "aspect": "Güney",
        "locality_field": "Örnek Tarla",
        "locality_meadow": "Dere Boyu çayır",
        "block": "Kuzey Sırt",
        "block_direction": "kuzey",
        "water": "Örnek Dere",
        "parcels": (
            {
                "cadastral_no": "910/1",
                "locality": "field",
                "kind": Parcel.Kind.FIELD,
                "decare": "24.00",
                "elevation_m": 1003,
                "slope_pct": 2.4,
                "lat": 39.000,
                "lon": 36.000,
                "water_distance_m": 500,
                "note": "Mercimek tarlası",
            },
            {
                "cadastral_no": "910/2",
                "locality": "field",
                "kind": Parcel.Kind.FIELD,
                "decare": "16.00",
                "elevation_m": 1001,
                "slope_pct": 1.5,
                "lat": 39.001,
                "lon": 36.001,
                "water_distance_m": 250,
                "note": "Arpa tarlası",
            },
            {
                "cadastral_no": "910/3",
                "locality": "meadow",
                "kind": Parcel.Kind.MEADOW,
                "decare": "8.00",
                "elevation_m": 990,
                "slope_pct": 3.0,
                "lat": 39.010,
                "lon": 36.010,
                "water_distance_m": 40,
                "note": "Dere boyu çayır",
            },
        ),
        "crops": (
            {
                "name": "mercimek",
                "parcel": "910/1",
                "planted_on": (3, 15),
                "harvested_on": (7, 25),
                "fertilizers": ("DAP", "Amonyum sülfat"),
                "norms": (
                    {"item": "tohum", "kind": Norm.Kind.SEED, "rate": "8", "price": "90", "unit": "kg", "date": (3, 15)},
                    {"item": "DAP", "kind": Norm.Kind.FERTILIZER, "rate": "8", "price": "20", "unit": "kg", "date": (3, 15)},
                    {"item": "Amonyum sülfat", "kind": Norm.Kind.FERTILIZER, "rate": "10", "price": "15", "unit": "kg", "date": (4, 25)},
                ),
                "applications": (
                    {"item": "DAP", "kind": Application.Kind.FERTILIZER, "rate": "8", "date": (3, 15)},
                    {"item": "Amonyum sülfat", "kind": Application.Kind.FERTILIZER, "rate": "10", "date": (4, 25)},
                ),
                "harvest": {"kg_per_da": "140", "moisture_pct": 12.0, "price_per_kg": "28", "note": "Kuru hasat"},
            },
            {
                "name": "arpa",
                "parcel": "910/2",
                "planted_on": (3, 20),
                "harvested_on": (7, 15),
                "fertilizers": ("DAP", "Üre"),
                "norms": (
                    {"item": "tohum", "kind": Norm.Kind.SEED, "rate": "18", "price": "60", "unit": "kg", "date": (3, 20)},
                    {"item": "DAP", "kind": Norm.Kind.FERTILIZER, "rate": "10", "price": "20", "unit": "kg", "date": (3, 20)},
                    {"item": "Üre", "kind": Norm.Kind.FERTILIZER, "rate": "12", "price": "25", "unit": "kg", "date": (4, 15)},
                    {"item": "Çapa", "kind": Norm.Kind.LABOR, "rate": "1", "price": "140", "unit": "da", "date": (4, 28)},
                ),
                "applications": (
                    {"item": "DAP", "kind": Application.Kind.FERTILIZER, "rate": "10", "date": (3, 20)},
                    {"item": "Üre", "kind": Application.Kind.FERTILIZER, "rate": "12", "date": (4, 15)},
                    {"item": "Çapa", "kind": Application.Kind.LABOR, "rate": "1", "date": (4, 28)},
                ),
                "harvest": {"kg_per_da": "380", "moisture_pct": 11.0, "price_per_kg": "11", "note": "Kuru hasat"},
            },
        ),
    },
}


def dec(value):
    return Decimal(str(value))


def q2(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Command(BaseCommand):
    help = "Reset demo users' own data and rebuild two complete, isolated demo farms."

    def add_arguments(self, parser):
        parser.add_argument(
            "--year",
            type=int,
            default=DEFAULT_YEAR,
            help=f"Demo sezon yılı (varsayılan: {DEFAULT_YEAR})",
        )
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="İki demo kullanıcı için de yeni şifre üret.",
        )

    def handle(self, *args, **options):
        year = options["year"]
        if not 1900 <= year <= 2200:
            raise CommandError("--year 1900 ile 2200 arasında olmalıdır.")
        reset = options["reset_password"]
        lines = []
        with transaction.atomic():
            for spec in DEMO_USERS:
                user = self._ensure_user(spec, reset)
                self._cleanup_user_data(user)
                self._build_user_data(user, DEMO_DATASETS[spec["phone"]], year)
                password = getattr(user, "_demo_password", None)
                lines.append((spec, password))

        self._ensure_climate(year)
        self.stdout.write(self.style.SUCCESS(f"Demo hazır ({year})."))
        for spec, password in lines:
            note = f"şifre: {password}" if password else "şifre değiştirilmedi"
            self.stdout.write(f"  {spec['role']} ({spec['phone']}) → {note}")

    def _ensure_user(self, spec, reset):
        user = User.objects.filter(phone=spec["phone"]).first()
        created = user is None
        if created:
            user = User(
                phone=spec["phone"],
                name=spec["name"],
                email=spec["email"],
                is_active=True,
                is_staff=spec["is_staff"],
                is_superuser=spec["is_superuser"],
            )
        else:
            user.name = spec["name"]
            user.email = spec["email"]
            user.is_active = True
            user.is_staff = spec["is_staff"]
            user.is_superuser = spec["is_superuser"]
        if created or reset:
            password = secrets.token_urlsafe(16)
            user.set_password(password)
            user._demo_password = password
        user.save()
        return user

    def _cleanup_user_data(self, user):
        """Remove only this demo user's owned rows, keeping the account/password."""
        plantings = Planting.objects.filter(parcel__user=user)
        Application.objects.filter(planting__in=plantings).delete()
        Harvest.objects.filter(planting__in=plantings).delete()
        Cost.objects.filter(planting__in=plantings).delete()
        plantings.delete()
        Measurement.objects.filter(user=user).delete()
        Document.objects.filter(user=user).delete()
        Parcel.objects.filter(user=user).delete()
        Norm.objects.filter(user=user).delete()
        Block.objects.filter(user=user).delete()
        Locality.objects.filter(user=user).delete()
        WaterSource.objects.filter(user=user).delete()

    def _product(self, name, kind, unit=None):
        clean_name = " ".join((name or "").split())
        product = InputItem.objects.filter(name__iexact=clean_name).first()
        if product is None:
            product = InputItem.objects.create(
                name=clean_name,
                kind=kind,
                default_unit=unit or InputItem.default_unit_for_kind(kind),
            )
        return product

    def _build_user_data(self, user, data, year):
        aspect, _ = Aspect.objects.get_or_create(name=data["aspect"])
        locality_field, _ = Locality.objects.get_or_create(user=user, name=data["locality_field"])
        locality_meadow, _ = Locality.objects.get_or_create(user=user, name=data["locality_meadow"])
        block, _ = Block.objects.get_or_create(
            user=user,
            name=data["block"],
            defaults={"direction": data["block_direction"]},
        )
        water, _ = WaterSource.objects.get_or_create(user=user, name=data["water"])

        parcels = {}
        for row in data["parcels"]:
            parcel = Parcel.objects.create(
                user=user,
                cadastral_no=row["cadastral_no"],
                locality=locality_field if row["locality"] == "field" else locality_meadow,
                block=block if row["kind"] == Parcel.Kind.FIELD else None,
                kind=row["kind"],
                decare=dec(row["decare"]),
                elevation_m=row["elevation_m"],
                slope_pct=row["slope_pct"],
                aspect=aspect,
                lat=row["lat"],
                lon=row["lon"],
                water_distance_m=row["water_distance_m"],
                water=water,
                climate_cell=Parcel.ClimateCell.MERKEZ,
                gdd5_calibrated=1700,
                rain_calibrated_mm=340,
                last_frost="05-15",
                first_frost="10-15",
                frost_free_days=153,
                season_start="05-15",
                season_end="09-25",
                season_days=133,
                source="seed_demo",
                notes=row["note"],
            )
            parcels[parcel.cadastral_no] = parcel

        for crop_data in data["crops"]:
            crop, _ = Crop.objects.get_or_create(name=crop_data["name"])
            parcel = parcels[crop_data["parcel"]]
            decares = parcel.decare
            planted_on = date(year, *crop_data["planted_on"])
            harvested_on = date(year, *crop_data["harvested_on"])
            planting = Planting.objects.create(
                parcel=parcel,
                year=year,
                crop=crop,
                planted_on=planted_on,
                harvested_on=harvested_on,
                status=Planting.Status.HARVESTED,
                note="Demo sezon kaydı",
            )
            planting.fertilizers.set(
                [Fertilizer.objects.get_or_create(name=name)[0] for name in crop_data["fertilizers"]]
            )

            for norm_row in crop_data["norms"]:
                target_quantity = q2(decares * dec(norm_row["rate"]))
                unit_price = dec(norm_row["price"])
                amount = q2(target_quantity * unit_price)
                product = self._product(
                    norm_row["item"], norm_row["kind"], norm_row.get("unit")
                )
                Norm.objects.create(
                    user=user,
                    year=year,
                    crop=crop,
                    date=date(year, *norm_row["date"]),
                    product=product,
                    rate_per_da=dec(norm_row["rate"]),
                    unit=norm_row.get("unit") or product.default_unit,
                    unit_price=unit_price,
                    note="Demo normu",
                )
                Cost.objects.create(
                    planting=planting,
                    date=date(year, *norm_row["date"]),
                    item=norm_row["item"],
                    unit=norm_row["unit"],
                    quantity=target_quantity,
                    unit_price=unit_price,
                    amount_try=amount,
                    note="Demo maliyet",
                )

            for app_row in crop_data["applications"]:
                applied_quantity = q2(decares * dec(app_row["rate"]))
                product = self._product(app_row["item"], app_row["kind"])
                Application.objects.create(
                    planting=planting,
                    date=date(year, *app_row["date"]),
                    product=product,
                    rate_per_da=dec(app_row["rate"]),
                    quantity=applied_quantity,
                    unit=product.default_unit,
                    note="Demo uygulaması",
                )

            harvest_row = crop_data["harvest"]
            kg_per_da = dec(harvest_row["kg_per_da"])
            total_kg = q2(decares * kg_per_da)
            price_per_kg = dec(harvest_row["price_per_kg"])
            Harvest.objects.create(
                planting=planting,
                date=harvested_on,
                kg_per_da=kg_per_da,
                total_kg=total_kg,
                moisture_pct=harvest_row["moisture_pct"],
                price_per_kg=price_per_kg,
                revenue_try=q2(total_kg * price_per_kg),
                note=harvest_row["note"],
            )

    def _ensure_climate(self, year):
        has_window = DailyClimate.objects.filter(
            station="merkez",
            date__gte=date(year - 1, 10, 1),
            date__lte=date(year, 7, 20),
        ).exists()
        if has_window:
            return
        sample_dir = Path(settings.BASE_DIR) / "sample"
        if not list(sample_dir.glob("era5-gunluk-merkez*.csv")):
            return
        call_command(
            "seed_climate",
            data_dir=str(sample_dir),
            stations="merkez",
            daily_only=True,
            stdout=StringIO(),
        )
