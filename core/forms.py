from django import forms
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone

from .models import (
    Application, Aspect, Block, Cost, Crop, Harvest, InputItem,
    Locality, Norm, Parcel, Planting, User, WaterSource, normalize_crop_name,
    normalize_lookup_name, normalize_phone,
)


class CheckboxSelectMultiple(forms.CheckboxSelectMultiple):
    """Checkbox group: put daisyUI classes on each input, not the wrapper div."""

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["attrs"].pop("class", None)
        return context


WIDGET_CLASSES = (
    (CheckboxSelectMultiple, "checkbox checkbox-primary"),
    (forms.CheckboxInput, "checkbox checkbox-primary"),
    (forms.SelectMultiple, "select w-full"),
    (forms.Select, "select w-full"),
    (forms.Textarea, "textarea w-full"),
    (forms.DateInput, "input w-full"),
    (forms.EmailInput, "input w-full"),
    (forms.PasswordInput, "input w-full"),
    (forms.NumberInput, "input w-full"),
    (forms.TextInput, "input w-full"),
)


def apply_daisy_classes(form):
    """Attach daisyUI classes to every widget rendered by a form."""
    for field in form.fields.values():
        widget = field.widget
        for widget_type, css in WIDGET_CLASSES:
            if isinstance(widget, widget_type):
                classes = widget.attrs.get("class", "")
                widget.attrs["class"] = f"{classes} {css}".strip()
                break


class DaisyFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_daisy_classes(self)


def clean_phone(phone):
    """Normalise any phone spelling to '5xxxxxxxxx'.

    '0555 000 00 00', '+90 555 000 00 00', '(555) 000-0000' → '5550000000'
    """
    digits = normalize_phone(phone)
    if len(digits) != 10 or not digits.startswith("5"):
        raise forms.ValidationError("Geçerli bir 5XX XXX XX XX cep telefonu yazın.")
    return digits


class LoginForm(DaisyFormMixin, forms.Form):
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


class RegisterForm(DaisyFormMixin, forms.Form):
    phone = forms.CharField(
        label="Telefon",
        max_length=20,
        widget=forms.TextInput(attrs={"inputmode": "tel", "autofocus": True, "placeholder": "5XX XXX XX XX", "autocomplete": "username"}),
    )
    name = forms.CharField(
        label="Ad Soyad",
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Adınız Soyadınız", "autocomplete": "name"}),
    )
    password1 = forms.CharField(
        label="Şifre",
        help_text="En az 8 karakter; yaygın veya yalnızca sayısal şifre olamaz.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Şifre Tekrarı",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_phone(self):
        phone = clean_phone(self.cleaned_data["phone"])
        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError("Bu telefonla kayıtlı bir hesap var. Giriş sayfasından giriş yapabilirsiniz.")
        return phone

    def clean_name(self):
        name = " ".join((self.cleaned_data.get("name") or "").split())
        if not name:
            raise forms.ValidationError("Ad Soyad zorunlu.")
        return name

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Şifreler eşleşmiyor.")
        elif p1:
            candidate = User(phone=cleaned.get("phone") or "", name=cleaned.get("name") or "")
            try:
                validate_password(p1, user=candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned


class CropForm(DaisyFormMixin, forms.ModelForm):
    class Meta:
        model = Crop
        fields = ["name"]
        labels = {"name": "Ürün Adı"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "örn. Nohut", "autofocus": True}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = normalize_crop_name(self.cleaned_data.get("name"))
        if not name:
            raise forms.ValidationError("Ürün adı zorunlu.")
        qs = Crop.objects.filter(name__iexact=name)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Bu ürün zaten kayıtlı.")
        return name


class BlockForm(DaisyFormMixin, forms.ModelForm):
    class Meta:
        model = Block
        fields = ["name", "direction", "note"]
        labels = {"name": "Blok Adı", "direction": "Yön / Konum", "note": "Not"}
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


class ParcelForm(DaisyFormMixin, forms.ModelForm):
    new_locality = forms.CharField(
        label="Yeni Mevki", max_length=80, required=False,
        help_text="Listede yoksa mevki adını yaz; kayıtla birlikte eklenir.",
        widget=forms.TextInput(attrs={"placeholder": "örn. Pazarsu"}),
    )
    new_water = forms.CharField(
        label="Yeni Su Kaynağı", max_length=120, required=False,
        help_text="Listede yoksa su kaynağı adını yaz; kayıtla birlikte eklenir.",
        widget=forms.TextInput(attrs={"placeholder": "örn. Pazarsu çayı"}),
    )

    class Meta:
        model = Parcel
        fields = ["cadastral_no", "locality", "block", "decare", "elevation_m", "slope_pct", "aspect", "water", "climate_cell", "notes"]
        labels = {
            "cadastral_no": "Ada / Parsel",
            "locality": "Mevki",
            "block": "Blok",
            "decare": "Dekar",
            "elevation_m": "Rakım (m)",
            "slope_pct": "Eğim (%)",
            "aspect": "Bakı Yönü",
            "water": "Su Kaynağı",
            "climate_cell": "İklim Hücresi",
            "notes": "Not",
        }
        widgets = {
            "cadastral_no": forms.TextInput(attrs={"placeholder": "örn. 705/6"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["block"].required = False
        self.fields["block"].empty_label = "Blok yok (isteğe bağlı)"
        if user is not None:
            self.fields["block"].queryset = Block.objects.filter(user=user)
            self.fields["locality"].queryset = Locality.objects.filter(user=user)
            self.fields["water"].queryset = WaterSource.objects.filter(user=user)
        else:
            self.fields["block"].queryset = Block.objects.none()
            self.fields["locality"].queryset = Locality.objects.none()
            self.fields["water"].queryset = WaterSource.objects.none()
        self.fields["locality"].empty_label = "Mevki yok (isteğe bağlı)"
        self.fields["aspect"].queryset = Aspect.objects.all()
        self.fields["aspect"].empty_label = "Bakı yönü yok (isteğe bağlı)"
        self.fields["water"].empty_label = "Su kaynağı yok (isteğe bağlı)"
        order = []
        for name in self.fields:
            if name in ("new_locality", "new_water"):
                continue
            order.append(name)
            if name == "locality":
                order.append("new_locality")
            if name == "water":
                order.append("new_water")
        self.order_fields(order)

    def clean_cadastral_no(self):
        cadastral_no = (self.cleaned_data.get("cadastral_no") or "").strip()
        if self.user is not None:
            qs = Parcel.objects.filter(user=self.user, cadastral_no=cadastral_no)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Bu ada/parsel zaten kayıtlı.")
        return cadastral_no

    def clean(self):
        cleaned_data = super().clean()
        if self.errors:
            return cleaned_data
        for field, text_field, model in (("locality", "new_locality", Locality), ("water", "new_water", WaterSource)):
            new_name = normalize_lookup_name(cleaned_data.get(text_field) or "")
            selected = cleaned_data.get(field)
            if new_name and selected is not None:
                self.add_error(text_field, "Seçim yaptınız; yeni ad alanını boş bırakın.")
            elif new_name:
                if self.user is None:
                    self.add_error(text_field, "Yeni kayıt eklemek için kullanıcı gerekli.")
                else:
                    existing = model.objects.filter(user=self.user, name__iexact=new_name).first()
                    cleaned_data[field] = existing if existing is not None else model(user=self.user, name=new_name)
        return cleaned_data

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        for field in ("locality", "water"):
            value = self.cleaned_data.get(field)
            if value is not None and value.pk is None:
                exclude.add(field)
        return exclude

    def save(self, commit=True):
        with transaction.atomic():
            obj = super().save(commit=False)
            for field in ("locality", "water"):
                value = getattr(obj, field, None)
                if value is not None and value.pk is None:
                    row, _ = value.__class__.objects.get_or_create(user=self.user, name=value.name)
                    setattr(obj, field, row)
            if commit:
                obj.save()
                self.save_m2m()
        return obj


class CropChoiceMixin:
    """Select from the shared crop catalogue."""

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        field = self.fields.get("crop")
        if field is not None:
            field.queryset = Crop.objects.all()
            field.empty_label = "Ürün seçin"


class PlantingForm(CropChoiceMixin, DaisyFormMixin, forms.ModelForm):
    class Meta:
        model = Planting
        fields = ["parcel", "crop", "planted_on", "harvested_on", "status", "note"]
        labels = {
            "parcel": "Parsel",
            "crop": "Ürün",
            "planted_on": "Ekim Tarihi",
            "harvested_on": "Hasat Tarihi",
            "status": "Durum",
            "note": "Not",
        }
        widgets = {
            "planted_on": forms.DateInput(attrs={"type": "date"}),
            "harvested_on": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2, "placeholder": "İsteğe bağlı not"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if user is not None:
            self.fields["parcel"].queryset = Parcel.objects.filter(user=user).order_by("locality__name", "cadastral_no")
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


class NormForm(CropChoiceMixin, DaisyFormMixin, forms.ModelForm):
    class Meta:
        model = Norm
        fields = ["year", "crop", "date", "product", "rate_per_da", "unit", "unit_price", "note"]
        labels = {
            "year": "Yıl",
            "crop": "Ürün",
            "date": "Tarih",
            "product": "Girdi",
            "rate_per_da": "Miktar / Dekar",
            "unit": "Birim",
            "unit_price": "Fiyat (TL)",
            "note": "Not",
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if self.instance.pk is None:
            self.fields["year"].initial = timezone.localdate().year
            self.fields["date"].initial = timezone.localdate()
        self.fields["year"].help_text = "Normun geçerli olduğu sezon."
        self.fields["date"].help_text = "Normun uygulanacağı tarih; yıl ile aynı olmalı."
        self.fields["product"].queryset = InputItem.objects.all()
        self.fields["product"].empty_label = "Girdi seçin"
        self.fields["unit"].required = False
        self.fields["unit"].empty_label = "Girdinin varsayılan birimi"

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get("product")
        if product is not None and not cleaned_data.get("unit"):
            cleaned_data["unit"] = product.default_unit
        year = cleaned_data.get("year")
        crop = cleaned_data.get("crop")
        if self.user is not None and year and crop and crop.pk and product:
            qs = Norm.objects.filter(
                user=self.user, year=year, crop=crop, product=product
            )
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError(
                    {"product": "Bu yıl ürün ve girdi için norm zaten kayıtlı."}
                )
        return cleaned_data


def _planting_choices(user):
    return Planting.objects.filter(parcel__user=user).select_related("parcel", "crop").order_by("-year", "parcel__cadastral_no")


def _setup_planting_field(form, user):
    field = form.fields["planting"]
    field.queryset = _planting_choices(user) if user is not None else Planting.objects.none()
    field.empty_label = "Ekim seçin"


class ApplicationForm(DaisyFormMixin, forms.ModelForm):
    class Meta:
        model = Application
        fields = ["planting", "date", "product", "rate_per_da", "quantity", "unit", "note"]
        labels = {
            "planting": "Ekim",
            "date": "Tarih",
            "product": "Girdi",
            "rate_per_da": "Doz / Dekar",
            "quantity": "Miktar",
            "unit": "Birim",
            "note": "Not",
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        _setup_planting_field(self, user)
        self.fields["product"].queryset = InputItem.objects.all()
        self.fields["product"].empty_label = "Girdi seçin"
        self.fields["unit"].required = False
        self.fields["unit"].empty_label = "Girdinin varsayılan birimi"

    def clean(self):
        cleaned_data = super().clean()
        product = cleaned_data.get("product")
        if product is not None and not cleaned_data.get("unit"):
            cleaned_data["unit"] = product.default_unit
        return cleaned_data


class HarvestForm(DaisyFormMixin, forms.ModelForm):
    class Meta:
        model = Harvest
        fields = ["planting", "date", "kg_per_da", "total_kg", "moisture_pct", "price_per_kg", "revenue_try", "note"]
        labels = {
            "planting": "Ekim",
            "date": "Tarih",
            "kg_per_da": "kg/da",
            "total_kg": "Toplam kg",
            "moisture_pct": "Nem (%)",
            "price_per_kg": "TL/kg",
            "revenue_try": "Gelir (TL)",
            "note": "Not",
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "note": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        _setup_planting_field(self, user)


class CostForm(DaisyFormMixin, forms.ModelForm):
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
        unit_choices = [("", "Birim seçin")] + list(InputItem.Unit.choices)
        known_values = {value for value, _ in unit_choices}
        current_unit = (
            self.data.get(self.add_prefix("unit"))
            if self.is_bound
            else (self.initial.get("unit") or getattr(self.instance, "unit", "") or "")
        )
        if current_unit and current_unit not in known_values:
            unit_choices.append((current_unit, current_unit))
        self.fields["unit"] = forms.ChoiceField(
            label="Birim",
            choices=unit_choices,
            required=False,
            widget=forms.Select(attrs={"class": "select w-full"}),
        )
