from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.contrib.auth.forms import ReadOnlyPasswordHashWidget
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import climate
from .forms import ApplicationForm, CostForm, NormForm, ParcelForm, PlantingForm
from .admin import AgroUserChangeForm, AgroUserCreationForm
from .models import (
    Application, Aspect, Block, Crop, DailyClimate, Document, Fertilizer,
    Harvest, Locality, Measurement, Norm, Parcel, Planting, User, WaterSource,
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
        self.crop = Crop.objects.get_or_create(name="nohut")[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop
        )
        self.other_planting = Planting.objects.create(
            parcel=self.other_parcel, year=2027, crop=self.crop
        )

    def test_parcel_form_only_lists_users_blocks(self):
        form = ParcelForm(user=self.user)
        self.assertEqual(list(form.fields["block"].queryset), [self.block])

    def test_planting_form_lists_shared_crops(self):
        form = PlantingForm(user=self.user)
        self.assertIn(self.crop, list(form.fields["crop"].queryset))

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

    def test_parcel_form_scopes_localities_and_water_to_user(self):
        own_locality = Locality.objects.create(user=self.user, name="Kendi mevkisi")
        Locality.objects.create(user=self.other_user, name="Yabancı mevkisi")
        own_water = WaterSource.objects.create(user=self.user, name="Kendi suyu")
        WaterSource.objects.create(user=self.other_user, name="Yabancı suyu")
        form = ParcelForm(user=self.user)
        self.assertEqual(list(form.fields["locality"].queryset), [own_locality])
        self.assertEqual(list(form.fields["water"].queryset), [own_water])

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
        self.staff = User.objects.create_user(
            "5550000019", "secret", name="Yönetici", is_staff=True, is_superuser=True
        )
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="10/1", decare=10)
        self.crop = Crop.objects.get_or_create(name="nohut")[0]

    def test_crop_name_is_normalized_on_save(self):
        crop = Crop.objects.create(name="  FASULYE   Yerli ")
        self.assertEqual(crop.name, "fasulye yerli")

    def test_crop_names_are_globally_unique(self):
        Crop.objects.create(name="bakla")
        with self.assertRaises(Exception):
            Crop.objects.create(name=" BAKLA ")

    def test_shared_catalogue_seeded_with_defaults(self):
        for name in ("buğday", "arpa", "mercimek", "nohut", "kimyon"):
            self.assertTrue(Crop.objects.filter(name=name).exists(), name)

    def test_crop_catalogue_lists_all_crops_for_any_user(self):
        self.client.force_login(self.other_user)
        response = self.client.get(reverse("crops"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "nohut")
        self.assertContains(response, "buğday")

    def test_crop_create_via_view_normalizes_and_saves(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("crop_new"), {"name": "  Soya  "})
        self.assertRedirects(response, reverse("crops"))
        self.assertTrue(Crop.objects.filter(name="soya").exists())

    def test_crop_create_duplicate_name_shows_error(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("crop_new"), {"name": " NOHUT "})
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)

    def test_crop_edit_via_view(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("crop_edit", args=[self.crop.pk]),
            {"name": " Kırmızı Nohut "},
        )
        self.assertRedirects(response, reverse("crops"))
        self.crop.refresh_from_db()
        self.assertEqual(self.crop.name, "kırmızı nohut")

    def test_crop_delete_unused(self):
        extra = Crop.objects.create(name="fiğ")
        self.client.force_login(self.staff)
        response = self.client.post(reverse("crop_delete", args=[extra.pk]))
        self.assertRedirects(response, reverse("crops"))
        self.assertFalse(Crop.objects.filter(pk=extra.pk).exists())

    def test_crop_delete_in_use_is_blocked(self):
        Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        self.client.force_login(self.staff)
        response = self.client.post(reverse("crop_delete", args=[self.crop.pk]), follow=True)
        self.assertTrue(Crop.objects.filter(pk=self.crop.pk).exists())
        self.assertContains(response, "silinemez")

    def test_crop_delete_in_norm_is_blocked(self):
        Norm.objects.create(user=self.user, year=2027, crop=self.crop, item="tohum", rate_kg_da=12)
        self.client.force_login(self.staff)
        response = self.client.post(reverse("crop_delete", args=[self.crop.pk]))
        self.assertRedirects(response, reverse("crops"))
        self.assertTrue(Crop.objects.filter(pk=self.crop.pk).exists())

    def test_standard_user_can_only_read_crop_catalogue(self):
        extra = Crop.objects.create(name="fiğ")
        self.client.force_login(self.user)
        listing = self.client.get(reverse("crops"))
        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, "yalnızca görüntüleyebilirsiniz")
        self.assertNotContains(listing, reverse("crop_new"))
        self.assertEqual(self.client.get(reverse("crop_new")).status_code, 403)
        self.assertEqual(self.client.post(reverse("crop_new"), {"name": "soya"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("crop_edit", args=[self.crop.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("crop_edit", args=[self.crop.pk]), {"name": "x"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("crop_delete", args=[extra.pk])).status_code, 403)
        self.assertTrue(Crop.objects.filter(pk=extra.pk).exists())

    def test_crop_counts_are_scoped_to_requesting_user(self):
        Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        Norm.objects.create(user=self.user, year=2027, crop=self.crop, item="tohum", rate_kg_da=12)
        other_parcel = Parcel.objects.create(user=self.other_user, cadastral_no="11/1", decare=5)
        Planting.objects.create(parcel=other_parcel, year=2027, crop=self.crop)
        Norm.objects.create(user=self.other_user, year=2027, crop=self.crop, item="tohum", rate_kg_da=8)
        self.client.force_login(self.user)
        response = self.client.get(reverse("crops"))
        row = next(c for c in response.context["crops"] if c.pk == self.crop.pk)
        self.assertEqual(row.planting_count, 1)
        self.assertEqual(row.norm_count, 1)
        self.client.force_login(self.other_user)
        response = self.client.get(reverse("crops"))
        row = next(c for c in response.context["crops"] if c.pk == self.crop.pk)
        self.assertEqual(row.planting_count, 1)
        self.assertEqual(row.norm_count, 1)


class BlockCatalogueTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000012", "secret", name="Onİkinci")
        self.other = User.objects.create_user("5550000013", "secret", name="OnÜçüncü")
        self.block = Block.objects.create(user=self.user, name="Pazarsu")

    def test_blocks_are_user_scoped(self):
        Block.objects.create(user=self.other, name="Yabancı")
        self.client.force_login(self.user)
        response = self.client.get(reverse("blocks"))
        self.assertContains(response, "Pazarsu")
        self.assertNotContains(response, "Yabancı")

    def test_block_create_and_duplicate_validation(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("block_new"), {"name": "  Merkez "})
        self.assertRedirects(response, reverse("blocks"))
        self.assertTrue(Block.objects.filter(user=self.user, name="Merkez").exists())
        dup = self.client.post(reverse("block_new"), {"name": "merkez"})
        self.assertEqual(dup.status_code, 200)
        self.assertIn("name", dup.context["form"].errors)

    def test_deleting_block_keeps_parcel(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="12/1", block=self.block)
        self.client.force_login(self.user)
        response = self.client.post(reverse("block_delete", args=[self.block.pk]))
        self.assertRedirects(response, reverse("blocks"))
        parcel.refresh_from_db()
        self.assertIsNone(parcel.block)


class PlantingFormUXTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000014", "secret", name="OnDördüncü")
        self.other = User.objects.create_user("5550000015", "secret", name="OnBeşinci")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="14/1", decare=Decimal("10.50"))
        self.crop = Crop.objects.get_or_create(name="nohut")[0]

    def test_planting_form_exposes_only_simplified_fields(self):
        form = PlantingForm(user=self.user)
        self.assertEqual(
            list(form.fields),
            ["parcel", "crop", "planted_on", "harvested_on", "status", "fertilizers", "note"],
        )

    def test_planting_year_defaults_to_current_year(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "crop": self.crop.pk,
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        self.assertEqual(planting.year, timezone.localdate().year)

    def test_planting_year_comes_from_planted_on(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "crop": self.crop.pk,
                "planted_on": "2027-04-15",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        self.assertEqual(planting.year, 2027)

    def test_editing_planting_preserves_year(self):
        planting = Planting.objects.create(parcel=self.parcel, year=2025, crop=self.crop)
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "crop": self.crop.pk,
                "planted_on": "2027-04-15",
                "status": Planting.Status.PLANTED,
            },
            instance=planting,
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        planting.refresh_from_db()
        self.assertEqual(planting.year, 2025)

    def test_duplicate_planting_for_same_year_is_rejected(self):
        Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "crop": self.crop.pk,
                "planted_on": "2027-04-15",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("__all__", form.errors)

    def test_same_parcel_and_crop_allowed_in_different_year(self):
        Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "crop": self.crop.pk,
                "planted_on": "2028-04-15",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_planting_form_requires_crop(self):
        form = PlantingForm(
            data={
                "parcel": self.parcel.pk,
                "crop": "",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("crop", form.errors)

    def test_norm_form_defaults_current_year_and_requires_crop(self):
        form = NormForm(user=self.user)
        self.assertEqual(form.fields["year"].initial, timezone.localdate().year)
        self.assertNotIn("new_crop", form.fields)
        invalid = NormForm(
            data={
                "year": 2027,
                "crop": "",
                "item": "tohum",
                "kind": Norm.Kind.SEED,
                "rate_kg_da": "12",
            },
            user=self.user,
        )
        self.assertFalse(invalid.is_valid())
        self.assertIn("crop", invalid.errors)

    def test_planting_list_uses_parcel_decare_and_hides_variety(self):
        Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop,
            decare=Decimal("99"), variety="eski çeşit",
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["planting"]))
        self.assertEqual(response.status_code, 200)
        columns = [c["label"] for c in response.context["columns"]]
        self.assertEqual(columns, ["Yıl", "Parsel", "Ürün", "Gübreler", "Dönüm", "Ekim", "Hasat", "Durum"])
        cells = response.context["rows"][0]["cells"]
        self.assertEqual(cells[4]["value"], Decimal("10.50"))
        self.assertNotContains(response, "Çeşit")
        self.assertNotContains(response, "eski çeşit")

    def test_planting_form_uses_owl_relation_widget(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_new", args=["planting"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="planting-relations"')
        self.assertContains(response, 'id="planting-relations-props"')
        self.assertContains(response, "core/vendor/owl.js")
        self.assertContains(response, "core/js/agrotrace.js")
        props = response.context["planting_relations"]
        self.assertEqual(props["parcelDecares"][str(self.parcel.pk)], "10.5")
        self.assertTrue(props["isNew"])

    def test_shared_crops_visible_to_new_user(self):
        new_user = User.objects.create_user("5550000016", "secret", name="OnAltıncı")
        self.client.force_login(new_user)
        response = self.client.get(reverse("record_new", args=["planting"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "buğday")
        self.assertNotContains(response, "Henüz ürün yok")

    def test_planting_edit_shows_related_records_and_prefills_new_child(self):
        planting = Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        application = Application.objects.create(
            planting=planting, date="2027-05-01", kind=Application.Kind.FERTILIZER,
            item="DAP",
        )
        self.client.force_login(self.user)
        edit = self.client.get(reverse("record_edit", args=["planting", planting.pk]))
        self.assertEqual(edit.status_code, 200)
        self.assertContains(edit, "İlişkili kayıtlar")
        self.assertContains(edit, "DAP")
        self.assertEqual(list(edit.context["related"]["applications"]), [application])

        new = self.client.get(
            reverse("record_new", args=["application"]) + f"?planting={planting.pk}"
        )
        self.assertEqual(new.status_code, 200)
        self.assertEqual(new.context["form"]["planting"].value(), planting.pk)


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
        self.crop = Crop.objects.get_or_create(name="nohut")[0]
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

    def test_parcel_with_another_users_locality_is_rejected(self):
        foreign_locality = Locality.objects.create(user=self.other, name="Yabancı mevki")
        parcel = Parcel(user=self.user, cadastral_no="20/3", locality=foreign_locality)
        with self.assertRaises(ValidationError) as raised:
            parcel.full_clean()
        self.assertIn("locality", raised.exception.message_dict)

    def test_parcel_with_another_users_water_source_is_rejected(self):
        foreign_water = WaterSource.objects.create(user=self.other, name="Yabancı su")
        parcel = Parcel(user=self.user, cadastral_no="20/4", water=foreign_water)
        with self.assertRaises(ValidationError) as raised:
            parcel.full_clean()
        self.assertIn("water", raised.exception.message_dict)


class DeletionProtectionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000030", "secret", name="Otuz")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="30/1", decare=10)
        self.crop = Crop.objects.get_or_create(name="nohut")[0]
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
        self.crop = Crop.objects.get_or_create(name="nohut")[0]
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
        self.crop = Crop.objects.get_or_create(name="nohut")[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop, decare=Decimal("99.00")
        )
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
        other_parcel = Parcel.objects.create(user=self.other, cadastral_no="41/1", decare=10)
        Planting.objects.create(parcel=other_parcel, year=2027, crop=self.crop)
        Norm.objects.create(user=self.other, year=2027, crop=self.crop, item="tohum",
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


class DefinitionCatalogueTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000070", "secret", name="Yetmiş")
        self.other = User.objects.create_user("5550000071", "secret", name="YetmişBir")

    def test_default_catalogues_are_seeded(self):
        self.assertTrue(Aspect.objects.filter(name="Kuzey").exists())
        for name in ("DAP", "Üre", "Azot"):
            self.assertTrue(Fertilizer.objects.filter(name=name).exists(), name)

    def test_parcel_form_creates_new_locality_and_water(self):
        form = ParcelForm(
            data={
                "cadastral_no": "70/1",
                "locality": "",
                "new_locality": "  Kavakaltı  ",
                "water": "",
                "new_water": " Pazarsu çayı ",
                "kind": "field",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        parcel = form.save(commit=False)
        parcel.user = self.user
        parcel.save()
        self.assertEqual(parcel.locality.name, "Kavakaltı")
        self.assertEqual(parcel.locality.user, self.user)
        self.assertEqual(parcel.water.name, "Pazarsu çayı")
        self.assertEqual(Locality.objects.filter(user=self.user, name="Kavakaltı").count(), 1)

    def test_parcel_form_reuses_existing_locality_case_insensitively(self):
        existing = Locality.objects.create(user=self.user, name="Kavakaltı")
        form = ParcelForm(
            data={"cadastral_no": "70/2", "locality": "", "new_locality": "kavakaltı", "kind": "field"},
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["locality"].pk, existing.pk)
        self.assertEqual(Locality.objects.filter(user=self.user).count(), 1)

    def test_parcel_form_rejects_locality_and_new_locality_together(self):
        existing = Locality.objects.create(user=self.user, name="Kavakaltı")
        form = ParcelForm(
            data={"cadastral_no": "70/3", "locality": existing.pk, "new_locality": "Başka", "kind": "field"},
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("new_locality", form.errors)

    def test_parcel_form_uses_catalogued_aspect(self):
        aspect = Aspect.objects.get(name="Kuzey")
        form = ParcelForm(
            data={"cadastral_no": "70/4", "aspect": aspect.pk, "kind": "field"},
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        parcel = form.save(commit=False)
        parcel.user = self.user
        parcel.save()
        self.assertEqual(parcel.aspect, aspect)

    def test_parcel_view_creates_new_locality(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("parcel_new"),
            {
                "cadastral_no": "70/7",
                "locality": "",
                "new_locality": "Yeni Mevki",
                "aspect": "",
                "water": "",
                "new_water": "",
                "kind": "field",
                "climate_cell": "",
            },
        )
        self.assertRedirects(response, reverse("parcels"))
        parcel = Parcel.objects.get(user=self.user, cadastral_no="70/7")
        self.assertEqual(parcel.locality.name, "Yeni Mevki")

    def test_planting_form_saves_multiple_fertilizers(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="70/5", decare=5)
        crop = Crop.objects.get_or_create(name="buğday")[0]
        dap = Fertilizer.objects.get(name="DAP")
        ure = Fertilizer.objects.get(name="Üre")
        form = PlantingForm(
            data={
                "parcel": parcel.pk,
                "crop": crop.pk,
                "status": Planting.Status.PLAN,
                "fertilizers": [dap.pk, ure.pk],
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        self.assertCountEqual([f.name for f in planting.fertilizers.all()], ["DAP", "Üre"])

    def test_planting_list_shows_fertilizers(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="70/6", decare=5)
        crop = Crop.objects.get_or_create(name="nohut")[0]
        planting = Planting.objects.create(parcel=parcel, year=2027, crop=crop)
        planting.fertilizers.add(Fertilizer.objects.get(name="DAP"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["planting"]))
        self.assertContains(response, "DAP")

    def test_record_api_includes_fertilizers(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="70/8", decare=5)
        crop = Crop.objects.get_or_create(name="arpa")[0]
        planting = Planting.objects.create(parcel=parcel, year=2027, crop=crop)
        planting.fertilizers.add(Fertilizer.objects.get(name="Azot"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("api_records"))
        self.assertContains(response, "Azot")


class AdminPagesTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            "5550000080", "strong-pass-123", name="Yönetici", is_staff=True, is_superuser=True
        )

    def test_admin_index_shows_definition_menu(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tanımlar")
        self.assertContains(response, "Ürünler")
        self.assertContains(response, "Gübreler")

    def test_definition_changelists_render(self):
        self.client.force_login(self.admin_user)
        for name in (
            "admin:core_crop_changelist",
            "admin:core_aspect_changelist",
            "admin:core_fertilizer_changelist",
            "admin:core_locality_changelist",
            "admin:core_watersource_changelist",
        ):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)

    def test_planting_admin_renders_fertilizers(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("admin:core_planting_changelist"))
        self.assertEqual(response.status_code, 200)
