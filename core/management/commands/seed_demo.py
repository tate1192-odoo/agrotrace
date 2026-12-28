from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Block, Farm, Membership, Norm, Parcel, Planting, Season, User

PASSWORD = "uzunyayla"


class Command(BaseCommand):
    help = "Create the prototype user, two farms and (demo) sample data."

    @transaction.atomic
    def handle(self, *args, **options):
        user, _ = User.objects.get_or_create(
            phone="5550000000",
            defaults={"name": "Örnek Kullanıcı", "email": "", "is_staff": True, "is_superuser": True},
        )
        user.is_staff = True
        user.is_superuser = True
        user.set_password(PASSWORD)
        user.save()

        orensehir, _ = Farm.objects.get_or_create(
            name="Örenşehir",
            defaults={"city": "Kayseri", "district": "Pınarbaşı", "neighborhood": "Örenşehir"},
        )
        Membership.objects.get_or_create(farm=orensehir, user=user, defaults={"role": Membership.Role.OWNER})

        demo, _ = Farm.objects.get_or_create(
            name="Demo – Örnek İşletme",
            defaults={"city": "Kayseri", "district": "Pınarbaşı", "neighborhood": "Demo"},
        )
        Membership.objects.get_or_create(farm=demo, user=user, defaults={"role": Membership.Role.ADVISOR})
        block, _ = Block.objects.get_or_create(farm=demo, name="Pazarsu")
        p1, _ = Parcel.objects.get_or_create(
            farm=demo, cadastral_no="900/1",
            defaults={"locality": "Pazarsu", "block": block, "kind": Parcel.Kind.FIELD, "decare": 30.0, "elevation_m": 1680, "slope_pct": 1.2, "aspect": "KD"},
        )
        p2, _ = Parcel.objects.get_or_create(
            farm=demo, cadastral_no="900/2",
            defaults={"locality": "Pazarsu", "block": block, "kind": Parcel.Kind.FIELD, "decare": 20.0, "elevation_m": 1682, "slope_pct": 1.5, "aspect": "KD"},
        )
        season, _ = Season.objects.get_or_create(
            farm=demo, year=2027, name="ÖRNEK – nohut", defaults={"status": Season.Status.PLAN},
        )
        for parcel in (p1, p2):
            Planting.objects.get_or_create(
                farm=demo, season=season, parcel=parcel, crop="nohut",
                defaults={"status": Planting.Status.PLAN, "note": "Sadece demo"},
            )
        norms = [
            ("nohut", "tohum", Norm.Kind.SEED, 12.0, 100),
            ("nohut", "DAP", Norm.Kind.FERTILIZER, 10.0, 20),
            ("nohut", "Amonyum sülfat", Norm.Kind.FERTILIZER, 15.0, 15),
        ]
        for crop, item, kind, rate, price in norms:
            Norm.objects.get_or_create(
                farm=demo, season=season, crop=crop, item=item,
                defaults={"kind": kind, "rate_kg_da": rate, "unit_price": price, "note": "Demo değeri"},
            )
        self.stdout.write(self.style.SUCCESS(
            f"Demo hazır. Giriş: telefon 555 000 00 00 · şifre {PASSWORD}"
        ))
