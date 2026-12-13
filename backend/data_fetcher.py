
import requests
import rasterio
import numpy as np
import geopandas as gpd

from pyproj import Transformer

from .config import (
    OPENWEATHER_KEY,
    CHENNAI_LAT,
    CHENNAI_LON,
    DATA_DIR
)


# --------------------------------------------------
# PROJECT PATHS
# --------------------------------------------------

ROADS_FILE = DATA_DIR / "chennai_roads.geojson"

DRAINS_FILE = DATA_DIR / "macro_drains.geojson"

ELEVATION_FILE = (
    DATA_DIR / "nasadem" / "chennai_nasadem_mosaic.tif"
)

PROJECTED_CRS = "EPSG:32644"

API_TIMEOUT_SECONDS = 15


# --------------------------------------------------
# CURRENT RAINFALL
# --------------------------------------------------

def get_rainfall_1h():
    """
    Fetch rainfall accumulated during the previous hour.

    Returns:
        float: Rainfall in millimetres.
        None: If the API request fails or rainfall data is unavailable.

    Missing rainfall data is never interpreted as zero.
    """

    if not OPENWEATHER_KEY:
        print("WARNING: OpenWeather API key is missing.")
        return None

    url = "https://api.openweathermap.org/data/2.5/weather"

    params = {
        "lat": CHENNAI_LAT,
        "lon": CHENNAI_LON,
        "units": "metric",
        "appid": OPENWEATHER_KEY
    }

    try:

        response = requests.get(
            url,
            params=params,
            timeout=API_TIMEOUT_SECONDS
        )

        response.raise_for_status()

        data = response.json()

        if not isinstance(data, dict):
            print("WARNING: Invalid OpenWeather response.")
            return None

        rain_data = data.get("rain")

        # Do not assume missing rainfall information means zero.
        if not isinstance(rain_data, dict):
            print("WARNING: Rainfall information unavailable.")
            return None

        rainfall = rain_data.get("1h")

        if rainfall is None:
            print("WARNING: Previous-hour rainfall value unavailable.")
            return None

        rainfall = float(rainfall)

        if not np.isfinite(rainfall) or rainfall < 0:
            print("WARNING: Invalid rainfall value received.")
            return None

        print(
            f"Previous-hour rainfall: {rainfall:.2f} mm"
        )

        return rainfall

    except requests.RequestException as error:

        print(
            "OpenWeather API request failed:",
            error
        )

        return None

    except (ValueError, TypeError, KeyError) as error:

        print(
            "Invalid rainfall response:",
            error
        )

        return None


# --------------------------------------------------
# LOAD ROAD NETWORK
# --------------------------------------------------

def load_roads():
    """
    Load Chennai road network and project it to metres.

    Original road geometries are preserved as line features.
    """

    if not ROADS_FILE.exists():

        raise FileNotFoundError(
            f"Road network not found: {ROADS_FILE}"
        )

    roads = gpd.read_file(ROADS_FILE)

    if roads.empty:
        raise ValueError(
            "Road network contains no features."
        )

    if roads.crs is None:
        raise ValueError(
            "Road network CRS is missing."
        )

    roads = roads[
        roads.geometry.notna()
        & ~roads.geometry.is_empty
    ].copy()

    if roads.empty:
        raise ValueError(
            "Road network contains no valid geometries."
        )

    roads = roads.to_crs(PROJECTED_CRS)

    print(
        "Road network loaded:",
        len(roads)
    )

    print(
        "Road network CRS:",
        roads.crs
    )

    return roads


# --------------------------------------------------
# LOAD DRAINAGE NETWORK
# --------------------------------------------------

def load_drains():
    """
    Load Chennai macro drainage network.

    Drainage geometries are projected into metres so that
    road-to-drain distances can be calculated correctly.
    """

    if not DRAINS_FILE.exists():

        raise FileNotFoundError(
            f"Drainage network not found: {DRAINS_FILE}"
        )

    drains = gpd.read_file(DRAINS_FILE)

    if drains.empty:
        raise ValueError(
            "Drainage network contains no features."
        )

    if drains.crs is None:
        raise ValueError(
            "Drainage network CRS is missing."
        )

    drains = drains[
        drains.geometry.notna()
        & ~drains.geometry.is_empty
    ].copy()

    if drains.empty:
        raise ValueError(
            "Drainage network contains no valid geometries."
        )

    drains = drains.to_crs(PROJECTED_CRS)

    print(
        "Drainage network loaded:",
        len(drains)
    )

    print(
        "Drainage network CRS:",
        drains.crs
    )

    return drains


# --------------------------------------------------
# COMPUTE DISTANCE TO NEAREST DRAIN
# --------------------------------------------------

def compute_drain_distance(roads, drains):
    """
    Calculate the distance from each road-segment centroid
    to the nearest mapped drainage feature.

    Distance is measured in metres using EPSG:32644.

    Important:
    This represents distance to the available mapped macro
    drainage network, not necessarily every underground or
    unmapped local drain.
    """

    roads = roads.copy()

    if roads.crs is None or drains.crs is None:
        raise ValueError(
            "Road and drainage CRS must be available."
        )

    roads = roads.to_crs(PROJECTED_CRS)

    drains = drains.to_crs(PROJECTED_CRS)

    if roads.empty:
        roads["drain_dist_m"] = np.nan
        return roads

    if drains.empty:
        roads["drain_dist_m"] = np.nan

        print(
            "WARNING: No drainage geometries available."
        )

        return roads

    # Combine drainage features into one geometry.
    try:

        drain_geometry = drains.geometry.union_all()

    except AttributeError:

        # Compatibility fallback for older GeoPandas versions.
        from shapely.ops import unary_union

        drain_geometry = unary_union(
            drains.geometry
        )

    if (
        drain_geometry is None
        or drain_geometry.is_empty
    ):

        roads["drain_dist_m"] = np.nan

        print(
            "WARNING: Drainage geometry is empty."
        )

        return roads

    # Calculate road-segment centroids.
    centroids = roads.geometry.centroid

    # Calculate distances in metres.
    distances = centroids.distance(
        drain_geometry
    )

    distances = distances.astype(float)

    # Invalid geometries should not create false distance values.
    distances = distances.replace(
        [np.inf, -np.inf],
        np.nan
    )

    roads["drain_dist_m"] = distances

    valid_distances = roads["drain_dist_m"].dropna()

    print(
        "\nDrainage distance calculation completed!"
    )

    print(
        "Valid drainage distances:",
        len(valid_distances)
    )

    if not valid_distances.empty:

        print(
            "Average drainage distance:",
            round(valid_distances.mean(), 2),
            "metres"
        )

        print(
            "Median drainage distance:",
            round(valid_distances.median(), 2),
            "metres"
        )

    return roads


# --------------------------------------------------
# COMPUTE ROAD ELEVATION USING NASADEM
# --------------------------------------------------

def compute_elevation(roads):
    """
    Extract NASADEM elevation at each road-segment centroid.

    Output elevation is measured in metres.

    Invalid, masked, missing and out-of-range raster samples
    become NaN.

    The original road geometry and row order are preserved.
    """

    roads = roads.copy()

    if not ELEVATION_FILE.exists():

        raise FileNotFoundError(
            f"NASADEM raster not found: {ELEVATION_FILE}"
        )

    if roads.crs is None:
        raise ValueError(
            "Road network CRS is missing."
        )

    if roads.empty:
        roads["elevation_m"] = np.nan
        return roads

    elevations = np.full(
        len(roads),
        np.nan,
        dtype=float
    )

    with rasterio.open(ELEVATION_FILE) as src:

        if src.crs is None:
            raise ValueError(
                "NASADEM raster CRS is missing."
            )

        # Transform road coordinates into raster coordinates.
        transformer = Transformer.from_crs(
            roads.crs,
            src.crs,
            always_xy=True
        )

        # Calculate road-segment centroids.
        centroids = roads.geometry.centroid

        valid_positions = []
        x_coordinates = []
        y_coordinates = []

        for position, point in enumerate(centroids):

            if point is None or point.is_empty:
                continue

            if not np.isfinite(point.x):
                continue

            if not np.isfinite(point.y):
                continue

            valid_positions.append(position)

            x_coordinates.append(point.x)
            y_coordinates.append(point.y)

        if valid_positions:

            # Vectorised coordinate transformation.
            raster_x, raster_y = transformer.transform(
                x_coordinates,
                y_coordinates
            )

            coordinates = list(
                zip(raster_x, raster_y)
            )

            # Extract raster samples.
            samples = src.sample(
                coordinates,
                masked=True
            )

            for position, sample in zip(
                valid_positions,
                samples
            ):

                value = sample[0]

                if np.ma.is_masked(value):
                    continue

                value = float(value)

                if not np.isfinite(value):
                    continue

                if (
                    src.nodata is not None
                    and np.isclose(
                        value,
                        src.nodata
                    )
                ):
                    continue

                # NASADEM invalid/no-data sentinel protection.
                if value <= -32000:
                    continue

                elevations[position] = value

    # Preserve the original GeoDataFrame index.
    roads["elevation_m"] = elevations

    valid_elevations = roads["elevation_m"].dropna()

    print(
        "\nRoad elevation extraction completed!"
    )

    print(
        "Valid elevation values:",
        len(valid_elevations)
    )

    print(
        "Missing elevation values:",
        roads["elevation_m"].isna().sum()
    )

    if not valid_elevations.empty:

        print(
            "Average road elevation:",
            round(valid_elevations.mean(), 2),
            "metres"
        )

        print(
            "Minimum road elevation:",
            round(valid_elevations.min(), 2),
            "metres"
        )

        print(
            "Maximum road elevation:",
            round(valid_elevations.max(), 2),
            "metres"
        )

    return roads
