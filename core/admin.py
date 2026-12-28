from django.contrib import admin

from .models import (
    Application, Block, Cost, Crop, DailyClimate, Document, Harvest,
    HourlySoilClimate, Measurement, Norm, Parcel, Planting,
    User,
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("phone", "name", "email", "is_staff", "is_active")
    search_fields = ("phone", "name")
    list_filter = ("is_staff", "is_active")


@admin.register(Crop)
class CropAdmin(admin.ModelAdmin):
    list_display = ("name", "user")
    list_filter = ("user",)
    search_fields = ("name",)


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "direction")
    list_filter = ("user",)


@admin.register(Parcel)
class ParcelAdmin(admin.ModelAdmin):
    list_display = ("cadastral_no", "locality", "block", "kind", "decare", "climate_cell", "user")
    list_filter = ("user", "kind", "climate_cell", "block")
    search_fields = ("cadastral_no", "locality")


@admin.register(Planting)
class PlantingAdmin(admin.ModelAdmin):
    list_display = ("year", "parcel", "crop", "variety", "decare", "planted_on", "harvested_on", "status")
    list_filter = ("year", "status", "parcel__user")
    search_fields = ("crop__name", "parcel__cadastral_no")


@admin.register(Norm)
class NormAdmin(admin.ModelAdmin):
    list_display = ("year", "crop", "item", "kind", "rate_kg_da", "unit_price")
    list_filter = ("user", "year", "kind", "crop")
    list_editable = ("rate_kg_da", "unit_price")


@admin.register(DailyClimate)
class DailyClimateAdmin(admin.ModelAdmin):
    list_display = ("station", "date", "tmax", "tmin", "tmean", "rain_mm", "snow_cm", "radiation_mj", "et0_mm")
    list_filter = ("station",)
    search_fields = ("station",)
    list_per_page = 60
    date_hierarchy = "date"


@admin.register(HourlySoilClimate)
class HourlySoilClimateAdmin(admin.ModelAdmin):
    list_display = ("station", "time", "temp_0_7", "temp_7_28", "moisture_0_7")
    list_filter = ("station",)
    list_per_page = 60


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("planting", "date", "kind", "item", "rate_kg_da", "quantity_kg", "amount_try")
    list_filter = ("kind", "planting__parcel__user")


@admin.register(Harvest)
class HarvestAdmin(admin.ModelAdmin):
    list_display = ("planting", "date", "kg_per_da", "total_kg", "moisture_pct", "price_per_kg", "revenue_try")
    list_filter = ("planting__parcel__user",)


@admin.register(Cost)
class CostAdmin(admin.ModelAdmin):
    list_display = ("planting", "date", "item", "unit", "quantity", "unit_price", "amount_try")
    list_filter = ("planting__parcel__user",)


for _model in (Measurement, Document):
    admin.site.register(_model)
