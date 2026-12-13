
from pathlib import Path
import geopandas as gpd

from .data_fetcher import load_roads


BASE_DIR = Path(__file__).resolve().parent.parent

SAR_FILE = BASE_DIR / "data" / "sar_water_mask.geojson"


def main():

    print("\n========== AUFIS SAR SPATIAL ANALYSIS ==========\n")

    if not SAR_FILE.exists():
        print("ERROR: SAR file not found!")
        return

    # Load datasets
    print("Loading roads...")
    roads = load_roads()

    print("Loading SAR polygons...")
    water = gpd.read_file(SAR_FILE)

    if roads.crs is None or water.crs is None:
        print("ERROR: Missing CRS.")
        return

    if water.empty:
        print("ERROR: SAR file contains no polygons.")
        return

    # Convert to common projected CRS
    water = water.to_crs(roads.crs)

    # Remove empty geometries
    roads = roads[
        roads.geometry.notna()
        & ~roads.geometry.is_empty
    ].copy()

    water = water[
        water.geometry.notna()
        & ~water.geometry.is_empty
    ].copy()

    if roads.empty or water.empty:
        print("ERROR: No valid geometries.")
        return

    print("\nRoad count:", len(roads))
    print("SAR polygon count:", len(water))

    # ------------------------------------------
    # 1. EXACT INTERSECTION
    # ------------------------------------------

    water_union = water.geometry.union_all()

    exact_intersections = roads.geometry.intersects(
        water_union
    )

    print("\nExact road intersections:")
    print(int(exact_intersections.sum()))

    # ------------------------------------------
    # 2. DISTANCE-BASED ANALYSIS
    # ------------------------------------------

    print("\n--- SAR POLYGON TO ROAD DISTANCES ---")

    for index, polygon in water.iterrows():

        distances = roads.geometry.distance(
            polygon.geometry
        )

        nearest_distance = distances.min()

        print(
            f"Polygon {index}: "
            f"Nearest road distance = "
            f"{nearest_distance:.2f} metres"
        )

    # ------------------------------------------
    # 3. CHECK NEARBY ROADS
    # ------------------------------------------

    print("\n--- ROADS NEAR SAR POLYGONS ---")

    for buffer_distance in [10, 25, 50, 100]:

        nearby_count = 0

        for polygon in water.geometry:

            nearby_roads = roads.sindex.query(
                polygon.buffer(buffer_distance),
                predicate="intersects"
            )

            nearby_count += len(nearby_roads)

        print(
            f"Road-polygon proximity checks within "
            f"{buffer_distance} m: {nearby_count}"
        )

    # ------------------------------------------
    # 4. SAR COVERAGE
    # ------------------------------------------

    print("\n--- SAR GEOGRAPHICAL COVERAGE ---")

    road_area = roads.total_bounds
    sar_area = water.total_bounds

    print("Road bounds:", road_area)
    print("SAR bounds:", sar_area)

    # Count roads whose geometry intersects the
    # rectangular SAR bounding extent.
    from shapely.geometry import box

    sar_extent = box(*sar_area)

    roads_in_sar_extent = roads.geometry.intersects(
        sar_extent
    )

    print(
        "Road segments inside SAR bounding extent:",
        int(roads_in_sar_extent.sum())
    )

    # ------------------------------------------
    # 5. SAR POLYGON ATTRIBUTES
    # ------------------------------------------

    print("\n--- SAR POLYGON DETAILS ---")

    print(
        water[
            [
                column
                for column in ["id", "area_ha", "class", "count"]
                if column in water.columns
            ]
        ].to_string(index=False)
    )

    print("\n========== ANALYSIS COMPLETED ==========\n")


if __name__ == "__main__":
    main()
