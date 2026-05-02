import osmnx as ox
import matplotlib.pyplot as plt
import networkx as nx
import random
import copy
# pick area (Chelsea, MA or anywhere)
place = "Boston, Massachusetts, USA"

cars = 5000

G = ox.graph_from_place(place, network_type="drive")
def clean_lanes(lanes):
    if lanes is None:
        return 1

    # case: list like ["2", "2"]
    if isinstance(lanes, list):
        lanes = lanes[0]

    # case: string like "2;2"
    if isinstance(lanes, str):
        try:
            return int(lanes.split(";")[0])
        except:
            return 1

    # case: already int
    try:
        return int(lanes)
    except:
        return 1
def clean_speed(speed):
    if speed is None:
        return None

    if isinstance(speed, list):
        speed = speed[0]

    if isinstance(speed, str):
        speed = speed.split(";")[0]
        speed = speed.replace("mph", "").strip()

        try:
            return float(speed)
        except:
            return None

    try:
        return float(speed)
    except:
        return None

# --- 1. SETUP GRAPH ---
place = "Boston, Massachusetts, USA"
# Tip: If the simulation is too slow, try a smaller area like "Chelsea, Massachusetts, USA" first!
G = ox.graph_from_place(place, network_type="drive")

# --- 2. INITIALIZE EDGE ATTRIBUTES ---
# We need to set the baseline capacity and free-flow time (t0) for every street
for u, v, k, data in G.edges(keys=True, data=True):
    # Clean up the lanes and speed using your functions
    lanes = clean_lanes(data.get("lanes"))
    speed_mph = clean_speed(data.get("speed")) or 30.0 # Default to 30mph if missing
    
    length_meters = data.get("length", 1)
    
    # Calculate free-flow time (t0) in MINUTES
    speed_mps = speed_mph * 0.44704 # Convert mph to meters per second
    t0_seconds = length_meters / speed_mps
    data['t0_minutes'] = t0_seconds / 60.0
    
    # Calculate Capacity (vehicles per hour)
    data['capacity'] = lanes * 900
    data['current_volume'] = 0

# --- 3. SIMULATION SETUP ---
total_minutes = 300          # Run the simulation for 1 hour
cars_per_minute = 50        # How many cars enter the map every minute
agent_multiplier = 10        # Each simulated agent represents 10 real cars (saves RAM)

active_trips = []            # Cars currently driving
completed_trip_times = []    # Travel times of cars that reached their destination
nodes = list(G.nodes())

print("Starting simulation... This may take a moment to route the paths.")

# --- 4. THE TIME-STEP LOOP ---
for minute in range(total_minutes):
    
    # A. Spawn New Cars
    for _ in range(cars_per_minute):
        origin = random.choice(nodes)
        dest = random.choice(nodes)
        
        try:
            # Route based on the ideal free-flow time (t0)
            path = nx.shortest_path(G, origin, dest, weight='t0_minutes')
            if len(path) > 1:
                active_trips.append({
                    'path': path,
                    'current_node_idx': 0,
                    'minutes_spent_on_edge': 0,
                    'start_time': minute
                })
        except nx.NetworkXNoPath:
            # Sometimes a random node is disconnected (e.g., a dead end not properly linked)
            pass 

    # B. Reset & Count Volumes
    # Reset all volumes to 0 for the new minute
    for u, v, k, data in G.edges(keys=True, data=True):
        data['current_volume'] = 0
        
    # Count where all the active cars are right now
    for trip in active_trips:
        u = trip['path'][trip['current_node_idx']]
        v = trip['path'][trip['current_node_idx'] + 1]
        # MultiDiGraphs can have parallel edges, we grab the first one [0] for simplicity
        G[u][v][0]['current_volume'] += (1 * agent_multiplier)

    # C. Move Cars
    for trip in active_trips[:]: # Iterate over a copy so we can safely remove finished trips
        u = trip['path'][trip['current_node_idx']]
        v = trip['path'][trip['current_node_idx'] + 1]
        edge_data = G[u][v][0]
        
        # Calculate the dynamic BPR time based on current traffic
        # Note: We multiply volume by 60 to convert "cars right now" to an hourly rate
        hourly_volume = edge_data['current_volume'] * 60
        v_c_ratio = hourly_volume / edge_data['capacity']
        
        current_travel_time = edge_data['t0_minutes'] * (1 + 0.15 * (v_c_ratio**4))
        
        # Add 1 minute to the car's clock
        trip['minutes_spent_on_edge'] += 1
        
        # Did the car spend enough time to cross this edge?
        if trip['minutes_spent_on_edge'] >= current_travel_time:
            trip['current_node_idx'] += 1          # Move to the next street
            trip['minutes_spent_on_edge'] = 0      # Reset edge timer
            
            # Did the car reach its final destination?
            if trip['current_node_idx'] >= len(trip['path']) - 1:
                total_time = minute - trip['start_time']
                completed_trip_times.append(total_time)
                active_trips.remove(trip)

# --- 5. RESULTS ---
if completed_trip_times:
    avg_time = sum(completed_trip_times) / len(completed_trip_times)
    print(f"Simulation Complete!")
    print(f"Total cars that reached destination: {len(completed_trip_times)}")
    print(f"Cars stuck in traffic when time ran out: {len(active_trips)}")
    print(f"Average time spent driving: {avg_time:.2f} minutes")
else:
    print("No cars completed their trips. Try increasing the simulation time!")
# ==========================================
# 6. VISUALIZE TRUE CONGESTION
# ==========================================
print("Generating congestion map...")

edge_colors = []
widths = []

for u, v, k, data in G.edges(keys=True, data=True):
    # 1. Get the actual traffic from the last minute of the simulation
    # Multiply by 60 because 'current_volume' is cars per minute, and capacity is per hour
    hourly_vol = data.get('current_volume', 0) * 60
    capacity = data.get('capacity', 900)
    
    # 2. Calculate Saturation (V/C Ratio)
    v_c_ratio = hourly_vol / capacity
    
    # 3. Set visual width based on physical lanes
    lanes = clean_lanes(data.get('lanes'))
    if lanes >= 3:
        width = 2
    elif lanes == 2:
        width = 1
    else:
        width = 0.5
    widths.append(width)
    
    # 4. Color based on actual congestion (V/C ratio)
    if v_c_ratio >= 1.0:
        edge_colors.append('red')       # Over capacity (Gridlock)
    elif v_c_ratio >= 0.75:
        edge_colors.append('orange')    # Near capacity (Heavy Traffic)
    else:
        edge_colors.append('#cccccc')   # Flowing freely (Light gray)

fig, ax = ox.plot_graph(
    G,
    edge_color=edge_colors,
    node_size=0,
    edge_linewidth=widths,
    bgcolor="white",
    show=False,
    close=False
)

plt.title("Traffic Congestion at Minute 60", fontsize=14, color="white")
plt.show()
