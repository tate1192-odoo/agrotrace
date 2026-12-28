"""Drop the v_climate_window view.

The calibrated window moved to core/climate.py (named constants, parameterized
query, per-station calibration) so the coefficients are no longer stored in a
migration. Forward-only; the view was read-only reference data.
"""
from django.db import migrations

class Migration(migrations.Migration):

    dependencies = [("core", "0005_norm_ordering_crop")]

    operations = [
        migrations.RunSQL(
            "DROP VIEW IF EXISTS v_climate_window;",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
