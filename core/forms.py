import re

from django import forms

from .models import Block, Norm, Parcel, Planting, Season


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
        fields = ["cadastral_no", "locality", "block", "kind", "decare", "elevation_m", "slope_pct", "aspect", "notes"]
        labels = {
            "cadastral_no": "Ada / parsel",
            "locality": "Mevki",
            "block": "Blok",
            "kind": "Nitelik",
            "decare": "Dönüm",
            "elevation_m": "Rakım (m)",
            "slope_pct": "Eğim (%)",
            "aspect": "Bakı yönü",
            "notes": "Not",
        }
        widgets = {
            "cadastral_no": forms.TextInput(attrs={"placeholder": "örn. 705/6"}),
            "locality": forms.TextInput(attrs={"placeholder": "örn. Pazarsu"}),
            "aspect": forms.TextInput(attrs={"placeholder": "örn. KB, KD, B"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, farm=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.farm = farm
        self.fields["block"].required = False
        if farm is not None:
            self.fields["block"].queryset = Block.objects.filter(farm=farm)

    def clean_cadastral_no(self):
        cadastral_no = (self.cleaned_data.get("cadastral_no") or "").strip()
        if self.farm is not None:
            qs = Parcel.objects.filter(farm=self.farm, cadastral_no=cadastral_no)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Bu ada/parsel bu çiftlikte zaten kayıtlı.")
        return cadastral_no


class SeasonForm(forms.ModelForm):
    class Meta:
        model = Season
        fields = ["year", "name", "status"]


class PlantingForm(forms.ModelForm):
    class Meta:
        model = Planting
        fields = ["season", "parcel", "crop", "variety", "planted_on", "harvested_on", "status", "note"]
        widgets = {
            "planted_on": forms.DateInput(attrs={"type": "date"}),
            "harvested_on": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, farm=None, **kwargs):
        super().__init__(*args, **kwargs)
        if farm is not None:
            self.fields["season"].queryset = Season.objects.filter(farm=farm)
            self.fields["parcel"].queryset = Parcel.objects.filter(farm=farm)


class NormForm(forms.ModelForm):
    class Meta:
        model = Norm
        fields = ["season", "crop", "item", "kind", "rate_kg_da", "unit_price", "note"]

    def __init__(self, *args, farm=None, **kwargs):
        super().__init__(*args, **kwargs)
        if farm is not None:
            self.fields["season"].queryset = Season.objects.filter(farm=farm)
