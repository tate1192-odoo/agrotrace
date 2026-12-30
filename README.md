# AgroTrace — tarla günlüğü (Django 5.2 + PostgreSQL)

Tarla bazlı tarım günlüğü: parseller, sezon ekim + norm → sipariş listesi, ERA5 iklim penceresi. Kod İngilizce, arayüz Türkçe.

## Çalıştırma

```bash
cp .env.example .env           # bir kez; DB bilgileri ve SECRET_KEY
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Giriş: `seed_demo` iki demo kullanıcı oluşturur: yönetici `555 000 00 00` (süper kullanıcı, `/admin/` dahil) ve standart kullanıcı `555 000 00 01`. İkisinin şifresi de sabittir: `DEMO_PASSWORD` ortam değişkeni ya da varsayılan `agrotrace2026`. `seed_demo` her çalıştırmada iki kullanıcıyı bu şifreye ayarlar; `--reset-password` geriye dönük uyumluluk için kabul edilir. `--year` (varsayılan `2026`) demo sezonunu belirler; kullanıcıların eski demo verileri her çalıştırmada temizlenip iki ayrı çiftlik yeniden kurulur. DB `agrotrace` (PostgreSQL, peer auth, `.env`).

`DEBUG` varsayılanı `0`'dır; yerel geliştirmede `.env` içinde `DEBUG=1` gerekir. `DEBUG=0` iken `SECRET_KEY` boşsa uygulama açılmaz. Reverse proxy arkasında `BEHIND_PROXY=1`, HTTPS için `COOKIE_SECURE=1` ve `CSRF_TRUSTED_ORIGINS` `.env`'den verilir.

## Testler

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py test core
```

## Komutlar

```bash
.venv/bin/python manage.py seed_demo [--year 2026]  # 2 demo kullanıcı + izole çiftlikler + iklim
.venv/bin/python manage.py seed_parcels [--data-dir sample] [--phone 5550000000] [--overwrite]
.venv/bin/python manage.py seed_climate [--data-dir veri] [--stations merkez,...] [--daily-only] [--replace]
```

- `seed_parcels` varsayılan olarak var olan parselleri atlar; güncellemek için `--overwrite` gerekir. Satırlar önce doğrulanır, hata olursa hiçbir kayıt yazılmaz; bakı yönü kısaltmaları (`G, D, KB...`) ortak `Aspect` kataloğuna eşlenir.
- `seed_climate` varsayılan olarak mevcut kayıtları silmeden günceller (upsert); `--replace` yalnızca seçili istasyonun eski satırlarını temizler. Örnek veri: `--data-dir sample --stations merkez --daily-only`.
- `seed_demo`, seçili sezon için merkez iklim penceresi yoksa `sample/era5-gunluk-merkez-2025-2026.csv` dosyasını yükler.

## Kod düzeni

- `config/` — ayarlar (`.env`), URL'ler
- `core/models.py` — `User`; `user` FK'li `Block, Parcel, Norm, Measurement, Document, Locality, WaterSource`; `Planting` (parsel + yıl + ürün; yıl ekim tarihinden türetilir, dekar parselden okunur; `fertilizers` M2M modelde ve adminde kalır, kullanıcı formunda gösterilmez) → `Application, Harvest, Cost` (arayüzde **Giderler**); ortak `Crop, InputItem, Aspect, Fertilizer, DailyClimate, HourlySoilClimate`. `Norm` ve `Application` serbest metin kalem/tür yerine ortak `InputItem` kataloğuna `PROTECT` FK kullanır; miktar (`rate_per_da`, `quantity`) ve birim (`unit`) ayrı alanlardır. `InputItem` türleri (tohum, gübre, ilaç, işçilik, sulama, diğer) ve varsayılan birimleri (`kg, lt, da, adet, saat, m3`) taşır
- Kataloglar — ortak (admin yönetir): `Crop` (Buğday, Arpa, Mercimek, Nohut, Kimyon), `InputItem` (Tohum, DAP, Üre, Amonyum Sülfat, Azot, Çapa, Sulama, İlaç + yeni girdiler), `Aspect` (bakı yönü), `Fertilizer` (DAP, Üre, Azot); kullanıcı bazlı: `Locality` (mevki), `WaterSource` (su kaynağı). `Parcel.locality/aspect/water` FK (`SET_NULL`), `Planting.crop`, `Norm.crop/product` ve `Application.product` `PROTECT`. Ürün ve girdi adları normalize edilir (kırpılmış, tek boşluk, her kelimenin ilk harfi Türkçe kuralla büyük: `Kırmızı Nohut`; `DAP` gibi kısaltmalar büyük kalır); `/orders/` parselleri `crop_id` üzerinden gruplar
- Dekar/doz/miktar/verim alanları `DecimalField`; dekarın tek kaynağı `Parcel.decare` (kod ve sembol `da` / `kg/da` kalır). Norm girdisinin türüne göre miktar ve birim (`kg`, `lt`, `da`, `m3`...) ayrı izlenir; `/orders/` hesabı `ekilen dekar × rate_per_da` ile satırda ilgili birimi gösterir, tutar `Decimal` ile hesaplanır. `Norm`, `Application`, `Harvest` ve `Cost` tarih zorunlu tutar; tarih ekim–hasat aralığında olmalıdır. Aynı ekime farklı tarihlerde birden fazla hasat girilebilir (`planting + date` tekil); kg/da ↔ toplam kg ve TL/kg ↔ gelir tutarları tutarlı doğrulanır. Uygulamanın kendi tutar alanı yoktur; para tek defter `Cost` üzerinden izlenir. `Planting.parcel` ve ekime bağlı `Application/Harvest/Cost` `PROTECT` (ilişkili kaydı olan ekim silinemez, önce bağlı kayıtlar silinir), blok/parsel sahipliği model `clean()`'inde kontrol edilir
- `Parcel` — dekar, eğim, bakı, su + kalibre iklim alanları (`climate_cell`, `gdd5_calibrated`, `rain_calibrated_mm`, `last_frost/first_frost`, `season_start/season_end`); arayüzde `kind` (nitelik) alanı gösterilmez (modelde varsayılan `Tarla` olarak kalır); ekim dekarı ve `/orders/` hesabı parselin dekarını kullanır
- `core/views.py` — `dashboard, parcels, parcel_form, crops, crop_form, crop_delete, blocks, block_form, block_delete, order_list, climate, login_view, logout_view`, `record_list/new/edit/delete`, `api_records`
- `core/templatetags/agrotrace.py` — Türkçe sayı/para (`tr_num`, `money`) ve birim (`unit_symbol`) biçimlendirme filtreleri
- `core/forms.py` — kullanıcı bazlı queryset'lerle formlar (`ParcelForm, BlockForm, CropForm, PlantingForm, NormForm, ApplicationForm, HarvestForm, CostForm`). Ürünler ortak `/crops/` kataloğundan yönetilir; yazma/silme yalnızca `is_staff` kullanıcılara açıktır, standart kullanıcı yalnızca okur ve sayaçlar kendi kayıtlarını gösterir. Ekim/norm formları yalnızca seçim yapar; norm ve uygulama formları girdiyi `InputItem` kataloğundan seçer, birim boş bırakılırsa girdinin varsayılan birimi kullanılır. Parsel formunda mevki/su kaynağı kullanıcının kataloğundan seçilir, listede yoksa `Yeni Mevki` / `Yeni Su Kaynağı` alanıyla kayıtla birlikte eklenir; bakı yönü ortak listeden seçilir. Ekim formunda gübre çoklu seçimi yoktur (gübre Norm ve Uygulamalarda tutulur); yıl ekim tarihinden (yoksa içinde bulunulan yıldan) otomatik gelir, dekar parselden okunur; yıl/çeşit/dekar elle girilmez. Gider (`Cost`) formunda `Birim` alanı seçim listesidir (`kg`, `lt`, `dekar`, `adet`, `saat`, `m³`) ve `Fiyat` etiketi kullanılır. Başlık ve etiketlerde 2+ kelimeli adların her kelimesinin ilk harfi büyüktür (`Toplam Alan`, `Ekim Sayısı`, `Tarım Takibi`).
- `core/climate.py` — kalibre iklim penceresi (1 Eki – 20 Tem): pencere sınırları, ay setleri ve istasyon katsayıları adlandırılmış sabitler; sorgu parametreli SQL ile çalışır. Kalibrasyonu tanımlı istasyon: `merkez` (`CALIBRATIONS`); diğerleri için pencere boş döner ve `pick_station` kalibre hücre yoksa `merkez`'e sessizce düşmez (panelde iklim uyarısı gösterilir)
- `core/tests.py` — form scope, ürün/tanım/girdi katalogları, kullanıcı sınırı, silme koruması, sipariş listesi hesabı ve birimler, tarih doğrulaması, gübre M2M ve iklim penceresi testleri
- `core/management/commands/` — `seed_demo, seed_parcels, seed_climate`
- `templates/core/` — Unfold tarzı admin kabuğu: sabit sol menü (`_sidebar_nav.html`, gruplu `nav_groups`, marka altı `Tarım Takibi`, altta kullanıcı kartı; Panel kartları `Parseller`, `Toplam Alan`, `Ekim Sayısı` ve `Ekimler` tablosu), üst bar, mobil çekmece menü ve açık zemin üzerinde beyaz kartlı içerik. Giriş ekranı ikiye bölünmüş düzen (solda form, sağda `static/core/img/login-bg.jpg` tarla fotoğrafı). Ortak `_form_fields.html` (erişilebilir etiket, zorunlu işareti, `aria-invalid`/`aria-describedby`, hata özeti) ve odak geri yükleyen silme onay diyaloğu; `static/core/agrotrace.css` derlenmiş tek CSS (Tailwind v4 + daisyUI `light`/`dark` temaları, marka yeşili)
- `assets/app.css` — Tailwind v4 + daisyUI 5 kaynağı (tema değişkenleri, OWL relation stil sınıfları); `templates/`, `core/forms.py` (widget sınıfları) ve `static/core/js` taranır. Derleme: `npx @tailwindcss/cli -i assets/app.css -o static/core/agrotrace.css --minify` (node yalnız derleme zamanında gerekir, çıktı repoda). Tema `theme` çerezi + `data-theme="light|dark"` ile seçilir (varsayılan `light`, `core/context.py`)
- `config/settings.py` — `UNFOLD` ayarı: admin markası ve sol menü grupları (Kayıtlar / Tanımlar), her menü öğesi `view_*` iznine bağlı; admin sınıfları `unfold.admin.ModelAdmin`'den türer (`AgroUserAdmin` = `DjangoUserAdmin` + `UnfoldModelAdmin`). `django-unfold` Python >=3.13 ister (CI 3.13). `SECRET_KEY` örnek/yer tutucu değerler reddedilir; `DEBUG=1` iken boşsa süreç başına rastgele anahtar üretilir
- `static/core/vendor/owl.js`, `static/core/js/agrotrace.js` — Odoo v20 OWL (3.0.0-beta.2) ile ekim formundaki reaktif yıl/parsel dekari ilişki widget'ı (`PlantingRelations`, `useProps` + `proxy`); OWL yalnızca ihtiyaç duyan sayfada yüklenir
- `core/migrations/0004_crop_catalogue.py` — metin `crop` alanlarını `Crop` FK'sine taşıyan veri migration'ı (varyantları birleştirir); `0006` eski `v_climate_window` görünümünü kaldırır (hesap artık `core/climate.py`'de); `0007_definition_catalogues` parsel mevki/bakı/su metinlerini katalog tablolarına taşır, `Crop`'u ortak listeye çevirir (aynı adlı satırları birleştirir), gübre M2M'ini ve varsayılan katalogları ekler; `0008_canonical_area_dates_ledger` `cadastre_m2`/`Planting.decare` alanlarını kaldırır, zorunlu tarihleri doldurur, uygulama tutarlarını `Cost`'a taşır, hasat tekilliğini `ekim+tarih` yapar ve katalog adlarını büyük/küçük harf duyarsız tekil yapar; `0009_input_product_catalogue` serbest metin norm/uygulama kalemlerini `InputItem` kataloğuna taşır, tür varsayılan birimlerini (`kg/lt/da/m3`) atar ve miktar-birim alanlarını ayırır; `0010`/`0011` arayüz etiketlerini (`dekar`, `fiyat`, `Giderler`) ve katalog adlarının büyük harfli yazımını günceller
- `sample/` — jenerik örnek CSV'ler

URL'ler: `/`, `/login/`, `/kayit/` (üyelik), `/logout/`, `/parcels/`, `/parcels/new/`, `/parcels/<id>/edit/`, `/blocks/`, `/crops/`, `/records/` (eski bağlantı `/data/planting/` adresine yönlenir), `/data/<kind>/` (Ekimler, Normlar, Uygulamalar, Hasatlar, Giderler sekmeleri; düzenle/sil, `?format=csv` dışa aktarma), `/api/records/` (JSON; iptal ekimler hariç, sunucu tarafı sayfalama ve sayısal tipler; `kind` değerleri değişmez), `/orders/` (sol menüde gösterilmez, URL doğrudan açılır), `/climate/`, `/admin/`

## Veri

- Demo yönetici (`5550000000`): 3 parsel (900/1 ve 900/2 tarla 20'şer dekar, 900/3 çayır 10 dekar), 2026'da tamamlanmış Nohut + Buğday sezonu; norm, uygulama, hasat ve gider (`Cost`) kayıtları → `/orders/` toplamı **85.000,00 TL**
- Demo standart kullanıcı (`5550000001`): 3 parsel (910/1 24 dekar, 910/2 16 dekar, 910/3 çayır 8 dekar), 2026'da tamamlanmış Mercimek + Arpa sezonu; kendi blok/mevki/su kaynağı ve kayıtları → `/orders/` toplamı **52.240,00 TL**
- İki kullanıcının parselleri, normları ve kayıtları birbirinden izoledir; ortak ürün/gübre/bakı katalogları paylaşılır
- İklim: `veri/` varsa 4 istasyon × 13.057 gün (1991–2026), 2 istasyon × 94.224 saat toprak (2016–2026); yoksa `sample/era5-gunluk-merkez-2025-2026.csv` (304 gün, 1 Eki 2025 – 31 Tem 2026) demo için yüklenir

## Tanımlar (kataloglar)

Admin (`/admin/`, django-unfold teması) sol menüsünde **Tanımlar** grubu:
- Ortak: Ürünler (`Crop`), Girdiler (`InputItem`: tohum, gübre, ilaç, işçilik, sulama; ad + tür + varsayılan birim), Bakı yönleri (`Aspect`), Gübreler (`Fertilizer`)
- Kullanıcı bazlı: Mevkiler (`Locality`), Su kaynakları (`WaterSource`) — parsel formundan yeni ad yazarak da eklenir

`Planting.fertilizers` M2M alanı modelde ve admin'de tutulur (kullanıcı ekim formunda ve listesinde gösterilmez). Varsayılan kataloglar migration ile gelir: Buğday, Arpa, Mercimek, Nohut, Kimyon / Tohum, DAP, Üre, Amonyum Sülfat, Azot, Çapa, Sulama, İlaç / DAP, Üre, Azot / 8 bakı yönü (`0011_capitalize_catalog_names` mevcut kayıtları da bu biçime çevirir). Yeni ortak kalemler admin'den eklenir.

## Eksikler

- Üyelik `/kayit/` altında açıktır (telefon + ad + şifre, SMS doğrulaması yok); yeni hesap `is_staff=False` oluşur, kendi kayıtlarını görür ve otomatik giriş yapar. IP başına saatte 10 kayıt denemesi sınırı vardır (proxy IP'si `BEHIND_PROXY=1` iken `X-Forwarded-For` ilk hop'tan alınır; sayaç `LocMemCache` üzerinde olduğu için gunicorn worker başına tutulur) SMS/e-posta servisi olmadığı için şifre sıfırlama yönetici tarafından (`/admin/`) yapılır
- `Measurement` CSV'si aktarılmadı; `Measurement, Document` için UI yok (admin var)
- Login'de IP + telefon başına 15 dakikada 5 başarısız deneme sınırı var (`LocMemCache` tabanlı — paylaşımlı Redis/Memcached yok, sayaç gunicorn worker başına tutulur ve yeniden başlatmada sıfırlanır; `BEHIND_PROXY=1` iken IP `X-Forwarded-For` ilk hop'tan alınır, proxy kapalıyken `X-Forwarded-For` yok sayılır); kalıcı kilit/dağıtık cache yok
- Grafik yok

## MCP ve REST API (`django-admin-api-mcp`)

Proje `django-admin-api-mcp` (`~=0.2.0`) ile mevcut Django `ModelAdmin` sınıflarını hem MCP sunucusu hem REST API olarak sunar. Ajan kendi kullanıcısının admin izinleriyle çalışır; yazmalar admin `ModelForm`'u + `Model.clean()` + `save_model()`/`save_related()` akışından geçer ve `LogEntry` (`Via MCP.`) üretir.

- **Uç noktalar:**
  - MCP Streamable HTTP: `/mcp/` (slash'siz `/mcp` POST'u da desteklenir). Stateless düz JSON yanıtlar — gunicorn WSGI + nginx + Cloudflare arkasında ek ayar istemez.
  - REST: `/api/v1/<app>/<model>/` (`/api/v1/openapi.json`, `/api/v1/docs/`). Kullanıcı arayüzünün eski `/api/records/` uç noktası değişmeden durur.
  - Lokal stdio: `python manage.py mcp_serve` (`ADMIN_API_TOKEN` ortam değişkeni gerekir; `DEBUG=0` iken `--user` parametresi paket tarafından kapalıdır).
- **Güvenlik ve veri kuralları:**
  - MCP HTTP yalnızca `Authorization: Bearer aapi_…` token kabul eder (session çerezini reddeder, `401`). Ham token DB'de tutulmaz (hash saklanır).
  - `User` (`core.user`) modeli üç katmanla kapalıdır: `settings.ADMIN_API_MODELS` exclude, `UserAdmin` üzerinde `api_enabled = False` / `mcp_enabled = False` ve paketin kendi token adminlerinin API dışında tutulması. `auth`, `admin`, `sessions`, `contenttypes` ve `admin_api_mcp` da dışlanmıştır.
  - Token sahibinin `is_staff=True` olması gerekir (Django admin `has_permission` kuralı). Token `scope`'ları kullanıcı izninin üstüne çıkamaz, sadece daraltır (`core.parcel:view` gibi). Süper kullanıcı olmayan staff token'ları API/MCP sorgularında yalnızca kendi satırlarını görür; formdaki `parcel`, `planting`, `block`, `locality`, `water` seçenekleri de kendi kayıtlarıyla sınırlı olduğu için başka kullanıcının parseline/ekimine yazamaz (`ApiUserScopedQuerysetMixin`).
  - `api_site` üzerinde `require_dry_run=True` vardır (REST'te de geçerlidir): `create_object` / `update_object` önce `dry_run=true` çalıştırıp dönen `confirm_token` ile kaydedilir. `delete_object` önizleme döner, `confirm=true` ve `confirm_token` olmadan silmez.
  - Sahiplikli modellerde (`Parcel, Block, Norm, Locality, WaterSource, Measurement, Document`) `user` alanı API formunda yoktur; token kullanıcısına otomatik bağlanır. Böylece ajanın `User` ID'si bilmesine gerek kalmaz ve blok/mevki sahiplik kontrolleri doğru `user` ile çalışır.
  - `Cost` (arayüzde Giderler) kaydında `amount_try` boş bırakılırsa `quantity × unit_price` hesaplanır. Fiyat/miktar güncellerken tutarı yeniden hesaplatmak için `amount_try: null` gönderin (eski `amount_try` bırakılırsa model tutarsızlık hatası verir).
  - Sabit **11 genel MCP aracı** (`list_models, describe_model, list_objects, resolve_entities, get_object, get_history, create_object, update_object, delete_object, run_action, run_view`). Model özel açıklamaları `core/admin.py` içindeki Türkçe `mcp_description` alanlarından ve sunucu `instructions` metninden gelir (`config/urls.py`).
  - Kapatma: `.env` içinde `ADMIN_API_MCP_ENABLED=0` MCP HTTP'yi kapatır (`404`). `ADMIN_API_MODELS` ile diğer modeller de dışlanabilir.
- **Token üretimi (SSH'sız, `/admin/` üzerinden):** `https://uzunyayla.org/admin/` → *API Tokens* → *Add* (`/admin/admin_api_mcp/apitoken/add/`). Kullanıcı seçilir, `kind` = `mcp`, scope kutusuna satır başına bir scope yazılır (ör. aşağıdaki örnek: silme izni vermeyen set). Kaydedince ham token yalnızca bir kez gösterilir. Sunucuda CLI ile üretmek istersen:
  ```bash
  python manage.py create_api_token 5550000000 --kind mcp --name claude-agrotrace \
    --scope 'core.*:view' \
    --scope 'core.parcel:add' --scope 'core.parcel:change' \
    --scope 'core.planting:add' --scope 'core.planting:change' \
    --scope 'core.application:add' --scope 'core.application:change' \
    --scope 'core.harvest:add' --scope 'core.harvest:change' \
    --scope 'core.cost:add' --scope 'core.cost:change'
  ```
- **İstemci örnekleri:**
  - Claude Code (HTTP): `claude mcp add --transport http agrotrace https://uzunyayla.org/mcp/ --header "Authorization: Bearer aapi_…"`
  - OpenCode V2 (`mcp.servers` altında `type: "remote"`, `oauth: false`, `headers`):
    ```jsonc
    {
      "mcp": {
        "servers": {
          "agrotrace": {
            "type": "remote",
            "url": "https://uzunyayla.org/mcp/",
            "oauth": false,
            "headers": { "Authorization": "Bearer {env:AGROTRACE_MCP_TOKEN}" }
          }
        }
      }
    }
    ```
  - Lokal stdio (Claude Code): `claude mcp add agrotrace-stdio -e ADMIN_API_TOKEN=aapi_… -- /home/tate/AgroTrace/.venv/bin/python /home/tate/AgroTrace/manage.py mcp_serve`

## Üretim

```bash
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3
```

- Statik dosyaları whitenoise servis eder (`/static/`, `STORAGES["staticfiles"]`); `collectstatic` bir kez (deploy'da) çalıştırılır.
- `.env`: `DEBUG=0`, güçlü `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `BEHIND_PROXY=1`, `COOKIE_SECURE=1`.
- CI: `.github/workflows/ci.yml` — push ve PR'da Postgres 16 servisiyle `ruff check`, `makemigrations --check --dry-run`, `manage.py check` + `manage.py test core`.

