
import os
import earthaccess

# Project data directory
os.makedirs("data/nasadem", exist_ok=True)

print("Connecting to NASA Earthdata...")

# Reuse your saved Earthdata credentials
auth = earthaccess.login(strategy="all")

if not auth.authenticated:
    raise Exception("NASA Earthdata authentication failed.")

print("Authentication successful!")

# Chennai bounding box:
# (West longitude, South latitude, East longitude, North latitude)
chennai_bbox = (80.0, 12.8, 80.4, 13.3)

print("Searching NASADEM elevation data for Chennai...")

granules = earthaccess.search_data(
    short_name="NASADEM_HGT",
    version="001",
    bounding_box=chennai_bbox,
    count=20
)

print("Granules found:", len(granules))

if not granules:
    raise Exception("No NASADEM files found for Chennai.")

print("Downloading NASADEM files...")

downloaded_files = earthaccess.download(
    granules,
    local_path="data/nasadem"
)

print("\nDownload completed!")

for file in downloaded_files:
    print(file)

print("\nNASADEM data saved in data/nasadem/")
