import django.db.models.deletion
from django.db import migrations, models
from django.db.models.functions import Lower

KIND_UNIT = {
    "seed": "kg",
    "fertilizer": "kg",
    "pesticide": "lt",
    "labor": "da",
    "irrigation": "m3",
    "other": "kg",
}

KIND_LABELS = {
    "seed": "Tohum",
    "fertilizer": "Gübre",
    "pesticide": "İlaç",
    "labor": "İşçilik",
    "irrigation": "Sulama",
    "other": "Girdi",
}

DEFAULT_PRODUCTS = (
    ("tohum", "seed", "kg"),
    ("DAP", "fertilizer", "kg"),
    ("Üre", "fertilizer", "kg"),
    ("Amonyum sülfat", "fertilizer", "kg"),
    ("Azot", "fertilizer", "kg"),
    ("Çapa", "labor", "da"),
    ("Sulama", "irrigation", "m3"),
    ("İlaç", "pesticide", "lt"),
)


def normalize_name(value):
    return " ".join((value or "").split())


def migrate_inputs(apps, schema_editor):
    InputItem = apps.get_model("core", "InputItem")
    Norm = apps.get_model("core", "Norm")
    Application = apps.get_model("core", "Application")

    def get_product(name, kind, default_unit=None):
        clean_name = normalize_name(name) or KIND_LABELS.get(kind, "Girdi")
        existing = InputItem.objects.filter(name__iexact=clean_name).order_by("id").first()
        if existing is not None:
            return existing
        return InputItem.objects.create(
            name=clean_name,
            kind=kind if kind in KIND_UNIT else "other",
            default_unit=default_unit or KIND_UNIT.get(kind, "kg"),
        )

    for name, kind, unit in DEFAULT_PRODUCTS:
        get_product(name, kind, unit)

    seen_norms = set()
    for norm in Norm.objects.all().order_by("id").iterator():
        kind = norm.kind if norm.kind in KIND_UNIT else "other"
        product = get_product(norm.item, kind, KIND_UNIT[kind])
        key = (norm.user_id, norm.year, norm.crop_id, product.pk)
        if key in seen_norms:
            # Case/spacing variants collapse into one product; keep every row
            # valid by giving the later duplicate its own catalogue entry.
            base = f"{normalize_name(norm.item) or KIND_LABELS[kind]} ({norm.pk})"
            candidate = base
            suffix = 2
            while InputItem.objects.filter(name__iexact=candidate).exists():
                candidate = f"{base} {suffix}"
                suffix += 1
            product = InputItem.objects.create(
                name=candidate, kind=kind, default_unit=KIND_UNIT[kind]
            )
        seen_norms.add((norm.user_id, norm.year, norm.crop_id, product.pk))
        Norm.objects.filter(pk=norm.pk).update(
            product_id=product.pk, unit=product.default_unit
        )

    for application in Application.objects.all().order_by("id").iterator():
        kind = application.kind if application.kind in KIND_UNIT else "fertilizer"
        product = get_product(application.item, kind, KIND_UNIT[kind])
        Application.objects.filter(pk=application.pk).update(
            product_id=product.pk, unit=product.default_unit
        )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0008_canonical_area_dates_ledger"),
    ]

    operations = [
        migrations.CreateModel(
            name="InputItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80, verbose_name="girdi adı")),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("seed", "Tohum"),
                            ("fertilizer", "Gübre"),
                            ("pesticide", "İlaç"),
                            ("labor", "İşçilik"),
                            ("irrigation", "Sulama"),
                            ("other", "Diğer"),
                        ],
                        default="other",
                        max_length=12,
                        verbose_name="tür",
                    ),
                ),
                (
                    "default_unit",
                    models.CharField(
                        choices=[
                            ("kg", "kg"),
                            ("lt", "litre"),
                            ("da", "dönüm"),
                            ("adet", "adet"),
                            ("saat", "saat"),
                            ("m3", "m³"),
                        ],
                        default="kg",
                        max_length=10,
                        verbose_name="varsayılan birim",
                    ),
                ),
            ],
            options={
                "verbose_name": "girdi",
                "verbose_name_plural": "girdiler",
                "ordering": ["kind", "name"],
                "constraints": [
                    models.UniqueConstraint(Lower("name"), name="inputitem_name_ci_unique")
                ],
            },
        ),
        migrations.RemoveConstraint(model_name="norm", name="norm_unique"),
        migrations.AddField(
            model_name="norm",
            name="product",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="norms",
                to="core.inputitem",
                verbose_name="girdi",
            ),
        ),
        migrations.AddField(
            model_name="application",
            name="product",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="applications",
                to="core.inputitem",
                verbose_name="girdi",
            ),
        ),
        migrations.RenameField(model_name="norm", old_name="rate_kg_da", new_name="rate_per_da"),
        migrations.RenameField(model_name="application", old_name="rate_kg_da", new_name="rate_per_da"),
        migrations.RenameField(model_name="application", old_name="quantity_kg", new_name="quantity"),
        migrations.AddField(
            model_name="norm",
            name="unit",
            field=models.CharField(
                blank=True,
                choices=[
                    ("kg", "kg"),
                    ("lt", "litre"),
                    ("da", "dönüm"),
                    ("adet", "adet"),
                    ("saat", "saat"),
                    ("m3", "m³"),
                ],
                default="",
                max_length=10,
                verbose_name="birim",
            ),
        ),
        migrations.AddField(
            model_name="application",
            name="unit",
            field=models.CharField(
                blank=True,
                choices=[
                    ("kg", "kg"),
                    ("lt", "litre"),
                    ("da", "dönüm"),
                    ("adet", "adet"),
                    ("saat", "saat"),
                    ("m3", "m³"),
                ],
                default="",
                max_length=10,
                verbose_name="birim",
            ),
        ),
        migrations.RunPython(migrate_inputs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="norm",
            name="product",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="norms",
                to="core.inputitem",
                verbose_name="girdi",
            ),
        ),
        migrations.AlterField(
            model_name="application",
            name="product",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="applications",
                to="core.inputitem",
                verbose_name="girdi",
            ),
        ),
        migrations.AlterField(
            model_name="norm",
            name="rate_per_da",
            field=models.DecimalField(decimal_places=2, max_digits=12, verbose_name="miktar / dönüm"),
        ),
        migrations.AlterField(
            model_name="application",
            name="rate_per_da",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True, verbose_name="doz / dönüm"),
        ),
        migrations.AlterField(
            model_name="application",
            name="quantity",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True, verbose_name="miktar"),
        ),
        migrations.AlterModelOptions(
            name="norm",
            options={
                "ordering": ["-year", "crop__name", "date", "product__kind", "product__name"],
                "verbose_name": "norm",
                "verbose_name_plural": "normlar",
            },
        ),
        migrations.RemoveField(model_name="norm", name="item"),
        migrations.RemoveField(model_name="norm", name="kind"),
        migrations.RemoveField(model_name="application", name="item"),
        migrations.RemoveField(model_name="application", name="kind"),
        migrations.AddConstraint(
            model_name="norm",
            constraint=models.UniqueConstraint(fields=("user", "year", "crop", "product"), name="norm_unique"),
        ),
    ]
