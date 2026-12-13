
import json
import requests
from pathlib import Path

# Project directory
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

# Required output file
OUTPUT_FILE = DATA_DIR / "assembly_boundaries.geojson"

# Tamil Nadu Assembly Constituency GeoJSON
SOURCE_URL = (
    "https://raw.githubusercontent.com/"
    "saisantoshv3/assemnbly_gis_files/main/"
    "2026_assembly_election/tamil_nadu_S22/tamil_nadu.geojson"
)


def download_boundaries():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    print("Downloading Tamil Nadu assembly boundaries...")

    headers = {
        "User-Agent": "AUFIS-Flood-Intelligence-System/1.0"
    }

    try:
        response = requests.get(
            SOURCE_URL,
            headers=headers,
            timeout=120
        )

        response.raise_for_status()

        geojson_data = response.json()

        # Validate GeoJSON structure
        if not isinstance(geojson_data, dict):
            raise ValueError("GeoJSON must be a JSON object.")

        if geojson_data.get("type") != "FeatureCollection":
            raise ValueError("Invalid GeoJSON FeatureCollection.")

        features = geojson_data.get("features")

        if not isinstance(features, list) or not features:
            raise ValueError("No constituency boundary features found.")

        # Validate each feature
        for index, feature in enumerate(features):
            if feature.get("type") != "Feature":
                raise ValueError(
                    f"Invalid feature at position {index}"
                )

            geometry = feature.get("geometry")

            if not geometry or geometry.get("type") not in (
                "Polygon",
                "MultiPolygon"
            ):
                raise ValueError(
                    f"Invalid geometry at feature {index}"
                )

            if not geometry.get("coordinates"):
                raise ValueError(
                    f"Missing coordinates at feature {index}"
                )

        # Write valid JSON, not JavaScript
        with OUTPUT_FILE.open("w", encoding="utf-8") as file:
            json.dump(
                geojson_data,
                file,
                ensure_ascii=False,
                indent=2
            )

        print("\nSUCCESS!")
        print(f"Saved file: {OUTPUT_FILE}")
        print(f"Total boundary features: {len(features)}")

        print("\nConstituency properties:")
        for feature in features[:5]:
            print(feature.get("properties", {}))

        print("\nGeoJSON validation completed.")

    except requests.RequestException as error:
        print("Download failed:", error)

    except (ValueError, json.JSONDecodeError) as error:
        print("GeoJSON validation failed:", error)

    except OSError as error:
        print("File operation failed:", error)


if __name__ == "__main__":
    download_boundaries()
