# AgroTrace — SaaS prototipi (Django 5.2 + PostgreSQL)

Çok çiftlikli tarım planlama prototipi: parseller, sezon ekim + norm → sipariş listesi, ERA5 iklim penceresi. Kod İngilizce, arayüz Türkçe.

## Çalıştırma

```bash
cd /home/tate/AgroTrace
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Giriş: `555 000 00 00` · şifre `uzunyayla` (süper kullanıcı, `/admin/` dahil). DB `uzunyayla` (PostgreSQL, peer auth, `.env`).

## Komutlar

```bash
.venv/bin/python manage.py seed_demo      # kullanıcı, 2 çiftlik, demo sezon/norm
.venv/bin/python manage.py seed_parcels   # Örenşehir 16 parsel (veri/*.csv)
.venv/bin/python manage.py seed_climate   # ERA5 günlük + saatlik (--daily-only)
```

## Kod düzeni

- `config/` — ayarlar (`.env`), URL'ler
- `core/models.py` — `User, Farm, Membership`; çiftliğe ait `Block, Parcel, Season, Planting, Norm, Application, Harvest, Cost, Measurement, Document`; ortak `DailyClimate, HourlySoilClimate`
- `core/views.py` — `dashboard, parcels, parcel_form, order_list, climate, login_view, logout_view, select_farm`
- `core/middleware.py` — `ActiveFarmMiddleware` (`request.farm`, `request.memberships`)
- `core/management/commands/` — `seed_demo, seed_parcels, seed_climate`
- `templates/core/`, `static/core/agrotrace.css` — `theme` çerezi ile dark/light
- `core/migrations/0002_climate_window.py` — `v_climate_window` görünümü (merkez istasyon, 1 Eki – 20 Tem, kalibre)

URL'ler: `/`, `/login/`, `/logout/`, `/farm/select/`, `/parcels/`, `/parcels/new/`, `/parcels/<id>/edit/`, `/orders/`, `/climate/`, `/admin/`

## Veri

- Örenşehir (Kayseri / Pınarbaşı): 16 parsel (13 tarla 541,35 dönüm + 3 çayır 84,20 dönüm)
- Demo – Örnek İşletme: 2027 nohut sezonu, 3 norm → sipariş listesi 81.250 TL
- İklim: 4 istasyon × 13.057 gün (1991–2026), 2 istasyon × 94.224 saat toprak (2016–2026)

## Eksikler

- Sezon/ekim/norm/uygulama/hasat/maliyet/ölçüm girişi sadece `/admin/`; `Measurement` CSV'si aktarılmadı
- Çiftlik izolasyonu view filtresiyle; rol yetkisi, form doğrulaması, test yok
- Grafik yok; üretim ayarları yok (DEBUG=1, dev sunucusu)
