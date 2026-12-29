import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def lookup_name(value):
    return " ".join((value or "").split())


DEFAULT_ASPECTS = ["Kuzey", "Güney", "Doğu", "Batı", "Kuzeydoğu", "Kuzeybatı", "Güneydoğu", "Güneybatı"]
DEFAULT_CROPS = ["buğday", "arpa", "mercimek", "nohut", "kimyon"]
DEFAULT_FERTILIZERS = ["DAP", "Üre", "Azot"]


def copy_parcel_catalogues(apps, schema_editor):
    Parcel = apps.get_model("core", "Parcel")
    Aspect = apps.get_model("core", "Aspect")
    Locality = apps.get_model("core", "Locality")
    WaterSource = apps.get_model("core", "WaterSource")
    for parcel in Parcel.objects.all().iterator():
        aspect_name = lookup_name(parcel.aspect)
        if aspect_name:
            aspect, _ = Aspect.objects.get_or_create(name=aspect_name)
            parcel.aspect_ref_id = aspect.pk
        locality_name = lookup_name(parcel.locality)
        if locality_name:
            locality, _ = Locality.objects.get_or_create(user_id=parcel.user_id, name=locality_name)
            parcel.locality_ref_id = locality.pk
        water_name = lookup_name(parcel.water_name)
        if water_name:
            water, _ = WaterSource.objects.get_or_create(user_id=parcel.user_id, name=water_name)
            parcel.water_ref_id = water.pk
        parcel.save(update_fields=["aspect_ref", "locality_ref", "water_ref"])


def merge_crops(apps, schema_editor):
    Crop = apps.get_model("core", "Crop")
    Planting = apps.get_model("core", "Planting")
    Norm = apps.get_model("core", "Norm")
    keep_by_name = {}
    for crop in Crop.objects.order_by("id"):
        key = lookup_name(crop.name).lower()
        keep = keep_by_name.get(key)
        if keep is None:
            keep_by_name[key] = crop
            if crop.name != key:
                Crop.objects.filter(pk=crop.pk).update(name=key)
        else:
            Planting.objects.filter(crop_id=crop.pk).update(crop_id=keep.pk)
            Norm.objects.filter(crop_id=crop.pk).update(crop_id=keep.pk)
            crop.delete()


def seed_defaults(apps, schema_editor):
    Aspect = apps.get_model("core", "Aspect")
    Crop = apps.get_model("core", "Crop")
    Fertilizer = apps.get_model("core", "Fertilizer")
    for name in DEFAULT_ASPECTS:
        Aspect.objects.get_or_create(name=name)
    for name in DEFAULT_CROPS:
        Crop.objects.get_or_create(name=name)
    for name in DEFAULT_FERTILIZERS:
        Fertilizer.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0006_drop_climate_window_view"),
    ]

    operations = [
        migrations.CreateModel(
            name="Aspect",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=20, unique=True, verbose_name="bakı yönü")),
            ],
            options={
                "verbose_name": "bakı yönü",
                "verbose_name_plural": "bakı yönleri",
                "ordering": ["name"],
            },
        ),
        migrations.CreateModel(
            name="Fertilizer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60, unique=True, verbose_name="gübre")),
            ],
            options={
                "verbose_name": "gübre",
                "verbose_name_plural": "gübreler",
                "ordering": ["name"],
            },
        ),
        migrations.CreateModel(
            name="Locality",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80, verbose_name="mevki")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "mevki",
                "verbose_name_plural": "mevkiler",
                "ordering": ["name"],
                "constraints": [models.UniqueConstraint(fields=("user", "name"), name="locality_unique")],
            },
        ),
        migrations.CreateModel(
            name="WaterSource",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120, verbose_name="su kaynağı")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "su kaynağı",
                "verbose_name_plural": "su kaynakları",
                "ordering": ["name"],
                "constraints": [models.UniqueConstraint(fields=("user", "name"), name="water_source_unique")],
            },
        ),
        # Temporary FK targets so the free-text values can be copied over.
        migrations.AddField(
            model_name="parcel",
            name="locality_ref",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="parcels", to="core.locality", verbose_name="mevki"),
        ),
        migrations.AddField(
            model_name="parcel",
            name="aspect_ref",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="parcels", to="core.aspect", verbose_name="bakı yönü"),
        ),
        migrations.AddField(
            model_name="parcel",
            name="water_ref",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="parcels", to="core.watersource", verbose_name="su kaynağı"),
        ),
        migrations.RunPython(copy_parcel_catalogues, migrations.RunPython.noop),
        migrations.RemoveField(model_name="parcel", name="locality"),
        migrations.RemoveField(model_name="parcel", name="aspect"),
        migrations.RemoveField(model_name="parcel", name="water_name"),
        migrations.RenameField(model_name="parcel", old_name="locality_ref", new_name="locality"),
        migrations.RenameField(model_name="parcel", old_name="aspect_ref", new_name="aspect"),
        migrations.RenameField(model_name="parcel", old_name="water_ref", new_name="water"),
        migrations.AlterModelOptions(
            name="parcel",
            options={
                "verbose_name": "parsel",
                "verbose_name_plural": "parseller",
                "ordering": ["locality__name", "cadastral_no"],
            },
        ),
        # Crop becomes a shared catalogue: merge duplicate per-user rows by name.
        migrations.RunPython(merge_crops, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="crop", name="crop_unique"),
        migrations.RemoveField(model_name="crop", name="user"),
        migrations.AlterField(
            model_name="crop",
            name="name",
            field=models.CharField(max_length=60, unique=True, verbose_name="ürün"),
        ),
        migrations.AddField(
            model_name="planting",
            name="fertilizers",
            field=models.ManyToManyField(blank=True, related_name="plantings", to="core.fertilizer", verbose_name="gübreler"),
        ),
        migrations.RunPython(seed_defaults, migrations.RunPython.noop),
    ]
