"""AgroTrace — core data model (parcel-based yearly notebook)."""
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


def q2(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


UNIT_SYMBOLS = {
    "kg": "kg",
    "lt": "lt",
    "da": "da",
    "adet": "adet",
    "saat": "saat",
    "m3": "m³",
}


def unit_label(value):
    """Canonical display symbol for an input unit code."""
    return UNIT_SYMBOLS.get(value, value or "")


def validate_season_date(planting, value, errors, field="date"):
    """Shared date rule for records attached to a planting."""
    if value is None:
        errors[field] = "Tarih zorunlu."
        return
    if planting is None:
        return
    if planting.planted_on and value < planting.planted_on:
        errors[field] = "Tarih ekim tarihinden önce olamaz."
    elif planting.harvested_on and value > planting.harvested_on:
        errors[field] = "Tarih hasat tarihinden sonra olamaz."


def normalize_phone(value):
    """Return a Turkish mobile number in canonical ``5xxxxxxxxx`` form."""
    digits = "".join(character for character in str(value or "") if character.isdigit())
    if len(digits) == 12 and digits.startswith("90"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


class UserManager(BaseUserManager):
    def create_user(self, phone, password=None, **extra):
        phone = normalize_phone(phone)
        if len(phone) != 10 or not phone.startswith("5"):
            raise ValueError("A valid Turkish mobile phone is required.")
        user = self.model(phone=phone, **extra)
        user.set_password(password or None)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra):
        extra.setdefault("name", "Yönetici")
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if not extra.get("is_staff") or not extra.get("is_superuser"):
            raise ValueError("Superuser must have is_staff and is_superuser.")
        return self.create_user(phone, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    phone = models.CharField("telefon", max_length=20, unique=True)
    name = models.CharField("ad", max_length=120)
    email = models.EmailField("e-posta", blank=True)
    is_active = models.BooleanField("aktif", default=True)
    is_staff = models.BooleanField("personel", default=False)
    date_joined = models.DateTimeField("kayıt", default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        verbose_name = "kullanıcı"
        verbose_name_plural = "kullanıcılar"

    def save(self, *args, **kwargs):
        self.phone = normalize_phone(self.phone)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.phone})"


class UserScopedModel(models.Model):
    """Base for user-owned top-level records (parcels, norms, measurements, documents)."""
    user = models.ForeignKey(User, on_delete=models.CASCADE)

    class Meta:
        abstract = True


CATALOG_ACRONYMS = frozenset({"DAP", "NPK", "MAP"})


def lower_tr(text):
    """Lowercase with Turkish I/İ rules (Python's .lower() is not locale-aware)."""
    return "".join({"I": "ı", "İ": "i"}.get(ch, ch.lower()) for ch in (text or ""))


def upper_tr_first(text):
    """Uppercase only the first character with Turkish I/İ rules."""
    if not text:
        return text
    first = {"i": "İ", "ı": "I"}.get(text[0], text[0].upper())
    return first + text[1:]


def normalize_catalog_name(value):
    """Canonical display name: single-spaced, each word capitalized (acronyms kept).

    Examples: 'nohut' -> 'Nohut', 'kırmızı nohut' -> 'Kırmızı Nohut',
    'ıspanak' -> 'Ispanak', 'isirgan' -> 'İsirgan', 'DAP' -> 'DAP'.
    """
    words = " ".join((value or "").split()).split(" ")
    cleaned = []
    for word in words:
        if not word:
            continue
        if word.upper() in CATALOG_ACRONYMS:
            cleaned.append(word.upper())
            continue
        lowered = lower_tr(word)
        cleaned.append(upper_tr_first(lowered))
    return " ".join(cleaned)


def normalize_crop_name(value):
    """Canonical crop spelling: trimmed, single-spaced, title-cased."""
    return normalize_catalog_name(value)


class Crop(models.Model):
    """Shared crop catalogue (admin-managed). Plantings and norms reference it by FK.

    Keyed by normalized name so 'Nohut'/'nohut'/'nohut ' can never split into
    two crops the order list fails to match together.
    """
    name = models.CharField("ürün", max_length=60, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "ürün"
        verbose_name_plural = "ürünler"

    def clean(self):
        self.name = normalize_crop_name(self.name)
        if not self.name:
            raise ValidationError({"name": "Ürün adı zorunlu."})

    def save(self, *args, **kwargs):
        self.name = normalize_crop_name(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


def normalize_lookup_name(value):
    """Canonical spelling for parcel attribute catalogues: trimmed, single-spaced."""
    return " ".join((value or "").split())


class Aspect(models.Model):
    """Shared slope-aspect catalogue (Kuzey, Güney, KD...)."""
    name = models.CharField("bakı yönü", max_length=20)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("name"), name="aspect_name_ci_unique")]
        ordering = ["name"]
        verbose_name = "bakı yönü"
        verbose_name_plural = "bakı yönleri"

    def clean(self):
        self.name = normalize_lookup_name(self.name)
        if not self.name:
            raise ValidationError({"name": "Bakı yönü zorunlu."})
        qs = Aspect.objects.filter(name__iexact=self.name)
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError({"name": "Bu bakı yönü zaten kayıtlı."})

    def save(self, *args, **kwargs):
        self.name = normalize_lookup_name(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Fertilizer(models.Model):
    """Shared fertilizer catalogue (DAP, üre, azot...)."""
    name = models.CharField("gübre", max_length=60)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("name"), name="fertilizer_name_ci_unique")]
        ordering = ["name"]
        verbose_name = "gübre"
        verbose_name_plural = "gübreler"

    def clean(self):
        self.name = normalize_lookup_name(self.name)
        if not self.name:
            raise ValidationError({"name": "Gübre adı zorunlu."})
        qs = Fertilizer.objects.filter(name__iexact=self.name)
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError({"name": "Bu gübre zaten kayıtlı."})

    def save(self, *args, **kwargs):
        self.name = normalize_lookup_name(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class InputItem(models.Model):
    """Shared Odoo-style input/product catalogue for norms and applications."""
    class Kind(models.TextChoices):
        SEED = "seed", "Tohum"
        FERTILIZER = "fertilizer", "Gübre"
        PESTICIDE = "pesticide", "İlaç"
        LABOR = "labor", "İşçilik"
        IRRIGATION = "irrigation", "Sulama"
        OTHER = "other", "Diğer"

    class Unit(models.TextChoices):
        KG = "kg", "kg"
        LT = "lt", "litre"
        DA = "da", "dekar"
        ADET = "adet", "adet"
        SAAT = "saat", "saat"
        M3 = "m3", "m³"

    kind_units = {
        Kind.SEED: Unit.KG,
        Kind.FERTILIZER: Unit.KG,
        Kind.PESTICIDE: Unit.LT,
        Kind.LABOR: Unit.DA,
        Kind.IRRIGATION: Unit.M3,
        Kind.OTHER: Unit.KG,
    }

    name = models.CharField("girdi adı", max_length=80)
    kind = models.CharField("tür", max_length=12, choices=Kind.choices, default=Kind.OTHER)
    default_unit = models.CharField(
        "varsayılan birim", max_length=10, choices=Unit.choices, default=Unit.KG
    )

    class Meta:
        constraints = [models.UniqueConstraint(Lower("name"), name="inputitem_name_ci_unique")]
        ordering = ["kind", "name"]
        verbose_name = "girdi"
        verbose_name_plural = "girdiler"

    @classmethod
    def default_unit_for_kind(cls, kind):
        return cls.kind_units.get(kind, cls.Unit.KG)

    def clean(self):
        self.name = normalize_catalog_name(self.name)
        if not self.name:
            raise ValidationError({"name": "Girdi adı zorunlu."})
        qs = InputItem.objects.filter(name__iexact=self.name)
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError({"name": "Bu girdi zaten kayıtlı."})

    def save(self, *args, **kwargs):
        self.name = normalize_catalog_name(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"


class ScopedCatalogueMixin:
    """Shared case-insensitive name validation for per-user catalogues."""

    label = "Ad"

    def clean(self):
        self.name = normalize_lookup_name(self.name)
        if not self.name:
            raise ValidationError({"name": f"{self.label} zorunlu."})
        if self.user_id:
            qs = type(self).objects.filter(user_id=self.user_id, name__iexact=self.name)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.exists():
                raise ValidationError({"name": f"Bu {self.label.lower()} zaten kayıtlı."})

    def save(self, *args, **kwargs):
        self.name = normalize_lookup_name(self.name)
        super().save(*args, **kwargs)


class Locality(ScopedCatalogueMixin, UserScopedModel):
    """Per-user locality (mevki) catalogue."""
    name = models.CharField("mevki", max_length=80)
    label = "Mevki"

    class Meta:
        constraints = [models.UniqueConstraint("user", Lower("name"), name="locality_user_name_ci_unique")]
        ordering = ["name"]
        verbose_name = "mevki"
        verbose_name_plural = "mevkiler"

    def __str__(self):
        return self.name


class WaterSource(ScopedCatalogueMixin, UserScopedModel):
    """Per-user water source catalogue (river, well, pond...)."""
    name = models.CharField("su kaynağı", max_length=120)
    label = "Su kaynağı"

    class Meta:
        constraints = [models.UniqueConstraint("user", Lower("name"), name="water_source_user_name_ci_unique")]
        ordering = ["name"]
        verbose_name = "su kaynağı"
        verbose_name_plural = "su kaynakları"

    def __str__(self):
        return self.name


class Block(ScopedCatalogueMixin, UserScopedModel):
    name = models.CharField("ad", max_length=80)
    direction = models.CharField("yön", max_length=120, blank=True)
    note = models.TextField("not", blank=True)
    label = "Blok"

    class Meta:
        constraints = [models.UniqueConstraint("user", Lower("name"), name="block_user_name_ci_unique")]
        ordering = ["name"]
        verbose_name = "blok"
        verbose_name_plural = "bloklar"

    def __str__(self):
        return self.name


class Parcel(UserScopedModel):
    class Kind(models.TextChoices):
        FIELD = "field", "Tarla"
        MEADOW = "meadow", "Çayır"
        HOUSE = "house", "Ev / ahır"

    class ClimateCell(models.TextChoices):
        MERKEZ = "merkez", "Merkez"
        KARAKUYU = "karakuyu", "Karakuyu"
        PAZARSU = "pazarsu", "Pazarsu"

    cadastral_no = models.CharField("ada/parsel", max_length=30)
    locality = models.ForeignKey(Locality, verbose_name="mevki", null=True, blank=True, on_delete=models.SET_NULL, related_name="parcels")
    block = models.ForeignKey(Block, verbose_name="blok", null=True, blank=True, on_delete=models.SET_NULL, related_name="parcels")
    kind = models.CharField("nitelik", max_length=10, choices=Kind.choices, default=Kind.FIELD)
    decare = models.DecimalField("dekar", max_digits=10, decimal_places=2, null=True, blank=True)
    elevation_m = models.FloatField("rakım (m)", null=True, blank=True)
    slope_pct = models.FloatField("eğim (%)", null=True, blank=True)
    aspect = models.ForeignKey(Aspect, verbose_name="bakı yönü", null=True, blank=True, on_delete=models.SET_NULL, related_name="parcels")
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    water_distance_m = models.FloatField("su mesafesi (m)", null=True, blank=True)
    water = models.ForeignKey(WaterSource, verbose_name="su kaynağı", null=True, blank=True, on_delete=models.SET_NULL, related_name="parcels")
    climate_cell = models.CharField("iklim hücresi", max_length=20, choices=ClimateCell.choices, blank=True)
    gdd5_calibrated = models.FloatField("kalibre GDD5", null=True, blank=True)
    rain_calibrated_mm = models.FloatField("kalibre yağış (mm)", null=True, blank=True)
    last_frost = models.CharField("son don (AA-GG)", max_length=5, blank=True)
    first_frost = models.CharField("ilk don (AA-GG)", max_length=5, blank=True)
    frost_free_days = models.IntegerField("donsuz gün", null=True, blank=True)
    season_start = models.CharField("sezon başı (AA-GG)", max_length=5, blank=True)
    season_end = models.CharField("sezon sonu (AA-GG)", max_length=5, blank=True)
    season_days = models.IntegerField("sezon gün", null=True, blank=True)
    source = models.CharField("kaynak", max_length=200, blank=True)
    notes = models.TextField("notlar", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "cadastral_no"], name="parcel_unique")]
        ordering = ["locality__name", "cadastral_no"]
        verbose_name = "parsel"
        verbose_name_plural = "parseller"

    def __str__(self):
        return f"{self.cadastral_no} · {self.locality or ''}"

    def clean(self):
        errors = {}
        self.cadastral_no = (self.cadastral_no or "").strip()
        if not self.cadastral_no:
            errors["cadastral_no"] = "Ada/parsel zorunlu."
        if self.block_id and self.user_id and self.block.user_id != self.user_id:
            errors["block"] = "Blok bu kullanıcıya ait değil."
        if self.locality_id and self.user_id and self.locality.user_id != self.user_id:
            errors["locality"] = "Mevki bu kullanıcıya ait değil."
        if self.water_id and self.user_id and self.water.user_id != self.user_id:
            errors["water"] = "Su kaynağı bu kullanıcıya ait değil."
        if self.decare is not None and self.decare < 0:
            errors["decare"] = "Dekar negatif olamaz."
        if self.slope_pct is not None and not 0 <= self.slope_pct <= 100:
            errors["slope_pct"] = "Eğim 0 ile 100 arasında olmalıdır."
        if self.lat is not None and not -90 <= self.lat <= 90:
            errors["lat"] = "Enlem -90 ile 90 arasında olmalıdır."
        if self.lon is not None and not -180 <= self.lon <= 180:
            errors["lon"] = "Boylam -180 ile 180 arasında olmalıdır."
        if errors:
            raise ValidationError(errors)


class Planting(models.Model):
    """One crop on one parcel in one year (the yearly notebook entry)."""
    class Status(models.TextChoices):
        PLAN = "plan", "Plan"
        PLANTED = "planted", "Ekildi"
        HARVESTED = "harvested", "Hasat"
        CANCELLED = "cancelled", "İptal"

    parcel = models.ForeignKey(Parcel, on_delete=models.PROTECT, related_name="plantings")
    year = models.IntegerField("yıl")
    crop = models.ForeignKey(Crop, verbose_name="ürün", on_delete=models.PROTECT, related_name="plantings")
    variety = models.CharField("çeşit", max_length=80, blank=True)
    planted_on = models.DateField("ekim tarihi", null=True, blank=True)
    harvested_on = models.DateField("hasat tarihi", null=True, blank=True)
    status = models.CharField("durum", max_length=10, choices=Status.choices, default=Status.PLAN)
    fertilizers = models.ManyToManyField(Fertilizer, verbose_name="gübreler", blank=True, related_name="plantings")
    note = models.TextField("not", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["parcel", "year", "crop"], name="planting_unique")]
        ordering = ["-year", "parcel__cadastral_no"]
        verbose_name = "ekim"
        verbose_name_plural = "ekimler"

    def clean(self):
        errors = {}
        if self.year is not None and not 1900 <= self.year <= 2200:
            errors["year"] = "Yıl 1900 ile 2200 arasında olmalıdır."
        if self.planted_on and self.harvested_on and self.planted_on > self.harvested_on:
            errors["harvested_on"] = "Hasat tarihi ekim tarihinden önce olamaz."
        if errors:
            raise ValidationError(errors)

    def related_counts(self):
        return {
            "applications": self.applications.count(),
            "harvests": self.harvests.count(),
            "costs": self.costs.count(),
        }

    def __str__(self):
        return f"{self.year} · {self.crop} · {self.parcel.cadastral_no}"


class Norm(UserScopedModel):
    """Plan norm per year × crop (seed, DAP, labour...). The order list is built from these."""
    Kind = InputItem.Kind
    Unit = InputItem.Unit

    year = models.IntegerField("yıl")
    crop = models.ForeignKey(Crop, verbose_name="ürün", on_delete=models.PROTECT, related_name="norms")
    date = models.DateField("tarih")
    product = models.ForeignKey(
        InputItem, verbose_name="girdi", on_delete=models.PROTECT, related_name="norms"
    )
    rate_per_da = models.DecimalField("miktar / dekar", max_digits=12, decimal_places=2)
    unit = models.CharField(
        "birim", max_length=10, choices=InputItem.Unit.choices, blank=True, default=""
    )
    unit_price = models.DecimalField("fiyat", max_digits=12, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "year", "crop", "product"], name="norm_unique")]
        ordering = ["-year", "crop__name", "date", "product__kind", "product__name"]
        verbose_name = "norm"
        verbose_name_plural = "normlar"

    def __str__(self):
        return f"{self.year} · {self.crop} · {self.product}"

    @property
    def unit_display(self):
        return unit_label(self.unit or (self.product.default_unit if self.product_id else ""))

    def clean(self):
        errors = {}
        if not self.product_id:
            errors["product"] = "Girdi zorunlu."
        elif not self.unit:
            self.unit = self.product.default_unit
        if self.year is not None and not 1900 <= self.year <= 2200:
            errors["year"] = "Yıl 1900 ile 2200 arasında olmalıdır."
        if self.date is None:
            errors["date"] = "Tarih zorunlu."
        elif self.year is not None and self.date.year != self.year:
            errors["date"] = "Norm tarihi norm yılıyla aynı yıl olmalıdır."
        if self.rate_per_da is not None and self.rate_per_da < 0:
            errors["rate_per_da"] = "Miktar negatif olamaz."
        if self.unit_price is not None and self.unit_price < 0:
            errors["unit_price"] = "Fiyat negatif olamaz."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.unit and self.product_id:
            self.unit = self.product.default_unit
        super().save(*args, **kwargs)


class Application(models.Model):
    """Input used on a planting (fertilizer, pesticide, labour, irrigation)."""
    Kind = InputItem.Kind
    Unit = InputItem.Unit

    planting = models.ForeignKey(Planting, verbose_name="ekim", on_delete=models.PROTECT, related_name="applications")
    date = models.DateField("tarih")
    product = models.ForeignKey(
        InputItem, verbose_name="girdi", on_delete=models.PROTECT, related_name="applications"
    )
    rate_per_da = models.DecimalField("doz / dekar", max_digits=10, decimal_places=2, null=True, blank=True)
    quantity = models.DecimalField("miktar", max_digits=10, decimal_places=2, null=True, blank=True)
    unit = models.CharField(
        "birim", max_length=10, choices=InputItem.Unit.choices, blank=True, default=""
    )
    note = models.TextField("not", blank=True)

    class Meta:
        ordering = ["date", "id"]
        verbose_name = "uygulama"
        verbose_name_plural = "uygulamalar"

    def __str__(self):
        return f"{self.planting} · {self.product}"

    @property
    def unit_display(self):
        return unit_label(self.unit or (self.product.default_unit if self.product_id else ""))

    def clean(self):
        errors = {}
        if not self.product_id:
            errors["product"] = "Girdi zorunlu."
        elif not self.unit:
            self.unit = self.product.default_unit
        for field in ("rate_per_da", "quantity"):
            value = getattr(self, field)
            if value is not None and value < 0:
                errors[field] = "Değer negatif olamaz."
        planting = self.planting if self.planting_id else None
        validate_season_date(planting, self.date, errors)
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.unit and self.product_id:
            self.unit = self.product.default_unit
        super().save(*args, **kwargs)


class Harvest(models.Model):
    planting = models.ForeignKey(Planting, verbose_name="ekim", on_delete=models.PROTECT, related_name="harvests")
    date = models.DateField("tarih")
    kg_per_da = models.DecimalField("kg/da", max_digits=10, decimal_places=2, null=True, blank=True)
    total_kg = models.DecimalField("toplam kg", max_digits=10, decimal_places=2, null=True, blank=True)
    moisture_pct = models.FloatField("nem (%)", null=True, blank=True)
    price_per_kg = models.DecimalField("TL/kg", max_digits=10, decimal_places=2, null=True, blank=True)
    revenue_try = models.DecimalField("gelir (TL)", max_digits=14, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["planting", "date"], name="harvest_unique")]
        ordering = ["date", "id"]
        verbose_name = "hasat"
        verbose_name_plural = "hasatlar"

    def clean(self):
        errors = {}
        if self.date is None:
            errors["date"] = "Tarih zorunlu."
        for field in ("kg_per_da", "total_kg"):
            value = getattr(self, field)
            if value is not None and value < 0:
                errors[field] = "Miktar negatif olamaz."
        if self.moisture_pct is not None and not 0 <= self.moisture_pct <= 100:
            errors["moisture_pct"] = "Nem oranı 0 ile 100 arasında olmalıdır."
        for field in ("price_per_kg", "revenue_try"):
            value = getattr(self, field)
            if value is not None and value < 0:
                errors[field] = "Değer negatif olamaz."

        if self.kg_per_da is None and self.total_kg is None:
            errors["total_kg"] = "Hasat miktarı (toplam kg veya kg/da) zorunlu."
        planting = self.planting if self.planting_id else None
        decares = None
        if planting is not None:
            decares = planting.parcel.decare
            validate_season_date(planting, self.date, errors)
        if decares is not None and decares > 0:
            if self.total_kg is not None and self.kg_per_da is not None:
                expected = q2(self.kg_per_da * decares)
                if abs(self.total_kg - expected) > Decimal("0.01"):
                    errors["total_kg"] = "Toplam kg, kg/da × parsel dekari ile uyumlu olmalıdır."
            elif self.total_kg is None and self.kg_per_da is not None:
                self.total_kg = q2(self.kg_per_da * decares)
            elif self.kg_per_da is None and self.total_kg is not None:
                self.kg_per_da = q2(self.total_kg / decares)
        elif planting is not None and self.total_kg is not None and self.kg_per_da is None:
            errors["kg_per_da"] = "Parsel dekari girilmeden kg/da hesaplanamaz."

        if self.total_kg is not None and self.total_kg >= 0:
            if self.price_per_kg is not None and self.revenue_try is not None:
                expected_revenue = q2(self.total_kg * self.price_per_kg)
                if abs(self.revenue_try - expected_revenue) > Decimal("0.01"):
                    errors["revenue_try"] = "Gelir, toplam kg × TL/kg ile uyumlu olmalıdır."
            elif self.revenue_try is None and self.price_per_kg is not None:
                self.revenue_try = q2(self.total_kg * self.price_per_kg)
            elif self.price_per_kg is None and self.revenue_try is not None and self.total_kg > 0:
                self.price_per_kg = q2(self.revenue_try / self.total_kg)

        if self.planting_id and self.date:
            qs = Harvest.objects.filter(planting_id=self.planting_id, date=self.date)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.exists():
                errors["date"] = "Bu ekim ve tarih için hasat zaten kayıtlı."
        if errors:
            raise ValidationError(errors)


class Cost(models.Model):
    planting = models.ForeignKey(Planting, verbose_name="ekim", on_delete=models.PROTECT, related_name="costs")
    date = models.DateField("tarih")
    item = models.CharField("kalem", max_length=100)
    unit = models.CharField("birim", max_length=20, blank=True)
    quantity = models.DecimalField("miktar", max_digits=10, decimal_places=2, null=True, blank=True)
    unit_price = models.DecimalField("fiyat", max_digits=12, decimal_places=2, null=True, blank=True)
    amount_try = models.DecimalField("tutar (TL)", max_digits=14, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        verbose_name = "gider"
        verbose_name_plural = "giderler"

    def clean(self):
        errors = {}
        if self.date is None:
            errors["date"] = "Tarih zorunlu."
        if self.quantity is not None and self.quantity < 0:
            errors["quantity"] = "Miktar negatif olamaz."
        for field in ("unit_price", "amount_try"):
            value = getattr(self, field)
            if value is not None and value < 0:
                errors[field] = "Değer negatif olamaz."
        if self.amount_try is None and self.quantity is not None and self.unit_price is not None:
            self.amount_try = q2(self.quantity * self.unit_price)
        elif self.amount_try is not None and self.quantity is not None and self.unit_price is not None:
            expected = q2(self.quantity * self.unit_price)
            if abs(self.amount_try - expected) > Decimal("0.01"):
                errors["amount_try"] = "Tutar, miktar × fiyat ile uyumlu olmalıdır."
        planting = self.planting if self.planting_id else None
        validate_season_date(planting, self.date, errors)
        if errors:
            raise ValidationError(errors)


class Measurement(UserScopedModel):
    """Field measurement log (own thermometer / rain gauge)."""
    date = models.DateField("tarih")
    parcel = models.ForeignKey(Parcel, verbose_name="parsel", null=True, blank=True, on_delete=models.SET_NULL, related_name="measurements")
    parcel_label = models.CharField("parsel yazısı", max_length=30, blank=True)
    locality = models.CharField("mevki", max_length=80, blank=True)
    elevation_m = models.FloatField("rakım (m)", null=True, blank=True)
    tmin = models.FloatField(null=True, blank=True)
    tmax = models.FloatField(null=True, blank=True)
    soil5 = models.FloatField("toprak 5 cm", null=True, blank=True)
    soil5_min = models.FloatField("toprak 5 cm min", null=True, blank=True)
    rain_mm = models.FloatField("yağış (mm)", null=True, blank=True)
    snow_cm = models.FloatField("kar (cm)", null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = "ölçüm"
        verbose_name_plural = "ölçümler"

    def clean(self):
        if self.parcel_id and self.user_id and self.parcel.user_id != self.user_id:
            raise ValidationError({"parcel": "Parsel bu kullanıcıya ait değil."})


class DailyClimate(models.Model):
    """Daily climate (ERA5 / ERA5-Land). Shared reference — per station."""
    station = models.CharField("istasyon", max_length=20)
    date = models.DateField("tarih")
    tmax = models.FloatField(null=True, blank=True)
    tmin = models.FloatField(null=True, blank=True)
    tmean = models.FloatField(null=True, blank=True)
    rain_mm = models.FloatField("yağış (mm)", null=True, blank=True)
    snow_cm = models.FloatField("kar (cm)", null=True, blank=True)
    radiation_mj = models.FloatField("radyasyon (MJ/m²)", null=True, blank=True)
    et0_mm = models.FloatField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["station", "date"], name="daily_climate_unique")]
        indexes = [models.Index(fields=["date"])]
        verbose_name = "günlük iklim"
        verbose_name_plural = "günlük iklim"


class HourlySoilClimate(models.Model):
    station = models.CharField("istasyon", max_length=20)
    time = models.DateTimeField("zaman")
    temp_0_7 = models.FloatField("toprak 0-7 °C", null=True, blank=True)
    temp_7_28 = models.FloatField("toprak 7-28 °C", null=True, blank=True)
    moisture_0_7 = models.FloatField("nem 0-7", null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["station", "time"], name="hourly_soil_climate_unique")]
        verbose_name = "saatlik toprak"
        verbose_name_plural = "saatlik toprak"


class Document(UserScopedModel):
    parcel = models.ForeignKey(Parcel, verbose_name="parsel", null=True, blank=True, on_delete=models.SET_NULL, related_name="documents")
    name = models.CharField("ad", max_length=160)
    kind = models.CharField("tür", max_length=40, blank=True)
    path = models.CharField("yol", max_length=300)
    date = models.DateField("tarih", null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        verbose_name = "belge"
        verbose_name_plural = "belgeler"

    def clean(self):
        if self.parcel_id and self.user_id and self.parcel.user_id != self.user_id:
            raise ValidationError({"parcel": "Parsel bu kullanıcıya ait değil."})
