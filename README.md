# AgroTrace — SaaS prototipi (Django 5.2 + PostgreSQL)

Tarla bazlı tarım günlüğü prototipi: parseller, sezon ekim + norm → sipariş listesi, ERA5 iklim penceresi. Kod İngilizce, arayüz Türkçe.

## Çalıştırma

```bash
cd /home/tate/AgroTrace
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Giriş: `555 000 00 00` · şifre `argo` (süper kullanıcı, `/admin/` dahil). DB `agrotrace` (PostgreSQL, peer auth, `.env`).

## Komutlar

```bash
.venv/bin/python manage.py seed_demo      # kullanıcı, demo parseller, sezon/norm
.venv/bin/python manage.py seed_parcels   # parselleri CSV'den yükle (--data-dir sample)
.venv/bin/python manage.py seed_climate   # ERA5 günlük + saatlik (--daily-only)
```

## Kod düzeni

- `config/` — ayarlar (`.env`), URL'ler
- `core/models.py` — `User`; `user` FK'li `Block, Parcel, Norm, Measurement, Document`; `Planting` (parsel + yıl + ürün, dönüm snapshot) → `Application, Harvest, Cost`; ortak `DailyClimate, HourlySoilClimate`
- `Parcel` — dönüm, eğim, bakı, su + kalibre iklim alanları (`climate_cell`, `gdd5_calibrated`, `rain_calibrated_mm`, `last_frost/first_frost`, `season_start/season_end`)
- `core/views.py` — `dashboard, parcels, parcel_form, order_list, climate, login_view, logout_view`
- `core/management/commands/` — `seed_demo, seed_parcels, seed_climate`
- `templates/core/`, `static/core/agrotrace.css` — `theme` çerezi ile dark/light
- `core/migrations/0002_climate_window.py` — `v_climate_window` görünümü (merkez istasyon, 1 Eki – 20 Tem, kalibre)
- `sample/` — jenerik örnek CSV'ler

URL'ler: `/`, `/login/`, `/logout/`, `/parcels/`, `/parcels/new/`, `/parcels/<id>/edit/`, `/records/` (Tabulator tablosu, `/api/records/` JSON), `/orders/`, `/climate/`, `/admin/`

## Veri

- Demo kullanıcı: 2 parsel (900/1, 900/2), 2027 nohut ekimi, 3 norm → sipariş listesi 81.250 TL
- İklim: 4 istasyon × 13.057 gün (1991–2026), 2 istasyon × 94.224 saat toprak (2016–2026)

## Eksikler

- Sezon/ekim/norm/uygulama/hasat/maliyet/ölçüm girişi sadece `/admin/`; `Measurement` CSV'si aktarılmadı
- Form doğrulaması, test yok
- Grafik yok; üretim ayarları yok (DEBUG=1, dev sunucusu)
