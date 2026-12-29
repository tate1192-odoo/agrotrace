import datetime
from decimal import Decimal

import django.db.models.deletion
from django.db import migrations, models
from django.db.models.functions import Lower

KIND_LABELS = {
    "fertilizer": "Gübre",
    "pesticide": "İlaç",
    "labor": "Çapa",
    "irrigation": "Sulama",
}


def _fallback_date(planting):
    if planting.planted_on:
        return planting.planted_on
    if planting.harvested_on:
        return planting.harvested_on
    if 1900 <= planting.year <= 2200:
        return datetime.date(planting.year, 1, 1)
    return datetime.date(2000, 1, 1)


def fill_dates_and_move_amounts(apps, schema_editor):
    Planting = apps.get_model("core", "Planting")
    Norm = apps.get_model("core", "Norm")
    Application = apps.get_model("core", "Application")
    Harvest = apps.get_model("core", "Harvest")
    Cost = apps.get_model("core", "Cost")

    for planting in Planting.objects.select_related("parcel").iterator():
        parcel = planting.parcel
        changed = []
        if parcel.decare is None and parcel.cadastre_m2 is not None:
            parcel.decare = Decimal(str(parcel.cadastre_m2)) / Decimal("1000")
            changed.append("decare")
        if parcel.decare is None and planting.decare is not None:
            parcel.decare = planting.decare
            changed.append("decare")
        if changed:
            parcel.save(update_fields=changed)

    for norm in Norm.objects.all().iterator():
        year = norm.year if 1900 <= norm.year <= 2200 else 2000
        Norm.objects.filter(pk=norm.pk).update(date=datetime.date(year, 1, 1))

    for application in Application.objects.select_related("planting").iterator():
        updates = {}
        if application.date is None:
            updates["date"] = _fallback_date(application.planting)
        if not (application.item or "").strip():
            updates["item"] = KIND_LABELS.get(application.kind, "Uygulama")
        if updates:
            Application.objects.filter(pk=application.pk).update(**updates)
        if application.amount_try is not None:
            date = updates.get("date", application.date)
            item = updates.get("item", (application.item or "").strip() or KIND_LABELS.get(application.kind, "Uygulama"))
            exists = Cost.objects.filter(
                planting_id=application.planting_id,
                date=date,
                item=item,
                amount_try=application.amount_try,
            ).exists()
            if not exists:
                Cost.objects.create(
                    planting_id=application.planting_id,
                    date=date,
                    item=item,
                    unit="kg" if application.quantity_kg is not None else "",
                    quantity=application.quantity_kg,
                    amount_try=application.amount_try,
                    note="Uygulama tutarından aktarıldı",
                )

    for harvest in Harvest.objects.select_related("planting").iterator():
        if harvest.date is None:
            Harvest.objects.filter(pk=harvest.pk).update(
                date=harvest.planting.harvested_on or _fallback_date(harvest.planting)
            )

    for cost in Cost.objects.select_related("planting").iterator():
        if cost.date is None:
            Cost.objects.filter(pk=cost.pk).update(date=_fallback_date(cost.planting))


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("core", "0007_definition_catalogues"),
    ]

    operations = [
        migrations.AddField(
            model_name="norm",
            name="date",
            field=models.DateField(blank=True, null=True, verbose_name="tarih"),
        ),
        migrations.RunPython(fill_dates_and_move_amounts, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="norm",
            name="date",
            field=models.DateField(verbose_name="tarih"),
        ),
        migrations.AlterField(
            model_name="application",
            name="date",
            field=models.DateField(verbose_name="tarih"),
        ),
        migrations.AlterField(
            model_name="application",
            name="item",
            field=models.CharField(max_length=80, verbose_name="kalem"),
        ),
        migrations.AlterField(
            model_name="application",
            name="planting",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="applications",
                to="core.planting",
                verbose_name="ekim",
            ),
        ),
        migrations.RemoveField(model_name="application", name="amount_try"),
        migrations.AlterField(
            model_name="harvest",
            name="date",
            field=models.DateField(verbose_name="tarih"),
        ),
        migrations.AlterField(
            model_name="harvest",
            name="planting",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="harvests",
                to="core.planting",
                verbose_name="ekim",
            ),
        ),
        migrations.AlterField(
            model_name="cost",
            name="date",
            field=models.DateField(verbose_name="tarih"),
        ),
        migrations.AlterField(
            model_name="cost",
            name="planting",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="costs",
                to="core.planting",
                verbose_name="ekim",
            ),
        ),
        migrations.RemoveConstraint(model_name="harvest", name="harvest_unique"),
        migrations.AddConstraint(
            model_name="harvest",
            constraint=models.UniqueConstraint(fields=("planting", "date"), name="harvest_unique"),
        ),
        migrations.AlterModelOptions(
            name="norm",
            options={
                "ordering": ["-year", "crop__name", "date", "kind", "item"],
                "verbose_name": "norm",
                "verbose_name_plural": "normlar",
            },
        ),
        migrations.AlterModelOptions(
            name="harvest",
            options={
                "ordering": ["date", "id"],
                "verbose_name": "hasat",
                "verbose_name_plural": "hasatlar",
            },
        ),
        migrations.RemoveField(model_name="parcel", name="cadastre_m2"),
        migrations.RemoveField(model_name="planting", name="decare"),
        migrations.AlterField(
            model_name="aspect",
            name="name",
            field=models.CharField(max_length=20, verbose_name="bakı yönü"),
        ),
        migrations.AddConstraint(
            model_name="aspect",
            constraint=models.UniqueConstraint(Lower("name"), name="aspect_name_ci_unique"),
        ),
        migrations.AlterField(
            model_name="fertilizer",
            name="name",
            field=models.CharField(max_length=60, verbose_name="gübre"),
        ),
        migrations.AddConstraint(
            model_name="fertilizer",
            constraint=models.UniqueConstraint(Lower("name"), name="fertilizer_name_ci_unique"),
        ),
        migrations.RemoveConstraint(model_name="locality", name="locality_unique"),
        migrations.AddConstraint(
            model_name="locality",
            constraint=models.UniqueConstraint("user", Lower("name"), name="locality_user_name_ci_unique"),
        ),
        migrations.RemoveConstraint(model_name="watersource", name="water_source_unique"),
        migrations.AddConstraint(
            model_name="watersource",
            constraint=models.UniqueConstraint("user", Lower("name"), name="water_source_user_name_ci_unique"),
        ),
        migrations.RemoveConstraint(model_name="block", name="block_unique"),
        migrations.AddConstraint(
            model_name="block",
            constraint=models.UniqueConstraint("user", Lower("name"), name="block_user_name_ci_unique"),
        ),
    ]
