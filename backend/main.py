
import json
import sqlite3
import traceback
import threading

from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import geopandas as gpd

from shapely.geometry import Point

from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from pydantic import BaseModel, Field

from apscheduler.schedulers.background import BackgroundScheduler

from . import data_fetcher, risk_engine
from .config import REFRESH_INTERVAL_MIN

try:
    from .social_media import collect_social_reports
except ImportError as error:
    print("Social-media collector unavailable:", error)
    collect_social_reports = None


# ==================================================
# PROJECT DIRECTORIES
# ==================================================

BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data"
FRONTEND_DIR = BASE_DIR / "frontend"

LOGIN_FILE = FRONTEND_DIR / "login.html"
AUTHORITY_FILE = FRONTEND_DIR / "index.html"
CITIZEN_FILE = FRONTEND_DIR / "citizen.html"

SAR_WATER_FILE = DATA_DIR / "sar_water_mask.geojson"
ASSEMBLY_FILE = DATA_DIR / "assembly_boundaries.geojson"

DATABASE_FILE = DATA_DIR / "aufis_portal.db"


# ==================================================
# GLOBAL CACHE AND LOCK
# ==================================================

latest_roads_geojson = None

scheduler = BackgroundScheduler()

refresh_lock = threading.Lock()

assembly_boundaries = None
assembly_boundary_error = None
assembly_lock = threading.Lock()


# ==================================================
# DEMO LOGIN CREDENTIALS
# ==================================================

DEMO_USERS = {
    "authority": {
        "password": "chennai@2026",
        "role": "authority"
    },
    "citizen": {
        "password": "citizen@2026",
        "role": "citizen"
    }
}


class LoginRequest(BaseModel):
    role: str
    username: str
    password: str


# ==================================================
# PORTAL REQUEST MODELS
# ==================================================

class LocationRequest(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class SOSRequest(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    message: str = Field(
        default="Emergency assistance required.",
        max_length=1000
    )


class ReportRequest(BaseModel):
    assembly: str = Field(min_length=1, max_length=150)
    text: str = Field(min_length=1, max_length=3000)


class AlertRequest(BaseModel):
    assembly: str = Field(min_length=1, max_length=150)
    phone: str = Field(default="", max_length=20)
    message: str = Field(min_length=1, max_length=3000)


# ==================================================
# DATABASE CONNECTION
# ==================================================

def get_db():

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        DATABASE_FILE,
        timeout=30
    )

    connection.row_factory = sqlite3.Row

    return connection


def initialize_portal_database():

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    with get_db() as connection:

        connection.execute("""
            CREATE TABLE IF NOT EXISTS citizens (
                username TEXT PRIMARY KEY,
                latitude REAL,
                longitude REAL,
                assembly TEXT,
                location_updated_at TEXT
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS sos_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                citizen TEXT NOT NULL,
                assembly TEXT,
                lat REAL,
                lon REAL,
                message TEXT,
                time TEXT NOT NULL,
                status TEXT DEFAULT 'Pending'
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS citizen_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                citizen TEXT NOT NULL,
                assembly TEXT NOT NULL,
                text TEXT NOT NULL,
                time TEXT NOT NULL,
                status TEXT DEFAULT 'Received'
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS authority_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assembly TEXT NOT NULL,
                phone TEXT,
                message TEXT NOT NULL,
                time TEXT NOT NULL,
                status TEXT DEFAULT 'Published'
            )
        """)

        connection.commit()

    print("AUFIS portal database initialized:", DATABASE_FILE)


def current_time():

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ==================================================
# BASIC ROLE CHECK
# ==================================================

def require_role(
    expected_role: str,
    x_user: str = Header(default="", alias="X-User"),
    x_role: str = Header(default="", alias="X-Role")
):

    username = x_user.strip()
    role = x_role.strip().lower()

    if not username:
        raise HTTPException(
            status_code=401,
            detail="User information is missing."
        )

    if role != expected_role:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to access this resource."
        )

    return username


def require_citizen(
    x_user: str = Header(default="", alias="X-User"),
    x_role: str = Header(default="", alias="X-Role")
):

    return require_role("citizen", x_user, x_role)


def require_authority(
    x_user: str = Header(default="", alias="X-User"),
    x_role: str = Header(default="", alias="X-Role")
):

    return require_role("authority", x_user, x_role)


# ==================================================
# ASSEMBLY BOUNDARY LOADING
# ==================================================

ASSEMBLY_NAME_FIELDS = [
    "AC_NAME",
    "ac_name",
    "ACNAME",
    "acname",

    # Actual assembly-name field in your GeoJSON
    "AC_NAME1",
    "ac_name1",

    "ASSEMBLY_NAME",
    "assembly_name",
    "NAME",
    "name",
    "NAME_1",
    "NAME_2",
    "constituency",
    "Constituency"
]


def load_assembly_boundaries():

    global assembly_boundaries
    global assembly_boundary_error

    with assembly_lock:

        if assembly_boundaries is not None:
            return assembly_boundaries

        if not ASSEMBLY_FILE.exists():

            assembly_boundary_error = (
                "Assembly boundary file not found: "
                "data/assembly_boundaries.geojson"
            )

            print("WARNING:", assembly_boundary_error)

            return None

        try:

            print("\nLoading assembly boundary data...")

            boundaries = gpd.read_file(ASSEMBLY_FILE)

            if boundaries.empty:
                raise ValueError(
                    "Assembly boundary file is empty."
                )

            print(
                "Assembly boundary columns:",
                list(boundaries.columns)
            )

            # Validate CRS

            if boundaries.crs is None:

                raise ValueError(
                    "Assembly boundary file has no CRS information. "
                    "Please provide a valid CRS."
                )

            # Convert to GPS coordinate system

            boundaries = boundaries.to_crs(epsg=4326)

            # Identify the assembly-name column

            name_field = next(
                (
                    field
                    for field in ASSEMBLY_NAME_FIELDS
                    if field in boundaries.columns
                ),
                None
            )

            if name_field is None:

                raise ValueError(
                    "No recognized assembly-name column was found. "
                    "Available columns: "
                    + ", ".join(map(str, boundaries.columns))
                )

            print(
                "Assembly-name column selected:",
                name_field
            )

            # Normalize assembly names

            boundaries["assembly_name"] = (
                boundaries[name_field]
                .astype("string")
                .str.strip()
            )

            # Remove missing and empty assembly names

            boundaries = boundaries[
                boundaries["assembly_name"].notna()
                & (boundaries["assembly_name"] != "")
            ].copy()

            # Remove invalid and empty geometries

            boundaries = boundaries[
                boundaries.geometry.notna()
                & ~boundaries.geometry.is_empty
            ].copy()

            boundaries = boundaries[
                boundaries.geometry.is_valid
            ].copy()

            if boundaries.empty:

                raise ValueError(
                    "No usable assembly names or valid geometries "
                    "were found in the boundary file."
                )

            # Check geometry type

            allowed_geometry_types = {
                "Polygon",
                "MultiPolygon"
            }

            boundaries = boundaries[
                boundaries.geometry.geom_type.isin(
                    allowed_geometry_types
                )
            ].copy()

            if boundaries.empty:

                raise ValueError(
                    "Assembly boundary file contains no Polygon "
                    "or MultiPolygon geometries."
                )

            # Reset index for consistent lookup

            boundaries = boundaries.reset_index(drop=True)

            assembly_boundaries = boundaries

            assembly_boundary_error = None

            print(
                "\nAssembly boundaries loaded successfully."
            )

            print(
                "Number of assembly boundaries:",
                len(assembly_boundaries)
            )

            print(
                "Assembly names:",
                get_assembly_names()
                if False else
                assembly_boundaries["assembly_name"]
                .dropna()
                .unique()
                .tolist()
            )

            return assembly_boundaries

        except Exception as error:

            assembly_boundary_error = str(error)

            assembly_boundaries = None

            print(
                "WARNING: Assembly boundary loading failed:",
                assembly_boundary_error
            )

            traceback.print_exc()

            return None


def find_assembly(latitude, longitude):

    boundaries = load_assembly_boundaries()

    if boundaries is None:
        return None

    try:

        latitude = float(latitude)
        longitude = float(longitude)

        if not (
            -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            return None

        # GPS coordinates use longitude first, latitude second

        point = Point(longitude, latitude)

        matches = boundaries[
            boundaries.geometry.intersects(point)
        ]

        if matches.empty:
            return None

        return str(
            matches.iloc[0]["assembly_name"]
        )

    except Exception as error:

        print("Assembly lookup failed:", error)

        return None


def get_assembly_names():

    boundaries = load_assembly_boundaries()

    if boundaries is None:
        return []

    return sorted(
        boundaries["assembly_name"]
        .dropna()
        .astype(str)
        .str.strip()
        .unique()
        .tolist()
    )


# ==================================================
# JSON SERIALIZATION HELPER
# ==================================================

def make_json_safe(value):

    if isinstance(value, np.ndarray):
        return [
            make_json_safe(item)
            for item in value.tolist()
        ]

    if isinstance(value, np.generic):
        return make_json_safe(value.item())

    if isinstance(value, dict):
        return {
            str(key): make_json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple, set)):
        return [
            make_json_safe(item)
            for item in value
        ]

    if value is None:
        return None

    try:

        missing = pd.isna(value)

        if isinstance(missing, (bool, np.bool_)) and missing:
            return None

    except (TypeError, ValueError):
        pass

    return value


# ==================================================
# DATA REFRESH FUNCTION
# Existing flood-data logic preserved
# ==================================================

def refresh_data():

    global latest_roads_geojson

    if not refresh_lock.acquire(blocking=False):
        print("\nAUFIS refresh already running. Skipping duplicate.")
        return False

    try:

        print("\n===================================")
        print("AUFIS: Refreshing flood-risk data")
        print("===================================")

        # 1. Fetch rainfall

        print("\nFetching rainfall data...")

        rainfall = data_fetcher.get_rainfall_1h()

        print("Rainfall:", rainfall)

        if rainfall is None:
            print(
                "WARNING: Rainfall unavailable. "
                "Classification will continue without rainfall."
            )

        # 2. Load roads

        print("\nLoading road network...")

        roads = data_fetcher.load_roads()

        if roads is None or roads.empty:
            raise ValueError("Road network is empty or unavailable.")

        # 3. Load drains

        print("\nLoading drainage network...")

        drains = data_fetcher.load_drains()

        # 4. Drain distance

        print("\nCalculating drainage distance...")

        roads = data_fetcher.compute_drain_distance(
            roads,
            drains
        )

        # 5. Elevation

        print("\nCalculating road elevation...")

        roads = data_fetcher.compute_elevation(roads)

        # 6. Social-media collection

        social_reports = None

        if collect_social_reports is not None:

            print("\nCollecting public social-media reports...")

            try:

                social_reports = collect_social_reports()

                if not isinstance(social_reports, list):
                    social_reports = []

                print(
                    "Social reports collected:",
                    len(social_reports)
                )

            except Exception as error:

                print(
                    "WARNING: Social-media collection failed:",
                    str(error)
                )

                social_reports = None

        else:

            print(
                "\nSocial-media collector is unavailable. "
                "Using previously saved reports if available."
            )

        # 7. SAR data

        sar_file = None

        if SAR_WATER_FILE.exists():

            print("\nUsing available Sentinel-1 water mask...")

            sar_file = str(SAR_WATER_FILE)

        else:

            print(
                "\nNo Sentinel-1 water mask found."
                "\nContinuing with available environmental data."
            )

        # 8. Road classification

        print("\nClassifying flood-risk roads...")

        roads = risk_engine.classify_roads(
            roads=roads,
            rainfall_1h=rainfall,
            sar_water_geojson=sar_file,
            social_reports=social_reports
        )

        if roads is None or roads.empty:
            raise ValueError("Road classification returned no road data.")

        required_columns = [
            "status",
            "current_flood_score",
            "risk_score"
        ]

        missing_columns = [
            column
            for column in required_columns
            if column not in roads.columns
        ]

        if missing_columns:
            raise ValueError(
                "Risk engine is missing required columns: "
                + ", ".join(missing_columns)
            )

        # 9. Convert to WGS84

        print("\nConverting road coordinates to WGS84...")

        roads_wgs = roads.to_crs(epsg=4326)

        # 10. Sanitize properties

        print("\nPreparing road attributes for GeoJSON...")

        geometry_column = roads_wgs.geometry.name

        for column in roads_wgs.columns:

            if column == geometry_column:
                continue

            roads_wgs[column] = roads_wgs[column].map(
                make_json_safe
            )

        # 11. Convert to GeoJSON

        print("\nConverting road network to GeoJSON...")

        new_geojson = json.loads(
            roads_wgs.to_json()
        )

        json.dumps(
            new_geojson,
            allow_nan=False
        )

        # Update cache only after successful processing

        latest_roads_geojson = new_geojson

        print("\nRoad GeoJSON conversion successful!")

        print("\nAUFIS data refresh completed!")

        print("\nRoad status summary:")

        print(
            roads["status"].value_counts().reindex(
                ["red", "blue", "grey"],
                fill_value=0
            )
        )

        print(
            "\nAverage current flood evidence score:",
            roads["current_flood_score"].mean()
        )

        print(
            "Average environmental risk score:",
            roads["risk_score"].mean()
        )

        return True

    except Exception as error:

        print("\nAUFIS data refresh failed!")

        print("Error:", str(error))

        traceback.print_exc()

        print(
            "\nPrevious successful road data, if available, "
            "has been preserved."
        )

        return False

    finally:

        refresh_lock.release()


# ==================================================
# FASTAPI LIFECYCLE
# ==================================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    print("\nStarting AUFIS backend...")

    initialize_portal_database()

    print(
        f"\nAutomatic data refresh interval: "
        f"{REFRESH_INTERVAL_MIN} minutes"
    )

    scheduler.add_job(
        refresh_data,
        trigger="interval",
        minutes=REFRESH_INTERVAL_MIN,
        id="flood_data_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True
    )

    scheduler.start()

    print("\nPerforming initial data refresh...")

    refresh_data()

    yield

    if scheduler.running:
        scheduler.shutdown(wait=True)

    print("\nAUFIS backend stopped.")


# ==================================================
# FASTAPI APPLICATION
# ==================================================

app = FastAPI(
    title="AUFIS - Adaptive Urban Flood Intelligence System",
    description="Chennai Urban Flood Monitoring and Risk Prediction API",
    version="1.0.0",
    lifespan=lifespan
)


# ==================================================
# CORS CONFIGURATION
# ==================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"]
)


# ==================================================
# LOGIN PAGE
# ==================================================

@app.get("/", include_in_schema=False)
def home():

    if not LOGIN_FILE.exists():
        raise HTTPException(
            status_code=500,
            detail="login.html not found inside the frontend directory."
        )

    return FileResponse(LOGIN_FILE)


@app.get("/login", include_in_schema=False)
def login_page():

    if not LOGIN_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail="Login page not found."
        )

    return FileResponse(LOGIN_FILE)


# ==================================================
# AUTHORITY PAGE
# ==================================================

@app.get("/authority", include_in_schema=False)
def authority_page():

    if not AUTHORITY_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail="index.html not found inside the frontend directory."
        )

    return FileResponse(AUTHORITY_FILE)


# ==================================================
# CITIZEN PAGE
# ==================================================

@app.get("/citizen", include_in_schema=False)
def citizen_page():

    if not CITIZEN_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail="citizen.html not found inside the frontend directory."
        )

    return FileResponse(CITIZEN_FILE)


# ==================================================
# LOGIN API - DEMO ONLY
# ==================================================

@app.post("/api/login")
def login(request: LoginRequest):

    username = request.username.strip().lower()
    role = request.role.strip().lower()

    account = DEMO_USERS.get(username)

    if (
        account is None
        or account["password"] != request.password
        or account["role"] != role
    ):

        raise HTTPException(
            status_code=401,
            detail="Invalid username or password."
        )

    return {
        "username": username,
        "role": role,
        "message": "Login successful."
    }


# ==================================================
# HEALTH CHECK API
# ==================================================

@app.get("/api/health")
def health_check():

    return {
        "system": "AUFIS",
        "status": "running",
        "refresh_interval_minutes": REFRESH_INTERVAL_MIN,
        "earth_engine_sar_file_available": SAR_WATER_FILE.exists(),
        "road_data_available": latest_roads_geojson is not None,
        "social_collector_available": collect_social_reports is not None,
        "portal_database_available": DATABASE_FILE.exists(),
        "assembly_boundary_file_available": ASSEMBLY_FILE.exists(),
        "assembly_boundaries_loaded": assembly_boundaries is not None,
        "assembly_boundary_error": assembly_boundary_error
    }


# ==================================================
# ROAD FLOOD STATUS API
# ==================================================

@app.get("/api/roads")
def get_roads():

    global latest_roads_geojson

    if latest_roads_geojson is None:

        success = refresh_data()

        if not success or latest_roads_geojson is None:

            raise HTTPException(
                status_code=503,
                detail="Road flood data is currently unavailable."
            )

    return latest_roads_geojson


# ==================================================
# MANUAL DATA REFRESH API
# ==================================================

@app.post("/api/refresh")
def manual_refresh():

    success = refresh_data()

    if not success:

        raise HTTPException(
            status_code=503,
            detail="Unable to refresh AUFIS data."
        )

    return {
        "message": "AUFIS data refreshed successfully.",
        "refresh_interval_minutes": REFRESH_INTERVAL_MIN
    }


# ==================================================
# ASSEMBLY LIST API
# Used by authority Send Alert panel
# ==================================================

@app.get("/api/assemblies")
def get_assemblies(
    username: str = Depends(require_authority)
):

    names = get_assembly_names()

    if not names:

        raise HTTPException(
            status_code=503,
            detail=(
                assembly_boundary_error
                or "Assembly boundaries are unavailable."
            )
        )

    return names


# ==================================================
# CITIZEN GPS LOCATION API
# POST /api/citizen/location
# ==================================================

@app.post("/api/citizen/location")
def save_citizen_location(
    request: LocationRequest,
    username: str = Depends(require_citizen)
):

    assembly = find_assembly(
        request.lat,
        request.lon
    )

    timestamp = current_time()

    with get_db() as connection:

        connection.execute("""
            INSERT INTO citizens (
                username,
                latitude,
                longitude,
                assembly,
                location_updated_at
            )
            VALUES (?, ?, ?, ?, ?)

            ON CONFLICT(username)
            DO UPDATE SET
                latitude = excluded.latitude,
                longitude = excluded.longitude,
                assembly = excluded.assembly,
                location_updated_at = excluded.location_updated_at
        """, (
            username,
            request.lat,
            request.lon,
            assembly,
            timestamp
        ))

        connection.commit()

    return {
        "message": (
            "GPS location saved."
            if assembly
            else "GPS saved, but assembly could not be identified."
        ),
        "latitude": request.lat,
        "longitude": request.lon,
        "assembly": assembly,
        "location_updated_at": timestamp
    }


# ==================================================
# CITIZEN PROFILE API
# GET /api/citizen/profile
# ==================================================

@app.get("/api/citizen/profile")
def get_citizen_profile(
    username: str = Depends(require_citizen)
):

    with get_db() as connection:

        row = connection.execute("""
            SELECT username, latitude, longitude,
                   assembly, location_updated_at
            FROM citizens
            WHERE username = ?
        """, (username,)).fetchone()

    if row is None:

        return {
            "username": username,
            "latitude": None,
            "longitude": None,
            "assembly": None,
            "location_updated_at": None
        }

    return dict(row)


# ==================================================
# CITIZEN INBOX API
# GET /api/citizen/inbox
# ==================================================

@app.get("/api/citizen/inbox")
def get_citizen_inbox(
    username: str = Depends(require_citizen)
):

    with get_db() as connection:

        citizen = connection.execute("""
            SELECT assembly
            FROM citizens
            WHERE username = ?
        """, (username,)).fetchone()

        if citizen is None or not citizen["assembly"]:
            return []

        rows = connection.execute("""
            SELECT assembly, message, time, status
            FROM authority_alerts
            WHERE assembly = ?
            ORDER BY id DESC
        """, (citizen["assembly"],)).fetchall()

    return [
        dict(row)
        for row in rows
    ]


# ==================================================
# CITIZEN SOS API
# POST /api/citizen/sos
# ==================================================

@app.post("/api/citizen/sos")
def submit_sos(
    request: SOSRequest,
    username: str = Depends(require_citizen)
):

    assembly = find_assembly(
        request.lat,
        request.lon
    )

    if not assembly:

        raise HTTPException(
            status_code=422,
            detail=(
                "Your assembly constituency could not be identified. "
                "Please check that the assembly boundary data is available "
                "and your GPS location is inside a mapped constituency."
            )
        )

    timestamp = current_time()

    with get_db() as connection:

        connection.execute("""
            INSERT INTO citizens (
                username,
                latitude,
                longitude,
                assembly,
                location_updated_at
            )
            VALUES (?, ?, ?, ?, ?)

            ON CONFLICT(username)
            DO UPDATE SET
                latitude = excluded.latitude,
                longitude = excluded.longitude,
                assembly = excluded.assembly,
                location_updated_at = excluded.location_updated_at
        """, (
            username,
            request.lat,
            request.lon,
            assembly,
            timestamp
        ))

        cursor = connection.execute("""
            INSERT INTO sos_requests (
                citizen,
                assembly,
                lat,
                lon,
                message,
                time,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            username,
            assembly,
            request.lat,
            request.lon,
            request.message,
            timestamp,
            "Pending"
        ))

        sos_id = cursor.lastrowid

        connection.commit()

    return {
        "message": "SOS request submitted successfully.",
        "sos": {
            "id": sos_id,
            "citizen": username,
            "assembly": assembly,
            "lat": request.lat,
            "lon": request.lon,
            "time": timestamp,
            "status": "Pending"
        }
    }


# ==================================================
# CITIZEN FLOOD REPORT API
# POST /api/citizen/report
# ==================================================

@app.post("/api/citizen/report")
def submit_citizen_report(
    request: ReportRequest,
    username: str = Depends(require_citizen)
):

    with get_db() as connection:

        citizen = connection.execute("""
            SELECT assembly
            FROM citizens
            WHERE username = ?
        """, (username,)).fetchone()

        if citizen is None or not citizen["assembly"]:

            raise HTTPException(
                status_code=422,
                detail=(
                    "Please enable GPS and obtain your "
                    "assembly assignment first."
                )
            )

        assigned_assembly = citizen["assembly"]

        if (
            assigned_assembly.casefold()
            != request.assembly.strip().casefold()
        ):

            raise HTTPException(
                status_code=403,
                detail=(
                    "The submitted assembly does not match "
                    "your GPS assignment."
                )
            )

        timestamp = current_time()

        cursor = connection.execute("""
            INSERT INTO citizen_reports (
                citizen,
                assembly,
                text,
                time,
                status
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            username,
            assigned_assembly,
            request.text.strip(),
            timestamp,
            "Received"
        ))

        report_id = cursor.lastrowid

        connection.commit()

    return {
        "message": "Flood report submitted successfully.",
        "report": {
            "id": report_id,
            "citizen": username,
            "assembly": assigned_assembly,
            "text": request.text.strip(),
            "time": timestamp,
            "status": "Received"
        }
    }


# ==================================================
# AUTHORITY SOS LIST API
# GET /api/authority/sos
# ==================================================

@app.get("/api/authority/sos")
def get_authority_sos(
    username: str = Depends(require_authority)
):

    with get_db() as connection:

        rows = connection.execute("""
            SELECT
                id,
                citizen,
                assembly,
                lat,
                lon,
                time,
                status,
                message
            FROM sos_requests
            ORDER BY id DESC
        """).fetchall()

    return [
        dict(row)
        for row in rows
    ]


# ==================================================
# AUTHORITY CITIZEN REPORTS API
# GET /api/authority/reports
# ==================================================

@app.get("/api/authority/reports")
def get_authority_reports(
    username: str = Depends(require_authority)
):

    with get_db() as connection:

        rows = connection.execute("""
            SELECT
                id,
                citizen,
                assembly,
                text,
                time,
                status
            FROM citizen_reports
            ORDER BY id DESC
        """).fetchall()

    return [
        dict(row)
        for row in rows
    ]


# ==================================================
# AUTHORITY SEND ALERT API
# POST /api/authority/send-alert
# ==================================================

@app.post("/api/authority/send-alert")
def send_authority_alert(
    request: AlertRequest,
    username: str = Depends(require_authority)
):

    assembly = request.assembly.strip()
    message = request.message.strip()
    phone = request.phone.strip()

    if not message:
        raise HTTPException(
            status_code=422,
            detail="Alert message cannot be empty."
        )

    if phone and not phone.isdigit():
        raise HTTPException(
            status_code=422,
            detail="Mobile number must contain digits only."
        )

    available_assemblies = get_assembly_names()

    if not available_assemblies:

        raise HTTPException(
            status_code=503,
            detail=(
                assembly_boundary_error
                or "Assembly boundaries are unavailable."
            )
        )

    matching_assembly = next(
        (
            name for name in available_assemblies
            if name.casefold() == assembly.casefold()
        ),
        None
    )

    if matching_assembly is None:

        raise HTTPException(
            status_code=422,
            detail="The selected assembly constituency is not recognized."
        )

    timestamp = current_time()

    with get_db() as connection:

        cursor = connection.execute("""
            INSERT INTO authority_alerts (
                assembly,
                phone,
                message,
                time,
                status
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            matching_assembly,
            phone,
            message,
            timestamp,
            "Published"
        ))

        alert_id = cursor.lastrowid

        connection.commit()

    return {
        "message": (
            "Emergency alert published to the citizen portal inbox "
            f"for {matching_assembly}."
        ),
        "alert": {
            "id": alert_id,
            "assembly": matching_assembly,
            "phone": phone,
            "message": message,
            "time": timestamp,
            "status": "Published"
        },
        "delivery": "Portal inbox",
        "sms_sent": False
    }


# ==================================================
# FRONTEND STATIC FILES
# MUST REMAIN LAST
# ==================================================

if not FRONTEND_DIR.exists():

    raise RuntimeError(
        f"Frontend directory not found: {FRONTEND_DIR}"
    )

if not LOGIN_FILE.exists():

    raise RuntimeError(
        f"Login page not found: {LOGIN_FILE}"
    )

app.mount(
    "/",
    StaticFiles(
        directory=str(FRONTEND_DIR),
        html=True
    ),
    name="frontend"
)
