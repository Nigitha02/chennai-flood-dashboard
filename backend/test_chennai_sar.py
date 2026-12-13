
import os
import ee
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

load_dotenv(os.path.join(BASE_DIR, ".env"))

GEE_PROJECT_ID = os.getenv("GEE_PROJECT_ID")

print("Connecting to Google Earth Engine...")

ee.Initialize(project=GEE_PROJECT_ID)

print("Earth Engine connected successfully!")

# 1. Find Chennai district in India
print("\nSearching for Chennai district...")

districts = ee.FeatureCollection(
    "FAO/GAUL/2015/level2"
)

chennai = districts.filter(
    ee.Filter.eq("ADM0_NAME", "India")
).filter(
    ee.Filter.eq("ADM2_NAME", "Chennai")
)

district_count = chennai.size().getInfo()

print("Chennai districts found:", district_count)

if district_count == 0:
    print("Chennai boundary was not found.")
    raise SystemExit

aoi = chennai.geometry()

# 2. Load Sentinel-1 data
sentinel = (
    ee.ImageCollection("COPERNICUS/S1_GRD")
    .filterBounds(aoi)
    .filter(
        ee.Filter.eq("instrumentMode", "IW")
    )
    .filter(
        ee.Filter.listContains(
            "transmitterReceiverPolarisation", "VV"
        )
    )
    .select("VV")
)

# 3. Check before-period imagery
before = sentinel.filterDate(
    "2026-09-08", "2026-10-08"
)

# 4. Check after-period imagery
after = sentinel.filterDate(
    "2026-10-08", "2026-11-07"
)

print("\nSentinel-1 imagery results:")
print("Before-period images:", before.size().getInfo())
print("After-period images:", after.size().getInfo())

print("\nChennai Sentinel-1 availability test completed!")
