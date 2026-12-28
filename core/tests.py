from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.contrib.auth.forms import ReadOnlyPasswordHashWidget
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from . import climate
from .forms import ApplicationForm, CostForm, NormForm, ParcelForm, PlantingForm
from .admin import AgroUserChangeForm, AgroUserCreationForm
from .models import (
    Application, Block, Crop, DailyClimate, Document, Harvest,
    Measurement, Norm, Parcel, Planting, User,
)


class UserScopedFormTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000001", "secret", name="Birinci")
        self.other_user = User.objects.create_user("5550000002", "secret", name="İkinci")
        self.block = Block.objects.create(user=self.user, name="Blok 1")
        self.parcel = Parcel.objects.create(
            user=self.user, cadastral_no="1/1", block=self.block, decare=10
        )
        self.other_parcel = Parcel.objects.create(
            user=self.other_user, cadastral_no="2/1", decare=20
        )
        self.crop = Crop.objects.create(user=self.user, name="nohut")
        self.other_crop = Crop.objects.create(user=self.other_user, name="nohut")
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop
        )
        self.other_planting = Planting.objects.create(
            parcel=self.other_parcel, year=2027, crop=self.other_crop
        )

    def test_parcel_form_only_lists_users_blocks(self):
        form = ParcelForm(user=self.user)
        self.assertEqual(list(form.fields["block"].queryset), [self.block])

    def test_planting_form_only_lists_users_crops(self):
        form = PlantingForm(user=self.user)
        self.assertEqual(list(form.fields["crop"].queryset), [self.crop])

    def test_planting_form_rejects_another_users_parcel(self):
        form = PlantingForm(
            data={
                "parcel": self.other_parcel.pk,
                "year": 2027,
                "crop": self.crop.pk,
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("parcel", form.errors)

    def test_planting_form_rejects_another_users_crop(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 2027,
                "crop": self.other_crop.pk,
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("crop", form.errors)

    def test_application_form_rejects_another_users_planting(self):
        form = ApplicationForm(
            data={
                "planting": self.other_planting.pk,
                "kind": Application.Kind.FERTILIZER,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("planting", form.errors)


class CropCatalogueTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000010", "secret", name="Onuncu")
        self.other_user = User.objects.create_user("5550000011", "secret", name="Onbirinci")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="10/1", decare=10)

    def test_crop_name_is_normalized_on_save(self):
        crop = Crop.objects.create(user=self.user, name="  NOHUT   Yerli ")
        self.assertEqual(crop.name, "nohut yerli")

    def test_crop_names_are_unique_per_user(self):
        Crop.objects.create(user=self.user, name="nohut")
        with self.assertRaises(Exception):
            Crop.objects.create(user=self.user, name="nohut")

    def test_same_crop_name_allowed_for_another_user(self):
        Crop.objects.create(user=self.user, name="nohut")
        Crop.objects.create(user=self.other_user, name="nohut")

    def test_new_crop_field_creates_crop_and_uses_it(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 2027,
                "crop": "",
                "new_crop": "  Arpa ",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        self.assertEqual(planting.crop.name, "arpa")
        self.assertEqual(planting.crop.user, self.user)

    def test_new_crop_reuses_existing_row(self):
        crop = Crop.objects.create(user=self.user, name="nohut")
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 2027,
                "crop": "",
                "new_crop": "Nohut",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        self.assertEqual(planting.crop_id, crop.pk)
        self.assertEqual(Crop.objects.filter(user=self.user).count(), 1)

    def test_crop_or_new_crop_required(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 2027,
                "crop": "",
                "new_crop": "",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("crop", form.errors)

    def test_crop_and_new_crop_together_is_rejected(self):
        crop = Crop.objects.create(user=self.user, name="nohut")
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 2027,
                "crop": crop.pk,
                "new_crop": "arpa",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("new_crop", form.errors)

    def test_invalid_form_does_not_create_new_crop(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 1800,
                "crop": "",
                "new_crop": "arpa",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertFalse(Crop.objects.filter(user=self.user, name="arpa").exists())

    def test_norm_new_crop_creates_crop_and_saves(self):
        form = NormForm(
            data={
                "year": 2027,
                "crop": "",
                "new_crop": "Arpa",
                "item": "tohum",
                "kind": Norm.Kind.SEED,
                "rate_kg_da": "12",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        norm = form.save(commit=False)
        norm.user = self.user
        norm.save()
        self.assertEqual(norm.crop.name, "arpa")
        self.assertEqual(norm.crop.user, self.user)

    def test_duplicate_planting_with_new_crop_is_rejected(self):
        crop = Crop.objects.create(user=self.user, name="nohut")
        Planting.objects.create(parcel=self.parcel, year=2027, crop=crop)
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "year": 2027,
                "crop": "",
                "new_crop": " Nohut ",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("__all__", form.errors)

    def test_duplicate_norm_with_new_crop_is_rejected(self):
        crop = Crop.objects.create(user=self.user, name="nohut")
        Norm.objects.create(user=self.user, year=2027, crop=crop, item="tohum", rate_kg_da=Decimal("12"))
        form = NormForm(
            data={
                "year": 2027,
                "crop": "",
                "new_crop": "nohut",
                "item": "tohum",
                "kind": Norm.Kind.SEED,
                "rate_kg_da": "15",
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("item", form.errors)

    def test_norm_new_crop_via_view_saves(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_new", kwargs={"kind": "norm"}),
            {
                "year": 2027,
                "crop": "",
                "new_crop": "Arpa",
                "item": "tohum",
                "kind": Norm.Kind.SEED,
                "rate_kg_da": "12",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Norm.objects.filter(user=self.user, crop__name="arpa").exists())


class AuthenticationAdminTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000060", "strong-pass-123", name="Altmış")

    def test_user_manager_normalizes_turkish_phone(self):
        self.assertEqual(self.user.phone, "5550000060")
        user = User.objects.create_user("+90 (555) 000 00 61", "strong-pass-123", name="AltmışBir")
        self.assertEqual(user.phone, "5550000061")

    def test_admin_creation_form_hashes_password(self):
        form = AgroUserCreationForm(data={
            "phone": "0555 000 00 62",
            "name": "Altmışİki",
            "email": "",
            "password1": "strong-pass-123",
            "password2": "strong-pass-123",
            "is_active": True,
            "is_staff": False,
            "is_superuser": False,
        })
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertTrue(user.check_password("strong-pass-123"))
        self.assertNotEqual(user.password, "strong-pass-123")

    def test_admin_change_form_does_not_expose_plain_password(self):
        form = AgroUserChangeForm(instance=self.user)
        self.assertIsInstance(form.fields["password"].widget, ReadOnlyPasswordHashWidget)

    def test_login_rate_limit_blocks_repeated_failures(self):
        cache.clear()
        for _ in range(5):
            response = self.client.post(reverse("login"), {
                "phone": "0555 000 00 60",
                "password": "wrong-password",
            })
            self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse("login"), {
            "phone": "0555 000 00 60",
            "password": "wrong-password",
        })
        self.assertContains(response, "Çok fazla başarısız deneme")


class ValidationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000003", "secret", name="Üçüncü")
        self.parcel = Parcel.objects.create(
            user=self.user, cadastral_no="3/1", decare=10
        )
        self.crop = Crop.objects.create(user=self.user, name="nohut")
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop,
            planted_on=date(2027, 4, 1), harvested_on=date(2027, 8, 1),
        )

    def assertFieldError(self, instance, field):
        with self.assertRaises(ValidationError) as raised:
            instance.full_clean()
        self.assertIn(field, raised.exception.message_dict)

    def test_negative_parcel_area_is_rejected(self):
        self.parcel.decare = -1
        self.assertFieldError(self.parcel, "decare")

    def test_invalid_harvest_moisture_is_rejected(self):
        harvest = Harvest(
            planting=self.planting, moisture_pct=101
        )
        self.assertFieldError(harvest, "moisture_pct")

    def test_negative_norm_price_is_rejected(self):
        norm = Norm(
            user=self.user,
            year=2027,
            crop=self.crop,
            item="tohum",
            rate_kg_da=12,
            unit_price=Decimal("-1"),
        )
        self.assertFieldError(norm, "unit_price")

    def test_application_before_planting_is_rejected(self):
        application = Application(
            planting=self.planting,
            date=date(2027, 3, 1),
            kind=Application.Kind.FERTILIZER,
        )
        self.assertFieldError(application, "date")

    def test_application_after_harvest_is_rejected(self):
        application = Application(
            planting=self.planting,
            date=date(2027, 9, 1),
            kind=Application.Kind.FERTILIZER,
        )
        self.assertFieldError(application, "date")

    def test_harvest_before_planting_is_rejected(self):
        harvest = Harvest(planting=self.planting, date=date(2027, 3, 1))
        self.assertFieldError(harvest, "date")

    def test_cost_accepts_date(self):
        form = CostForm(
            data={
                "planting": self.planting.pk,
                "date": "2027-05-10",
                "item": "mazot",
                "unit": "lt",
                "quantity": "20.5",
                "amount_try": "900",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        cost = form.save()
        self.assertEqual(cost.date, date(2027, 5, 10))
        self.assertEqual(cost.quantity, Decimal("20.50"))


class CrossUserIntegrityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000020", "secret", name="Yirmi")
        self.other = User.objects.create_user("5550000021", "secret", name="YirmiBir")
        self.block = Block.objects.create(user=self.other, name="Yabancı blok")
        self.parcel = Parcel.objects.create(user=self.other, cadastral_no="20/1", decare=5)

    def test_parcel_with_another_users_block_is_rejected(self):
        parcel = Parcel(user=self.user, cadastral_no="20/2", block=self.block)
        with self.assertRaises(ValidationError) as raised:
            parcel.full_clean()
        self.assertIn("block", raised.exception.message_dict)

    def test_measurement_with_another_users_parcel_is_rejected(self):
        measurement = Measurement(user=self.user, date=date(2027, 5, 1), parcel=self.parcel)
        with self.assertRaises(ValidationError) as raised:
            measurement.full_clean()
        self.assertIn("parcel", raised.exception.message_dict)

    def test_document_with_another_users_parcel_is_rejected(self):
        document = Document(user=self.user, name="tapu.pdf", path="tapu.pdf", parcel=self.parcel)
        with self.assertRaises(ValidationError) as raised:
            document.full_clean()
        self.assertIn("parcel", raised.exception.message_dict)

    def test_planting_with_another_users_crop_is_rejected(self):
        own_parcel = Parcel.objects.create(user=self.user, cadastral_no="20/3", decare=5)
        foreign_crop = Crop.objects.create(user=self.other, name="nohut")
        planting = Planting(parcel=own_parcel, year=2027, crop=foreign_crop)
        with self.assertRaises(ValidationError) as raised:
            planting.full_clean()
        self.assertIn("crop", raised.exception.message_dict)

    def test_norm_with_another_users_crop_is_rejected(self):
        foreign_crop = Crop.objects.create(user=self.other, name="nohut")
        norm = Norm(user=self.user, year=2027, crop=foreign_crop, item="tohum", rate_kg_da=10)
        with self.assertRaises(ValidationError) as raised:
            norm.full_clean()
        self.assertIn("crop", raised.exception.message_dict)


class DeletionProtectionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000030", "secret", name="Otuz")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="30/1", decare=10)
        self.crop = Crop.objects.create(user=self.user, name="nohut")
        self.planting = Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)

    def test_parcel_with_planting_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.parcel.delete()

    def test_crop_in_use_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.crop.delete()


class NormDuplicateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000004", "secret", name="Dördüncü")
        self.crop = Crop.objects.create(user=self.user, name="nohut")
        self.norm = Norm.objects.create(
            user=self.user, year=2027, crop=self.crop, item="tohum", rate_kg_da=12
        )

    def test_duplicate_norm_is_rejected_by_form(self):
        form = NormForm(
            data={"year": 2027, "crop": self.crop.pk, "item": "tohum", "kind": Norm.Kind.SEED, "rate_kg_da": 15},
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("item", form.errors)

    def test_editing_same_norm_is_allowed(self):
        form = NormForm(
            data={"year": 2027, "crop": self.crop.pk, "item": "tohum", "kind": Norm.Kind.SEED, "rate_kg_da": 18},
            instance=self.norm,
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_duplicate_norm_via_view_shows_form_error(self):
        self.client.force_login(self.user)
        response = self.client.post(
            "/data/norm/new/",
            {"year": 2027, "crop": self.crop.pk, "item": "tohum", "kind": Norm.Kind.SEED, "rate_kg_da": 15},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)


class OrderListTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000040", "secret", name="Kırk")
        self.other = User.objects.create_user("5550000041", "secret", name="KırkBir")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="40/1", decare=Decimal("30.50"))
        self.crop = Crop.objects.create(user=self.user, name="nohut")
        self.planting = Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        self.norm = Norm.objects.create(
            user=self.user, year=2027, crop=self.crop, item="tohum",
            rate_kg_da=Decimal("12.50"), unit_price=Decimal("100.00"),
        )

    def test_order_list_uses_decimal_and_crop_row(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("order_list"), {"year": 2027})
        self.assertEqual(response.status_code, 200)
        rows = response.context["rows"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["crop"].name, "nohut")
        self.assertEqual(row["decares"], Decimal("30.50"))
        self.assertEqual(row["quantity"], Decimal("381.3"))
        # amount uses the unrounded quantity (30.50 da x 12.50 kg/da = 381.25 kg x 100 TL)
        self.assertEqual(row["amount"], Decimal("38125.00"))
        self.assertEqual(response.context["total_amount"], Decimal("38125.00"))

    def test_cancelled_planting_not_ordered(self):
        self.planting.status = Planting.Status.CANCELLED
        self.planting.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse("order_list"), {"year": 2027})
        self.assertEqual(response.context["rows"], [])

    def test_another_users_crop_norm_not_in_order(self):
        other_crop = Crop.objects.create(user=self.other, name="nohut")
        other_parcel = Parcel.objects.create(user=self.other, cadastral_no="41/1", decare=10)
        Planting.objects.create(parcel=other_parcel, year=2027, crop=other_crop)
        Norm.objects.create(user=self.other, year=2027, crop=other_crop, item="tohum",
                            rate_kg_da=Decimal("5"), unit_price=Decimal("10"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("order_list"), {"year": 2027})
        self.assertEqual(len(response.context["rows"]), 1)


class ClimateWindowTests(TestCase):
    def setUp(self):
        DailyClimate.objects.bulk_create([
            DailyClimate(station="merkez", date=date(2027, 12, 1), rain_mm=10, tmax=10, tmin=2, tmean=6),
            DailyClimate(station="merkez", date=date(2028, 3, 10), rain_mm=20, tmax=12, tmin=4, tmean=8),
            DailyClimate(station="merkez", date=date(2028, 6, 15), rain_mm=0, tmax=30, tmin=20, tmean=25),
            DailyClimate(station="merkez", date=date(2028, 7, 10), rain_mm=5, tmax=30, tmin=20, tmean=25),
            DailyClimate(station="merkez", date=date(2028, 7, 20), rain_mm=5, tmax=30, tmin=20, tmean=25),
            DailyClimate(station="merkez", date=date(2028, 7, 21), rain_mm=100, tmax=30, tmin=20, tmean=25),
            DailyClimate(station="karakuyu", date=date(2028, 3, 10), rain_mm=50, tmax=12, tmin=4, tmean=8),
        ])

    def test_window_aggregates_only_inside_dates(self):
        rows = climate.climate_window("merkez", 5)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["year"], 2028)
        self.assertEqual(row["rain_mm"], Decimal("33"))
        self.assertEqual(row["kg_da_equivalent"], Decimal("25"))
        self.assertEqual(row["spring_mm"], Decimal("16"))
        self.assertEqual(row["autumn_mm"], Decimal("8"))
        self.assertEqual(row["winter_mm"], Decimal("8"))
        self.assertEqual(row["early_summer_mm"], Decimal("8"))
        self.assertEqual(row["gdd5_apr_jun"], Decimal("18"))
        self.assertEqual(row["hot_days"], 3)

    def test_station_without_calibration_has_no_window(self):
        self.assertEqual(climate.climate_window("karakuyu"), [])

    def test_pick_station_prefers_calibrated_cell(self):
        self.assertEqual(climate.pick_station(["karakuyu", "merkez"]), "merkez")
        self.assertEqual(climate.pick_station(["karakuyu"]), "merkez")

    def test_dashboard_and_climate_pages_render(self):
        user = User.objects.create_user("5550000050", "secret", name="Elli")
        Parcel.objects.create(user=user, cadastral_no="50/1", decare=5, climate_cell="merkez")
        self.client.force_login(user)
        dashboard = self.client.get(reverse("dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.context["window_station"], "merkez")
        self.assertEqual(len(dashboard.context["window"]), 1)
        page = self.client.get(reverse("climate"), {"station": "karakuyu"})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["window"], [])
        self.assertIsNone(page.context["calibration"])
