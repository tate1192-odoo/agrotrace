import re

from django import forms

from .models import Application, Block, Cost, Harvest, Norm, Parcel, Planting


def clean_phone(phone):
    """Normalise any phone spelling to '5xxxxxxxxx'.

    '0555 000 00 00', '+90 555 000 00 00', '(555) 000-0000' → '5550000000'
    """
    digits = re.sub(r"[^0-9]", "", phone or "")
    if len(digits) == 12 and digits.startswith("90"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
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


class PlantingForm(forms.ModelForm):
    class Meta:
        model = Planting
        fields = ["parcel", "year", "crop", "variety", "decare", "planted_on", "harvested_on", "status", "note"]
        widgets = {
            "planted_on": forms.DateInput(attrs={"type": "date"}),
            "harvested_on": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["parcel"].queryset = Parcel.objects.filter(user=user)


class NormForm(forms.ModelForm):
    class Meta:
        model = Norm
        fields = ["year", "crop", "item", "kind", "rate_kg_da", "unit_price", "note"]

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean(self):
        cleaned_data = super().clean()
        year = cleaned_data.get("year")
        crop = cleaned_data.get("crop")
        item = cleaned_data.get("item")
        if self.user is not None and year and crop and item:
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
