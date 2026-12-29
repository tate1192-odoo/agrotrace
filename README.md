# AgroTrace — SaaS prototipi (Django 5.2 + PostgreSQL)

Tarla bazlı tarım günlüğü prototipi: parseller, sezon ekim + norm → sipariş listesi, ERA5 iklim penceresi. Kod İngilizce, arayüz Türkçe.

## Çalıştırma

```bash
cp .env.example .env           # bir kez; DB bilgileri ve SECRET_KEY
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Giriş: `seed_demo` yeni demo kullanıcısı oluşturduğunda rastgele bir parola üretip çıktıda gösterir. Mevcut kullanıcının parolası tekrar çalıştırmada değiştirilmez; yeni parola üretmek için `seed_demo --reset-password` kullanılır. Demo kullanıcı süper kullanıcıdır (`/admin/` dahil). DB `agrotrace` (PostgreSQL, peer auth, `.env`).

`DEBUG` varsayılanı `0`'dır; yerel geliştirmede `.env` içinde `DEBUG=1` gerekir. `DEBUG=0` iken `SECRET_KEY` boşsa uygulama açılmaz. Reverse proxy arkasında `BEHIND_PROXY=1`, HTTPS için `COOKIE_SECURE=1` ve `CSRF_TRUSTED_ORIGINS` `.env`'den verilir.

## Testler

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py test core
```

## Komutlar

```bash
.venv/bin/python manage.py seed_demo      # kullanıcı, demo parseller, sezon/norm
.venv/bin/python manage.py seed_parcels   # parselleri CSV'den yükle (--data-dir sample)
.venv/bin/python manage.py seed_climate   # ERA5 günlük + saatlik (--daily-only)
```

## Kod düzeni

- `config/` — ayarlar (`.env`), URL'ler
- `core/models.py` — `User`; `user` FK'li `Block, Parcel, Norm, Measurement, Document, Locality, WaterSource`; `Planting` (parsel + yıl + ürün; yıl ekim tarihinden türetilir, dönüm parselden okunur; `fertilizers` M2M) → `Application, Harvest, Cost`; ortak `Crop, Aspect, Fertilizer, DailyClimate, HourlySoilClimate`
- Kataloglar — ortak (admin yönetir): `Crop` (buğday, arpa, mercimek, nohut, kimyon), `Aspect` (bakı yönü), `Fertilizer` (DAP, Üre, Azot); kullanıcı bazlı: `Locality` (mevki), `WaterSource` (su kaynağı). `Parcel.locality/aspect/water` FK (`SET_NULL`), `Planting.crop` ve `Norm.crop` `PROTECT`. Ürün adı normalize edilir (kırpılmış, tek boşluk, küçük harf); sipariş listesi parselleri `crop_id` üzerinden gruplar
- Dönüm/doz/miktar/verim alanları `DecimalField`; para hesabı tek yerde (`order_list`) `Decimal` ile yapılır. `Planting.parcel` `PROTECT` (ekimi olan parsel silinemez), blok/parsel sahipliği model `clean()`'inde kontrol edilir
- `Parcel` — dönüm, eğim, bakı, su + kalibre iklim alanları (`climate_cell`, `gdd5_calibrated`, `rain_calibrated_mm`, `last_frost/first_frost`, `season_start/season_end`); ekim dönümü ve sipariş listesi hesabı parselin dönümünü kullanır (eski `Planting.decare` kolonu geriye uyumluluk için durur)
- `core/views.py` — `dashboard, parcels, parcel_form, crops, crop_form, crop_delete, blocks, block_form, block_delete, order_list, climate, login_view, logout_view`, `record_list/new/edit/delete`, `api_records`
- `core/forms.py` — kullanıcı bazlı queryset'lerle formlar (`ParcelForm, BlockForm, CropForm, PlantingForm, NormForm, ApplicationForm, HarvestForm, CostForm`). Ürünler ortak `/crops/` kataloğundan yönetilir; yazma/silme yalnızca `is_staff` kullanıcılara açıktır, standart kullanıcı yalnızca okur ve sayaçlar kendi kayıtlarını gösterir. Ekim/norm formları yalnızca seçim yapar. Parsel formunda mevki/su kaynağı kullanıcının kataloğundan seçilir, listede yoksa `Yeni mevki` / `Yeni su kaynağı` alanıyla kayıtla birlikte eklenir; bakı yönü ortak listeden seçilir. Ekim formunda gübreler çoklu seçimdir (`fertilizers`); yıl ekim tarihinden (yoksa içinde bulunulan yıldan) otomatik gelir, dönüm parselden okunur; yıl/çeşit/dönüm elle girilmez.
- `core/climate.py` — kalibre iklim penceresi (1 Eki – 20 Tem): pencere sınırları, ay setleri ve istasyon katsayıları adlandırılmış sabitler; sorgu parametreli SQL ile çalışır. Kalibrasyonu tanımlı istasyon: `merkez` (`CALIBRATIONS`); diğerleri için pencere boş döner
- `core/tests.py` — form scope, ürün/tanım katalogları, kullanıcı sınırı, silme koruması, sipariş listesi hesabı, tarih doğrulaması, gübre M2M ve iklim penceresi testleri
- `core/management/commands/` — `seed_demo, seed_parcels, seed_climate`
- `templates/core/` — daisyUI 5 bileşenleriyle Tailwind utility sınıfları; `static/core/agrotrace.css` derlenmiş tek CSS (Tailwind v4 + daisyUI `light`/`dark` temaları, marka yeşili)
- `assets/app.css` — Tailwind v4 + daisyUI 5 kaynağı (tema değişkenleri, OWL relation stil sınıfları); `templates/`, `core/forms.py` (widget sınıfları) ve `static/core/js` taranır. Derleme: `npx @tailwindcss/cli -i assets/app.css -o static/core/agrotrace.css --minify` (node yalnız derleme zamanında gerekir, çıktı repoda). Tema `theme` çerezi + `data-theme="light|dark"` ile seçilir
- `config/settings.py` — `UNFOLD` ayarı: admin markası ve sol menü grupları (Kayıtlar / Tanımlar), her menü öğesi `view_*` iznine bağlı; admin sınıfları `unfold.admin.ModelAdmin`'den türer (`AgroUserAdmin` = `DjangoUserAdmin` + `UnfoldModelAdmin`). `django-unfold` Python >=3.13 ister (CI 3.13). `SECRET_KEY` örnek/yer tutucu değerler reddedilir; `DEBUG=1` iken boşsa süreç başına rastgele anahtar üretilir
- `static/core/vendor/owl.js`, `static/core/js/agrotrace.js` — Odoo v20 OWL (3.0.0-beta.2) ile ekim formundaki reaktif yıl/parsel dönümü ilişki widget'ı (`PlantingRelations`, `useProps` + `proxy`); OWL yalnızca ihtiyaç duyan sayfada yüklenir
- `core/migrations/0004_crop_catalogue.py` — metin `crop` alanlarını `Crop` FK'sine taşıyan veri migration'ı (varyantları birleştirir); `0006` eski `v_climate_window` görünümünü kaldırır (hesap artık `core/climate.py`'de); `0007_definition_catalogues` parsel mevki/bakı/su metinlerini katalog tablolarına taşır, `Crop`'u ortak listeye çevirir (aynı adlı satırları birleştirir), gübre M2M'ini ve varsayılan katalogları ekler
- `sample/` — jenerik örnek CSV'ler

URL'ler: `/`, `/login/`, `/logout/`, `/parcels/`, `/parcels/new/`, `/parcels/<id>/edit/`, `/blocks/`, `/crops/`, `/records/` (Tabulator tablosu, `/api/records/` JSON), `/data/<kind>/` (kayıt listesi + form), `/orders/`, `/climate/`, `/admin/`

## Veri

- Demo kullanıcı: 2 parsel (900/1, 900/2), 2027 nohut ekimi, 3 norm → sipariş listesi 81.250 TL
- İklim: 4 istasyon × 13.057 gün (1991–2026), 2 istasyon × 94.224 saat toprak (2016–2026)

## Tanımlar (kataloglar)

Admin (`/admin/`, django-unfold teması) sol menüsünde **Tanımlar** grubu:
- Ortak: Ürünler (`Crop`), Bakı yönleri (`Aspect`), Gübreler (`Fertilizer`)
- Kullanıcı bazlı: Mevkiler (`Locality`), Su kaynakları (`WaterSource`) — parsel formundan yeni ad yazarak da eklenir

Ekim formunda gübreler çoklu seçim (checkbox) listesidir (`Planting.fertilizers` M2M). Varsayılan kataloglar migration ile gelir: buğday, arpa, mercimek, nohut, kimyon / DAP, Üre, Azot / 8 bakı yönü. Yeni ortak kalemler admin'den eklenir.

## Eksikler

- `Measurement` CSV'si aktarılmadı; `Measurement, Document` için UI yok (admin var)
- Login'de IP + telefon başına 15 dakikada 5 başarısız deneme sınırı var (cache tabanlı); kalıcı kilit/dağıtık cache yok
- Grafik yok

## Üretim

```bash
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3
```

- Statik dosyaları whitenoise servis eder (`/static/`, `STORAGES["staticfiles"]`); `collectstatic` bir kez (deploy'da) çalıştırılır.
- `.env`: `DEBUG=0`, güçlü `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `BEHIND_PROXY=1`, `COOKIE_SECURE=1`.
- CI: `.github/workflows/ci.yml` — push ve PR'da Postgres 16 servisiyle `ruff check`, `makemigrations --check --dry-run`, `manage.py check` + `manage.py test core`.

