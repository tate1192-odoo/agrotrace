import csv
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import DailyClimate, HourlySoilClimate

DATA_DIR = Path(settings.BASE_DIR) / "veri"

DAILY_FILES = {
    "merkez": "era5-gunluk-merkez-1991-2026.csv",
    "karakuyu": "era5-gunluk-karakuyu-1991-2026.csv",
    "pazarsu": "era5-gunluk-pazarsu-1991-2026.csv",
    "kayseri": "era5-gunluk-kayseri-istasyon-1991-2026.csv",
}
HOURLY_FILES = {
    "merkez": "era5-saatlik-toprak-merkez-2016-2026.csv",
    "karakuyu": "era5-saatlik-toprak-karakuyu-2016-2026.csv",
}


def to_float(value):
    value = (value or "").strip()
    if value in ("", "nan", "NaN"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def read_csv(path):
    """Open-Meteo CSV: 2 metadata lines + blank line, then the header ('time,...') and data rows."""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    for i, row in enumerate(rows):
        if row and row[0].strip() == "time":
            header = [h.strip() for h in row]
            data = [r for r in rows[i + 1:] if r and r[0].strip()]
            return header, data
    raise ValueError(f"{path}: başlık satırı bulunamadı")


def column_index(header, prefix):
    for i, h in enumerate(header):
        if h.startswith(prefix):
            return i
    return None


class Command(BaseCommand):
    help = "Load ERA5 daily (4 stations) and hourly soil (2 stations) data from veri/."

    def add_arguments(self, parser):
        parser.add_argument("--daily-only", action="store_true", help="Skip hourly soil data.")

    def handle(self, *args, **options):
        for station, filename in DAILY_FILES.items():
            count = self.load_daily(station, filename)
            self.stdout.write(f"günlük {station}: {count} satır")
        if not options["daily_only"]:
            for station, filename in HOURLY_FILES.items():
                count = self.load_hourly(station, filename)
                self.stdout.write(f"saatlik {station}: {count} satır")
        self.stdout.write(self.style.SUCCESS("İklim verisi yüklendi."))

    def load_daily(self, station, filename):
        header, data = read_csv(DATA_DIR / filename)
        idx = {
            "date": column_index(header, "time"),
            "tmax": column_index(header, "temperature_2m_max"),
            "tmin": column_index(header, "temperature_2m_min"),
            "tmean": column_index(header, "temperature_2m_mean"),
            "rain_mm": column_index(header, "precipitation_sum"),
            "snow_cm": column_index(header, "snowfall_sum"),
            "radiation_mj": column_index(header, "shortwave_radiation_sum"),
            "et0_mm": column_index(header, "et0_fao_evapotranspiration"),
        }
        objects = []
        for row in data:
            iso = row[idx["date"]].strip()[:10]
            y, m, d = map(int, iso.split("-"))
            values = {}
            for field in ("tmax", "tmin", "tmean", "rain_mm", "snow_cm", "radiation_mj", "et0_mm"):
                i = idx[field]
                values[field] = to_float(row[i]) if i is not None and i < len(row) else None
            objects.append(DailyClimate(station=station, date=date(y, m, d), **values))
        with transaction.atomic():
            DailyClimate.objects.filter(station=station).delete()
            DailyClimate.objects.bulk_create(objects, batch_size=2000)
        return len(objects)

    def load_hourly(self, station, filename):
        header, data = read_csv(DATA_DIR / filename)
        i_time = column_index(header, "time")
        i_s0 = column_index(header, "soil_temperature_0_to_7cm")
        i_s7 = column_index(header, "soil_temperature_7_to_28cm")
        i_moisture = column_index(header, "soil_moisture_0_to_7cm")
        # The Open-Meteo export uses a fixed UTC+3 offset (utc_offset_seconds=10800);
        # do not apply Istanbul's historical 2016 DST.
        tz = timezone(timedelta(seconds=10800))
        objects = []
        for row in data:
            stamp = datetime.strptime(row[i_time].strip()[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
            objects.append(HourlySoilClimate(
                station=station, time=stamp,
                temp_0_7=to_float(row[i_s0]),
                temp_7_28=to_float(row[i_s7]),
                moisture_0_7=to_float(row[i_moisture]),
            ))
        with transaction.atomic():
            HourlySoilClimate.objects.filter(station=station).delete()
            HourlySoilClimate.objects.bulk_create(objects, batch_size=5000)
        return len(objects)
