import csv
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import DailyClimate, HourlySoilClimate

DATA_DIR = Path(settings.BASE_DIR) / "veri"

STATIONS = ("merkez", "karakuyu", "pazarsu", "kayseri")
HOURLY_STATIONS = ("merkez", "karakuyu")
DAILY_FIELDS = ("tmax", "tmin", "tmean", "rain_mm", "snow_cm", "radiation_mj", "et0_mm")
HOURLY_FIELDS = ("temp_0_7", "temp_7_28", "moisture_0_7")


def to_float(value):
    text = (value or "").strip()
    if text in ("", "nan", "NaN", "None"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def read_csv(path):
    """Open-Meteo CSV: metadata lines, a blank line, then the 'time,...' header."""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    for i, row in enumerate(rows):
        if row and row[0].strip() == "time":
            header = [h.strip() for h in row]
            data = [r for r in rows[i + 1:] if r and r[0].strip()]
            return header, data
    raise CommandError(f"{path}: başlık satırı ('time') bulunamadı")


def column_index(header, prefix):
    for i, h in enumerate(header):
        if h.startswith(prefix):
            return i
    return None


def _column(header, prefix, path):
    index = column_index(header, prefix)
    if index is None:
        raise CommandError(f"{path}: '{prefix}' sütunu bulunamadı")
    return index


class Command(BaseCommand):
    help = (
        "Load ERA5 daily and hourly soil climate CSV files. Existing rows are "
        "updated in place; other stations/dates are kept unless --replace is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", default=str(DATA_DIR), help="CSV klasörü (varsayılan: veri/)")
        parser.add_argument(
            "--stations",
            default="",
            help="Virgülle ayrılmış istasyon listesi (varsayılan: tüm istasyonlar)",
        )
        parser.add_argument("--daily-only", action="store_true", help="Saatlik toprak verisini yükleme.")
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Yüklemeden önce seçili istasyonun mevcut kayıtlarını sil.",
        )

    def handle(self, *args, **options):
        data_dir = Path(options["data_dir"])
        if not data_dir.is_dir():
            raise CommandError(f"Veri klasörü yok: {data_dir}")

        requested = self._requested_stations(options["stations"])
        replace = options["replace"]
        total = 0
        for station in requested:
            files = sorted(data_dir.glob(f"era5-gunluk-{station}*.csv"))
            if not files:
                raise CommandError(f"{station} için günlük iklim CSV'si bulunamadı: {data_dir}")
            count = self.load_daily(station, files, replace=replace)
            total += count
            self.stdout.write(f"günlük {station}: {count} satır")

        if not options["daily_only"]:
            hourly_stations = [s for s in requested if s in HOURLY_STATIONS]
            if not options["stations"].strip():
                hourly_stations = list(HOURLY_STATIONS)
            for station in hourly_stations:
                files = sorted(data_dir.glob(f"era5-saatlik-toprak-{station}*.csv"))
                if not files:
                    raise CommandError(f"{station} için saatlik toprak CSV'si bulunamadı: {data_dir}")
                count = self.load_hourly(station, files, replace=replace)
                total += count
                self.stdout.write(f"saatlik {station}: {count} satır")
        self.stdout.write(self.style.SUCCESS(f"İklim verisi yüklendi ({total} satır)."))

    def _requested_stations(self, value):
        if not value.strip():
            return list(STATIONS)
        stations = [part.strip() for part in value.split(",") if part.strip()]
        unknown = [s for s in stations if s not in STATIONS]
        if unknown:
            raise CommandError(
                f"Bilinmeyen istasyon: {', '.join(unknown)} (geçerli: {', '.join(STATIONS)})"
            )
        return stations

    def _daily_rows(self, path):
        header, data = read_csv(path)
        idx = {
            "date": _column(header, "time", path),
            "tmax": _column(header, "temperature_2m_max", path),
            "tmin": _column(header, "temperature_2m_min", path),
            "tmean": _column(header, "temperature_2m_mean", path),
            "rain_mm": _column(header, "precipitation_sum", path),
            "snow_cm": _column(header, "snowfall_sum", path),
            "radiation_mj": _column(header, "shortwave_radiation_sum", path),
            "et0_mm": _column(header, "et0_fao_evapotranspiration", path),
        }
        rows = {}
        for row in data:
            iso = row[idx["date"]].strip()[:10]
            try:
                day = date.fromisoformat(iso)
            except ValueError as exc:
                raise CommandError(f"{path}: geçersiz tarih: {row[idx['date']]!r}") from exc
            rows[day] = {
                field: to_float(row[idx[field]]) if idx[field] < len(row) else None
                for field in DAILY_FIELDS
            }
        return rows

    def load_daily(self, station, files, replace=False):
        rows = {}
        for path in files:
            rows.update(self._daily_rows(path))
        objects = [
            DailyClimate(station=station, date=day, **values)
            for day, values in sorted(rows.items())
        ]
        with transaction.atomic():
            if replace:
                DailyClimate.objects.filter(station=station).delete()
                DailyClimate.objects.bulk_create(objects, batch_size=2000)
            else:
                DailyClimate.objects.bulk_create(
                    objects,
                    batch_size=2000,
                    update_conflicts=True,
                    unique_fields=["station", "date"],
                    update_fields=list(DAILY_FIELDS),
                )
        return len(objects)

    def _hourly_rows(self, path):
        header, data = read_csv(path)
        i_time = _column(header, "time", path)
        idx = {
            "temp_0_7": _column(header, "soil_temperature_0_to_7cm", path),
            "temp_7_28": _column(header, "soil_temperature_7_to_28cm", path),
            "moisture_0_7": _column(header, "soil_moisture_0_to_7cm", path),
        }
        # Open-Meteo exports use a fixed UTC+3 offset (utc_offset_seconds=10800);
        # do not apply Istanbul's historical 2016 DST.
        tz = timezone(timedelta(seconds=10800))
        rows = {}
        for row in data:
            try:
                stamp = datetime.strptime(row[i_time].strip()[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
            except ValueError as exc:
                raise CommandError(f"{path}: geçersiz zaman: {row[i_time]!r}") from exc
            rows[stamp] = {
                field: to_float(row[idx[field]]) if idx[field] < len(row) else None
                for field in HOURLY_FIELDS
            }
        return rows

    def load_hourly(self, station, files, replace=False):
        rows = {}
        for path in files:
            rows.update(self._hourly_rows(path))
        objects = [
            HourlySoilClimate(station=station, time=stamp, **values)
            for stamp, values in sorted(rows.items())
        ]
        with transaction.atomic():
            if replace:
                HourlySoilClimate.objects.filter(station=station).delete()
                HourlySoilClimate.objects.bulk_create(objects, batch_size=5000)
            else:
                HourlySoilClimate.objects.bulk_create(
                    objects,
                    batch_size=5000,
                    update_conflicts=True,
                    unique_fields=["station", "time"],
                    update_fields=list(HOURLY_FIELDS),
                )
        return len(objects)
