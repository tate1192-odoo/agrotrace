from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import ReadOnlyPasswordHashField
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password

from admin_api_mcp import ApiAdminMixin
from admin_api_mcp.admin import ApiTokenAdmin, McpUserInstructionsAdmin
from admin_api_mcp.auth import get_token_model
from admin_api_mcp.models import McpUserInstructions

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


# API / MCP helpers (request.is_api is set by ApiRequestMiddleware / ApiRequestSite).
class ApiOwnerFieldsMixin:
    """Bind user-owned rows to the token user without requiring a `user` field from the agent.

    The form is instantiated with `instance=None` on create, so assign `user` on
    `self.instance` right after form `__init__` (before `form.is_valid()` runs
    `Model.clean()` ownership checks and before insert).
    """

    def get_form(self, request, obj=None, change=False, **kwargs):
        base_class = super().get_form(request, obj, change=change, **kwargs)
        if not getattr(request, "is_api", False):
            return base_class
        user = getattr(request, "user", None)

        class OwnerForm(base_class):
            def __init__(self, *args, **fkwargs):
                super().__init__(*args, **fkwargs)
                if not self.instance.user_id and getattr(user, "pk", None):
                    self.instance.user = user

        return OwnerForm


class ApiUserScopedQuerysetMixin:
    """Non-superuser staff API tokens see and reference only their own rows (superusers see all).

    Own-model rows are narrowed via get_api_queryset; user-owned FK form fields
    (parcel, planting, block, locality, water) are narrowed in get_form so a staff
    token cannot write a child record onto another user's parcel/planting.
    """

    user_lookup = "user"
    FK_USER_FILTERS = (
        ("parcel", "user"),
        ("planting", "parcel__user"),
        ("block", "user"),
        ("locality", "user"),
        ("water", "user"),
    )

    def get_api_queryset(self, request):
        qs = super().get_queryset(request)
        if not request.user.is_superuser and getattr(request.user, "pk", None):
            qs = qs.filter(**{self.user_lookup: request.user})
        return qs

    def get_form(self, request, obj=None, change=False, **kwargs):
        form_class = super().get_form(request, obj, change=change, **kwargs)
        if not getattr(request, "is_api", False) or request.user.is_superuser:
            return form_class
        for field_name, lookup in self.FK_USER_FILTERS:
            field = form_class.base_fields.get(field_name)
            if field is not None and hasattr(field, "queryset"):
                field.queryset = field.queryset.filter(**{lookup: request.user})
        return form_class


@admin.register(User)
class UserAdmin(DjangoUserAdmin, UnfoldModelAdmin):
    api_enabled = False
    mcp_enabled = False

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


# Package token admin search_fields reference `user__username`; our User uses `phone`.
# Registering our subclasses here also prevents AdminApiSite from re-registering the originals.
@admin.register(get_token_model())
class AgroApiTokenAdmin(ApiTokenAdmin):
    search_fields = ["name", "prefix", "user__phone"]


@admin.register(McpUserInstructions)
class AgroMcpUserInstructionsAdmin(McpUserInstructionsAdmin):
    search_fields = ["user__phone", "instructions"]


@admin.register(Crop)
class CropAdmin(ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Ürün kataloğu (Nohut, Buğday vb.). Ortak listedir; ekim ve norm kayıtları bu kataloğu kullanır."
    list_display = ("name",)
    search_fields = ("name",)
    ordering = ("name",)


@admin.register(InputItem)
class InputItemAdmin(ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Girdi kataloğu (Tohum, DAP, Üre vb.). Türü (kind: seed/fertilizer/pesticide/labor/irrigation/other) ve varsayılan birimi (default_unit) taşır."
    list_display = ("name", "kind", "default_unit")
    list_filter = ("kind",)
    search_fields = ("name",)
    ordering = ("kind", "name")


@admin.register(Aspect)
class AspectAdmin(ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Bakı yönü kataloğu (Kuzey, Güney, ...)."
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Fertilizer)
class FertilizerAdmin(ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Ekim kaydındaki gübreler çoklu seçim listesi (kullanıcı ekranında kapalı, katalog kaydıdır). Uygulanan gübreler için Application kaydı kullanılır."
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Locality)
class LocalityAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Kullanıcıya ait mevki (yerel bölge) adları. Sahibi (user) otomatik token kullanıcısıdır."
    api_fields = ("name",)
    list_display = ("name", "user")
    list_filter = ("user",)
    search_fields = ("name",)
    list_select_related = ("user",)


@admin.register(WaterSource)
class WaterSourceAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Kullanıcıya ait su kaynağı adları. Sahibi (user) otomatik token kullanıcısıdır."
    api_fields = ("name",)
    list_display = ("name", "user")
    list_filter = ("user",)
    search_fields = ("name",)
    list_select_related = ("user",)


@admin.register(Block)
class BlockAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Parselleri gruplayan blok. Sahibi (user) otomatik token kullanıcısıdır."
    api_fields = ("name", "direction", "note")
    list_display = ("name", "user", "direction")
    list_filter = ("user",)
    search_fields = ("name",)
    list_select_related = ("user",)


@admin.register(Parcel)
class ParcelAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = (
        "Arazi parseli. Alan `decare` alanında dekardır (`da` birim kodu da dekar demektir). "
        "Sahibi (user) otomatik token kullanıcısına bağlanır. Mevki, su kaynağı ve blok bu kullanıcıya ait olmalıdır."
    )
    api_fields = (
        "cadastral_no", "locality", "block", "decare", "elevation_m", "slope_pct",
        "aspect", "water", "climate_cell", "notes",
    )
    list_display = ("cadastral_no", "locality", "block", "kind", "decare", "climate_cell", "user")
    list_filter = ("user", "kind", "climate_cell", "block")
    search_fields = ("cadastral_no", "locality__name")
    list_select_related = ("locality", "block", "user", "aspect", "water")


@admin.register(Planting)
class PlantingAdmin(ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = (
        "Bir parselde bir yılda ekilen ürün kaydı. `year` yıl alanı zorunludur (ekim yılı); aynı parsel+yıl+ürün tekilidir. "
        "Alan (dekar) parselden okunur. Bağlı uygulama, hasat veya gider kaydı varsa ekim silinemez."
    )
    user_lookup = "parcel__user"
    api_fields = ("parcel", "year", "crop", "variety", "planted_on", "harvested_on", "status", "note")
    list_display = ("year", "parcel", "crop", "variety", "parcel_decare", "planted_on", "harvested_on", "status")
    list_filter = ("year", "status", "parcel__user")
    search_fields = ("crop__name", "parcel__cadastral_no")
    filter_horizontal = ("fertilizers",)
    list_select_related = ("parcel", "crop", "parcel__user")

    @admin.display(description="dekar", ordering="parcel__decare")
    def parcel_decare(self, obj):
        return obj.parcel.decare


@admin.register(Norm)
class NormAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = (
        "Ürün bazında dönüm (dekar) başına planlanan girdi normu: `rate_per_da` miktar, `unit` birim kodu (kg, lt, da...), "
        "`unit_price` fiyattır. `unit` boş bırakılırsa girdinin varsayılan birimi alınır. Tarih yılı `year` ile aynı olmalıdır."
    )
    api_fields = ("year", "crop", "date", "product", "rate_per_da", "unit", "unit_price", "note")
    list_display = ("year", "crop", "date", "product", "rate_per_da", "unit", "unit_price")
    list_filter = ("user", "year", "product__kind", "crop")
    search_fields = ("product__name", "crop__name")
    list_editable = ("rate_per_da", "unit_price")
    list_select_related = ("user", "crop", "product")


@admin.register(DailyClimate)
class DailyClimateAdmin(ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Ortak günlük iklim verisi (istasyon bazında). Genellikle salt okunur kullanılır."
    list_display = ("station", "date", "tmax", "tmin", "tmean", "rain_mm", "snow_cm", "radiation_mj", "et0_mm")
    list_filter = ("station",)
    search_fields = ("station",)
    list_per_page = 60
    date_hierarchy = "date"


@admin.register(HourlySoilClimate)
class HourlySoilClimateAdmin(ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Ortak saatlik toprak iklimi verisi (istasyon bazında). Genellikle salt okunur kullanılır."
    list_display = ("station", "time", "temp_0_7", "temp_7_28", "moisture_0_7")
    list_filter = ("station",)
    list_per_page = 60


@admin.register(Application)
class ApplicationAdmin(ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = (
        "Bir ekime uygulanan girdi kaydı (gübre, ilaç, tohum, işçilik, sulama). `rate_per_da` dekara doz, `quantity` toplam miktardır. "
        "Uygulamanın kendi para/tutar alanı yoktur; para giderleri Cost (Giderler) kayıtlarında tutulur. Tarih ekim–hasat arasında olmalıdır."
    )
    user_lookup = "planting__parcel__user"
    api_fields = ("planting", "date", "product", "rate_per_da", "quantity", "unit", "note")
    list_display = ("planting", "date", "product", "rate_per_da", "quantity", "unit")
    list_filter = ("product__kind", "planting__parcel__user")
    search_fields = ("product__name", "planting__parcel__cadastral_no")
    list_select_related = ("planting", "planting__parcel", "planting__crop", "product")


@admin.register(Harvest)
class HarvestAdmin(ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = (
        "Ekime ait hasat kaydı. `kg_per_da` veya `total_kg` verilince diğeri parsel dekarından model tarafından hesaplanır; "
        "`price_per_kg` (TL/kg) veya `revenue_try` (gelir) tutarlılığı model clean() ile doğrulanır. Aynı ekim ve tarihte ikinci hasat olmaz."
    )
    user_lookup = "planting__parcel__user"
    api_fields = ("planting", "date", "kg_per_da", "total_kg", "moisture_pct", "price_per_kg", "revenue_try", "note")
    list_display = ("planting", "date", "kg_per_da", "total_kg", "moisture_pct", "price_per_kg", "revenue_try")
    list_filter = ("planting__parcel__user",)
    search_fields = ("planting__parcel__cadastral_no",)
    list_select_related = ("planting", "planting__parcel", "planting__crop")


@admin.register(Cost)
class CostAdmin(ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = (
        "Kullanıcı arayüzünde Giderler adıyla görünen gider kaydı (ekime bağlı kalem). "
        "`item` gider kalemi, `unit` birim kodu (kg, lt, da...), `unit_price` fiyattır. "
        "`amount_try` (tutar) boş bırakılırsa `quantity × unit_price` model tarafından hesaplanır. Tarih ekim–hasat arasında olmalıdır. "
        "Fiyat veya miktar güncellenirken tutarın yeniden hesaplanması için `amount_try: null` gönderin (yoksa eski tutarla uyumsuzluk hatası verir)."
    )
    user_lookup = "planting__parcel__user"
    api_fields = ("planting", "date", "item", "unit", "quantity", "unit_price", "amount_try", "note")
    list_display = ("planting", "date", "item", "unit", "quantity", "unit_price", "amount_try")
    list_filter = ("planting__parcel__user",)
    search_fields = ("item", "note", "planting__parcel__cadastral_no")
    list_select_related = ("planting", "planting__parcel", "planting__crop")


@admin.register(Measurement)
class MeasurementAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Kullanıcının kendi arazi ölçüm kayıtları (sıcaklık, yağış, toprak ısısı)."
    api_fields = (
        "date", "parcel", "parcel_label", "locality", "elevation_m",
        "tmin", "tmax", "soil5", "soil5_min", "rain_mm", "snow_cm", "note",
    )
    user_lookup = "user"


@admin.register(Document)
class DocumentAdmin(ApiOwnerFieldsMixin, ApiUserScopedQuerysetMixin, ApiAdminMixin, UnfoldModelAdmin):
    mcp_description = "Parsellere bağlı belge kayıtları."
    api_fields = ("parcel", "name", "kind", "path", "date", "note")
