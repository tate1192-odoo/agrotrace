from django import forms
from django.utils import timezone

from .models import (
    Application, Block, Cost, Crop, Harvest, Norm, Parcel, Planting,
    normalize_crop_name, normalize_phone,
)


def clean_phone(phone):
    """Normalise any phone spelling to '5xxxxxxxxx'.

    '0555 000 00 00', '+90 555 000 00 00', '(555) 000-0000' → '5550000000'
    """
    digits = normalize_phone(phone)
    if len(digits) != 10 or not digits.startswith("5"):
        raise forms.ValidationError("Geçerli bir 5XX XXX XX XX cep telefonu yazın.")
    return digits


class LoginForm(forms.Form):
    phone = forms.CharField(
        label="Telefon",
        max_length=20,
        widget=forms.TextInput(attrs={"inputmode": "tel", "autofocus": True, "placeholder": "5XX XXX XX XX", "autocomplete": "username"}),
    )
    password = forms.CharField(
        label="Şifre",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def clean_phone(self):
        return clean_phone(self.cleaned_data["phone"])


class CropForm(forms.ModelForm):
    class Meta:
        model = Crop
        fields = ["name"]
        labels = {"name": "Ürün adı"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "örn. nohut", "autofocus": True}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = normalize_crop_name(self.cleaned_data.get("name"))
        if not name:
            raise forms.ValidationError("Ürün adı zorunlu.")
        if self.user is not None:
            qs = Crop.objects.filter(user=self.user, name=name)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Bu ürün zaten kayıtlı.")
        return name


class BlockForm(forms.ModelForm):
    class Meta:
        model = Block
        fields = ["name", "direction", "note"]
        labels = {"name": "Blok adı", "direction": "Yön / konum", "note": "Not"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "örn. Pazarsu", "autofocus": True}),
            "direction": forms.TextInput(attrs={"placeholder": "örn. kuzeydoğu"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("Blok adı zorunlu.")
        if self.user is not None:
            qs = Block.objects.filter(user=self.user, name__iexact=name)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Bu blok adı zaten kayıtlı.")
        return name


class ParcelSelect(forms.Select):
    """Select widget that carries the parcel decare for the live readout."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            decare = instance.decare
            option["attrs"]["data-decare"] = "" if decare is None else f"{decare:.2f}".rstrip("0").rstrip(".")
        return option


class ParcelForm(forms.ModelForm):
    class Meta:
        model = Parcel
        fields = ["cadastral_no", "locality", "block", "kind", "decare", "elevation_m", "slope_pct", "aspect", "climate_cell", "notes"]
        labels = {
            "cadastral_no": "Ada / parsel",
            "locality": "Mevki",
            "block": "Blok",
            "kind": "Nitelik",
            "decare": "Dönüm",
            "elevation_m": "Rakım (m)",
            "slope_pct": "Eğim (%)",
            "aspect": "Bakı yönü",
            "climate_cell": "İklim hücresi",
            "notes": "Not",
        }
        widgets = {
            "cadastral_no": forms.TextInput(attrs={"placeholder": "örn. 705/6"}),
            "locality": forms.TextInput(attrs={"placeholder": "örn. Pazarsu"}),
            "aspect": forms.TextInput(attrs={"placeholder": "örn. KB, KD, B"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["block"].required = False
        self.fields["block"].empty_label = "Blok yok (isteğe bağlı)"
        if user is not None:
            self.fields["block"].queryset = Block.objects.filter(user=user)
        else:
            self.fields["block"].queryset = Block.objects.none()

    def clean_cadastral_no(self):
        cadastral_no = (self.cleaned_data.get("cadastral_no") or "").strip()
        if self.user is not None:
            qs = Parcel.objects.filter(user=self.user, cadastral_no=cadastral_no)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Bu ada/parsel zaten kayıtlı.")
        return cadastral_no


class CropChoiceMixin:
    """Restrict crop dropdown to the signed-in user's crop catalogue."""

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        field = self.fields.get("crop")
        if field is not None:
            field.queryset = Crop.objects.filter(user=user) if user is not None else Crop.objects.none()
            field.empty_label = "Ürün seçin"


class PlantingForm(CropChoiceMixin, forms.ModelForm):
    class Meta:
        model = Planting
        fields = ["parcel", "crop", "planted_on", "harvested_on", "status", "note"]
        labels = {
            "parcel": "Parsel",
            "crop": "Ürün",
            "planted_on": "Ekim tarihi",
            "harvested_on": "Hasat tarihi",
            "status": "Durum",
            "note": "Not",
        }
        widgets = {
            "parcel": ParcelSelect(),
            "planted_on": forms.DateInput(attrs={"type": "date"}),
            "harvested_on": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2, "placeholder": "İsteğe bağlı not"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if user is not None:
            self.fields["parcel"].queryset = Parcel.objects.filter(user=user).order_by("locality", "cadastral_no")
        else:
            self.fields["parcel"].queryset = Parcel.objects.none()
        self.fields["parcel"].empty_label = "Parsel seçin"
        self.fields["planted_on"].help_text = "Yıl, ekim tarihinin yılından otomatik alınır."

    def clean(self):
        cleaned_data = super().clean()
        if self.instance.pk:
            year = self.instance.year
        else:
            planted_on = cleaned_data.get("planted_on")
            year = planted_on.year if planted_on else timezone.localdate().year
        self.instance.year = year
        cleaned_data["year"] = year
        return cleaned_data

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        # The year is derived in clean(), not submitted as a field; keep it in
        # model validation so the parcel+year+crop uniqueness check still runs.
        if self.instance.year is not None:
            exclude.discard("year")
        return exclude


class NormForm(CropChoiceMixin, forms.ModelForm):
    class Meta:
        model = Norm
        fields = ["year", "crop", "item", "kind", "rate_kg_da", "unit_price", "note"]
        widgets = {
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if self.instance.pk is None:
            self.fields["year"].initial = timezone.localdate().year
        self.fields["year"].help_text = "Normun geçerli olduğu sezon."

    def clean(self):
        cleaned_data = super().clean()
        year = cleaned_data.get("year")
        crop = cleaned_data.get("crop")
        item = cleaned_data.get("item")
        if self.user is not None and year and crop and crop.pk and item:
            qs = Norm.objects.filter(user=self.user, year=year, crop=crop, item=item)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError({"item": "Bu yıl ürün ve kalem için norm zaten kayıtlı."})
        return cleaned_data


def _planting_choices(user):
    return Planting.objects.filter(parcel__user=user).select_related("parcel", "crop").order_by("-year", "parcel__cadastral_no")


def _setup_planting_field(form, user):
    field = form.fields["planting"]
    field.queryset = _planting_choices(user) if user is not None else Planting.objects.none()
    field.empty_label = "Ekim seçin"


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["planting", "date", "kind", "item", "rate_kg_da", "quantity_kg", "amount_try", "note"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        _setup_planting_field(self, user)


class HarvestForm(forms.ModelForm):
    class Meta:
        model = Harvest
        fields = ["planting", "date", "kg_per_da", "total_kg", "moisture_pct", "price_per_kg", "revenue_try", "note"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        _setup_planting_field(self, user)

    def clean_planting(self):
        planting = self.cleaned_data["planting"]
        qs = Harvest.objects.filter(planting=planting)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Bu ekime zaten hasat kaydı girilmiş.")
        return planting


class CostForm(forms.ModelForm):
    class Meta:
        model = Cost
        fields = ["planting", "date", "item", "unit", "quantity", "unit_price", "amount_try", "note"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        _setup_planting_field(self, user)
