import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import Aspect, Block, Locality, Parcel, User, WaterSource, normalize_lookup_name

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

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def to_float(value):
    value = (value or "").strip().replace(",", ".")
    if value in ("", "None", "nan"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def to_int(value):
    number = to_float(value)
    return int(number) if number is not None else None


def mmdd(value):
    """Normalise '05-11' or '11 May' to '05-11'."""
    text = (value or "").strip()
    if not text:
        return ""
    if "-" in text:
        return text[:5]
    parts = text.split()
    if len(parts) == 2 and parts[1][:3].lower() in MONTHS:
        return f"{MONTHS[parts[1][:3].lower()]:02d}-{int(parts[0]):02d}"
    return text[:5]


class Command(BaseCommand):
    help = "Load parcels from CSV files for an existing user (default: veri/, phone 5550000000)."

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", default=str(DATA_DIR), help="CSV klasörü (varsayılan: veri/)")
        parser.add_argument("--phone", default="5550000000", help="Parsellerin yazılacağı kullanıcının telefonu")

    def handle(self, *args, **options):
        data_dir = Path(options["data_dir"])
        user = User.objects.filter(phone=options["phone"]).first()
        if user is None:
            raise CommandError(f"Kullanıcı yok: {options['phone']} (önce seed_demo çalıştır).")

        def read(name):
            with open(data_dir / name, encoding="utf-8-sig", newline="") as fh:
                return list(csv.DictReader(fh, delimiter=";"))

        slopes = read("parsel-egim-baki-dem.csv")
        water = {r["ada_parsel"].strip(): r for r in read("parsel-su-mesafesi.csv")}
        calibrated = {r["ada_parsel"].strip(): r for r in read("parsel-kalibre-iklim.csv")}

        count = 0
        for row in slopes:
            cadastral_no = row["ada_parsel"].strip()
            locality_name = normalize_lookup_name(row["mevki"])
            block, _ = Block.objects.get_or_create(user=user, name=BLOCK_MAP.get(locality_name, locality_name))
            locality, _ = Locality.objects.get_or_create(user=user, name=locality_name)
            aspect_name = normalize_lookup_name(row.get("baki_yon"))
            aspect = Aspect.objects.get_or_create(name=aspect_name)[0] if aspect_name else None
            water_name_text = normalize_lookup_name((water.get(cadastral_no, {}) or {}).get("akarsu_adi"))
            water_source = WaterSource.objects.get_or_create(user=user, name=water_name_text)[0] if water_name_text else None
            w = water.get(cadastral_no, {})
            k = calibrated.get(cadastral_no, {})
            kind = Parcel.Kind.MEADOW if "çayır" in locality_name.lower() else Parcel.Kind.FIELD
            Parcel.objects.update_or_create(
                user=user,
                cadastral_no=cadastral_no,
                defaults={
                    "locality": locality,
                    "block": block,
                    "kind": kind,
                    "cadastre_m2": to_float(row.get("kadastro_m2")),
                    "decare": to_float(k.get("donum")),
                    "elevation_m": to_float(row.get("dem_merkez_m")),
                    "slope_pct": to_float(row.get("egim_pct")),
                    "aspect": aspect,
                    "lat": to_float(row.get("lat")),
                    "lon": to_float(row.get("lon")),
                    "water_distance_m": to_float(w.get("en_yakin_akarsu_m")),
                    "water": water_source,
                    "climate_cell": (k.get("era5_hucre") or "").strip(),
                    "gdd5_calibrated": to_float(k.get("gdd5_kalibre")),
                    "rain_calibrated_mm": to_float(k.get("yagis_kalibre_mm")),
                    "last_frost": mmdd(k.get("A_sondon_MMDD")),
                    "first_frost": mmdd(k.get("A_ilkdon_MMDD")),
                    "frost_free_days": to_int(k.get("A_sezon_gun")),
                    "season_start": mmdd(k.get("B_sondon_MMDD")),
                    "season_end": mmdd(k.get("B_ilkdon_MMDD")),
                    "season_days": to_int(k.get("B_sezon_gun")),
                    "source": "parsel-egim-baki-dem.csv; parsel-su-mesafesi.csv; parsel-kalibre-iklim.csv",
                },
            )
            count += 1
        self.stdout.write(self.style.SUCCESS(f"{count} parsels written ({user})."))
