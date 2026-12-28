import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from core.models import Block, Farm, Parcel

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


def to_float(value):
    value = (value or "").strip().replace(",", ".")
    if value in ("", "None", "nan"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


class Command(BaseCommand):
    help = "Load farm parcels from CSV files (default: veri/, farm Örenşehir)."

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", default=str(DATA_DIR), help="CSV klasörü (varsayılan: veri/)")
        parser.add_argument("--farm", default="Örenşehir", help="Parsellerin yazılacağı çiftlik adı")

    def handle(self, *args, **options):
        data_dir = Path(options["data_dir"])
        farm, _ = Farm.objects.get_or_create(
            name=options["farm"],
            defaults={"city": "Kayseri", "district": "Pınarbaşı", "neighborhood": "Örenşehir"},
        )

        def read(name):
            with open(data_dir / name, encoding="utf-8-sig", newline="") as fh:
                return list(csv.DictReader(fh, delimiter=";"))

        slopes = read("parsel-egim-baki-dem.csv")
        water = {r["ada_parsel"].strip(): r for r in read("parsel-su-mesafesi.csv")}
        calibrated = {r["ada_parsel"].strip(): r for r in read("parsel-kalibre-iklim.csv")}

        count = 0
        for row in slopes:
            cadastral_no = row["ada_parsel"].strip()
            locality = row["mevki"].strip()
            block, _ = Block.objects.get_or_create(farm=farm, name=BLOCK_MAP.get(locality, locality))
            w = water.get(cadastral_no, {})
            k = calibrated.get(cadastral_no, {})
            kind = Parcel.Kind.MEADOW if "çayır" in locality.lower() else Parcel.Kind.FIELD
            Parcel.objects.update_or_create(
                farm=farm,
                cadastral_no=cadastral_no,
                defaults={
                    "locality": locality,
                    "block": block,
                    "kind": kind,
                    "cadastre_m2": to_float(row.get("kadastro_m2")),
                    "decare": to_float(k.get("donum")),
                    "elevation_m": to_float(row.get("dem_merkez_m")),
                    "slope_pct": to_float(row.get("egim_pct")),
                    "aspect": (row.get("baki_yon") or "").strip(),
                    "lat": to_float(row.get("lat")),
                    "lon": to_float(row.get("lon")),
                    "water_distance_m": to_float(w.get("en_yakin_akarsu_m")),
                    "water_name": (w.get("akarsu_adi") or "").strip(),
                    "source": "parsel-egim-baki-dem.csv; parsel-su-mesafesi.csv; parsel-kalibre-iklim.csv",
                },
            )
            count += 1
        self.stdout.write(self.style.SUCCESS(f"{count} parsels written ({farm.name})."))
