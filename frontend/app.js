
// ==================================================
// AUFIS - ADAPTIVE URBAN FLOOD INTELLIGENCE SYSTEM
// Frontend Map Configuration
// ==================================================

const API_URL = "/api/roads";
const REFRESH_URL = "/api/refresh";

// Frontend refresh interval: 10 minutes
const FRONTEND_REFRESH_INTERVAL = 10 * 60 * 1000;

// Chennai map configuration
const map = new maplibregl.Map({
    container: "map",
    style: "https://tiles.openfreemap.org/styles/liberty",
    center: [80.2707, 13.0827],
    zoom: 11,
    minZoom: 9,
    maxZoom: 19
});

// Navigation controls
map.addControl(
    new maplibregl.NavigationControl(),
    "top-right"
);

// Full-screen control
map.addControl(
    new maplibregl.FullscreenControl(),
    "top-right"
);


// ==================================================
// MAP STATUS
// ==================================================

let roadsLoaded = false;
let refreshInProgress = false;

function showMessage(message) {

    console.log("AUFIS:", message);

    let notification = document.getElementById(
        "map-notification"
    );

    if (!notification) {

        notification = document.createElement("div");
        notification.id = "map-notification";

        Object.assign(notification.style, {
            position: "absolute",
            top: "90px",
            left: "50%",
            transform: "translateX(-50%)",
            background: "#172b4d",
            color: "#ffffff",
            padding: "12px 20px",
            borderRadius: "8px",
            fontSize: "13px",
            fontFamily: "Arial, sans-serif",
            zIndex: "1000",
            boxShadow: "0 4px 15px rgba(0,0,0,0.2)",
            maxWidth: "85%",
            textAlign: "center"
        });

        document.body.appendChild(notification);
    }

    notification.textContent = message;
    notification.style.display = "block";
}


function hideMessage() {

    const notification = document.getElementById(
        "map-notification"
    );

    if (notification) {
        notification.style.display = "none";
    }
}


function hideLoading() {

    const loading = document.getElementById("loading");

    if (loading) {
        loading.classList.add("hidden");
    }
}


// ==================================================
// ROAD STATUS EXPRESSIONS
// ==================================================

function getRoadStatusExpression() {

    return [
        "downcase",
        [
            "to-string",
            [
                "coalesce",
                ["get", "status"],
                "grey"
            ]
        ]
    ];
}


// ==================================================
// ADD ROAD LAYERS
// ==================================================

function addRoadLayers() {

    // Do not create duplicate layers.
    if (map.getLayer("roads-grey-layer")) {
        return;
    }

    const statusExpression = getRoadStatusExpression();

    // --------------------------------------------------
    // 1. NORMAL GREY ROADS
    // --------------------------------------------------

    map.addLayer({

        id: "roads-grey-layer",

        type: "line",

        source: "roads",

        filter: [
            "==",
            statusExpression,
            "grey"
        ],

        layout: {
            "line-cap": "round",
            "line-join": "round"
        },

        paint: {

            "line-color": "#95a5a6",

            "line-width": [
                "interpolate",
                ["linear"],
                ["zoom"],
                9, 0.7,
                11, 0.9,
                14, 1.3,
                18, 1.8
            ],

            "line-opacity": 0.65
        }
    });


    // --------------------------------------------------
    // 2. DARK OUTLINE UNDER BLUE AND RED ROADS
    // --------------------------------------------------

    map.addLayer({

        id: "roads-alert-outline",

        type: "line",

        source: "roads",

        filter: [
            "any",

            [
                "==",
                statusExpression,
                "red"
            ],

            [
                "==",
                statusExpression,
                "blue"
            ]
        ],

        layout: {
            "line-cap": "round",
            "line-join": "round"
        },

        paint: {

            "line-color": "#263746",

            "line-width": [
                "interpolate",
                ["linear"],
                ["zoom"],
                9, 4,
                11, 6,
                14, 7.5,
                18, 9
            ],

            "line-opacity": 0.85
        }
    });


    // --------------------------------------------------
    // 3. RED FLOOD-RISK ROADS
    // --------------------------------------------------

    map.addLayer({

        id: "roads-red-layer",

        type: "line",

        source: "roads",

        filter: [
            "==",
            statusExpression,
            "red"
        ],

        layout: {
            "line-cap": "round",
            "line-join": "round"
        },

        paint: {

            "line-color": "#f04438",

            "line-width": [
                "interpolate",
                ["linear"],
                ["zoom"],
                9, 2.8,
                11, 4.2,
                14, 5.5,
                18, 7
            ],

            "line-opacity": 1,

            "line-blur": 0
        }
    });


    // --------------------------------------------------
    // 4. BLUE CURRENT WATER-EVIDENCE ROADS
    // --------------------------------------------------

    map.addLayer({

        id: "roads-blue-layer",

        type: "line",

        source: "roads",

        filter: [
            "==",
            statusExpression,
            "blue"
        ],

        layout: {
            "line-cap": "round",
            "line-join": "round"
        },

        paint: {

            "line-color": "#168fe5",

            "line-width": [
                "interpolate",
                ["linear"],
                ["zoom"],
                9, 2.8,
                11, 4.2,
                14, 5.5,
                18, 7
            ],

            "line-opacity": 1,

            "line-blur": 0
        }
    });


    // --------------------------------------------------
    // 5. ROAD INTERACTIONS
    // --------------------------------------------------

    const roadLayers = [
        "roads-grey-layer",
        "roads-red-layer",
        "roads-blue-layer"
    ];

    roadLayers.forEach(layerId => {

        map.on(
            "click",
            layerId,
            showRoadDetails
        );

        map.on(
            "mouseenter",
            layerId,
            () => {
                map.getCanvas().style.cursor = "pointer";
            }
        );

        map.on(
            "mouseleave",
            layerId,
            () => {
                map.getCanvas().style.cursor = "";
            }
        );

    });

    console.log("AUFIS road layers created.");
}


// ==================================================
// LOAD ROAD DATA
// ==================================================

async function loadRoadData(silent = false) {

    if (refreshInProgress) {
        return;
    }

    refreshInProgress = true;

    try {

        if (!silent) {

            showMessage(
                "Loading Chennai flood-risk data..."
            );

        }

        const response = await fetch(API_URL, {

            method: "GET",

            cache: "no-store",

            headers: {
                "Accept": "application/geo+json, application/json"
            }

        });

        if (!response.ok) {

            throw new Error(
                `Backend returned HTTP ${response.status}`
            );

        }

        const data = await response.json();

        if (
            !data ||
            !Array.isArray(data.features)
        ) {

            throw new Error(
                "Invalid GeoJSON received from backend."
            );

        }


        // --------------------------------------------------
        // UPDATE EXISTING ROAD SOURCE
        // --------------------------------------------------

        if (map.getSource("roads")) {

            map.getSource("roads").setData(data);

        } else {

            map.addSource("roads", {

                type: "geojson",

                data: data,

                generateId: true

            });

        }


        // Add classification layers if not already present.
        addRoadLayers();


        roadsLoaded = true;

        hideLoading();

        hideMessage();

        updateMapInformation(data);

        console.log(
            "AUFIS road data loaded successfully.",
            data.features.length,
            "road segments"
        );

    } catch (error) {

        console.error(
            "Road data loading failed:",
            error
        );

        hideLoading();

        showMessage(
            "Unable to load flood-risk data. Check whether the backend is running."
        );

    } finally {

        refreshInProgress = false;

    }
}


// ==================================================
// ROAD DETAILS POPUP
// ==================================================

function showRoadDetails(event) {

    if (
        !event.features ||
        event.features.length === 0
    ) {
        return;
    }

    const properties = event.features[0].properties;

    const status = String(
        properties.status || "grey"
    ).toLowerCase();

    const statusLabels = {

        red: "High Environmental Susceptibility",

        blue: "SAR Candidate Water Detected",

        grey: "No Significant Risk Detected"

    };

    const statusColors = {

        red: "#f04438",

        blue: "#168fe5",

        grey: "#95a5a6"

    };

    const elevation = Number(
        properties.elevation_m
    );

    const drainDistance = Number(
        properties.drain_dist_m
    );

    const formatValue = (value, unit) => {

        return Number.isFinite(value)
            ? `${value.toFixed(2)} ${unit}`
            : "Unavailable";

    };


    const popupContent = `
        <div style="
            font-family: Arial, sans-serif;
            min-width: 190px;
            color: #263238;
        ">

            <h3 style="margin: 0 0 10px; font-size: 15px;">
                Road Flood Information
            </h3>

            <p style="margin: 6px 0;">

                <strong>Status:</strong>

                <span style="
                    color: ${statusColors[status] || "#95a5a6"};
                    font-weight: bold;
                ">
                    ${statusLabels[status] || "Unknown"}
                </span>

            </p>

            <p style="margin: 6px 0;">
                <strong>Elevation:</strong>
                ${formatValue(elevation, "m")}
            </p>

            <p style="margin: 6px 0;">
                <strong>Drain Distance:</strong>
                ${formatValue(drainDistance, "m")}
            </p>

            <p style="margin: 6px 0;">
                <strong>Current Flood Evidence Score:</strong>
                ${properties.current_flood_score ?? "Unavailable"}
            </p>

            <p style="margin: 6px 0;">
                <strong>Environmental Risk Score:</strong>
                ${properties.risk_score ?? "Unavailable"}
            </p>

            <p style="margin: 6px 0;">
                <strong>SAR Candidate Detection:</strong>
                ${properties.sar_water ? "Detected" : "Not detected"}
            </p>

            <p style="margin: 6px 0;">
                <strong>Rainfall Available:</strong>
                ${properties.rainfall_available ? "Yes" : "No"}
            </p>

            <p style="margin: 6px 0;">
                <strong>Verified Social Reports:</strong>
                ${properties.social_report_count ?? 0}
            </p>

        </div>
    `;

    new maplibregl.Popup({

        closeButton: true,

        closeOnClick: true

    })

        .setLngLat(event.lngLat)

        .setHTML(popupContent)

        .addTo(map);

}


// ==================================================
// MAP INFORMATION
// ==================================================

function updateMapInformation(data) {

    const features = data.features || [];

    const counts = {

        red: 0,

        blue: 0,

        grey: 0

    };

    features.forEach(feature => {

        const status = String(
            feature.properties?.status || "grey"
        ).toLowerCase();

        if (
            Object.prototype.hasOwnProperty.call(
                counts,
                status
            )
        ) {

            counts[status]++;

        }

    });


    console.log("\nAUFIS Road Classification:");

    console.log(
        "High environmental susceptibility:",
        counts.red
    );

    console.log(
        "SAR candidate water roads:",
        counts.blue
    );

    console.log(
        "Other roads:",
        counts.grey
    );

    console.log(
        "Total road segments:",
        features.length
    );


    const totalElement = document.getElementById(
        "total-roads"
    );

    const redElement = document.getElementById(
        "red-roads"
    );

    const blueElement = document.getElementById(
        "blue-roads"
    );

    const greyElement = document.getElementById(
        "grey-roads"
    );


    if (totalElement) {

        totalElement.textContent = features.length;

    }

    if (redElement) {

        redElement.textContent = counts.red;

    }

    if (blueElement) {

        blueElement.textContent = counts.blue;

    }

    if (greyElement) {

        greyElement.textContent = counts.grey;

    }

}


// ==================================================
// MANUAL DATA REFRESH
// ==================================================

async function refreshFloodData() {

    if (refreshInProgress) {
        return;
    }

    try {

        showMessage(
            "Refreshing flood-risk information..."
        );

        const response = await fetch(

            REFRESH_URL,

            {
                method: "POST",
                cache: "no-store"
            }

        );

        if (!response.ok) {

            throw new Error(
                `Refresh failed: HTTP ${response.status}`
            );

        }

        await loadRoadData();

    } catch (error) {

        console.error(
            "Refresh failed:",
            error
        );

        showMessage(
            "Refresh failed. Please check the backend server."
        );

    }

}


// ==================================================
// MAP INITIALIZATION
// ==================================================

map.on("load", async () => {

    console.log("AUFIS map initialized.");

    await loadRoadData();

});


map.on("error", event => {

    console.error(
        "MapLibre error:",
        event.error
    );

});


// ==================================================
// AUTOMATIC FRONTEND DATA REFRESH
// ==================================================

setInterval(() => {

    if (roadsLoaded && !refreshInProgress) {

        console.log(
            "AUFIS: Automatic 10-minute map refresh."
        );

        // Fetch updated backend data without
        // disturbing the map or showing notifications.

        loadRoadData(true);

    }

}, FRONTEND_REFRESH_INTERVAL);


// ==================================================
// GLOBAL REFRESH FUNCTION
// ==================================================

window.refreshFloodData = refreshFloodData;
