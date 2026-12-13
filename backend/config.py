
import os
from pathlib import Path
from dotenv import load_dotenv


# --------------------------------------------------
# PROJECT PATHS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data"

load_dotenv(BASE_DIR / ".env")


# --------------------------------------------------
# OPENWEATHER CONFIGURATION
# --------------------------------------------------

OPENWEATHER_KEY = os.getenv("OPENWEATHER_KEY")

CHENNAI_LAT = 13.0827
CHENNAI_LON = 80.2707


# --------------------------------------------------
# FLOOD RISK THRESHOLDS
# --------------------------------------------------

RAIN_THRESHOLD_MM = 20.0

ELEVATION_THRESHOLD_M = 5.0

DRAIN_DIST_THRESHOLD_M = 100.0


# --------------------------------------------------
# AUTOMATIC DATA REFRESH
# --------------------------------------------------

# Backend automatically refreshes flood data every 10 minutes.
REFRESH_INTERVAL_MIN = 10


# --------------------------------------------------
# SOCIAL-MEDIA COLLECTION CONFIGURATION
# --------------------------------------------------

# Free public-source collection.
# No paid API key is required.

SOCIAL_COLLECTION_ENABLED = os.getenv(
    "SOCIAL_COLLECTION_ENABLED",
    "true"
).strip().lower() in {
    "1",
    "true",
    "yes",
    "on"
}


# --------------------------------------------------
# BLUESKY PUBLIC API
# --------------------------------------------------

BLUESKY_PUBLIC_API = (
    "https://public.api.bsky.app"
)


# --------------------------------------------------
# MASTODON PUBLIC API
# --------------------------------------------------

MASTODON_INSTANCE = os.getenv(
    "MASTODON_INSTANCE",
    "https://mastodon.social"
).rstrip("/")


# --------------------------------------------------
# SOCIAL REPORT FRESHNESS AND VERIFICATION
# --------------------------------------------------

SOCIAL_MAX_AGE_HOURS = int(
    os.getenv(
        "SOCIAL_MAX_AGE_HOURS",
        "6"
    )
)

SOCIAL_VERIFICATION_WINDOW_MIN = int(
    os.getenv(
        "SOCIAL_VERIFICATION_WINDOW_MIN",
        "120"
    )
)

SOCIAL_ROAD_MATCH_RADIUS_M = float(
    os.getenv(
        "SOCIAL_ROAD_MATCH_RADIUS_M",
        "1000"
    )
)


# Validate configuration values.
if SOCIAL_MAX_AGE_HOURS <= 0:
    raise ValueError(
        "SOCIAL_MAX_AGE_HOURS must be greater than zero."
    )

if SOCIAL_VERIFICATION_WINDOW_MIN <= 0:
    raise ValueError(
        "SOCIAL_VERIFICATION_WINDOW_MIN must be greater than zero."
    )

if SOCIAL_ROAD_MATCH_RADIUS_M <= 0:
    raise ValueError(
        "SOCIAL_ROAD_MATCH_RADIUS_M must be greater than zero."
    )


# --------------------------------------------------
# CHENNAI NEIGHBORHOOD COORDINATES
# --------------------------------------------------

# Coordinates represent approximate locality centroids.
# They are not exact road-level GPS locations.

CHENNAI_NEIGHBORHOODS = {

    "sholinganallur": (12.9010, 80.2279),

    "velachery": (12.9750, 80.2210),

    "tambaram": (12.9249, 80.1000),

    "pallikaranai": (12.9398, 80.2150),

    "perungudi": (12.9600, 80.2450),

    "thoraipakkam": (12.9370, 80.2360),

    "karapakkam": (12.9160, 80.2300),

    "navalur": (12.8450, 80.2260),

    "siruseri": (12.8240, 80.2210),

    "medavakkam": (12.9200, 80.1920),

    "madipakkam": (12.9620, 80.1980),

    "chromepet": (12.9516, 80.1462),

    "guindy": (13.0067, 80.2206),

    "adyar": (13.0012, 80.2565),

    "mylapore": (13.0368, 80.2676),

    "tnagar": (13.0418, 80.2341),

    "t nagar": (13.0418, 80.2341),

    "anna nagar": (13.0850, 80.2101),

    "ambattur": (13.1143, 80.1548),

    "mogappair": (13.0830, 80.1750),

    "porur": (13.0358, 80.1560),

    "kolathur": (13.1240, 80.2120),

    "perambur": (13.1160, 80.2330),

    "royapuram": (13.1137, 80.2950),

    "ennore": (13.2146, 80.3203),

    "omr": (12.9000, 80.2300),

    "ecr": (12.9500, 80.2600),

}


# --------------------------------------------------
# BLUESKY SEARCH TERMS
# --------------------------------------------------

SOCIAL_SEARCH_TERMS = [

    "Chennai flood",

    "Chennai waterlogging",

    "Chennai rain flooding",

    "Chennai inundation",

    "Velachery flood",

    "Sholinganallur flood",

    "Pallikaranai waterlogging",

    "Tambaram flood",

    "OMR waterlogging",

    "சென்னை வெள்ளம்",

    "சென்னை மழை",

]


# --------------------------------------------------
# MASTODON HASHTAGS
# --------------------------------------------------

MASTODON_HASHTAGS = [

    "ChennaiFlood",

    "ChennaiRains",

    "ChennaiWaterlogging",

    "TamilNaduRain",

]
