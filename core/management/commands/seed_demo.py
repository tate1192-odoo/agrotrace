import os

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import (
    Application, Aspect, Block, Crop, Fertilizer, Harvest, Locality, Norm, Parcel,
    Planting, User,
)


DEFAULT_DEMO_PASSWORD = "agrotrace2026"


class Command(BaseCommand):
    help = "Create the prototype user and demo parcel/year/norm data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="Reset the demo user password (DEMO_PASSWORD env, default agrotrace2026).",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        user, created = User.objects.get_or_create(
            phone="5550000000",
            defaults={"name": "Örnek Kullanıcı", "email": "", "is_staff": True, "is_superuser": True},
        )
        generated_password = None
        if created or options["reset_password"]:
            generated_password = os.environ.get("DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD
            user.set_password(generated_password)
            user.save(update_fields=["password"])

        block, _ = Block.objects.get_or_create(user=user, name="Pazarsu")
        locality, _ = Locality.objects.get_or_create(user=user, name="Pazarsu")
        aspect, _ = Aspect.objects.get_or_create(name="KD")
        nohut, _ = Crop.objects.get_or_create(name="nohut")
        dap, _ = Fertilizer.objects.get_or_create(name="DAP")
        p1, _ = Parcel.objects.get_or_create(
            user=user, cadastral_no="900/1",
            defaults={"locality": locality, "block": block, "kind": Parcel.Kind.FIELD, "decare": 30.0, "elevation_m": 1680, "slope_pct": 1.2, "aspect": aspect, "climate_cell": Parcel.ClimateCell.MERKEZ},
        )
        p2, _ = Parcel.objects.get_or_create(
            user=user, cadastral_no="900/2",
            defaults={"locality": locality, "block": block, "kind": Parcel.Kind.FIELD, "decare": 20.0, "elevation_m": 1682, "slope_pct": 1.5, "aspect": aspect, "climate_cell": Parcel.ClimateCell.MERKEZ},
        )
        for parcel in (p1, p2):
            planting, _ = Planting.objects.get_or_create(
                parcel=parcel, year=2027, crop=nohut,
                defaults={"status": Planting.Status.PLAN, "decare": parcel.decare, "note": "Sadece demo"},
            )
            planting.fertilizers.add(dap)
        norms = [
            ("tohum", Norm.Kind.SEED, 12.0, 100),
            ("DAP", Norm.Kind.FERTILIZER, 10.0, 20),
            ("Amonyum sülfat", Norm.Kind.FERTILIZER, 15.0, 15),
        ]
        for item, kind, rate, price in norms:
            Norm.objects.get_or_create(
                user=user, year=2027, crop=nohut, item=item,
                defaults={"kind": kind, "rate_kg_da": rate, "unit_price": price, "note": "Demo değeri"},
            )
        first_planting = Planting.objects.filter(parcel=p1, year=2027, crop=nohut).first()
        if first_planting:
            Application.objects.get_or_create(
                planting=first_planting, item="DAP",
                defaults={"date": "2027-04-10", "kind": Application.Kind.FERTILIZER, "rate_kg_da": 10, "quantity_kg": 300, "amount_try": 6000, "note": "Demo değeri"},
            )
            Harvest.objects.get_or_create(
                planting=first_planting,
                defaults={"date": "2027-08-01", "kg_per_da": 180, "total_kg": 5400, "price_per_kg": 30, "revenue_try": 162000, "note": "Demo değeri"},
            )
        if generated_password:
            self.stdout.write(self.style.SUCCESS(
                f"Demo hazır. Giriş: telefon 555 000 00 00 · şifre {generated_password}"
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                "Demo hazır. Mevcut demo kullanıcısının şifresi değiştirilmedi (sıfırlamak için --reset-password)."
            ))
