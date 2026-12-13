
import os
import requests
import geopandas as gpd
import fiona

# Create data folder
os.makedirs("data", exist_ok=True)

# OpenCity resource ID for Chennai Macro Drains
resource_id = "e8f2e6ae-791f-4c59-8a41-73527daeba46"

# Fetch resource information using OpenCity CKAN API
api_url = (
    "https://data.opencity.in/api/3/action/resource_show"
    f"?id={resource_id}"
)

print("Connecting to OpenCity API...")

response = requests.get(api_url, timeout=30)
response.raise_for_status()

result = response.json()

if not result.get("success"):
    raise Exception("OpenCity API could not find the resource.")

# Get actual KML download URL
download_url = result["result"]["url"]

print("Downloading Macro Drains KML...")

kml_response = requests.get(download_url, timeout=60)
kml_response.raise_for_status()

# Save downloaded KML
kml_path = "data/macro_drains.kml"

with open(kml_path, "wb") as file:
    file.write(kml_response.content)

print("KML downloaded successfully!")

# Enable KML support in Fiona
fiona.drvsupport.supported_drivers["KML"] = "rw"

# Convert KML into GeoDataFrame
drains = gpd.read_file(
    kml_path,
    driver="KML",
    engine="fiona"
)

# Ensure geographic coordinate system
if drains.crs is None:
    drains = drains.set_crs("EPSG:4326")
else:
    drains = drains.to_crs("EPSG:4326")

# Save as GeoJSON
output_path = "data/macro_drains.geojson"

drains.to_file(
    output_path,
    driver="GeoJSON"
)

print("Macro Drains GeoJSON created successfully!")
print("Total features:", len(drains))
print("Saved at:", output_path)
