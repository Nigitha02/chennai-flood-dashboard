
import os
from datetime import date, timedelta

import ee
import requests
from dotenv import load_dotenv


# Project paths
BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

DATA_DIR = os.path.join(BASE_DIR, "data")

os.makedirs(DATA_DIR, exist_ok=True)

load_dotenv(os.path.join(BASE_DIR, ".env"))

GEE_PROJECT_ID = os.getenv("GEE_PROJECT_ID")

OUTPUT_FILE = os.path.join(
    DATA_DIR,
    "sar_water_mask.geojson"
)


def initialize_earth_engine():
    """Connect to the registered Earth Engine project."""

    if not GEE_PROJECT_ID:
        raise ValueError(
            "GEE_PROJECT_ID is missing from the .env file."
        )

    print("Initializing Google Earth Engine...")

    ee.Initialize(project=GEE_PROJECT_ID)

    print("Earth Engine initialized successfully!")


def get_chennai_boundary():
    """Get Chennai district boundary from GAUL."""

    print("\nLoading Chennai district boundary...")

    districts = ee.FeatureCollection(
        "FAO/GAUL/2015/level2"
    )

    chennai = districts.filter(
        ee.Filter.eq("ADM0_NAME", "India")
    ).filter(
        ee.Filter.eq("ADM2_NAME", "Chennai")
    )

    count = chennai.size().getInfo()

    if count == 0:
        raise RuntimeError(
            "Chennai district boundary was not found."
        )

    print("Chennai district found!")

    return chennai.geometry()


def get_sentinel_images(aoi):
    """Fetch Sentinel-1 VV imagery for before and after periods."""

    today = date.today()

    after_start = today - timedelta(days=30)
    before_start = after_start - timedelta(days=30)
    before_end = after_start

    print("\nSentinel-1 date periods:")
    print("Before:", before_start, "to", before_end)
    print("After :", after_start, "to", today)

    collection = (
        ee.ImageCollection("COPERNICUS/S1_GRD")
        .filterBounds(aoi)
        .filter(
            ee.Filter.eq("instrumentMode", "IW")
        )
        .filter(
            ee.Filter.listContains(
                "transmitterReceiverPolarisation",
                "VV"
            )
        )
        .select("VV")
    )

    before_collection = collection.filterDate(
        before_start.isoformat(),
        before_end.isoformat()
    )

    after_collection = collection.filterDate(
        after_start.isoformat(),
        today.isoformat()
    )

    before_count = before_collection.size().getInfo()
    after_count = after_collection.size().getInfo()

    print("\nSentinel-1 image count:")
    print("Before period:", before_count)
    print("After period :", after_count)

    if before_count == 0 or after_count == 0:
        raise RuntimeError(
            "Insufficient Sentinel-1 images for comparison."
        )

    before_image = before_collection.median().clip(aoi)
    after_image = after_collection.median().clip(aoi)

    return before_image, after_image


def detect_chennai_water(before_image, after_image, aoi):
    """
    Create a preliminary candidate water-change mask.

    Uses:
    - Sentinel-1 VV backscatter
    - Before/after backscatter difference
    - SRTM terrain slope
    - JRC permanent-water occurrence
    """

    print("\nProcessing Sentinel-1 imagery...")

    # Change in VV backscatter (dB)
    change = after_image.subtract(before_image)

    # Preliminary water-related conditions
    low_backscatter = after_image.lt(-16)

    backscatter_decrease = change.lt(-2)

    # Terrain slope
    elevation = ee.Image("USGS/SRTMGL1_003")

    slope = ee.Terrain.slope(elevation)

    flat_terrain = slope.lt(5)

    # Exclude frequently permanent water
    permanent_water = (
        ee.Image("JRC/GSW1_4/GlobalSurfaceWater")
        .select("occurrence")
    )

    not_permanent_water = permanent_water.lt(80)

    # Combine conditions
    candidate_water = (
        low_backscatter
        .And(backscatter_decrease)
        .And(flat_terrain)
        .And(not_permanent_water)
    )

    # Remove isolated pixels
    connected_pixels = (
        candidate_water.selfMask()
        .connectedPixelCount(100, True)
    )

    candidate_water = (
        candidate_water
        .updateMask(connected_pixels.gte(8))
        .rename("class")
        .toByte()
    )

    print("Candidate water mask generated!")

    return candidate_water.selfMask()


def export_water_mask(water_mask, aoi):
    """Convert candidate water pixels to GeoJSON and save locally."""

    print("\nConverting water mask into polygons...")

    vectors = water_mask.reduceToVectors(
        reducer=ee.Reducer.countEvery(),
        geometry=aoi,
        scale=30,
        geometryType="polygon",
        eightConnected=True,
        labelProperty="class",
        maxPixels=1e10,
        tileScale=4
    )

    vectors = vectors.map(
        lambda feature: feature.set(
            "area_ha",
            feature.geometry().area(1).divide(10000)
        )
    )

    polygon_count = vectors.size().getInfo()

    print("Candidate water polygons:", polygon_count)

    if polygon_count == 0:
        print("No candidate water areas detected.")
        return None

    print("Preparing GeoJSON download...")

    download_url = vectors.getDownloadURL(
        filetype="geojson",
        filename="chennai_sar_water_mask"
    )

    response = requests.get(
        download_url,
        timeout=180
    )

    response.raise_for_status()

    with open(OUTPUT_FILE, "wb") as file:
        file.write(response.content)

    print("\nSAR processing completed!")
    print("GeoJSON saved at:")
    print(OUTPUT_FILE)

    return OUTPUT_FILE


def get_latest_water_mask():
    """Main AUFIS Chennai SAR processing pipeline."""

    initialize_earth_engine()

    aoi = get_chennai_boundary()

    before_image, after_image = get_sentinel_images(aoi)

    water_mask = detect_chennai_water(
        before_image,
        after_image,
        aoi
    )

    return export_water_mask(water_mask, aoi)


if __name__ == "__main__":
    get_latest_water_mask()
