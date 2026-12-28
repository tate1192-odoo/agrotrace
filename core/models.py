"""AgroTrace — core data model (multi-farm: every operational table carries farm_id)."""
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    def create_user(self, phone, password=None, **extra):
        if not phone:
            raise ValueError("Phone is required.")
        user = self.model(phone=str(phone).strip(), **extra)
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

    def __str__(self):
        return f"{self.name} ({self.phone})"


class Farm(models.Model):
    name = models.CharField("ad", max_length=160, unique=True)
    city = models.CharField("il", max_length=60, blank=True)
    district = models.CharField("ilçe", max_length=60, blank=True)
    neighborhood = models.CharField("mahalle", max_length=80, blank=True)
    founded_on = models.DateField("kuruluş", null=True, blank=True)
    notes = models.TextField("notlar", blank=True)

    class Meta:
        verbose_name = "çiftlik"
        verbose_name_plural = "çiftlikler"

    def __str__(self):
        return self.name


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Sahip"
        WORKER = "worker", "Çalışan"
        ADVISOR = "advisor", "Danışman"
        ADMIN = "admin", "Admin"

    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField("rol", max_length=12, choices=Role.choices, default=Role.OWNER)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["farm", "user"], name="membership_unique"),
        ]
        verbose_name = "üyelik"
        verbose_name_plural = "üyelikler"

    def __str__(self):
        return f"{self.user} → {self.farm} ({self.role})"


class FarmScopedModel(models.Model):
    """Base for every farm-owned operational record: farm_id is required."""
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE)

    class Meta:
        abstract = True


class Block(FarmScopedModel):
    name = models.CharField("ad", max_length=80)
    direction = models.CharField("yön", max_length=120, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farm", "name"], name="block_unique")]
        ordering = ["name"]
        verbose_name = "blok"
        verbose_name_plural = "bloklar"

    def __str__(self):
        return self.name


class Parcel(FarmScopedModel):
    class Kind(models.TextChoices):
        FIELD = "field", "Tarla"
        MEADOW = "meadow", "Çayır"
        HOUSE = "house", "Ev / ahır"

    cadastral_no = models.CharField("ada/parsel", max_length=30)
    locality = models.CharField("mevki", max_length=80, blank=True)
    block = models.ForeignKey(Block, verbose_name="blok", null=True, blank=True, on_delete=models.SET_NULL, related_name="parcels")
    kind = models.CharField("nitelik", max_length=10, choices=Kind.choices, default=Kind.FIELD)
    cadastre_m2 = models.FloatField("kadastro m²", null=True, blank=True)
    decare = models.FloatField("dönüm", null=True, blank=True)
    elevation_m = models.FloatField("rakım (m)", null=True, blank=True)
    slope_pct = models.FloatField("eğim (%)", null=True, blank=True)
    aspect = models.CharField("bakı yönü", max_length=10, blank=True)
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    water_distance_m = models.FloatField("su mesafesi (m)", null=True, blank=True)
    water_name = models.CharField("su adı", max_length=120, blank=True)
    source = models.CharField("kaynak", max_length=200, blank=True)
    notes = models.TextField("notlar", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farm", "cadastral_no"], name="parcel_unique")]
        ordering = ["locality", "cadastral_no"]
        verbose_name = "parsel"
        verbose_name_plural = "parseller"

    def __str__(self):
        return f"{self.cadastral_no} · {self.locality}"


class Season(FarmScopedModel):
    class Status(models.TextChoices):
        PLAN = "plan", "Plan"
        PLANTED = "planted", "Ekildi"
        HARVESTED = "harvested", "Hasat"
        CANCELLED = "cancelled", "İptal"

    year = models.IntegerField("yıl")
    name = models.CharField("ad", max_length=80)
    status = models.CharField("durum", max_length=10, choices=Status.choices, default=Status.PLAN)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farm", "year", "name"], name="season_unique")]
        ordering = ["-year", "name"]
        verbose_name = "sezon"
        verbose_name_plural = "sezonlar"

    def __str__(self):
        return f"{self.year} · {self.name}"


class Planting(FarmScopedModel):
    class Status(models.TextChoices):
        PLAN = "plan", "Plan"
        PLANTED = "planted", "Ekildi"
        HARVESTED = "harvested", "Hasat"
        CANCELLED = "cancelled", "İptal"

    season = models.ForeignKey(Season, on_delete=models.CASCADE, related_name="plantings")
    parcel = models.ForeignKey(Parcel, on_delete=models.CASCADE, related_name="plantings")
    crop = models.CharField("ürün", max_length=60)
    variety = models.CharField("çeşit", max_length=80, blank=True)
    planted_on = models.DateField("ekim tarihi", null=True, blank=True)
    harvested_on = models.DateField("hasat tarihi", null=True, blank=True)
    status = models.CharField("durum", max_length=10, choices=Status.choices, default=Status.PLAN)
    note = models.TextField("not", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farm", "season", "parcel", "crop"], name="planting_unique")]
        verbose_name = "ekim"
        verbose_name_plural = "ekimler"

    def __str__(self):
        return f"{self.season} · {self.crop} · {self.parcel.cadastral_no}"


class Norm(FarmScopedModel):
    """Norm per season × crop (seed, DAP, AS, Zn...). The order list is built from these."""
    class Kind(models.TextChoices):
        SEED = "seed", "Tohum"
        FERTILIZER = "fertilizer", "Gübre"
        LABOR = "labor", "Çapa / işçilik"
        PESTICIDE = "pesticide", "İlaç"
        OTHER = "other", "Diğer"

    season = models.ForeignKey(Season, on_delete=models.CASCADE, related_name="norms")
    crop = models.CharField("ürün", max_length=60)
    item = models.CharField("kalem", max_length=60)
    kind = models.CharField("tür", max_length=10, choices=Kind.choices, default=Kind.FERTILIZER)
    rate_kg_da = models.FloatField("doz (kg/da)")
    unit_price = models.DecimalField("birim fiyat", max_digits=12, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farm", "season", "crop", "item"], name="norm_unique")]
        ordering = ["season", "crop", "kind", "item"]
        verbose_name = "norm"
        verbose_name_plural = "normlar"

    def __str__(self):
        return f"{self.season.year} · {self.crop} · {self.item}"


class Application(FarmScopedModel):
    class Kind(models.TextChoices):
        FERTILIZER = "fertilizer", "Gübre"
        PESTICIDE = "pesticide", "İlaç"
        LABOR = "labor", "Çapa"
        IRRIGATION = "irrigation", "Sulama"

    planting = models.ForeignKey(Planting, verbose_name="ekim", null=True, blank=True, on_delete=models.SET_NULL, related_name="applications")
    date = models.DateField("tarih", null=True, blank=True)
    kind = models.CharField("tür", max_length=10, choices=Kind.choices, default=Kind.FERTILIZER)
    item = models.CharField("kalem", max_length=80, blank=True)
    rate_kg_da = models.FloatField("doz (kg/da)", null=True, blank=True)
    amount_try = models.DecimalField("tutar (TL)", max_digits=12, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        verbose_name = "uygulama"
        verbose_name_plural = "uygulamalar"


class Harvest(FarmScopedModel):
    planting = models.ForeignKey(Planting, verbose_name="ekim", null=True, blank=True, on_delete=models.SET_NULL, related_name="harvests")
    date = models.DateField("tarih", null=True, blank=True)
    kg_per_da = models.FloatField("kg/da", null=True, blank=True)
    total_kg = models.FloatField("toplam kg", null=True, blank=True)
    moisture_pct = models.FloatField("nem (%)", null=True, blank=True)
    price_per_kg = models.DecimalField("TL/kg", max_digits=10, decimal_places=2, null=True, blank=True)
    revenue_try = models.DecimalField("gelir (TL)", max_digits=14, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        verbose_name = "hasat"
        verbose_name_plural = "hasatlar"


class Cost(FarmScopedModel):
    season = models.ForeignKey(Season, verbose_name="sezon", null=True, blank=True, on_delete=models.CASCADE, related_name="costs")
    item = models.CharField("kalem", max_length=100)
    unit = models.CharField("birim", max_length=20, blank=True)
    quantity = models.FloatField("miktar", null=True, blank=True)
    unit_price = models.DecimalField("birim fiyat", max_digits=12, decimal_places=2, null=True, blank=True)
    amount_try = models.DecimalField("tutar (TL)", max_digits=14, decimal_places=2, null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        verbose_name = "maliyet"
        verbose_name_plural = "maliyetler"


class Measurement(FarmScopedModel):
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


class Document(FarmScopedModel):
    parcel = models.ForeignKey(Parcel, verbose_name="parsel", null=True, blank=True, on_delete=models.SET_NULL, related_name="documents")
    name = models.CharField("ad", max_length=160)
    kind = models.CharField("tür", max_length=40, blank=True)
    path = models.CharField("yol", max_length=300)
    date = models.DateField("tarih", null=True, blank=True)
    note = models.TextField("not", blank=True)

    class Meta:
        verbose_name = "belge"
        verbose_name_plural = "belgeler"
