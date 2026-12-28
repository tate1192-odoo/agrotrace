from django import forms
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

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
        if user is not None:
            self.fields["block"].queryset = Block.objects.filter(user=user)

    def clean_cadastral_no(self):
        cadastral_no = (self.cleaned_data.get("cadastral_no") or "").strip()
        if self.user is not None:
            qs = Parcel.objects.filter(user=self.user, cadastral_no=cadastral_no)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Bu ada/parsel zaten kayıtlı.")
        return cadastral_no


class CropFormMixin:
    """Per-user crop FK select plus an optional "yeni ürün" name that creates the crop on save."""

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["crop"].required = False
        if user is not None:
            self.fields["crop"].queryset = Crop.objects.filter(user=user)
        self.fields["new_crop"] = forms.CharField(
            label="Yeni ürün",
            max_length=60,
            required=False,
            help_text="Listede yoksa ürün adını yaz; kayıtla birlikte ürüne eklenir.",
            widget=forms.TextInput(attrs={"placeholder": "örn. nohut"}),
        )
        order = []
        for name in self.fields:
            if name == "new_crop":
                continue
            order.append(name)
            if name == "crop":
                order.append("new_crop")
        self.order_fields(order)

    def clean_crop(self):
        self._new_crop_resolved = False
        crop = self.cleaned_data.get("crop")
        if crop is not None:
            return crop
        new_name = normalize_crop_name(self.data.get("new_crop") or "")
        if new_name and self.user is not None:
            self._new_crop_resolved = True
            # Reuse an existing crop row when the typed name matches one, so
            # uniqueness checks see the real row. Otherwise keep validation
            # side-effect free; save() creates the Crop after validation.
            existing = Crop.objects.filter(user=self.user, name=new_name).first()
            if existing is not None:
                return existing
            return Crop(user=self.user, name=new_name)
        return crop

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        crop = self.cleaned_data.get("crop") if hasattr(self, "cleaned_data") else None
        if getattr(self, "_new_crop_resolved", False) and crop is not None and crop.pk is None:
            exclude.add("crop")
        return exclude

    def clean(self):
        cleaned_data = super().clean()
        new_name = normalize_crop_name(cleaned_data.get("new_crop") or "")
        crop = cleaned_data.get("crop")
        if new_name and crop is not None and not getattr(self, "_new_crop_resolved", False):
            self.add_error("new_crop", "Ürün seçtiniz; yeni ürün alanını boş bırakın.")
        elif new_name:
            if self.user is None:
                self.add_error("new_crop", "Yeni ürün eklemek için kullanıcı gerekli.")
            else:
                cleaned_data["new_crop"] = new_name
        elif crop is None:
            self.add_error("crop", "Ürün seçin ya da yeni ürün adı yazın.")
        return cleaned_data

    def save(self, commit=True):
        """Create a new crop only when the parent form is actually saved."""
        with transaction.atomic():
            obj = super().save(commit=False)
            new_name = self.cleaned_data.get("new_crop") or ""
            if new_name:
                if self.user is None:
                    raise DjangoValidationError("Yeni ürün eklemek için kullanıcı gerekli.")
                crop, _ = Crop.objects.get_or_create(user=self.user, name=new_name)
                obj.crop = crop
            if commit:
                obj.save()
                self.save_m2m()
        return obj


class PlantingForm(CropFormMixin, forms.ModelForm):
    class Meta:
        model = Planting
        fields = ["parcel", "year", "crop", "variety", "decare", "planted_on", "harvested_on", "status", "note"]
        widgets = {
            "planted_on": forms.DateInput(attrs={"type": "date"}),
            "harvested_on": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if user is not None:
            self.fields["parcel"].queryset = Parcel.objects.filter(user=user)


class NormForm(CropFormMixin, forms.ModelForm):
    class Meta:
        model = Norm
        fields = ["year", "crop", "item", "kind", "rate_kg_da", "unit_price", "note"]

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
    return Planting.objects.filter(parcel__user=user).select_related("parcel").order_by("-year", "parcel__cadastral_no")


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
        if user is not None:
            self.fields["planting"].queryset = _planting_choices(user)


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
        if user is not None:
            self.fields["planting"].queryset = _planting_choices(user)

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
        if user is not None:
            self.fields["planting"].queryset = _planting_choices(user)
