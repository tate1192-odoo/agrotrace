import html
import json
import os
import re
import shutil
import tempfile
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django import forms
from django.conf import settings
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.contrib.auth.forms import ReadOnlyPasswordHashWidget
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import climate
from .forms import ApplicationForm, CostForm, HarvestForm, NormForm, ParcelForm, PlantingForm
from .admin import AgroUserChangeForm, AgroUserCreationForm
from .models import (
    Application, Aspect, Block, Cost, Crop, DailyClimate, Document, Fertilizer,
    Harvest, InputItem, Locality, Measurement, Norm, Parcel, Planting, User,
    WaterSource, normalize_catalog_name, normalize_crop_name,
)


def get_product(name, kind=InputItem.Kind.OTHER, unit=None):
    """Return (or create) a shared input item for tests."""
    item = InputItem.objects.filter(name__iexact=name).first()
    if item is None:
        item = InputItem.objects.create(
            name=name,
            kind=kind,
            default_unit=unit or InputItem.default_unit_for_kind(kind),
        )
    return item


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
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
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
                "date": "2027-05-01",
                "product": get_product("DAP", InputItem.Kind.FERTILIZER).pk,
                "rate_per_da": "1",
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
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]

    def test_crop_name_is_normalized_on_save(self):
        crop = Crop.objects.create(name="  FASULYE   Yerli ")
        self.assertEqual(crop.name, "Fasulye Yerli")

    def test_crop_names_are_globally_unique(self):
        Crop.objects.create(name="bakla")
        with self.assertRaises(Exception):
            Crop.objects.create(name=" BAKLA ")

    def test_shared_catalogue_seeded_with_defaults(self):
        for name in ("Buğday", "Arpa", "Mercimek", "Nohut", "Kimyon"):
            self.assertTrue(Crop.objects.filter(name=name).exists(), name)

    def test_crop_catalogue_lists_all_crops_for_any_user(self):
        self.client.force_login(self.other_user)
        response = self.client.get(reverse("crops"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nohut")
        self.assertContains(response, "Buğday")

    def test_crop_create_via_view_normalizes_and_saves(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("crop_new"), {"name": "  Soya  "})
        self.assertRedirects(response, reverse("crops"))
        self.assertTrue(Crop.objects.filter(name="Soya").exists())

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
        self.assertEqual(self.crop.name, "Kırmızı Nohut")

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
        Norm.objects.create(user=self.user, year=2027, crop=self.crop, date=date(2027, 1, 15), product=get_product("tohum", InputItem.Kind.SEED), rate_per_da=12)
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
        Norm.objects.create(user=self.user, year=2027, crop=self.crop, date=date(2027, 1, 15), product=get_product("tohum", InputItem.Kind.SEED), rate_per_da=12)
        other_parcel = Parcel.objects.create(user=self.other_user, cadastral_no="11/1", decare=5)
        Planting.objects.create(parcel=other_parcel, year=2027, crop=self.crop)
        Norm.objects.create(user=self.other_user, year=2027, crop=self.crop, date=date(2027, 1, 15), product=get_product("tohum", InputItem.Kind.SEED), rate_per_da=8)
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
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]

    def test_planting_form_exposes_only_simplified_fields(self):
        form = PlantingForm(user=self.user)
        self.assertEqual(
            list(form.fields),
            ["parcel", "crop", "planted_on", "harvested_on", "status", "note"],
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
                "date": "2027-03-01",
                "product": get_product("tohum", InputItem.Kind.SEED).pk,
                "rate_per_da": "12",
            },
            user=self.user,
        )
        self.assertFalse(invalid.is_valid())
        self.assertIn("crop", invalid.errors)

    def test_planting_list_uses_parcel_decare_and_hides_variety(self):
        Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop,
            variety="eski çeşit",
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["planting"]))
        self.assertEqual(response.status_code, 200)
        columns = [c["label"] for c in response.context["columns"]]
        self.assertEqual(columns, ["Yıl", "Parsel", "Ürün", "Dekar", "Ekim Tarihi", "Hasat Tarihi", "Durum"])
        cells = response.context["rows"][0]["cells"]
        self.assertEqual(cells[3]["value"], Decimal("10.50"))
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
        self.assertContains(response, "Buğday")
        self.assertNotContains(response, "Henüz ürün yok")

    def test_planting_edit_shows_related_records_and_prefills_new_child(self):
        planting = Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        application = Application.objects.create(
            planting=planting, date=date(2027, 5, 1),
            product=get_product("DAP", InputItem.Kind.FERTILIZER),
        )
        self.client.force_login(self.user)
        edit = self.client.get(reverse("record_edit", args=["planting", planting.pk]))
        self.assertEqual(edit.status_code, 200)
        self.assertContains(edit, "İlişkili Kayıtlar")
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
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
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
            planting=self.planting, date=date(2027, 8, 1),
            total_kg=100, moisture_pct=101,
        )
        self.assertFieldError(harvest, "moisture_pct")

    def test_negative_norm_price_is_rejected(self):
        norm = Norm(
            user=self.user,
            year=2027,
            crop=self.crop,
            date=date(2027, 1, 1),
            product=get_product("tohum", InputItem.Kind.SEED),
            rate_per_da=12,
            unit_price=Decimal("-1"),
        )
        self.assertFieldError(norm, "unit_price")

    def test_application_before_planting_is_rejected(self):
        application = Application(
            planting=self.planting,
            date=date(2027, 3, 1),
            product=get_product("DAP", InputItem.Kind.FERTILIZER),
        )
        self.assertFieldError(application, "date")

    def test_application_after_harvest_is_rejected(self):
        application = Application(
            planting=self.planting,
            date=date(2027, 9, 1),
            product=get_product("DAP", InputItem.Kind.FERTILIZER),
        )
        self.assertFieldError(application, "date")

    def test_harvest_before_planting_is_rejected(self):
        harvest = Harvest(planting=self.planting, date=date(2027, 3, 1), total_kg=100)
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
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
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
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.tohum = get_product("tohum", InputItem.Kind.SEED)
        self.norm = Norm.objects.create(
            user=self.user, year=2027, crop=self.crop, date=date(2027, 3, 1),
            product=self.tohum, rate_per_da=12,
        )

    def test_duplicate_norm_is_rejected_by_form(self):
        form = NormForm(
            data={
                "year": 2027, "crop": self.crop.pk, "date": "2027-03-01",
                "product": self.tohum.pk, "rate_per_da": 15,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("product", form.errors)

    def test_editing_same_norm_is_allowed(self):
        form = NormForm(
            data={
                "year": 2027, "crop": self.crop.pk, "date": "2027-03-01",
                "product": self.tohum.pk, "rate_per_da": 18,
            },
            instance=self.norm,
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_duplicate_norm_via_view_shows_form_error(self):
        self.client.force_login(self.user)
        response = self.client.post(
            "/data/norm/new/",
            {
                "year": 2027, "crop": self.crop.pk, "date": "2027-03-01",
                "product": self.tohum.pk, "rate_per_da": 15,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)


class OrderListTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000040", "secret", name="Kırk")
        self.other = User.objects.create_user("5550000041", "secret", name="KırkBir")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="40/1", decare=Decimal("30.50"))
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop
        )
        self.norm = Norm.objects.create(
            user=self.user, year=2027, crop=self.crop, date=date(2027, 3, 1),
            product=get_product("tohum", InputItem.Kind.SEED),
            rate_per_da=Decimal("12.50"), unit_price=Decimal("100.00"),
        )

    def test_order_list_uses_decimal_and_crop_row(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("order_list"), {"year": 2027})
        self.assertEqual(response.status_code, 200)
        rows = response.context["rows"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["crop"].name, "Nohut")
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
        Norm.objects.create(user=self.other, year=2027, crop=self.crop,
                            date=date(2027, 3, 1),
                            product=get_product("tohum", InputItem.Kind.SEED),
                            rate_per_da=Decimal("5"), unit_price=Decimal("10"))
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
        self.assertIsNone(climate.pick_station(["karakuyu"]))
        self.assertIsNone(climate.pick_station([]))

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

    def test_dashboard_without_calibrated_cell_does_not_fall_back_to_merkez(self):
        user = User.objects.create_user("5550000051", "secret", name="ElliBir")
        Parcel.objects.create(user=user, cadastral_no="51/1", decare=5, climate_cell="karakuyu")
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["window_station"])
        self.assertEqual(response.context["window"], [])
        self.assertIsNone(response.context["window_calibration"])
        self.assertContains(response, "uygun iklim hücresi tanımlı değil")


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

    def test_planting_form_omits_fertilizers_but_model_keeps_them(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="70/5", decare=5)
        crop = Crop.objects.get_or_create(name=normalize_crop_name("buğday"))[0]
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
        self.assertNotIn("fertilizers", form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        planting = form.save()
        self.assertEqual(planting.fertilizers.count(), 0)
        planting.fertilizers.add(dap, ure)
        self.assertCountEqual([f.name for f in planting.fertilizers.all()], ["DAP", "Üre"])

    def test_planting_list_hides_fertilizers_column(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="70/6", decare=5)
        crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        planting = Planting.objects.create(parcel=parcel, year=2027, crop=crop)
        planting.fertilizers.add(Fertilizer.objects.get(name="DAP"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["planting"]))
        self.assertNotIn("Gübreler", [c["label"] for c in response.context["columns"]])
        self.assertNotContains(response, ">DAP<")

    def test_record_api_includes_fertilizers(self):
        parcel = Parcel.objects.create(user=self.user, cadastral_no="70/8", decare=5)
        crop = Crop.objects.get_or_create(name=normalize_crop_name("arpa"))[0]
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
            "admin:core_inputitem_changelist",
        ):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)

    def test_planting_admin_renders_fertilizers(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("admin:core_planting_changelist"))
        self.assertEqual(response.status_code, 200)


class SeedDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.output = StringIO()
        call_command("seed_demo", year=2026, stdout=cls.output)
        cls.admin = User.objects.get(phone="5550000000")
        cls.standard = User.objects.get(phone="5550000001")

    def _counts(self):
        return {
            "users": User.objects.count(),
            "parcels": Parcel.objects.count(),
            "plantings": Planting.objects.count(),
            "norms": Norm.objects.count(),
            "applications": Application.objects.count(),
            "harvests": Harvest.objects.count(),
            "costs": Cost.objects.count(),
        }

    def test_creates_admin_and_standard_users(self):
        self.assertTrue(self.admin.is_staff)
        self.assertTrue(self.admin.is_superuser)
        self.assertFalse(self.standard.is_staff)
        self.assertFalse(self.standard.is_superuser)
        self.assertEqual(self.admin.name, "Demo Yönetici")
        self.assertEqual(self.standard.name, "Demo Kullanıcı")

    def test_both_users_have_complete_isolated_farms(self):
        for user in (self.admin, self.standard):
            parcels = Parcel.objects.filter(user=user)
            self.assertEqual(parcels.count(), 3)
            self.assertEqual(parcels.filter(kind=Parcel.Kind.FIELD).count(), 2)
            self.assertEqual(parcels.filter(kind=Parcel.Kind.MEADOW).count(), 1)
            self.assertTrue(Block.objects.filter(user=user).exists())
            self.assertTrue(Locality.objects.filter(user=user).exists())
            self.assertTrue(WaterSource.objects.filter(user=user).exists())
            plantings = Planting.objects.filter(parcel__user=user)
            self.assertEqual(plantings.count(), 2)
            self.assertTrue(all(p.status == Planting.Status.HARVESTED for p in plantings))
            self.assertEqual(Norm.objects.filter(user=user, year=2026).count(), 7)
            self.assertEqual(Application.objects.filter(planting__parcel__user=user).count(), 5)
            self.assertEqual(Harvest.objects.filter(planting__parcel__user=user).count(), 2)
            self.assertEqual(Cost.objects.filter(planting__parcel__user=user).count(), 7)

        self.assertFalse(
            Parcel.objects.filter(user=self.admin).filter(pk__in=Parcel.objects.filter(user=self.standard)).exists()
        )
        self.assertFalse(
            Norm.objects.filter(user=self.admin).filter(
                year=2026, crop__name__in=["Mercimek", "Arpa"]
            ).exists()
        )
        self.assertFalse(
            Norm.objects.filter(user=self.standard).filter(
                year=2026, crop__name__in=["Nohut", "Buğday"]
            ).exists()
        )
        self.assertTrue(DailyClimate.objects.filter(station="merkez").exists())

    def test_demo_order_list_totals(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("order_list"), {"year": 2026})
        self.assertEqual(response.context["total_amount"], Decimal("85000.00"))
        self.assertNotContains(response, "Mercimek")

        self.client.force_login(self.standard)
        response = self.client.get(reverse("order_list"), {"year": 2026})
        self.assertEqual(response.context["total_amount"], Decimal("52240.00"))
        self.assertNotContains(response, "Nohut")

    def test_admin_access_for_both_demo_users(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)
        self.client.force_login(self.standard)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_fixed_demo_password_allows_login_for_both_users(self):
        output = self.output.getvalue()
        self.assertEqual(output.count("şifre: agrotrace2026"), 2)
        for phone in ("5550000000", "5550000001"):
            user = User.objects.get(phone=phone)
            self.assertTrue(user.check_password("agrotrace2026"))
            self.assertTrue(self.client.login(phone=phone, password="agrotrace2026"))

    def test_demo_password_env_overrides_fixed_password(self):
        with patch.dict(os.environ, {"DEMO_PASSWORD": "test-parola"}):
            out = StringIO()
            call_command("seed_demo", year=2026, stdout=out)
        self.assertIn("şifre: test-parola", out.getvalue())
        for phone in ("5550000000", "5550000001"):
            user = User.objects.get(phone=phone)
            self.assertTrue(user.check_password("test-parola"))
            self.assertFalse(user.check_password("agrotrace2026"))
            self.assertTrue(self.client.login(phone=phone, password="test-parola"))

    def test_seed_demo_is_idempotent_and_restores_fixed_password(self):
        for phone in ("5550000000", "5550000001"):
            user = User.objects.get(phone=phone)
            user.set_password("degistirilmis-parola")
            user.save(update_fields=["password"])
        before = self._counts()
        out = StringIO()
        call_command("seed_demo", year=2026, stdout=out)
        self.assertEqual(self._counts(), before)
        for phone in ("5550000000", "5550000001"):
            user = User.objects.get(phone=phone)
            self.assertTrue(user.check_password("agrotrace2026"))
            self.assertFalse(user.check_password("degistirilmis-parola"))
        self.assertIn("şifre: agrotrace2026", out.getvalue())

    def test_reset_password_flag_is_backward_compatible(self):
        for phone in ("5550000000", "5550000001"):
            user = User.objects.get(phone=phone)
            user.set_password("degistirilmis-parola")
            user.save(update_fields=["password"])
        out = StringIO()
        call_command("seed_demo", year=2026, reset_password=True, stdout=out)
        self.assertIn("şifre: agrotrace2026", out.getvalue())
        for phone in ("5550000000", "5550000001"):
            self.assertTrue(User.objects.get(phone=phone).check_password("agrotrace2026"))

    def test_seed_demo_custom_year(self):
        call_command("seed_demo", year=2027, stdout=StringIO())
        self.client.force_login(self.admin)
        response = self.client.get(reverse("order_list"), {"year": 2027})
        self.assertEqual(response.context["total_amount"], Decimal("85000.00"))
        self.assertFalse(Planting.objects.filter(parcel__user=self.admin, year=2026).exists())


class SeedClimateTests(TestCase):
    def setUp(self):
        self.sample_dir = Path(settings.BASE_DIR) / "sample"

    def test_sample_daily_load_is_non_destructive_and_idempotent(self):
        DailyClimate.objects.create(station="merkez", date=date(2020, 1, 1), rain_mm=1)
        DailyClimate.objects.create(station="karakuyu", date=date(2020, 1, 1), rain_mm=2)
        call_command(
            "seed_climate",
            data_dir=str(self.sample_dir),
            stations="merkez",
            daily_only=True,
            stdout=StringIO(),
        )
        self.assertTrue(DailyClimate.objects.filter(station="merkez", date=date(2020, 1, 1)).exists())
        self.assertTrue(DailyClimate.objects.filter(station="karakuyu", date=date(2020, 1, 1)).exists())
        self.assertTrue(DailyClimate.objects.filter(station="merkez", date=date(2026, 7, 20)).exists())
        count = DailyClimate.objects.filter(station="merkez").count()
        self.assertEqual(count, 305)
        call_command(
            "seed_climate",
            data_dir=str(self.sample_dir),
            stations="merkez",
            daily_only=True,
            stdout=StringIO(),
        )
        self.assertEqual(DailyClimate.objects.filter(station="merkez").count(), count)

    def test_replace_removes_only_selected_station_rows(self):
        DailyClimate.objects.create(station="merkez", date=date(2020, 1, 1), rain_mm=1)
        DailyClimate.objects.create(station="karakuyu", date=date(2020, 1, 1), rain_mm=2)
        call_command(
            "seed_climate",
            data_dir=str(self.sample_dir),
            stations="merkez",
            daily_only=True,
            replace=True,
            stdout=StringIO(),
        )
        self.assertFalse(DailyClimate.objects.filter(station="merkez", date=date(2020, 1, 1)).exists())
        self.assertTrue(DailyClimate.objects.filter(station="karakuyu", date=date(2020, 1, 1)).exists())
        self.assertEqual(DailyClimate.objects.filter(station="merkez").count(), 304)

    def test_missing_data_or_station_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(CommandError):
                call_command(
                    "seed_climate",
                    data_dir=tmp,
                    stations="merkez",
                    daily_only=True,
                    stdout=StringIO(),
                )
        with self.assertRaises(CommandError):
            call_command("seed_climate", stations="bilinmeyen", stdout=StringIO())

    def test_can_load_arbitrary_station_from_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(
                self.sample_dir / "era5-gunluk-merkez-2025-2026.csv",
                Path(tmp) / "era5-gunluk-pazarsu-2025-2026.csv",
            )
            call_command(
                "seed_climate",
                data_dir=tmp,
                stations="pazarsu",
                daily_only=True,
                stdout=StringIO(),
            )
            self.assertEqual(DailyClimate.objects.filter(station="pazarsu").count(), 304)
            self.assertFalse(DailyClimate.objects.filter(station="merkez").exists())


class SeedParcelsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000009", "secret", name="Dokuzuncu")
        self.sample_dir = Path(settings.BASE_DIR) / "sample"

    def test_sample_load_maps_aspects_and_kinds(self):
        call_command(
            "seed_parcels",
            data_dir=str(self.sample_dir),
            phone=self.user.phone,
            stdout=StringIO(),
        )
        parcels = Parcel.objects.filter(user=self.user)
        self.assertEqual(parcels.count(), 4)
        self.assertEqual(parcels.filter(kind=Parcel.Kind.MEADOW).count(), 1)
        p1 = parcels.get(cadastral_no="100/1")
        self.assertEqual(p1.decare, Decimal("25.00"))
        self.assertEqual(p1.aspect.name, "Güney")
        self.assertEqual(p1.water.name, "Örnek Dere")
        self.assertEqual(p1.block.name, "Örnek Tarla")
        p2 = parcels.get(cadastral_no="100/2")
        self.assertIsNone(p2.water)
        self.assertEqual(p2.aspect.name, "Doğu")
        p3 = parcels.get(cadastral_no="100/3")
        self.assertEqual(p3.aspect.name, "Kuzeybatı")
        meadow = parcels.get(cadastral_no="101/1")
        self.assertEqual(meadow.kind, Parcel.Kind.MEADOW)
        self.assertEqual(meadow.aspect.name, "Batı")

    def test_existing_parcels_skipped_unless_overwrite(self):
        call_command(
            "seed_parcels",
            data_dir=str(self.sample_dir),
            phone=self.user.phone,
            stdout=StringIO(),
        )
        p1 = Parcel.objects.get(user=self.user, cadastral_no="100/1")
        p1.decare = Decimal("99.00")
        p1.save()
        out = StringIO()
        call_command(
            "seed_parcels",
            data_dir=str(self.sample_dir),
            phone=self.user.phone,
            stdout=out,
        )
        self.assertIn("0 yeni, 0 güncellendi, 4 atlandı", out.getvalue())
        p1.refresh_from_db()
        self.assertEqual(p1.decare, Decimal("99.00"))
        out = StringIO()
        call_command(
            "seed_parcels",
            data_dir=str(self.sample_dir),
            phone=self.user.phone,
            overwrite=True,
            stdout=out,
        )
        self.assertIn("0 yeni, 4 güncellendi, 0 atlandı", out.getvalue())
        p1.refresh_from_db()
        self.assertEqual(p1.decare, Decimal("25.00"))

    def test_invalid_row_aborts_without_partial_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in (
                "parsel-egim-baki-dem.csv",
                "parsel-su-mesafesi.csv",
                "parsel-kalibre-iklim.csv",
            ):
                shutil.copy(self.sample_dir / name, Path(tmp) / name)
            path = Path(tmp) / "parsel-egim-baki-dem.csv"
            text = path.read_text(encoding="utf-8-sig")
            lines = text.splitlines()
            lines[2] = lines[2].replace("100/2", "")
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaises(CommandError):
                call_command(
                    "seed_parcels",
                    data_dir=tmp,
                    phone=self.user.phone,
                    stdout=StringIO(),
                )
        self.assertFalse(Parcel.objects.filter(user=self.user).exists())

    def test_unknown_phone_raises(self):
        with self.assertRaises(CommandError):
            call_command(
                "seed_parcels",
                data_dir=str(self.sample_dir),
                phone="5559999999",
                stdout=StringIO(),
            )


class CanonicalModelTests(TestCase):
    def test_legacy_area_fields_are_removed(self):
        with self.assertRaises(FieldDoesNotExist):
            Parcel._meta.get_field("cadastre_m2")
        with self.assertRaises(FieldDoesNotExist):
            Planting._meta.get_field("decare")

    def test_application_has_no_own_amount_field(self):
        with self.assertRaises(FieldDoesNotExist):
            Application._meta.get_field("amount_try")


class HarvestRulesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000100", "secret", name="Yüz")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="100/1", decare=10)
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel,
            year=2027,
            crop=self.crop,
            planted_on=date(2027, 4, 1),
            harvested_on=date(2027, 8, 20),
        )

    def test_multiple_harvests_on_different_dates_and_derived_totals(self):
        first = Harvest(
            planting=self.planting, date=date(2027, 8, 1),
            kg_per_da=100, price_per_kg=10,
        )
        first.full_clean()
        first.save()
        self.assertEqual(first.total_kg, Decimal("1000.00"))
        self.assertEqual(first.revenue_try, Decimal("10000.00"))

        second = Harvest(
            planting=self.planting, date=date(2027, 8, 15),
            total_kg=500, price_per_kg=12,
        )
        second.full_clean()
        second.save()
        self.assertEqual(second.kg_per_da, Decimal("50.00"))
        self.assertEqual(second.revenue_try, Decimal("6000.00"))
        self.assertEqual(self.planting.harvests.count(), 2)

    def test_duplicate_harvest_date_is_rejected(self):
        Harvest.objects.create(planting=self.planting, date=date(2027, 8, 1), total_kg=1000)
        duplicate = Harvest(planting=self.planting, date=date(2027, 8, 1), total_kg=900)
        with self.assertRaises(ValidationError) as raised:
            duplicate.full_clean()
        self.assertIn("date", raised.exception.message_dict)

    def test_harvest_requires_date_and_quantity(self):
        harvest = Harvest(planting=self.planting)
        with self.assertRaises(ValidationError) as raised:
            harvest.full_clean()
        self.assertIn("date", raised.exception.message_dict)
        self.assertIn("total_kg", raised.exception.message_dict)

    def test_inconsistent_harvest_totals_are_rejected(self):
        wrong_total = Harvest(
            planting=self.planting, date=date(2027, 8, 1),
            kg_per_da=100, total_kg=500,
        )
        with self.assertRaises(ValidationError) as raised:
            wrong_total.full_clean()
        self.assertIn("total_kg", raised.exception.message_dict)

        wrong_revenue = Harvest(
            planting=self.planting, date=date(2027, 8, 2),
            total_kg=1000, price_per_kg=10, revenue_try=500,
        )
        with self.assertRaises(ValidationError) as raised:
            wrong_revenue.full_clean()
        self.assertIn("revenue_try", raised.exception.message_dict)

    def test_harvest_form_allows_second_harvest(self):
        Harvest.objects.create(planting=self.planting, date=date(2027, 8, 1), total_kg=1000)
        form = HarvestForm(
            data={
                "planting": self.planting.pk,
                "date": "2027-08-15",
                "total_kg": "500",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.kg_per_da, Decimal("50.00"))


class InputDateRulesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000101", "secret", name="YüzBir")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="101/1", decare=10)
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel,
            year=2027,
            crop=self.crop,
            planted_on=date(2027, 4, 1),
            harvested_on=date(2027, 8, 20),
        )

    def test_application_requires_date_and_product(self):
        form = ApplicationForm(
            data={
                "planting": self.planting.pk,
                "date": "",
                "product": "",
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("date", form.errors)
        self.assertIn("product", form.errors)

    def test_application_date_must_be_inside_season(self):
        form = ApplicationForm(
            data={
                "planting": self.planting.pk,
                "date": "2027-09-01",
                "product": get_product("DAP", InputItem.Kind.FERTILIZER).pk,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("date", form.errors)

    def test_norm_requires_date_in_same_year(self):
        tohum = get_product("tohum", InputItem.Kind.SEED)
        required = NormForm(
            data={
                "year": 2027,
                "crop": self.crop.pk,
                "date": "",
                "product": tohum.pk,
                "rate_per_da": "12",
            },
            user=self.user,
        )
        self.assertFalse(required.is_valid())
        self.assertIn("date", required.errors)

        mismatch = NormForm(
            data={
                "year": 2027,
                "crop": self.crop.pk,
                "date": "2028-01-01",
                "product": tohum.pk,
                "rate_per_da": "12",
            },
            user=self.user,
        )
        self.assertFalse(mismatch.is_valid())
        self.assertIn("date", mismatch.errors)

    def test_norm_form_saves_date(self):
        tohum = get_product("tohum", InputItem.Kind.SEED)
        form = NormForm(
            data={
                "year": 2027,
                "crop": self.crop.pk,
                "date": "2027-05-01",
                "product": tohum.pk,
                "rate_per_da": "12",
                "unit_price": "100",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        obj = form.save(commit=False)
        obj.user = self.user
        obj.save()
        self.assertEqual(obj.date, date(2027, 5, 1))
        self.assertEqual(obj.product, tohum)
        self.assertEqual(obj.unit, "kg")


class PlantingDeletionGuardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000102", "secret", name="Yüzİki")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="102/1", decare=10)
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.planting = Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)
        self.application = Application.objects.create(
            planting=self.planting,
            date=date(2027, 5, 1),
            product=get_product("DAP", InputItem.Kind.FERTILIZER),
        )

    def test_planting_with_children_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.planting.delete()

    def test_delete_view_explains_blocked_planting(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_delete", args=["planting", self.planting.pk]),
            follow=True,
        )
        self.assertTrue(Planting.objects.filter(pk=self.planting.pk).exists())
        self.assertContains(response, "önce onları silin")

    def test_planting_can_be_deleted_after_children_removed(self):
        self.application.delete()
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_delete", args=["planting", self.planting.pk])
        )
        self.assertRedirects(response, reverse("record_list", args=["planting"]))
        self.assertFalse(Planting.objects.filter(pk=self.planting.pk).exists())


class CatalogueUniquenessTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000103", "secret", name="YüzÜç")
        self.other = User.objects.create_user("5550000104", "secret", name="YüzDört")

    def test_shared_catalogues_are_case_insensitively_unique(self):
        Aspect.objects.create(name="Özel yön")
        with self.assertRaises(ValidationError):
            Aspect(name="özel yön").full_clean()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Aspect.objects.create(name="ÖZEL YÖN")

        Fertilizer.objects.create(name="Kompost")
        with self.assertRaises(ValidationError):
            Fertilizer(name="kompost").full_clean()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Fertilizer.objects.create(name="Kompost")

    def test_scoped_catalogues_are_case_insensitively_unique_per_user(self):
        for model in (Locality, WaterSource, Block):
            model.objects.create(user=self.user, name="Pazarsu")
            with self.assertRaises(ValidationError):
                model(user=self.user, name="pazarsu").full_clean()
            model.objects.create(user=self.other, name="pazarsu")


class ApiRecordsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000105", "secret", name="YüzBeş")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="105/1", decare=Decimal("10.00"))
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.other_crop = Crop.objects.get_or_create(name=normalize_crop_name("arpa"))[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel,
            year=2027,
            crop=self.crop,
            planted_on=date(2027, 4, 1),
            harvested_on=date(2027, 8, 20),
        )
        Application.objects.create(
            planting=self.planting,
            date=date(2027, 5, 1),
            product=get_product("DAP", InputItem.Kind.FERTILIZER),
            rate_per_da=Decimal("2"),
            quantity=Decimal("20"),
            unit="kg",
        )
        Harvest.objects.create(
            planting=self.planting,
            date=date(2027, 8, 1),
            kg_per_da=Decimal("100"),
            total_kg=Decimal("1000"),
            moisture_pct=12.5,
            price_per_kg=Decimal("2"),
            revenue_try=Decimal("2000"),
        )
        Cost.objects.create(
            planting=self.planting,
            date=date(2027, 5, 10),
            item="mazot",
            quantity=Decimal("5"),
            amount_try=Decimal("125.50"),
        )
        cancelled = Planting.objects.create(
            parcel=self.parcel,
            year=2028,
            crop=self.other_crop,
            status=Planting.Status.CANCELLED,
        )
        Application.objects.create(
            planting=cancelled,
            date=date(2028, 5, 1),
            product=get_product("gizli", InputItem.Kind.FERTILIZER),
        )

    def test_api_filters_cancelled_and_returns_numeric_types(self):
        self.client.force_login(self.user)
        payload = self.client.get(reverse("api_records")).json()
        self.assertEqual(payload["total"], 4)
        self.assertEqual(payload["page"], 1)
        self.assertEqual(payload["last_page"], 1)
        kinds = [row["kind"] for row in payload["data"]]
        self.assertEqual(kinds, ["Ekim", "Gübre", "Hasat", "Maliyet"])
        self.assertNotIn("arpa", [row["crop"] for row in payload["data"]])
        self.assertNotIn("gizli", [row["item"] for row in payload["data"]])

        planting_row, app_row, harvest_row, cost_row = payload["data"]
        self.assertIsInstance(planting_row["year"], int)
        self.assertIsInstance(planting_row["decare"], float)
        self.assertEqual(planting_row["decare"], 10.0)
        self.assertIsInstance(app_row["rate_per_da"], float)
        self.assertIsInstance(app_row["quantity"], float)
        self.assertEqual(app_row["unit"], "kg")
        self.assertIsNone(app_row["amount_try"])
        self.assertIsInstance(harvest_row["total_kg"], float)
        self.assertIsInstance(harvest_row["moisture_pct"], float)
        self.assertIsInstance(harvest_row["amount_try"], float)
        self.assertIsInstance(cost_row["amount_try"], float)

    def test_api_pagination(self):
        self.client.force_login(self.user)
        page1 = self.client.get(reverse("api_records"), {"page": 1, "size": 2}).json()
        self.assertEqual(page1["total"], 4)
        self.assertEqual(page1["last_page"], 2)
        self.assertEqual(len(page1["data"]), 2)

        page2 = self.client.get(reverse("api_records"), {"page": 2, "size": 2}).json()
        self.assertEqual(page2["page"], 2)
        self.assertEqual(len(page2["data"]), 2)

        clamped = self.client.get(reverse("api_records"), {"page": 99, "size": 2}).json()
        self.assertEqual(clamped["page"], 2)
        self.assertEqual(len(clamped["data"]), 2)

    def test_api_record_list_has_norm_date_column(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["norm"]))
        columns = [c["label"] for c in response.context["columns"]]
        self.assertIn("Tarih", columns)


class InputCatalogueTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000110", "secret", name="YüzOn")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="110/1", decare=Decimal("10.00"))
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.planting = Planting.objects.create(
            parcel=self.parcel,
            year=2027,
            crop=self.crop,
            planted_on=date(2027, 4, 1),
            harvested_on=date(2027, 8, 20),
        )

    def test_default_products_seeded_with_kind_and_unit(self):
        expected = {
            "tohum": ("seed", "kg"),
            "DAP": ("fertilizer", "kg"),
            "Çapa": ("labor", "da"),
            "Sulama": ("irrigation", "m3"),
            "İlaç": ("pesticide", "lt"),
        }
        for name, (kind, unit) in expected.items():
            product = InputItem.objects.get(name__iexact=name)
            self.assertEqual(product.kind, kind)
            self.assertEqual(product.default_unit, unit)

    def test_input_item_names_are_case_insensitively_unique(self):
        InputItem.objects.create(name="Test Input", kind=InputItem.Kind.OTHER)
        with self.assertRaises(ValidationError):
            InputItem(name="test input", kind=InputItem.Kind.OTHER).full_clean()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InputItem.objects.create(name="TEST INPUT", kind=InputItem.Kind.OTHER)

    def test_legacy_norm_and_application_text_fields_are_removed(self):
        for model, fields in (
            (Norm, ("item", "kind", "rate_kg_da")),
            (Application, ("item", "kind", "rate_kg_da", "quantity_kg")),
        ):
            for field in fields:
                with self.assertRaises(FieldDoesNotExist):
                    model._meta.get_field(field)

    def test_forms_use_product_and_apply_default_units(self):
        tohum = get_product("tohum", InputItem.Kind.SEED)
        form = NormForm(
            data={
                "year": 2027,
                "crop": self.crop.pk,
                "date": "2027-03-01",
                "product": tohum.pk,
                "rate_per_da": "12",
                "unit": "",
                "unit_price": "100",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        norm = form.save(commit=False)
        norm.user = self.user
        norm.save()
        self.assertEqual(norm.product, tohum)
        self.assertEqual(norm.unit, "kg")

        spray = get_product("Test İlacı", InputItem.Kind.PESTICIDE, "lt")
        app_form = ApplicationForm(
            data={
                "planting": self.planting.pk,
                "date": "2027-05-01",
                "product": spray.pk,
                "rate_per_da": "0.5",
                "quantity": "5",
                "unit": "",
            },
            user=self.user,
        )
        self.assertTrue(app_form.is_valid(), app_form.errors)
        application = app_form.save()
        self.assertEqual(application.product, spray)
        self.assertEqual(application.quantity, Decimal("5.00"))
        self.assertEqual(application.unit, "lt")

    def test_forms_allow_explicit_unit_override(self):
        capa = get_product("Çapa", InputItem.Kind.LABOR, "da")
        form = ApplicationForm(
            data={
                "planting": self.planting.pk,
                "date": "2027-05-02",
                "product": capa.pk,
                "rate_per_da": "1",
                "quantity": "10",
                "unit": "saat",
            },
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().unit, "saat")

    def test_used_input_item_cannot_be_deleted(self):
        spray = get_product("Test İlacı", InputItem.Kind.PESTICIDE, "lt")
        Norm.objects.create(
            user=self.user,
            year=2027,
            crop=self.crop,
            date=date(2027, 3, 1),
            product=spray,
            rate_per_da=Decimal("0.5"),
        )
        with self.assertRaises(ProtectedError):
            spray.delete()

    def test_order_list_uses_product_units_for_labor_and_pesticide(self):
        capa = get_product("Çapa", InputItem.Kind.LABOR, "da")
        spray = get_product("Test İlacı", InputItem.Kind.PESTICIDE, "lt")
        Norm.objects.create(
            user=self.user,
            year=2027,
            crop=self.crop,
            date=date(2027, 3, 1),
            product=capa,
            rate_per_da=Decimal("1"),
            unit="da",
            unit_price=Decimal("100.00"),
        )
        Norm.objects.create(
            user=self.user,
            year=2027,
            crop=self.crop,
            date=date(2027, 5, 1),
            product=spray,
            rate_per_da=Decimal("0.5"),
            unit="lt",
            unit_price=Decimal("200.00"),
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("order_list"), {"year": 2027})
        rows = {row["item"]: row for row in response.context["rows"]}
        self.assertEqual(rows["Çapa"]["unit"], "da")
        self.assertEqual(rows["Çapa"]["quantity"], Decimal("10.0"))
        self.assertEqual(rows["Çapa"]["amount"], Decimal("1000.00"))
        self.assertEqual(rows["Test İlacı"]["unit"], "lt")
        self.assertEqual(rows["Test İlacı"]["quantity"], Decimal("5.0"))
        self.assertEqual(rows["Test İlacı"]["amount"], Decimal("1000.00"))
        self.assertEqual(response.context["total_amount"], Decimal("2000.00"))

class Phase5UITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000120", "secret", name="YüzYirmi")
        self.staff = User.objects.create_user(
            "5550000121", "secret", name="YüzYirmiBir", is_staff=True, is_superuser=True
        )
        self.parcel = Parcel.objects.create(
            user=self.user, cadastral_no="120/1", decare=Decimal("10.00"),
            climate_cell="merkez",
        )
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.block = Block.objects.create(user=self.user, name="Kuzey Blok")
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop=self.crop,
            planted_on=date(2027, 4, 1), harvested_on=date(2027, 8, 20),
        )
        self.product = get_product("DAP", InputItem.Kind.FERTILIZER)
        Norm.objects.create(
            user=self.user, year=2027, crop=self.crop, date=date(2027, 3, 1),
            product=self.product, rate_per_da=Decimal("2"), unit="kg",
            unit_price=Decimal("100"),
        )
        Application.objects.create(
            planting=self.planting, date=date(2027, 5, 1),
            product=self.product, rate_per_da=Decimal("2"), quantity=Decimal("20"),
            unit="kg",
        )
        Harvest.objects.create(
            planting=self.planting, date=date(2027, 8, 1),
            kg_per_da=Decimal("100"), total_kg=Decimal("1000"),
            moisture_pct=12.5, price_per_kg=Decimal("2"),
            revenue_try=Decimal("2000"),
        )
        Cost.objects.create(
            planting=self.planting, date=date(2027, 5, 10),
            item="mazot", quantity=Decimal("5"), unit="lt",
            unit_price=Decimal("25"), amount_try=Decimal("125.50"),
        )

    def test_records_have_single_tabbed_ui_actions_and_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["planting"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ekimler")
        for label in ("Normlar", "Uygulamalar", "Hasatlar", "Giderler"):
            self.assertContains(response, label)
        self.assertContains(response, "Düzenle")
        self.assertContains(response, "data-confirm=")
        self.assertNotContains(response, "tabulator")
        self.assertNotContains(response, 'id="kayitlar"')
        self.assertEqual(
            [item["kind"] for item in response.context["record_kinds"]],
            ["planting", "norm", "application", "harvest", "cost"],
        )
        self.assertRedirects(
            self.client.get(reverse("records")),
            reverse("record_list", args=["planting"]),
        )

        csv_response = self.client.get(
            reverse("record_list", args=["harvest"]), {"format": "csv"}
        )
        self.assertEqual(csv_response.status_code, 200)
        self.assertTrue(csv_response["Content-Type"].startswith("text/csv"))
        self.assertIn("agrotrace-harvest.csv", csv_response["Content-Disposition"])
        body = csv_response.content.decode("utf-8-sig")
        self.assertTrue(body.startswith("Yıl,Parsel,Ürün,Tarih"))
        self.assertIn("01.08.2027", body)

    def test_nav_is_list_driven_accessible_and_marks_active_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, 'id="mobile-menu"')
        self.assertContains(response, 'aria-label="Mobil Menü"')
        self.assertContains(response, 'id="theme-toggle"')
        self.assertContains(response, 'aria-label="Koyu Temaya Geç"')
        self.assertContains(response, 'data-theme="light"')
        self.assertContains(response, 'class="app-sidebar hidden lg:flex"')
        self.assertContains(response, 'class="app-topbar"')
        self.assertGreaterEqual(len(response.context["nav_groups"]), 4)
        self.assertEqual(
            [item["label"] for item in response.context["nav_items"] if item["active"]],
            ["Panel"],
        )
        self.assertContains(response, 'aria-current="page"')

        blocks = self.client.get(reverse("blocks"))
        self.assertEqual(
            [item["label"] for item in blocks.context["nav_items"] if item["active"]],
            ["Bloklar"],
        )
        records = self.client.get(reverse("record_list", args=["norm"]))
        self.assertEqual(
            [item["label"] for item in records.context["nav_items"] if item["active"]],
            ["Kayıtlar"],
        )

        self.client.cookies["theme"] = "dark"
        dark = self.client.get(reverse("dashboard"))
        self.assertContains(dark, 'data-theme="dark"')
        self.assertContains(dark, 'aria-label="Açık Temaya Geç"')

    def test_forms_expose_accessible_errors_required_markers_and_confirm_dialog(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("parcel_new"), {})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'role="alert"')
        self.assertContains(response, 'id="id_cadastral_no_error"')
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'aria-describedby="id_cadastral_no_error"')
        self.assertContains(response, 'href="#id_cadastral_no"')
        self.assertContains(response, "(zorunlu)")
        self.assertContains(response, 'for="id_cadastral_no"')

        planting_form = self.client.get(reverse("record_new", args=["planting"]))
        self.assertContains(planting_form, 'for="id_parcel"')
        self.assertNotContains(planting_form, "Gübreler")

        crop_list = self.client.get(reverse("crops"))
        self.assertContains(crop_list, 'id="confirm-dialog"')
        self.assertContains(crop_list, 'aria-labelledby="confirm-title"')
        self.assertContains(crop_list, "data-confirm-accept")
        self.assertContains(crop_list, "data-confirm-cancel")
        self.assertNotContains(crop_list, "onsubmit=")

        self.client.force_login(self.user)
        block_list = self.client.get(reverse("blocks"))
        self.assertContains(block_list, "data-confirm=")

        self.client.logout()
        login = self.client.post(reverse("login"), {})
        self.assertEqual(login.status_code, 200)
        self.assertContains(login, 'aria-describedby="id_phone_error"')
        self.assertContains(login, 'id="id_phone_error"')


    def test_login_uses_unfold_split_layout_with_photo(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "login-photo")
        self.assertContains(response, "core/img/login-bg.jpg")
        self.assertContains(response, "Tekrar hoş geldiniz")
        self.assertNotContains(response, "app-sidebar")
        self.assertNotContains(response, 'class="sr-only"')

    def test_dates_money_and_units_are_formatted_consistently(self):
        self.client.force_login(self.user)
        harvests = self.client.get(reverse("record_list", args=["harvest"]))
        self.assertContains(harvests, "01.08.2027")
        self.assertContains(harvests, "2.000,00 TL")
        self.assertNotContains(harvests, "2027-08-01")

        edit = self.client.get(reverse("record_edit", args=["planting", self.planting.pk]))
        self.assertContains(edit, "01.05.2027")
        self.assertContains(edit, "125,50 TL")
        self.assertContains(edit, "5,00 lt")

        order = self.client.get(reverse("order_list"), {"year": 2027})
        self.assertContains(order, "20,0 kg")
        self.assertContains(order, "100,00 TL")
        self.assertContains(order, "2.000,00 TL")

        norm = self.client.get(reverse("record_list", args=["norm"]))
        self.assertContains(norm, "01.03.2027")
        self.assertContains(norm, "100,00 TL")
        self.assertContains(norm, "Miktar / Dekar")

    def test_dashboard_and_climate_copy_are_consistent_and_free_of_dev_jargon(self):
        self.client.force_login(self.user)
        dashboard = self.client.get(reverse("dashboard"))
        for text in ("kalibre", "ERA5", "seed_climate", "prototip"):
            self.assertNotContains(dashboard, text)
        self.assertContains(dashboard, "kg/da Karşılığı")
        self.assertContains(dashboard, "Yazbaşı (mm)")
        self.assertContains(dashboard, "Tümünü Gör")
        self.assertContains(dashboard, "Toplam Alan")
        self.assertContains(dashboard, "Ekim Sayısı")
        self.assertNotContains(dashboard, "Çayır alanı")

        DailyClimate.objects.create(
            station="merkez", date=date(2026, 7, 20), rain_mm=5,
        )
        climate = self.client.get(reverse("climate"))
        for text in ("kalibre", "ERA5", "seed_climate", "prototip"):
            self.assertNotContains(climate, text)
        self.assertContains(climate, "kg/da Karşılığı")
        self.assertContains(climate, "Yazbaşı (mm)")

        empty = self.client.get(reverse("dashboard"))
        self.assertContains(empty, "Verim Penceresi")

    def test_climate_empty_state_has_user_facing_guidance(self):
        DailyClimate.objects.all().delete()
        self.client.force_login(self.user)
        response = self.client.get(reverse("climate"))
        self.assertContains(response, "Henüz iklim verisi yüklenmedi.")
        self.assertNotContains(response, "seed_climate")


class Stage1LabelsAndFormsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000091", "secret-pass-123", name="Birinci")
        self.parcel = Parcel.objects.create(user=self.user, cadastral_no="1/1", decare=Decimal("10.50"))
        self.crop = Crop.objects.get_or_create(name=normalize_crop_name("nohut"))[0]
        self.planting = Planting.objects.create(parcel=self.parcel, year=2027, crop=self.crop)

    def test_catalog_name_turkish_capitalization_rules(self):
        cases = {
            "nohut": "Nohut",
            "  kırmızı   nohut ": "Kırmızı Nohut",
            "kazım güzel": "Kazım Güzel",
            "ıspanak": "Ispanak",
            "isirgan": "İsirgan",
            "IĞDIR": "Iğdır",
            "İSTANBUL": "İstanbul",
            "DAP": "DAP",
            "dap": "DAP",
            "tohum": "Tohum",
        }
        for raw, expected in cases.items():
            self.assertEqual(normalize_catalog_name(raw), expected, raw)
        self.assertEqual(self.crop.name, "Nohut")

    def test_default_input_items_are_capitalized(self):
        self.assertTrue(InputItem.objects.filter(name="Tohum").exists())
        self.assertFalse(InputItem.objects.filter(name="tohum").exists())

    def test_parcel_form_hides_kind_and_table_hides_nitelik(self):
        form = ParcelForm(user=self.user)
        self.assertNotIn("kind", form.fields)
        self.assertEqual(form.fields["decare"].label, "Dekar")

        self.client.force_login(self.user)
        response = self.client.get(reverse("parcels"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Nitelik")
        self.assertNotContains(response, "Ev / ahır")
        self.assertContains(response, "Dekar")

        post = self.client.post(reverse("parcel_new"), {"cadastral_no": "2/1", "decare": "5"})
        self.assertRedirects(post, reverse("parcels"))
        created = Parcel.objects.get(user=self.user, cadastral_no="2/1")
        self.assertEqual(created.kind, Parcel.Kind.FIELD)
        self.assertEqual(created.decare, Decimal("5.00"))

    def test_branding_menu_and_cost_labels(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tarım Takibi")
        self.assertNotContains(response, "Tarla defteri")
        labels = [item["label"] for group in response.context["nav_groups"] for item in group["items"]]
        self.assertNotIn("Sipariş listesi", labels)
        self.assertIn("Giderler", labels)

        # Hidden from menu, but the page itself still works when opened directly.
        self.assertEqual(self.client.get(reverse("order_list")).status_code, 200)

        records = self.client.get(reverse("record_list", args=["cost"]))
        self.assertContains(records, '<h1 class="page-title">Giderler</h1>')

        cost_form = self.client.get(reverse("record_new", args=["cost"]))
        self.assertEqual(cost_form.status_code, 200)
        self.assertContains(cost_form, '<option value="da">dekar</option>')
        self.assertNotContains(cost_form, "Birim fiyat")
        self.assertEqual(cost_form.context["form"].fields["unit_price"].label, "Fiyat")
        self.assertEqual(cost_form.context["form"].fields["unit"].label, "Birim")

    def test_cost_form_unit_choices_preserve_legacy_values(self):
        form = CostForm(user=self.user)
        self.assertIsInstance(form.fields["unit"].widget, forms.Select)
        valid = CostForm(
            data={
                "planting": self.planting.pk,
                "date": "2027-05-01",
                "item": "Mazot",
                "unit": "lt",
                "quantity": "10",
                "unit_price": "30",
            },
            user=self.user,
        )
        self.assertTrue(valid.is_valid(), valid.errors)

        legacy = Cost.objects.create(
            planting=self.planting, date=date(2027, 5, 2), item="Yem", unit="çuval"
        )
        edit_form = CostForm(instance=legacy, user=self.user)
        self.assertIn(("çuval", "çuval"), edit_form.fields["unit"].choices)
        post_edit = CostForm(
            data={"planting": self.planting.pk, "date": "2027-05-02", "item": "Yem", "unit": "çuval"},
            instance=legacy,
            user=self.user,
        )
        self.assertTrue(post_edit.is_valid(), post_edit.errors)


class HeadingCaseConsistencyTests(TestCase):
    """Guard: multi-word headings, column headers and form labels use Turkish title case."""

    SKIP_TOKENS = {
        "/", "×", "·", "*", "(zorunlu)", "kg", "da", "lt", "mm", "cm", "m", "m³",
    }

    def assert_title_case(self, label, context=""):
        label_part = label.split("·")[0].strip()
        tokens = [t for t in label_part.split(" ") if t]
        for i, tok in enumerate(tokens):
            if i == 0 or tok in self.SKIP_TOKENS or tok.startswith("("):
                continue
            if "/" in tok or any(ch.isdigit() for ch in tok):
                continue
            if tok[0].islower():
                self.fail(f"{context}: {label!r} icinde '{tok}' kelimesi buyuk harfle baslamali")

    def check_html(self, html_text, url):
        patterns = [
            r"<th\b[^>]*>(.*?)</th>",
            r'<(?:h1|h2|h3|span)\b[^>]*class="[^"]*(?:page-title|card-title|stat-label)[^"]*"[^>]*>(.*?)</(?:h1|h2|h3|span)>',
            r'<label\b[^>]*class="label[\s"][^>]*>(.*?)</label>',
        ]
        for pattern in patterns:
            for frag in re.findall(pattern, html_text, flags=re.S):
                text = html.unescape(re.sub(r"<[^>]+>", " ", frag))
                text = " ".join(text.split()).replace("* ", "").strip()
                if text and text != "İşlemler":
                    self.assert_title_case(text, url)

    def test_authenticated_pages_have_consistent_heading_case(self):
        user = User.objects.create_user("5550000095", "secret-pass-123", name="Yönetim", is_staff=True)
        self.client.force_login(user)
        parcel = Parcel.objects.create(user=user, cadastral_no="5/1", decare=12)
        block = Block.objects.create(user=user, name="Pazarsu", direction="kuzey")
        crop = Crop.objects.create(name="sarı buğday")
        planting = Planting.objects.create(parcel=parcel, year=2026, crop=crop)
        Norm.objects.create(
            user=user, year=2026, crop=crop, date=date(2026, 3, 1),
            product=get_product("tohum", InputItem.Kind.SEED), rate_per_da=12, unit_price=100,
        )
        urls = [
            reverse("dashboard"),
            reverse("parcels"),
            reverse("parcel_new"),
            reverse("parcel_edit", args=[parcel.pk]),
            reverse("blocks"),
            reverse("block_new"),
            reverse("block_edit", args=[block.pk]),
            reverse("crops"),
            reverse("crop_new"),
            reverse("crop_edit", args=[crop.pk]),
            reverse("order_list"),
            reverse("climate"),
        ]
        for kind in ("planting", "norm", "application", "harvest", "cost"):
            urls.append(reverse("record_list", args=[kind]))
            urls.append(reverse("record_new", args=[kind]))
        urls.append(reverse("record_edit", args=["planting", planting.pk]))

        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.check_html(response.content.decode("utf-8"), url)

    def test_admin_unfold_sidebar_titles_use_title_case(self):
        for group in settings.UNFOLD["SIDEBAR"]["navigation"]:
            for item in group["items"]:
                self.assert_title_case(item["title"], "UNFOLD")


class AdminApiMcpIntegrationTests(TestCase):
    """MCP Streamable HTTP (/mcp/) and REST (/api/v1/) over admin_api_mcp."""

    def setUp(self):
        from admin_api_mcp.models import ApiToken

        self.token_model = ApiToken
        self.staff = User.objects.create_superuser(phone="5550000098", password="pass12345", name="Yönetici")
        self.parcel = Parcel.objects.create(user=self.staff, cadastral_no="10/1", decare=Decimal("20"))
        self.crop = Crop.objects.get(name="Nohut")
        self.planting = Planting.objects.create(
            parcel=self.parcel,
            year=2026,
            crop=self.crop,
            planted_on=date(2026, 4, 1),
            harvested_on=date(2026, 8, 10),
            status=Planting.Status.HARVESTED,
        )
        _, self.token = ApiToken.objects.create_token(self.staff, "claude-test", kind="mcp")

    def _post_mcp(self, payload, token=None, path="/mcp/"):
        headers = {}
        if token is not None:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        return self.client.post(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_ACCEPT="application/json",
            **headers,
        )

    def _rpc(self, method, params=None, token=None, req_id=1, path="/mcp/"):
        response = self._post_mcp(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
            token=token if token is not None else self.token,
            path=path,
        )
        return response.status_code, response.json() if response.content else {}

    def _tool(self, name, arguments, token=None, req_id=1):
        status, body = self._rpc("tools/call", {"name": name, "arguments": arguments}, token=token, req_id=req_id)
        result = (body or {}).get("result") or {}
        data = result.get("structuredContent")
        if data is None:
            text = (result.get("content") or [{}])[0].get("text")
            data = json.loads(text) if text else body
        return status, bool(result.get("isError")), data

    def _create_via_mcp(self, model, data, req_id=10, token=None):
        st, err, dry = self._tool("create_object", {"model": model, "data": data, "dry_run": True}, token=token, req_id=req_id)
        self.assertEqual(st, 200)
        self.assertFalse(err, dry)
        self.assertTrue(dry.get("valid"), dry)
        st, err, saved = self._tool(
            "create_object",
            {"model": model, "data": data, "confirm_token": dry["confirm_token"]},
            token=token,
            req_id=req_id + 1,
        )
        self.assertFalse(err, saved)
        return saved["object"]

    def test_initialize_tools_and_bearer_only_auth(self):
        r_init_anon = self._post_mcp({
            "jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "anon", "version": "1"}},
        })
        self.assertEqual(r_init_anon.status_code, 401)
        r = self._post_mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        self.assertEqual(r.status_code, 401)

        st, body = self._rpc("initialize", {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "test-client", "version": "1"},
        }, req_id=3)
        self.assertEqual(st, 200)
        result = body["result"]
        self.assertIn("AgroTrace kuralları", result.get("instructions", ""))
        self.assertIn("dekardır", result["instructions"])

        st, tools_body = self._rpc("tools/list", req_id=4)
        self.assertEqual(st, 200)
        names = sorted(t["name"] for t in tools_body["result"]["tools"])
        self.assertEqual(names, [
            "create_object", "delete_object", "describe_model", "get_history", "get_object",
            "list_models", "list_objects", "resolve_entities", "run_action", "run_view", "update_object",
        ])

        # Session cookie alone never authenticates MCP HTTP.
        self.client.force_login(self.staff)
        r_sess = self._post_mcp({"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {}})
        self.assertEqual(r_sess.status_code, 401)

        # Slash-less /mcp POST works without redirect.
        st_ns, _ = self._rpc("tools/list", req_id=6, path="/mcp")
        self.assertEqual(st_ns, 200)

    def test_user_model_is_hidden_on_mcp_and_rest(self):
        st, err, lm = self._tool("list_models", {})
        self.assertEqual(st, 200)
        self.assertFalse(err)
        paths = [m["model"] for m in lm["models"]]
        self.assertNotIn("core.user", paths)
        self.assertIn("core.parcel", paths)
        self.assertIn("core.cost", paths)

        st, err, _ = self._tool("get_object", {"model": "core.user", "id": self.staff.pk})
        self.assertTrue(err)

        r_user = self.client.get("/api/v1/core/user/", HTTP_AUTHORIZATION=f"Bearer {self.token}")
        self.assertEqual(r_user.status_code, 404)

    def test_writes_require_dry_run_and_confirm_and_bind_owner(self):
        count_before = Parcel.objects.count()
        st, err, res = self._tool("create_object", {
            "model": "core.parcel",
            "data": {"cadastral_no": "99/1", "decare": "12.50"},
        })
        self.assertTrue(err)
        self.assertEqual(res["error"], "dry_run_required")
        self.assertEqual(Parcel.objects.count(), count_before)

        st, err, dry = self._tool("create_object", {
            "model": "core.parcel",
            "data": {"cadastral_no": "99/1", "decare": "12.50"},
            "dry_run": True,
        })
        self.assertFalse(err, dry)
        self.assertTrue(dry["valid"])
        self.assertIn("confirm_token", dry)
        self.assertEqual(Parcel.objects.count(), count_before)

        saved = self._create_via_mcp("core.parcel", {"cadastral_no": "99/2", "decare": "12.50"})
        created = Parcel.objects.get(pk=saved["id"])
        self.assertEqual(created.user_id, self.staff.pk)
        self.assertEqual(created.decare, Decimal("12.50"))
        self.assertEqual(created.kind, Parcel.Kind.FIELD)

    def test_model_clean_calculations_and_validation_run_via_mcp(self):
        cost = self._create_via_mcp("core.cost", {
            "planting": self.planting.pk,
            "date": "2026-05-01",
            "item": "DAP gübresi",
            "unit": "kg",
            "quantity": "10",
            "unit_price": "25",
        })
        obj = Cost.objects.get(pk=cost["id"])
        self.assertEqual(obj.amount_try, Decimal("250.00"))

        st, err, ud = self._tool("update_object", {
            "model": "core.cost",
            "id": obj.pk,
            "data": {"unit_price": "30", "amount_try": None},
            "dry_run": True,
        })
        self.assertFalse(err, ud)
        self.assertTrue(ud["valid"], ud)
        _, err, _ = self._tool("update_object", {
            "model": "core.cost",
            "id": obj.pk,
            "data": {"unit_price": "30", "amount_try": None},
            "confirm_token": ud["confirm_token"],
        })
        self.assertFalse(err)
        obj.refresh_from_db()
        self.assertEqual(obj.amount_try, Decimal("300.00"))

        # Inconsistent update (leaving stale amount_try) is rejected by Model.clean().
        _, _, bad_upd = self._tool("update_object", {
            "model": "core.cost",
            "id": obj.pk,
            "data": {"unit_price": "50"},
            "dry_run": True,
        })
        self.assertFalse(bad_upd["valid"])

        harvest = self._create_via_mcp("core.harvest", {
            "planting": self.planting.pk,
            "date": "2026-08-01",
            "kg_per_da": "200",
            "price_per_kg": "30",
        }, req_id=20)
        h = Harvest.objects.get(pk=harvest["id"])
        self.assertEqual(h.total_kg, Decimal("4000.00"))
        self.assertEqual(h.revenue_try, Decimal("120000.00"))

        _, _, invalid_app = self._tool("create_object", {
            "model": "core.application",
            "data": {"planting": self.planting.pk, "date": "2026-03-01", "product": InputItem.objects.first().pk, "quantity": "5"},
            "dry_run": True,
        }, req_id=30)
        self.assertFalse(invalid_app["valid"])
        self.assertIn("Tarih ekim tarihinden önce olamaz.", str(invalid_app["errors"]))

        # History tool works with phone-based User (no .username attribute).
        st, err, hist = self._tool("get_history", {"model": "core.cost", "id": obj.pk})
        self.assertFalse(err, hist)
        self.assertTrue(hist["history"])

    def test_delete_preview_and_confirm(self):
        cost = Cost.objects.create(
            planting=self.planting, date=date(2026, 5, 2), item="Çapa", quantity=Decimal("5"), unit_price=Decimal("100"),
        )
        _, err, preview = self._tool("delete_object", {"model": "core.cost", "id": cost.pk})
        self.assertFalse(err, preview)
        self.assertTrue(Cost.objects.filter(pk=cost.pk).exists())
        self.assertTrue(preview.get("confirm_token"))

        _, err, done = self._tool("delete_object", {
            "model": "core.cost",
            "id": cost.pk,
            "confirm": True,
            "confirm_token": preview["confirm_token"],
        })
        self.assertFalse(err, done)
        self.assertFalse(Cost.objects.filter(pk=cost.pk).exists())

    def test_token_scopes_restrict_models_and_operations(self):
        _, view_token = self.token_model.objects.create_token(
            self.staff, "parcel-view", kind="mcp", scopes=["core.parcel:view"],
        )
        st, err, lm = self._tool("list_models", {}, token=view_token)
        self.assertFalse(err)
        self.assertEqual([m["model"] for m in lm["models"]], ["core.parcel"])

        _, err_list, _ = self._tool("list_objects", {"model": "core.norm"}, token=view_token)
        self.assertTrue(err_list)

        _, err_add, _ = self._tool("create_object", {
            "model": "core.parcel", "dry_run": True, "data": {"cadastral_no": "5/5"},
        }, token=view_token)
        self.assertTrue(err_add)

        st, err_ok, rows = self._tool("list_objects", {"model": "core.parcel"}, token=view_token)
        self.assertEqual(st, 200)
        self.assertFalse(err_ok, rows)
        self.assertEqual(rows["count"], 1)

    def test_non_superuser_api_token_sees_only_own_rows(self):
        from django.contrib.auth.models import Permission

        owner = User.objects.create_user("5550000097", "pass12345", name="Çiftçi", is_staff=True)
        owner.user_permissions.add(Permission.objects.get(codename="view_parcel"))
        own_parcel = Parcel.objects.create(user=owner, cadastral_no="77/1", decare=Decimal("5"))
        Parcel.objects.create(user=self.staff, cadastral_no="77/2", decare=Decimal("8"))
        _, scoped_token = self.token_model.objects.create_token(
            owner, "own-parcels", kind="mcp", scopes=["core.parcel:view"],
        )
        st, err, rows = self._tool("list_objects", {"model": "core.parcel"}, token=scoped_token)
        self.assertEqual(st, 200)
        self.assertFalse(err, rows)
        self.assertEqual(rows["count"], 1)
        self.assertEqual(Parcel.objects.get(pk=own_parcel.pk).cadastral_no, "77/1")

    def test_rest_coexists_with_existing_api_and_mcp_can_be_disabled(self):
        r_rest = self.client.get("/api/v1/core/parcel/", HTTP_AUTHORIZATION=f"Bearer {self.token}")
        self.assertEqual(r_rest.status_code, 200)

        self.client.force_login(self.staff)
        r_existing = self.client.get("/api/records/")
        self.assertEqual(r_existing.status_code, 200)
        self.assertIn("data", r_existing.json())

        with override_settings(ADMIN_API_MCP_ENABLED=False):
            r_off = self._post_mcp({"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": {}}, token=self.token)
            self.assertEqual(r_off.status_code, 404)

    def test_admin_token_pages_render_and_search_with_phone_user(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get("/admin/admin_api_mcp/apitoken/").status_code, 200)
        self.assertEqual(self.client.get("/admin/admin_api_mcp/apitoken/", {"q": "claude"}).status_code, 200)
        self.assertEqual(self.client.get("/admin/admin_api_mcp/apitoken/add/").status_code, 200)

    def test_all_user_owned_models_bind_owner_on_create(self):
        cases = [
            ("core.locality", {"name": "Kavakaltı"}),
            ("core.watersource", {"name": "Derbent Çayı"}),
            ("core.block", {"name": "Kuzey Blok", "direction": "Kuzey"}),
            ("core.measurement", {"date": "2026-05-01", "tmin": "5"}),
            ("core.document", {"name": "Tapu Belgesi", "path": "/docs/tapu.pdf"}),
        ]
        for idx, (model_path, payload) in enumerate(cases):
            saved = self._create_via_mcp(model_path, payload, req_id=100 + idx * 5)
            model = {
                "core.locality": Locality,
                "core.watersource": WaterSource,
                "core.block": Block,
                "core.measurement": Measurement,
                "core.document": Document,
            }[model_path]
            obj = model.objects.get(pk=saved["id"])
            self.assertEqual(obj.user_id, self.staff.pk, model_path)

        # Use a just-created Locality on a Parcel via FK id: passes both form and Model.clean().
        loc = Locality.objects.get(name="Kavakaltı")
        p_saved = self._create_via_mcp("core.parcel", {
            "cadastral_no": "120/4", "decare": "9", "locality": loc.pk,
        }, req_id=200)
        self.assertEqual(Parcel.objects.get(pk=p_saved["id"]).locality_id, loc.pk)

    def test_non_superuser_staff_token_cannot_write_on_other_users_records(self):
        from django.contrib.auth.models import Permission

        owner = User.objects.create_user("5550000096", "pass12345", name="Staff Çiftçi", is_staff=True)
        perms = [
            "view_parcel", "add_parcel", "change_parcel", "delete_parcel",
            "view_planting", "add_planting", "change_planting", "delete_planting",
            "view_cost", "add_cost", "change_cost", "delete_cost",
        ]
        owner.user_permissions.add(*[Permission.objects.get(codename=c) for c in perms])
        own_parcel = Parcel.objects.create(user=owner, cadastral_no="50/1", decare=Decimal("10"))
        other_parcel = Parcel.objects.create(user=self.staff, cadastral_no="60/1", decare=Decimal("15"))
        other_planting = Planting.objects.create(parcel=other_parcel, year=2026, crop=self.crop)

        scopes = ["core.parcel:*", "core.planting:*", "core.cost:*"]
        _, owner_token = self.token_model.objects.create_token(owner, "owner-writes", kind="mcp", scopes=scopes)

        # Legitimate write on own parcel succeeds.
        own_planting = self._create_via_mcp("core.planting", {
            "parcel": own_parcel.pk, "year": 2027, "crop": self.crop.pk, "status": "plan",
        }, req_id=300, token=owner_token)
        self.assertEqual(Planting.objects.get(pk=own_planting["id"]).parcel_id, own_parcel.pk)

        # Cross-user FK write on Planting.parcel is rejected by field validation (not saved).
        st, _, dry_p = self._tool("create_object", {
            "model": "core.planting", "dry_run": True,
            "data": {"parcel": other_parcel.pk, "year": 2027, "crop": self.crop.pk, "status": "plan"},
        }, token=owner_token, req_id=310)
        self.assertEqual(st, 200)
        self.assertFalse(dry_p.get("valid"), dry_p)
        self.assertIn("parcel", str(dry_p.get("errors")), dry_p)
        self.assertFalse(Planting.objects.filter(parcel=other_parcel, year=2027).exists())

        # Cross-user FK write on Cost.planting is also rejected.
        _, _, dry_c = self._tool("create_object", {
            "model": "core.cost", "dry_run": True,
            "data": {"planting": other_planting.pk, "date": "2026-05-01", "item": "Ure", "quantity": "5", "unit_price": "10"},
        }, token=owner_token, req_id=320)
        self.assertFalse(dry_c.get("valid"), dry_c)
        self.assertIn("planting", str(dry_c.get("errors")), dry_c)
        self.assertFalse(Cost.objects.filter(planting=other_planting).exists())

        # Read/update/delete on another user's row are blocked by scoped admin queryset.
        _, err_get, _ = self._tool("get_object", {"model": "core.parcel", "id": other_parcel.pk}, token=owner_token)
        self.assertTrue(err_get)
        _, err_upd, _ = self._tool("update_object", {
            "model": "core.parcel", "id": other_parcel.pk, "dry_run": True, "data": {"decare": "999"},
        }, token=owner_token)
        self.assertTrue(err_upd)
        _, err_del, _ = self._tool("delete_object", {"model": "core.parcel", "id": other_parcel.pk}, token=owner_token)
        self.assertTrue(err_del)
        other_parcel.refresh_from_db()
        self.assertEqual(other_parcel.decare, Decimal("15"))


class RegistrationTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def _valid_payload(self, **overrides):
        data = {
            "phone": "0555 321 00 01",
            "name": "Kazım Güzel",
            "password1": "Tarla-Kaydi-2026!",
            "password2": "Tarla-Kaydi-2026!",
        }
        data.update(overrides)
        return data

    def test_login_page_links_to_register_page(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="/kayit/"')
        reg = self.client.get(reverse("register"))
        self.assertEqual(reg.status_code, 200)
        self.assertContains(reg, "Üye Ol")
        self.assertContains(reg, "login-photo")

    def test_successful_signup_creates_standard_user_logs_in_and_isolates_data(self):
        other = User.objects.create_user("5550000002", "pass12345", name="Başka Çiftçi")
        other_parcel = Parcel.objects.create(user=other, cadastral_no="1/1", decare=Decimal("30"))
        count_before = User.objects.count()

        response = self.client.post(reverse("register"), self._valid_payload(), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, reverse("dashboard"), target_status_code=200)
        self.assertEqual(User.objects.count(), count_before + 1)

        user = User.objects.get(phone="5553210001")
        self.assertEqual(user.phone, "5553210001")  # normalized from 0555 321 00 01
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password("Tarla-Kaydi-2026!"))
        self.assertEqual(user.name, "Kazım Güzel")

        # User is logged in and lands on their own empty dashboard with + Yeni Parsel CTA.
        self.assertTrue(response.context["user"].is_authenticated)
        self.assertEqual(response.context["user"].pk, user.pk)
        self.assertContains(response, "+ Yeni Parsel")

        # Cannot see other user's parcel in list or edit URL, and cannot open admin.
        self.assertNotContains(response, "Başka Çiftçi")
        parcels_resp = self.client.get(reverse("parcels"))
        self.assertNotContains(parcels_resp, other_parcel.cadastral_no)
        self.assertEqual(self.client.get(reverse("parcel_edit", args=[other_parcel.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_duplicate_phone_and_phone_normalization(self):
        User.objects.create_user("5553210001", "pass12345", name="Mevcut")
        count_before = User.objects.count()
        response = self.client.post(reverse("register"), self._valid_payload(phone="+90 555 321 00 01"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), count_before)
        self.assertContains(response, "Bu telefonla kayıtlı bir hesap var.")

    def test_password_rules_mismatch_and_weak_passwords(self):
        # Mismatch
        r1 = self.client.post(reverse("register"), self._valid_payload(password2="Farkli-2026!"))
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, "Şifreler eşleşmiyor.")

        # Too short (<8)
        r2 = self.client.post(reverse("register"), self._valid_payload(password1="Ab1!", password2="Ab1!"))
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(User.objects.filter(phone="5553210001").exists())

        # Numeric-only (e.g. '12345678')
        r3 = self.client.post(reverse("register"), self._valid_payload(password1="12345678", password2="12345678"))
        self.assertEqual(r3.status_code, 200)
        self.assertFalse(User.objects.filter(phone="5553210001").exists())

        # Common password
        r4 = self.client.post(reverse("register"), self._valid_payload(password1="password", password2="password"))
        self.assertEqual(r4.status_code, 200)
        self.assertFalse(User.objects.filter(phone="5553210001").exists())

    def test_privilege_escalation_fields_in_post_are_ignored(self):
        self.client.post(reverse("register"), self._valid_payload(is_staff="on", is_superuser="on"))
        user = User.objects.get(phone="5553210001")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_signup_ip_rate_limit(self):
        # Invalid form POSTs still consume attempts (bots send junk), and never log in.
        with override_settings(BEHIND_PROXY=False):
            for _ in range(10):
                r = self.client.post(reverse("register"), {"phone": "bad"}, REMOTE_ADDR="203.0.113.10")
                self.assertEqual(r.status_code, 200)
            count_before = User.objects.count()
            blocked = self.client.post(reverse("register"), self._valid_payload(), REMOTE_ADDR="203.0.113.10")
            self.assertEqual(blocked.status_code, 429)
            self.assertContains(blocked, "Çok fazla kayıt denemesi", status_code=429)
            self.assertEqual(User.objects.count(), count_before)

            # Another remote IP is not affected by that bucket.
            other_ip = self.client.post(reverse("register"), self._valid_payload(phone="05550001122"), REMOTE_ADDR="203.0.113.11")
            self.assertEqual(other_ip.status_code, 302)

    def test_signup_rate_limit_forwarded_ip_isolated_and_spoofing_blocked(self):
        with override_settings(BEHIND_PROXY=True):
            # Bucket A fills up (first hop of XFF used even with extra proxy hops listed).
            for _ in range(10):
                r = self.client.post(
                    reverse("register"), {"phone": "bad"},
                    REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.20, 10.0.0.5",
                )
                self.assertEqual(r.status_code, 200)
            blocked_a = self.client.post(
                reverse("register"), {"phone": "bad"},
                REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.20",
            )
            self.assertEqual(blocked_a.status_code, 429)

            # Bucket B (different XFF client) is unaffected.
            ok_b = self.client.post(
                reverse("register"), {"phone": "bad"},
                REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="198.51.100.7",
            )
            self.assertEqual(ok_b.status_code, 200)

            # X-Real-IP fallback when XFF absent
            for _ in range(10):
                self.client.post(reverse("register"), {"phone": "bad"}, REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="192.0.2.9")
            r_real_blocked = self.client.post(reverse("register"), {"phone": "bad"}, REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="192.0.2.9")
            self.assertEqual(r_real_blocked.status_code, 429)

        with override_settings(BEHIND_PROXY=False):
            # Forged XFF cannot rotate buckets when not behind proxy.
            for _ in range(10):
                self.client.post(
                    reverse("register"), {"phone": "bad"},
                    REMOTE_ADDR="203.0.113.40", HTTP_X_FORWARDED_FOR=f"10.9.9.{_}",
                )
            blocked_real = self.client.post(
                reverse("register"), {"phone": "bad"},
                REMOTE_ADDR="203.0.113.40", HTTP_X_FORWARDED_FOR="10.8.8.8",
            )
            self.assertEqual(blocked_real.status_code, 429)

    def test_login_rate_limit_uses_forwarded_ip_per_client(self):
        User.objects.create_user("5550000042", "Tarla-Kaydi-2026!", name="Dört İki")
        with override_settings(BEHIND_PROXY=True):
            for _ in range(5):
                self.client.post(reverse("login"), {
                    "phone": "5550000042", "password": "wrong-pass",
                }, REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.60")
            blocked = self.client.post(reverse("login"), {
                "phone": "5550000042", "password": "Tarla-Kaydi-2026!",
            }, REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.60")
            self.assertContains(blocked, "Çok fazla başarısız deneme")

            # Different client IP can log in with the right password immediately.
            ok = self.client.post(reverse("login"), {
                "phone": "5550000042", "password": "Tarla-Kaydi-2026!",
            }, REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="198.51.100.99")
            self.assertEqual(ok.status_code, 302)

    def test_authenticated_user_visiting_register_redirects_to_dashboard(self):
        user = User.objects.create_user("5550000077", "pass12345", name="Yedinci")
        self.client.force_login(user)
        response = self.client.get(reverse("register"))
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
