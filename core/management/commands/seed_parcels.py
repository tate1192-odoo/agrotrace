import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import (
    Aspect, Block, Locality, Parcel, User, WaterSource, normalize_lookup_name,
    normalize_phone,
)

DATA_DIR = Path(settings.BASE_DIR) / "veri"

BLOCK_MAP = {
    "Karakuyu Yazısı": "Karakuyu",
    "Değirmenderesi": "Değirmenderesi",
    "Kazancık": "Kazancık",
    "Pazarsu": "Pazarsu",
    "Köyönü": "Köyönü",
    "Köyaltı çayır": "Köyaltı",
    "Köyönü çayır": "Köyönü",
    "Değirmenderesi çayır": "Değirmenderesi",
}

# Compass abbreviations in the source CSV -> shared Aspect catalogue names.
ASPECT_MAP = {
    "K": "Kuzey",
    "KUZEY": "Kuzey",
    "G": "Güney",
    "GÜNEY": "Güney",
    "D": "Doğu",
    "DOĞU": "Doğu",
    "B": "Batı",
    "BATI": "Batı",
    "KD": "Kuzeydoğu",
    "KUZEYDOĞU": "Kuzeydoğu",
    "KB": "Kuzeybatı",
    "KUZEYBATI": "Kuzeybatı",
    "GD": "Güneydoğu",
    "GÜNEYDOĞU": "Güneydoğu",
    "GB": "Güneybatı",
    "GÜNEYBATI": "Güneybatı",
}

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

REQUIRED_FILES = {
    "slopes": ("parsel-egim-baki-dem.csv", ("ada_parsel", "mevki", "dem_merkez_m", "egim_pct")),
    "water": ("parsel-su-mesafesi.csv", ("ada_parsel",)),
    "calibrated": ("parsel-kalibre-iklim.csv", ("ada_parsel", "donum")),
}


def to_float(value):
    text = (value or "").strip().replace(",", ".")
    if text in ("", "None", "nan"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_float(value, field, context):
    text = (value or "").strip()
    if text in ("", "None", "nan"):
        return None
    number = to_float(text)
    if number is None:
        raise CommandError(f"{context}: {field} geçersiz sayı: {value!r}")
    return number


def to_int(value):
    number = to_float(value)
    return int(number) if number is not None else None


def mmdd(value, field, context):
    """Normalise '05-11' or '11 May' to '05-11'."""
    text = (value or "").strip()
    if not text:
        return ""
    if "-" in text:
        parts = text.split("-")
        if len(parts) != 2 or not all(p.strip().isdigit() for p in parts):
            raise CommandError(f"{context}: {field} geçersiz tarih: {value!r}")
        month, day = int(parts[0]), int(parts[1])
    else:
        parts = text.split()
        if len(parts) == 2 and parts[1][:3].lower() in MONTHS and parts[0].isdigit():
            month, day = MONTHS[parts[1][:3].lower()], int(parts[0])
        else:
            raise CommandError(f"{context}: {field} geçersiz tarih: {value!r}")
    if not (1 <= month <= 12 and 1 <= day <= 31):
        raise CommandError(f"{context}: {field} geçersiz tarih: {value!r}")
    return f"{month:02d}-{day:02d}"


def aspect_for(value, context):
    text = normalize_lookup_name(value)
    if not text:
        return None
    mapped = ASPECT_MAP.get(text.upper())
    if mapped is None:
        raise CommandError(f"{context}: bilinmeyen bakı yönü: {value!r}")
    return Aspect.objects.get_or_create(name=mapped)[0]


class Command(BaseCommand):
    help = "Load parcels from CSV files for an existing user (default: veri/, phone 5550000000)."

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", default=str(DATA_DIR), help="CSV klasörü (varsayılan: veri/)")
        parser.add_argument("--phone", default="5550000000", help="Parsellerin yazılacağı kullanıcının telefonu")
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Var olan parselleri CSV değerleriyle güncelle (varsayılan: atla).",
        )

    def handle(self, *args, **options):
        data_dir = Path(options["data_dir"])
        if not data_dir.is_dir():
            raise CommandError(f"Veri klasörü yok: {data_dir}")
        phone = normalize_phone(options["phone"])
        user = User.objects.filter(phone=phone).first()
        if user is None:
            raise CommandError(f"Kullanıcı yok: {phone} (önce seed_demo çalıştır).")

        tables = {}
        for key, (filename, required) in REQUIRED_FILES.items():
            path = data_dir / filename
            if not path.is_file():
                raise CommandError(f"CSV dosyası bulunamadı: {path}")
            with open(path, encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh, delimiter=";")
                missing = [c for c in required if c not in (reader.fieldnames or [])]
                if missing:
                    raise CommandError(f"{path}: eksik sütun: {', '.join(missing)}")
                tables[key] = list(reader)

        slopes = tables["slopes"]
        water = self._index_by_cadastral(tables["water"], "parsel-su-mesafesi.csv")
        calibrated = self._index_by_cadastral(tables["calibrated"], "parsel-kalibre-iklim.csv")

        prepared = []
        seen = set()
        valid_cells = set(Parcel.ClimateCell.values)
        for number, row in enumerate(slopes, start=2):
            context = f"parsel-egim-baki-dem.csv satır {number}"
            cadastral_no = (row.get("ada_parsel") or "").strip()
            if not cadastral_no:
                raise CommandError(f"{context}: ada_parsel boş olamaz")
            if cadastral_no in seen:
                raise CommandError(f"{context}: tekrar eden ada_parsel: {cadastral_no}")
            seen.add(cadastral_no)
            locality_name = normalize_lookup_name(row.get("mevki"))
            if not locality_name:
                raise CommandError(f"{context}: mevki boş olamaz")
            w = water.get(cadastral_no, {})
            k = calibrated.get(cadastral_no, {})
            climate_cell = (k.get("era5_hucre") or "").strip()
            if climate_cell and climate_cell not in valid_cells:
                raise CommandError(f"{context}: bilinmeyen iklim hücresi: {climate_cell!r}")
            kind = Parcel.Kind.MEADOW if "çayır" in locality_name.lower() else Parcel.Kind.FIELD
            prepared.append({
                "cadastral_no": cadastral_no,
                "locality_name": locality_name,
                "block_name": BLOCK_MAP.get(locality_name, locality_name),
                "aspect": aspect_for(row.get("baki_yon"), context),
                "water_name": normalize_lookup_name(w.get("akarsu_adi")),
                "kind": kind,
                "decare": parse_float(k.get("donum"), "donum", context),
                "elevation_m": parse_float(row.get("dem_merkez_m"), "dem_merkez_m", context),
                "slope_pct": parse_float(row.get("egim_pct"), "egim_pct", context),
                "lat": parse_float(row.get("lat"), "lat", context),
                "lon": parse_float(row.get("lon"), "lon", context),
                "water_distance_m": parse_float(w.get("en_yakin_akarsu_m"), "en_yakin_akarsu_m", context),
                "climate_cell": climate_cell,
                "gdd5_calibrated": parse_float(k.get("gdd5_kalibre"), "gdd5_kalibre", context),
                "rain_calibrated_mm": parse_float(k.get("yagis_kalibre_mm"), "yagis_kalibre_mm", context),
                "last_frost": mmdd(k.get("A_sondon_MMDD"), "A_sondon_MMDD", context),
                "first_frost": mmdd(k.get("A_ilkdon_MMDD"), "A_ilkdon_MMDD", context),
                "frost_free_days": to_int(k.get("A_sezon_gun")),
                "season_start": mmdd(k.get("B_sondon_MMDD"), "B_sondon_MMDD", context),
                "season_end": mmdd(k.get("B_ilkdon_MMDD"), "B_ilkdon_MMDD", context),
                "season_days": to_int(k.get("B_sezon_gun")),
            })

        created = updated = skipped = 0
        with transaction.atomic():
            for row in prepared:
                existing = Parcel.objects.filter(
                    user=user, cadastral_no=row["cadastral_no"]
                ).first()
                if existing is not None and not options["overwrite"]:
                    skipped += 1
                    continue
                locality, _ = Locality.objects.get_or_create(
                    user=user, name=row["locality_name"]
                )
                block, _ = Block.objects.get_or_create(user=user, name=row["block_name"])
                water_source = None
                if row["water_name"]:
                    water_source, _ = WaterSource.objects.get_or_create(
                        user=user, name=row["water_name"]
                    )
                values = {
                    "user": user,
                    "cadastral_no": row["cadastral_no"],
                    "locality": locality,
                    "block": block,
                    "kind": row["kind"],
                    "decare": row["decare"],
                    "elevation_m": row["elevation_m"],
                    "slope_pct": row["slope_pct"],
                    "aspect": row["aspect"],
                    "lat": row["lat"],
                    "lon": row["lon"],
                    "water_distance_m": row["water_distance_m"],
                    "water": water_source,
                    "climate_cell": row["climate_cell"],
                    "gdd5_calibrated": row["gdd5_calibrated"],
                    "rain_calibrated_mm": row["rain_calibrated_mm"],
                    "last_frost": row["last_frost"],
                    "first_frost": row["first_frost"],
                    "frost_free_days": row["frost_free_days"],
                    "season_start": row["season_start"],
                    "season_end": row["season_end"],
                    "season_days": row["season_days"],
                    "source": "parsel-egim-baki-dem.csv; parsel-su-mesafesi.csv; parsel-kalibre-iklim.csv",
                }
                if existing is None:
                    parcel = Parcel(**values)
                    parcel.full_clean()
                    parcel.save()
                    created += 1
                else:
                    for field, value in values.items():
                        setattr(existing, field, value)
                    existing.full_clean()
                    existing.save()
                    updated += 1

        self.stdout.write(self.style.SUCCESS(
            f"{created} yeni, {updated} güncellendi, {skipped} atlandı ({user})."
        ))

    def _index_by_cadastral(self, rows, filename):
        indexed = {}
        for row in rows:
            key = (row.get("ada_parsel") or "").strip()
            if not key:
                raise CommandError(f"{filename}: ada_parsel boş satır var")
            if key in indexed:
                raise CommandError(f"{filename}: tekrar eden ada_parsel: {key}")
            indexed[key] = row
        return indexed
