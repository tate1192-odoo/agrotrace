"""Calibrated climate window behind the yield estimate.

The harvest window runs 1 October -> 20 July (harvest year = calendar year the
window ends in) and the raw ERA5 rain of a station is calibrated to the
station series.  Coefficients and window boundaries are named constants here
instead of being baked into a stored SQL view, so changing or adding a
calibrated station is a code change, not a migration.

Only ``merkez`` has calibration coefficients today; every other station has
no calibrated window (``calibrations`` returns no rows for it), rather than
silently reusing merkez's numbers.
"""
import logging
from dataclasses import dataclass
from decimal import Decimal

from django.db import DatabaseError, connection

logger = logging.getLogger(__name__)

DEFAULT_STATION = "merkez"

# Window definition shared by every calibrated station.
START_MONTH = 10        # window opens 1 October (of harvest_year - 1)
END_MONTH = 7           # ... and closes in July ...
END_DAY = 20            # ... on the 20th
FIRST_HARVEST_YEAR = 1992
SPRING_MONTHS = (3, 4, 5)
WINTER_MONTHS = (12, 1, 2)
GDD_MONTHS = (4, 5, 6)


@dataclass(frozen=True)
class Calibration:
    """Station calibration: raw rain -> calibrated rain -> kg/da equivalent."""
    rain_factor: Decimal
    yield_factor: Decimal
    gdd_base_c: float
    gdd_factor: Decimal
    hot_tmax_offset: float
    hot_tmax_c: float


CALIBRATIONS = {
    "merkez": Calibration(
        rain_factor=Decimal("0.819"),
        yield_factor=Decimal("0.755"),
        gdd_base_c=5.0,
        gdd_factor=Decimal("0.89"),
        hot_tmax_offset=0.61,
        hot_tmax_c=25.0,
    ),
}

_SQL = """
WITH daily AS (
    SELECT EXTRACT(YEAR FROM date)::int AS y,
           EXTRACT(MONTH FROM date)::int AS m,
           EXTRACT(DAY FROM date)::int AS dd,
           COALESCE(rain_mm, 0) * %(rain_factor)s AS p,
           tmax, tmin
    FROM core_dailyclimate
    WHERE station = %(station)s
),
windowed AS (
    SELECT CASE WHEN m >= %(start_month)s THEN y + 1 ELSE y END AS harvest_year,
           p, m, dd, tmax, tmin,
           CASE WHEN m >= %(start_month)s
                     OR m < %(end_month)s
                     OR (m = %(end_month)s AND dd <= %(end_day)s)
                THEN 1 ELSE 0 END AS inside_window
    FROM daily
)
SELECT harvest_year AS year,
       ROUND(SUM(p)) AS rain_mm,
       ROUND(SUM(p) * %(yield_factor)s) AS kg_da_equivalent,
       ROUND(SUM(CASE WHEN m = ANY(%(spring_months)s) THEN p ELSE 0 END)) AS spring_mm,
       ROUND(SUM(CASE WHEN m >= %(start_month)s THEN p ELSE 0 END)) AS autumn_mm,
       ROUND(SUM(CASE WHEN m = ANY(%(winter_months)s) THEN p ELSE 0 END)) AS winter_mm,
       ROUND(SUM(CASE WHEN m = %(end_month)s - 1
                           OR (m = %(end_month)s AND dd <= %(end_day)s)
                      THEN p ELSE 0 END)) AS early_summer_mm,
       ROUND(SUM(CASE WHEN m = ANY(%(gdd_months)s)
                           AND (tmax + tmin) / 2.0 > %(gdd_base_c)s
                      THEN (tmax + tmin) / 2.0 - %(gdd_base_c)s ELSE 0 END) * %(gdd_factor)s) AS gdd5_apr_jun,
       SUM(CASE WHEN (m = %(end_month)s - 1
                      OR (m = %(end_month)s AND dd <= %(end_day)s))
                     AND (tmax - %(hot_tmax_offset)s) > %(hot_tmax_c)s
                THEN 1 ELSE 0 END) AS hot_days
FROM windowed
WHERE inside_window = 1
GROUP BY harvest_year
HAVING harvest_year >= %(first_harvest_year)s
ORDER BY harvest_year DESC
"""

COLUMNS = (
    "year", "rain_mm", "kg_da_equivalent", "spring_mm", "autumn_mm",
    "winter_mm", "early_summer_mm", "gdd5_apr_jun", "hot_days",
)


def pick_station(cells, default=None):
    """First climate cell (most common first) that has a calibration.

    Returns ``default`` (None by default) when no cell is calibrated; a
    station without calibration must never silently reuse merkez's numbers.
    """
    for cell in cells:
        if cell in CALIBRATIONS:
            return cell
    return default


def climate_window(station=DEFAULT_STATION, limit=None):
    """Calibrated harvest-year rows for a station, newest first.

    Returns an empty list for a station without calibration or when the
    climate rows are not loaded yet.
    """
    calibration = CALIBRATIONS.get(station)
    if calibration is None:
        return []
    params = {
        "station": station,
        "rain_factor": calibration.rain_factor,
        "yield_factor": calibration.yield_factor,
        "gdd_base_c": calibration.gdd_base_c,
        "gdd_factor": calibration.gdd_factor,
        "hot_tmax_offset": calibration.hot_tmax_offset,
        "hot_tmax_c": calibration.hot_tmax_c,
        "start_month": START_MONTH,
        "end_month": END_MONTH,
        "end_day": END_DAY,
        "first_harvest_year": FIRST_HARVEST_YEAR,
        "spring_months": list(SPRING_MONTHS),
        "winter_months": list(WINTER_MONTHS),
        "gdd_months": list(GDD_MONTHS),
    }
    sql = _SQL
    if limit is not None:
        sql += " LIMIT %(limit)s"
        params["limit"] = int(limit)
    try:
        with connection.cursor() as cur:
            cur.execute(sql, params)
            return [dict(zip(COLUMNS, row)) for row in cur.fetchall()]
    except DatabaseError:
        logger.exception("climate window could not be read (station=%s)", station)
        return []
