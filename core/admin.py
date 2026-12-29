from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import ReadOnlyPasswordHashField
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password

from .models import (
    Application, Aspect, Block, Cost, Crop, DailyClimate, Document, Fertilizer,
    Harvest, HourlySoilClimate, InputItem, Locality, Measurement, Norm, Parcel,
    Planting, User, WaterSource,
)
from .models import normalize_phone


class AgroUserCreationForm(forms.ModelForm):
    password1 = forms.CharField(label="şifre", widget=forms.PasswordInput)
    password2 = forms.CharField(label="şifre tekrarı", widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ("phone", "name", "email", "is_active", "is_staff", "is_superuser")

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        if len(phone) != 10 or not phone.startswith("5"):
            raise ValidationError("Geçerli bir 5XX XXX XX XX cep telefonu yazın.")
        if User.objects.filter(phone=phone).exists():
            raise ValidationError("Bu telefon zaten kayıtlı.")
        return phone

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("password1") != cleaned.get("password2"):
            raise ValidationError("Şifreler eşleşmiyor.")
        if cleaned.get("password1"):
            validate_password(cleaned["password1"], user=self.instance)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.phone = self.cleaned_data["phone"]
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class AgroUserChangeForm(forms.ModelForm):
    password = ReadOnlyPasswordHashField(label="şifre")

    class Meta:
        model = User
        fields = (
            "phone", "name", "email", "password", "is_active", "is_staff",
            "is_superuser", "groups", "user_permissions",
        )

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        if len(phone) != 10 or not phone.startswith("5"):
            raise ValidationError("Geçerli bir 5XX XXX XX XX cep telefonu yazın.")
        if User.objects.filter(phone=phone).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Bu telefon zaten kayıtlı.")
        return phone


@admin.register(User)
class UserAdmin(DjangoUserAdmin, UnfoldModelAdmin):
    add_form = AgroUserCreationForm
    form = AgroUserChangeForm
    ordering = ("phone",)
    fieldsets = (
        (None, {"fields": ("phone", "password")}),
        ("Kişisel bilgi", {"fields": ("name", "email")}),
        ("Yetkiler", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Önemli tarihler", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("phone", "name", "email", "password1", "password2", "is_active", "is_staff", "is_superuser"),
        }),
    )
    list_display = ("phone", "name", "email", "is_staff", "is_active")
    search_fields = ("phone", "name")
    list_filter = ("is_staff", "is_active")


@admin.register(Crop)
class CropAdmin(UnfoldModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)
    ordering = ("name",)


@admin.register(InputItem)
class InputItemAdmin(UnfoldModelAdmin):
    list_display = ("name", "kind", "default_unit")
    list_filter = ("kind",)
    search_fields = ("name",)
    ordering = ("kind", "name")


@admin.register(Aspect)
class AspectAdmin(UnfoldModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Fertilizer)
class FertilizerAdmin(UnfoldModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Locality)
class LocalityAdmin(UnfoldModelAdmin):
    list_display = ("name", "user")
    list_filter = ("user",)
    search_fields = ("name",)
    list_select_related = ("user",)


@admin.register(WaterSource)
class WaterSourceAdmin(UnfoldModelAdmin):
    list_display = ("name", "user")
    list_filter = ("user",)
    search_fields = ("name",)
    list_select_related = ("user",)


@admin.register(Block)
class BlockAdmin(UnfoldModelAdmin):
    list_display = ("name", "user", "direction")
    list_filter = ("user",)
    list_select_related = ("user",)


@admin.register(Parcel)
class ParcelAdmin(UnfoldModelAdmin):
    list_display = ("cadastral_no", "locality", "block", "kind", "decare", "climate_cell", "user")
    list_filter = ("user", "kind", "climate_cell", "block")
    search_fields = ("cadastral_no", "locality__name")
    list_select_related = ("locality", "block", "user", "aspect", "water")


@admin.register(Planting)
class PlantingAdmin(UnfoldModelAdmin):
    list_display = ("year", "parcel", "crop", "variety", "parcel_decare", "planted_on", "harvested_on", "status")
    list_filter = ("year", "status", "parcel__user")
    search_fields = ("crop__name", "parcel__cadastral_no")
    filter_horizontal = ("fertilizers",)
    list_select_related = ("parcel", "crop", "parcel__user")

    @admin.display(description="dönüm", ordering="parcel__decare")
    def parcel_decare(self, obj):
        return obj.parcel.decare


@admin.register(Norm)
class NormAdmin(UnfoldModelAdmin):
    list_display = ("year", "crop", "date", "product", "rate_per_da", "unit", "unit_price")
    list_filter = ("user", "year", "product__kind", "crop")
    list_editable = ("rate_per_da", "unit_price")
    list_select_related = ("user", "crop", "product")


@admin.register(DailyClimate)
class DailyClimateAdmin(UnfoldModelAdmin):
    list_display = ("station", "date", "tmax", "tmin", "tmean", "rain_mm", "snow_cm", "radiation_mj", "et0_mm")
    list_filter = ("station",)
    search_fields = ("station",)
    list_per_page = 60
    date_hierarchy = "date"


@admin.register(HourlySoilClimate)
class HourlySoilClimateAdmin(UnfoldModelAdmin):
    list_display = ("station", "time", "temp_0_7", "temp_7_28", "moisture_0_7")
    list_filter = ("station",)
    list_per_page = 60


@admin.register(Application)
class ApplicationAdmin(UnfoldModelAdmin):
    list_display = ("planting", "date", "product", "rate_per_da", "quantity", "unit")
    list_filter = ("product__kind", "planting__parcel__user")
    list_select_related = ("planting", "planting__parcel", "planting__crop", "product")


@admin.register(Harvest)
class HarvestAdmin(UnfoldModelAdmin):
    list_display = ("planting", "date", "kg_per_da", "total_kg", "moisture_pct", "price_per_kg", "revenue_try")
    list_filter = ("planting__parcel__user",)
    list_select_related = ("planting", "planting__parcel", "planting__crop")


@admin.register(Cost)
class CostAdmin(UnfoldModelAdmin):
    list_display = ("planting", "date", "item", "unit", "quantity", "unit_price", "amount_try")
    list_filter = ("planting__parcel__user",)
    list_select_related = ("planting", "planting__parcel", "planting__crop")


@admin.register(Measurement)
class MeasurementAdmin(UnfoldModelAdmin):
    pass


@admin.register(Document)
class DocumentAdmin(UnfoldModelAdmin):
    pass
