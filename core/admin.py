from django.contrib import admin

from .models import (
    Application, Block, Cost, DailyClimate, Document, Farm, Harvest,
    HourlySoilClimate, Measurement, Membership, Norm, Parcel, Planting,
    Season, User,
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("phone", "name", "email", "is_staff", "is_active")
    search_fields = ("phone", "name")
    list_filter = ("is_staff", "is_active")


@admin.register(Farm)
class FarmAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "district", "neighborhood")
    search_fields = ("name",)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("farm", "user", "role")
    list_filter = ("farm", "role")


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ("name", "farm", "direction")
    list_filter = ("farm",)


@admin.register(Parcel)
class ParcelAdmin(admin.ModelAdmin):
    list_display = ("cadastral_no", "locality", "block", "kind", "decare", "elevation_m", "slope_pct", "aspect", "farm")
    list_filter = ("farm", "kind", "block")
    search_fields = ("cadastral_no", "locality")


@admin.register(Season)
class SeasonAdmin(admin.ModelAdmin):
    list_display = ("farm", "year", "name", "status")
    list_filter = ("farm", "status")


@admin.register(Planting)
class PlantingAdmin(admin.ModelAdmin):
    list_display = ("season", "parcel", "crop", "variety", "status")
    list_filter = ("farm", "season", "status")


@admin.register(Norm)
class NormAdmin(admin.ModelAdmin):
    list_display = ("season", "crop", "item", "kind", "rate_kg_da", "unit_price")
    list_filter = ("farm", "season", "kind")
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


for _model in (Application, Harvest, Cost, Measurement, Document):
    admin.site.register(_model)
