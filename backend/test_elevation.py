
from backend.data_fetcher import (
    load_roads,
    compute_elevation
)

print("Loading Chennai roads...")

roads = load_roads()

print("Extracting NASADEM elevations...")

roads = compute_elevation(roads)

print("\nSample elevation results:")

print(
    roads[
        ["elevation_m", "geometry"]
    ][["elevation_m"]].head(10)
)

# Save road data with elevation
roads.to_file(
    "data/chennai_roads_elevation.geojson",
    driver="GeoJSON"
)

print("\nRoad elevation data saved successfully!")
