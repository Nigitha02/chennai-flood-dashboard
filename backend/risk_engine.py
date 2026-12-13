
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import numpy as np

from shapely.geometry import Point

from .config import (
    RAIN_THRESHOLD_MM,
    ELEVATION_THRESHOLD_M,
    DRAIN_DIST_THRESHOLD_M,
    SOCIAL_ROAD_MATCH_RADIUS_M
)


# ==================================================
# CONFIGURATION
# ==================================================

# SAR candidate-to-road matching distance
SAR_ROAD_TOLERANCE_M = 250

ELEVATION_WEIGHT = 20
DRAIN_WEIGHT = 15
RAINFALL_WEIGHT = 30
SAR_WEIGHT = 60
SOCIAL_WEIGHT = 10

# Rule-based environmental risk threshold
HIGH_RISK_SCORE_THRESHOLD = 30

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

SOCIAL_REPORTS_FILE = DATA_DIR / "social_reports.json"


# ==================================================
# RAINFALL VALIDATION
# ==================================================

def validate_rainfall(rainfall_1h):

    if rainfall_1h is None:
        return None

    try:

        rainfall = float(rainfall_1h)

        if not np.isfinite(rainfall) or rainfall < 0:
            return None

        return rainfall

    except (TypeError, ValueError):

        return None


# ==================================================
# LOAD SOCIAL-MEDIA REPORTS
# ==================================================

def load_social_reports():

    """
    Load collected public social-media reports.

    Only VERIFIED reports are considered.

    Reports without coordinates cannot be matched
    to individual roads.
    """

    if not SOCIAL_REPORTS_FILE.exists():

        print("\nNo social-media reports file found.")

        return []

    try:

        with open(
            SOCIAL_REPORTS_FILE,
            "r",
            encoding="utf-8"
        ) as file:

            data = json.load(file)

        if isinstance(data, list):

            reports = data

        elif isinstance(data, dict):

            reports = data.get("reports", [])

        else:

            reports = []

        if not isinstance(reports, list):

            return []

        verified = [

            report

            for report in reports

            if isinstance(report, dict)

            and str(
                report.get("status", "")
            ).upper() == "VERIFIED"

        ]

        print(
            "\nSocial-media reports loaded:",
            len(reports)
        )

        print(
            "Verified social-media reports:",
            len(verified)
        )

        return verified

    except (OSError, json.JSONDecodeError) as error:

        print(
            "\nWARNING: Unable to read social-media reports:",
            str(error)
        )

        return []


# ==================================================
# CONVERT VERIFIED SOCIAL REPORTS TO POINTS
# ==================================================

def verified_social_points(reports, roads_crs):

    """
    Convert verified reports with valid latitude and
    longitude into spatial points.

    No arbitrary neighborhood-to-road assignment.
    """

    rows = []

    for report in reports or []:

        if not isinstance(report, dict):
            continue

        if str(
            report.get("status", "")
        ).upper() != "VERIFIED":

            continue

        try:

            lat = float(
                report.get(
                    "latitude",
                    report.get("lat")
                )
            )

            lon = float(
                report.get(
                    "longitude",
                    report.get("lon")
                )
            )

        except (TypeError, ValueError):

            continue

        if not (
            -90 <= lat <= 90
            and -180 <= lon <= 180
        ):

            continue

        rows.append({

            "neighborhood": report.get("neighborhood"),

            "source": report.get("source"),

            "source_id": report.get("source_id"),

            "geometry": Point(lon, lat)

        })

    if not rows:

        return None

    points = gpd.GeoDataFrame(
        rows,
        geometry="geometry",
        crs="EPSG:4326"
    )

    return points.to_crs(roads_crs)


# ==================================================
# MATCH SOCIAL REPORTS TO NEARBY ROADS
# ==================================================

def match_social_reports_to_roads(
    roads,
    reports,
    radius_m=SOCIAL_ROAD_MATCH_RADIUS_M
):

    """
    Count verified, geolocated social reports near roads.

    Social reports are supporting evidence only.
    They cannot independently confirm flooding.
    """

    report_counts = pd.Series(
        0,
        index=roads.index,
        dtype="int64"
    )

    points = verified_social_points(
        reports,
        roads.crs
    )

    if points is None or points.empty:

        print(
            "\nNo verified social reports with usable "
            "coordinates are available."
        )

        return report_counts

    try:

        radius_m = float(radius_m)

        if not np.isfinite(radius_m) or radius_m <= 0:

            raise ValueError(
                "Social road matching radius must be positive."
            )

        spatial_index = roads.sindex

        for _, point_row in points.iterrows():

            point_geometry = point_row.geometry

            nearby_indices = spatial_index.query(
                point_geometry.buffer(radius_m),
                predicate="intersects"
            )

            for position in nearby_indices:

                road_index = roads.index[position]

                report_counts.loc[road_index] += 1

    except Exception as error:

        print(
            "\nWARNING: Spatial social-report matching failed:",
            str(error)
        )

        return pd.Series(
            0,
            index=roads.index,
            dtype="int64"
        )

    print(
        "\nVerified social reports matched to roads:",
        int((report_counts > 0).sum())
    )

    print(
        "Maximum verified reports near one road:",
        int(report_counts.max())
    )

    return report_counts


# ==================================================
# LOAD SAR CANDIDATE WATER DATA
# ==================================================

def load_sar_candidates(
    sar_water_geojson,
    roads_crs
):

    """
    Load Sentinel-1 candidate water geometries.

    SAR candidate water is not automatically confirmed
    real-world flooding.
    """

    if sar_water_geojson is None:

        print("\nWARNING: SAR file path is unavailable.")

        return None

    sar_path = Path(sar_water_geojson)

    if not sar_path.exists():

        print(
            "\nWARNING: SAR file does not exist:",
            sar_path
        )

        return None

    water = gpd.read_file(sar_path)

    if water.empty:

        print("\nWARNING: SAR file contains no features.")

        return None

    if water.crs is None:

        raise ValueError(
            "SAR water GeoJSON has no CRS."
        )

    water = water.to_crs(roads_crs)

    water = water[
        water.geometry.notna()
        & ~water.geometry.is_empty
        & water.geometry.is_valid
    ].copy()

    if water.empty:

        print("\nWARNING: No valid SAR geometries.")

        return None

    print(
        "\nSAR candidate features:",
        len(water)
    )

    print(
        "SAR bounds:",
        water.total_bounds
    )

    return water.geometry.union_all()


# ==================================================
# MAIN ROAD CLASSIFICATION
# ==================================================

def classify_roads(
    roads,
    rainfall_1h,
    sar_water_geojson=None,
    social_reports=None
):

    """
    AUFIS environmental and flood-evidence assessment.

    BLUE:
        Road is close to a Sentinel-1 candidate water
        detection.

    RED:
        Road has sufficient environmental susceptibility
        and reaches the configured risk-score threshold.

        Rainfall contributes to the score when available,
        but missing rainfall does not disable red roads.

    GREY:
        Neither blue nor red conditions are satisfied.

    SOCIAL MEDIA:
        Only VERIFIED reports with valid coordinates
        are matched to nearby roads.

        Social reports provide supporting evidence only.
    """

    # --------------------------------------------------
    # 1. PREPARE ROAD DATA
    # --------------------------------------------------

    roads = roads.copy()

    if roads.crs is None:

        raise ValueError(
            "Road network CRS is missing."
        )

    required_columns = [
        "elevation_m",
        "drain_dist_m"
    ]

    for column in required_columns:

        if column not in roads.columns:

            raise ValueError(
                f"Missing required column: {column}"
            )

    roads = roads[
        roads.geometry.notna()
        & ~roads.geometry.is_empty
    ].copy()

    roads = roads.reset_index(drop=True)

    roads["elevation_m"] = pd.to_numeric(
        roads["elevation_m"],
        errors="coerce"
    )

    roads["drain_dist_m"] = pd.to_numeric(
        roads["drain_dist_m"],
        errors="coerce"
    )

    rainfall = validate_rainfall(rainfall_1h)

    # --------------------------------------------------
    # 2. INITIALIZE OUTPUT
    # --------------------------------------------------

    roads["status"] = "grey"

    roads["current_flood_score"] = 0

    roads["risk_score"] = 0

    roads["sar_water"] = False

    roads["sar_candidate_score"] = 0

    roads["rainfall_available"] = (
        rainfall is not None
    )

    roads["low_elevation"] = False

    roads["far_from_drain"] = False

    roads["high_rainfall"] = False

    roads["social_report_count"] = 0

    roads["social_support"] = False

    # --------------------------------------------------
    # 3. ELEVATION ANALYSIS
    # --------------------------------------------------

    low_elevation = (
        roads["elevation_m"]
        < ELEVATION_THRESHOLD_M
    ).fillna(False)

    roads["low_elevation"] = low_elevation

    # --------------------------------------------------
    # 4. DRAINAGE ANALYSIS
    # --------------------------------------------------

    valid_distances = (
        roads["drain_dist_m"].dropna()
    )

    if not valid_distances.empty:

        percentile_threshold = float(
            valid_distances.quantile(0.75)
        )

        effective_drain_threshold = max(
            float(DRAIN_DIST_THRESHOLD_M),
            percentile_threshold
        )

        far_from_drain = (
            roads["drain_dist_m"]
            > effective_drain_threshold
        ).fillna(False)

    else:

        effective_drain_threshold = None

        far_from_drain = pd.Series(
            False,
            index=roads.index
        )

    roads["far_from_drain"] = far_from_drain

    print(
        "\nEffective drainage threshold:",
        effective_drain_threshold,
        "metres"
    )

    # --------------------------------------------------
    # 5. RAINFALL ANALYSIS
    # --------------------------------------------------

    if rainfall is not None:

        high_rainfall = (
            rainfall >= RAIN_THRESHOLD_MM
        )

    else:

        high_rainfall = False

    roads["high_rainfall"] = high_rainfall

    print(
        "\nPrevious-hour rainfall:",
        rainfall
    )

    print(
        "High rainfall:",
        high_rainfall
    )

    # --------------------------------------------------
    # 6. SAR WATER CANDIDATE ANALYSIS
    # --------------------------------------------------

    water_union = load_sar_candidates(
        sar_water_geojson,
        roads.crs
    )

    sar_candidate = pd.Series(
        False,
        index=roads.index
    )

    if water_union is not None:

        sar_distances = roads.geometry.distance(
            water_union
        )

        sar_candidate = (
            sar_distances <= SAR_ROAD_TOLERANCE_M
        ).fillna(False)

        print(
            "\nMinimum road-to-SAR distance:",
            float(sar_distances.min()),
            "metres"
        )

        print(
            "Roads within SAR tolerance:",
            int(sar_candidate.sum())
        )

    else:

        print(
            "\nSAR candidate geometry unavailable."
        )

    roads["sar_water"] = sar_candidate

    roads["sar_candidate_score"] = (
        sar_candidate.astype(int) * SAR_WEIGHT
    )

    # --------------------------------------------------
    # 7. SOCIAL-MEDIA EVIDENCE
    # --------------------------------------------------

    if social_reports is None:

        social_reports = load_social_reports()

    social_report_count = (
        match_social_reports_to_roads(
            roads=roads,
            reports=social_reports
        )
    )

    roads["social_report_count"] = (
        social_report_count
    )

    social_support = (
        social_report_count > 0
    )

    roads["social_support"] = social_support

    # --------------------------------------------------
    # 8. CURRENT FLOOD EVIDENCE SCORE
    # --------------------------------------------------

    # Elevation and drainage distance are not proof
    # that a road is currently flooded.

    current_score = (
        sar_candidate.astype(int) * SAR_WEIGHT
    )

    # Verified social reports provide limited support.

    current_score += (
        social_support.astype(int) * SOCIAL_WEIGHT
    )

    roads["current_flood_score"] = (
        current_score.astype(int)
    )

    # --------------------------------------------------
    # 9. ENVIRONMENTAL RISK SCORE
    # --------------------------------------------------

    risk_score = (
        low_elevation.astype(int)
        * ELEVATION_WEIGHT
    )

    risk_score += (
        far_from_drain.astype(int)
        * DRAIN_WEIGHT
    )

    if rainfall is not None:

        risk_score += (
            int(high_rainfall)
            * RAINFALL_WEIGHT
        )

    risk_score += (
        social_support.astype(int)
        * SOCIAL_WEIGHT
    )

    roads["risk_score"] = risk_score.astype(int)

    # --------------------------------------------------
    # 10. BLUE ROAD CLASSIFICATION
    # --------------------------------------------------

    # Blue requires proximity to a SAR candidate.
    # Social reports alone cannot make a road blue.

    blue_roads = sar_candidate

    roads.loc[
        blue_roads,
        "status"
    ] = "blue"

    # --------------------------------------------------
    # 11. RED ROAD CLASSIFICATION
    # --------------------------------------------------

    # Rainfall is no longer mandatory.
    #
    # Red roads require:
    # - Environmental susceptibility
    # - Risk score at or above the configured threshold
    #
    # Rainfall increases the risk score when available.
    # A blue road remains blue.

    environmental_susceptibility = (
        low_elevation | far_from_drain
    )

    red_roads = (
        (~blue_roads)
        & environmental_susceptibility
        & (
            roads["risk_score"]
            >= HIGH_RISK_SCORE_THRESHOLD
        )
    )

    roads.loc[
        red_roads,
        "status"
    ] = "red"

    # --------------------------------------------------
    # 12. CLASSIFICATION SUMMARY
    # --------------------------------------------------

    print("\n========================================")

    print(
        "AUFIS ROAD CLASSIFICATION COMPLETED"
    )

    print("========================================")

    print(
        "\nPrevious-hour rainfall:",
        rainfall
    )

    print("\nRoad Classification Summary:")

    print(
        roads["status"].value_counts().reindex(
            ["red", "blue", "grey"],
            fill_value=0
        )
    )

    print(
        "\nSAR candidate roads:",
        int(sar_candidate.sum())
    )

    print(
        "Low elevation roads:",
        int(low_elevation.sum())
    )

    print(
        "Far-from-drain roads:",
        int(far_from_drain.sum())
    )

    print(
        "Roads near verified social reports:",
        int(social_support.sum())
    )

    print(
        "High environmental susceptibility roads:",
        int(red_roads.sum())
    )

    print(
        "\nAverage current flood evidence score:",
        roads["current_flood_score"].mean()
    )

    print(
        "Average environmental risk score:",
        roads["risk_score"].mean()
    )

    # --------------------------------------------------
    # 13. DIAGNOSTICS
    # --------------------------------------------------

    print(
        "\n========== AUFIS DIAGNOSTICS =========="
    )

    print("\nElevation statistics:")

    print(
        roads["elevation_m"].describe()
    )

    print("\nDrainage distance statistics:")

    print(
        roads["drain_dist_m"].describe()
    )

    print("\nRisk score distribution:")

    for threshold in [
        15, 20, 30, 35, 45, 50, 60, 65
    ]:

        count = int(
            (
                roads["risk_score"] >= threshold
            ).sum()
        )

        print(
            f"Roads with risk score >= {threshold}: "
            f"{count}"
        )

    print(
        "\n========================================\n"
    )

    return roads
