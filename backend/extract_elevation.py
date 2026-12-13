
import os
import zipfile
import glob
import rasterio
from rasterio.merge import merge

# Folders
input_dir = "data/nasadem"
extract_dir = "data/nasadem/extracted"

os.makedirs(extract_dir, exist_ok=True)

print("Extracting NASADEM ZIP files...")

# Extract all downloaded tiles
zip_files = glob.glob(os.path.join(input_dir, "*.zip"))

if not zip_files:
    raise FileNotFoundError("No NASADEM ZIP files found.")

for zip_path in zip_files:
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(extract_dir)

# Find elevation raster files
hgt_files = glob.glob(
    os.path.join(extract_dir, "**", "*.hgt"),
    recursive=True
)

if not hgt_files:
    raise FileNotFoundError("No HGT elevation files found.")

print("Elevation tiles found:", len(hgt_files))

# Open all elevation tiles
sources = [rasterio.open(path) for path in hgt_files]

try:
    # Combine tiles into one raster
    mosaic, transform = merge(sources)

    profile = sources[0].profile.copy()
    profile.update(
        driver="GTiff",
        height=mosaic.shape[1],
        width=mosaic.shape[2],
        transform=transform,
        count=1,
        compress="lzw"
    )

    output = os.path.join(
        input_dir,
        "chennai_nasadem_mosaic.tif"
    )

    with rasterio.open(output, "w", **profile) as destination:
        destination.write(mosaic)

finally:
    for src in sources:
        src.close()

print("NASADEM mosaic created successfully!")
print("Saved at:", output)
