"""Replace free-text Planting.crop / Norm.crop with a per-user Crop FK.

Data migration: every existing crop spelling becomes a Crop row for its owner
(normalized: trimmed, collapsed spaces, lowercase), then the FK is filled and
the old char columns are dropped. Forward-only: reversing would have to
recreate NOT NULL char columns from nothing.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def normalize_crop_name(value):
    return " ".join((value or "").split()).lower()


def forwards(apps, schema_editor):
    Crop = apps.get_model("core", "Crop")
    Planting = apps.get_model("core", "Planting")
    Norm = apps.get_model("core", "Norm")
    cache = {}

    def crop_id(user_id, name):
        normalized = normalize_crop_name(name) or f"ürün-{user_id}"
        key = (user_id, normalized)
        if key not in cache:
            crop, _ = Crop.objects.get_or_create(user_id=user_id, name=normalized)
            cache[key] = crop.pk
        return cache[key]

    for pk, name, user_id in Planting.objects.values_list("pk", "crop", "parcel__user_id").iterator():
        Planting.objects.filter(pk=pk).update(crop_ref_id=crop_id(user_id, name))
    for pk, name, user_id in Norm.objects.values_list("pk", "crop", "user_id").iterator():
        Norm.objects.filter(pk=pk).update(crop_ref_id=crop_id(user_id, name))


class Migration(migrations.Migration):

    dependencies = [("core", "0003_decimals_dates_protect")]

    operations = [
        migrations.CreateModel(
            name="Crop",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60, verbose_name="ürün")),
                (
                    "user",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL),
                ),
            ],
            options={
                "verbose_name": "ürün",
                "verbose_name_plural": "ürünler",
                "ordering": ["name"],
                "constraints": [models.UniqueConstraint(fields=("user", "name"), name="crop_unique")],
            },
        ),
        migrations.AddField(
            model_name="planting",
            name="crop_ref",
            field=models.ForeignKey(
                null=True,
                blank=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.crop",
                verbose_name="ürün",
            ),
        ),
        migrations.AddField(
            model_name="norm",
            name="crop_ref",
            field=models.ForeignKey(
                null=True,
                blank=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="core.crop",
                verbose_name="ürün",
            ),
        ),
        migrations.RemoveConstraint(model_name="norm", name="norm_unique"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveField(model_name="planting", name="crop"),
        migrations.RemoveField(model_name="norm", name="crop"),
        migrations.RenameField(model_name="planting", old_name="crop_ref", new_name="crop"),
        migrations.RenameField(model_name="norm", old_name="crop_ref", new_name="crop"),
        migrations.AlterField(
            model_name="planting",
            name="crop",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="plantings",
                to="core.crop",
                verbose_name="ürün",
            ),
        ),
        migrations.AlterField(
            model_name="norm",
            name="crop",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="norms",
                to="core.crop",
                verbose_name="ürün",
            ),
        ),
        migrations.AddConstraint(
            model_name="norm",
            constraint=models.UniqueConstraint(fields=("user", "year", "crop", "item"), name="norm_unique"),
        ),
    ]
