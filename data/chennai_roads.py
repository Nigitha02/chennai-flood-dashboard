
import os
import osmnx as ox

# Create data folder
os.makedirs("data", exist_ok=True)

# Download Chennai road network
G = ox.graph_from_place(
    "Chennai, Tamil Nadu, India",
    network_type="drive"
)

# Convert road network into GeoDataFrame
edges = ox.graph_to_gdfs(
    G,
    nodes=False,
    edges=True
)

# Save as GeoJSON
edges.to_file(
    "data/chennai_roads.geojson",
    driver="GeoJSON"
)

print("Chennai road network downloaded successfully!")
print("Total road segments:", len(edges))
