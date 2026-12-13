from config import (
    OPENWEATHER_KEY,
    CHENNAI_LAT,
    CHENNAI_LON,
    RAIN_THRESHOLD_MM,
    ELEVATION_THRESHOLD_M,
    DRAIN_DIST_THRESHOLD_M,
    REFRESH_INTERVAL_MIN
)

print("AUFIS Configuration Loaded!")
print("API Key Available:", bool(OPENWEATHER_KEY))
print("Chennai:", CHENNAI_LAT, CHENNAI_LON)
print("Rain Threshold:", RAIN_THRESHOLD_MM)
print("Elevation Threshold:", ELEVATION_THRESHOLD_M)
print("Drain Distance:", DRAIN_DIST_THRESHOLD_M)
print("Refresh Interval:", REFRESH_INTERVAL_MIN)