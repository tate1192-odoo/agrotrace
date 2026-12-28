from django.db import migrations

SQL = """
CREATE OR REPLACE VIEW v_climate_window AS
WITH daily AS (
  SELECT EXTRACT(YEAR FROM date)::int AS y,
         EXTRACT(MONTH FROM date)::int AS m,
         EXTRACT(DAY FROM date)::int AS dd,
         COALESCE(rain_mm, 0) * 0.819 AS p,
         tmax, tmin
  FROM core_dailyclimate
  WHERE station = 'merkez'
),
windowed AS (
  SELECT CASE WHEN m >= 10 THEN y + 1 ELSE y END AS harvest_year,
         p, m, dd, tmax, tmin,
         CASE WHEN m >= 10 OR m < 7 OR (m = 7 AND dd <= 20) THEN 1 ELSE 0 END AS inside_window
  FROM daily
)
SELECT harvest_year AS year,
       ROUND(SUM(p)) AS rain_mm,
       ROUND(SUM(p) * 0.755) AS kg_da_equivalent,
       ROUND(SUM(CASE WHEN m IN (3,4,5) THEN p ELSE 0 END)) AS spring_mm,
       ROUND(SUM(CASE WHEN m >= 10 THEN p ELSE 0 END)) AS autumn_mm,
       ROUND(SUM(CASE WHEN m IN (12,1,2) THEN p ELSE 0 END)) AS winter_mm,
       ROUND(SUM(CASE WHEN m = 6 OR (m = 7 AND dd <= 20) THEN p ELSE 0 END)) AS early_summer_mm,
       ROUND(SUM(CASE WHEN m IN (4,5,6) AND (tmax + tmin)/2.0 > 5
                      THEN (tmax + tmin)/2.0 - 5 ELSE 0 END) * 0.89) AS gdd5_apr_jun,
       SUM(CASE WHEN (m = 6 OR (m = 7 AND dd <= 20)) AND (tmax - 0.61) > 25 THEN 1 ELSE 0 END) AS hot_days
FROM windowed
WHERE inside_window = 1
GROUP BY harvest_year
HAVING harvest_year >= 1992;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunSQL(SQL, reverse_sql="DROP VIEW IF EXISTS v_climate_window;")]
