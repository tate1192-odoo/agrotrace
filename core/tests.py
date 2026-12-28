from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from .forms import ApplicationForm, NormForm, ParcelForm, PlantingForm
from .models import Application, Block, Harvest, Norm, Parcel, Planting, User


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
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop="nohut"
        )
        self.other_planting = Planting.objects.create(
            parcel=self.other_parcel, year=2027, crop="buğday"
        )

    def test_parcel_form_only_lists_users_blocks(self):
        form = ParcelForm(user=self.user)
        self.assertEqual(list(form.fields["block"].queryset), [self.block])

    def test_planting_form_rejects_another_users_parcel(self):
        form = PlantingForm(
            data={
                "parcel": self.other_parcel.pk,
                "year": 2027,
                "crop": "arpa",
                "status": Planting.Status.PLAN,
            },
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("parcel", form.errors)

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


class ValidationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000003", "secret", name="Üçüncü")
        self.parcel = Parcel.objects.create(
            user=self.user, cadastral_no="3/1", decare=10
        )
        self.planting = Planting.objects.create(
            parcel=self.parcel, year=2027, crop="nohut"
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
            crop="nohut",
            item="tohum",
            rate_kg_da=12,
            unit_price=Decimal("-1"),
        )
        self.assertFieldError(norm, "unit_price")


class NormDuplicateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("5550000004", "secret", name="Dördüncü")
        self.norm = Norm.objects.create(
            user=self.user, year=2027, crop="nohut", item="tohum", rate_kg_da=12
        )

    def test_duplicate_norm_is_rejected_by_form(self):
        form = NormForm(
            data={"year": 2027, "crop": "nohut", "item": "tohum", "kind": Norm.Kind.SEED, "rate_kg_da": 15},
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("item", form.errors)

    def test_editing_same_norm_is_allowed(self):
        form = NormForm(
            data={"year": 2027, "crop": "nohut", "item": "tohum", "kind": Norm.Kind.SEED, "rate_kg_da": 18},
            instance=self.norm,
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_duplicate_norm_via_view_shows_form_error(self):
        self.client.force_login(self.user)
        response = self.client.post(
            "/data/norm/new/",
            {"year": 2027, "crop": "nohut", "item": "tohum", "kind": Norm.Kind.SEED, "rate_kg_da": 15},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
