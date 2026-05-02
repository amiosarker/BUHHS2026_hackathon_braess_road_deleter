import osmnx as ox
import matplotlib.pyplot as plt
import networkx as nx
import random
import copy

place = "Boston, Massachusetts, USA"
# ==========================================
# 1. SETUP AND HELPER FUNCTIONS
# ==========================================
def clean_lanes(lanes):
    if lanes is None: return 1
    if isinstance(lanes, list): lanes = lanes[0]
    if isinstance(lanes, str):
        try: return int(lanes.split(";")[0])
        except: return 1
    try: return int(lanes)
    except: return 1

def clean_speed(speed):
    if speed is None: return 30.0
    if isinstance(speed, list): speed = speed[0]
    if isinstance(speed, str):
        speed = speed.split(";")[0].replace("mph", "").strip()
        try: return float(speed)
        except: return 30.0
    try: return float(speed)
    except: return 30.0

def prep_graph(place):
    
    """Loads graph and sets baseline BPR attributes."""
    print(f"Downloading network for {place}...")
    G = ox.graph_from_place(place, network_type="drive")
    
    for u, v, k, data in G.edges(keys=True, data=True):
        lanes = clean_lanes(data.get("lanes"))
        speed_mph = clean_speed(data.get("speed"))
        length_meters = data.get("length", 1)
        
        speed_mps = speed_mph * 0.44704
        data['t0_minutes'] = (length_meters / speed_mps) / 60.0
        data['capacity'] = lanes * 900
        data['current_volume'] = 0
        data['original_t0'] = data['t0_minutes'] 
        
    return G

def generate_demand(G, total_cars=1000):
    """Creates a fixed list of trips."""
    nodes = list(G.nodes())
    trips = []
    for i in range(total_cars):
        start_min = i % 60
        origin = random.choice(nodes)
        dest = random.choice(nodes)
        trips.append({'origin': origin, 'dest': dest, 'start_time': start_min})
    return trips

# ==========================================
# 2. THE SIMULATION ENGINE
# ==========================================
def run_simulation(G, demand_profile, agent_multiplier=5):
    """Runs a SINGLE simulation."""
    total_minutes = 300 
    active_trips = []
    completed_times = []
    
    pending_trips = copy.deepcopy(demand_profile) 

    for trip in pending_trips:
        try:
            trip['path'] = nx.shortest_path(G, trip['origin'], trip['dest'], weight='t0_minutes')
            trip['idx'] = 0
            trip['timer'] = 0
        except nx.NetworkXNoPath:
            trip['path'] = [] 

    for minute in range(total_minutes):
        for trip in pending_trips[:]:
            if trip['start_time'] <= minute and len(trip['path']) > 1:
                active_trips.append(trip)
                pending_trips.remove(trip)

        for u, v, k, data in G.edges(keys=True, data=True):
            data['current_volume'] = 0
            
        for trip in active_trips:
            u, v = trip['path'][trip['idx']], trip['path'][trip['idx'] + 1]
            G[u][v][0]['current_volume'] += (1 * agent_multiplier)

        for trip in active_trips[:]:
            u, v = trip['path'][trip['idx']], trip['path'][trip['idx'] + 1]
            edge_data = G[u][v][0]
            
            hourly_vol = edge_data['current_volume'] * 60
            v_c_ratio = hourly_vol / edge_data['capacity']
            
            travel_time = edge_data['t0_minutes'] * (1 + 0.15 * (v_c_ratio**4))
            trip['timer'] += 1
            
            if trip['timer'] >= travel_time:
                trip['idx'] += 1
                trip['timer'] = 0
                if trip['idx'] >= len(trip['path']) - 1:
                    completed_times.append(minute - trip['start_time'])
                    active_trips.remove(trip)

    avg_time = sum(completed_times) / len(completed_times) if completed_times else float('inf')
    return avg_time, len(completed_times)

def run_batch_simulations(G, demand_profiles):
    """Runs the simulation across multiple demand profiles and averages the results."""
    batch_avg_times = []
    batch_completed = []
    
    for i, profile in enumerate(demand_profiles):
        avg, comp = run_simulation(G, profile)
        batch_avg_times.append(avg)
        batch_completed.append(comp)
        
    overall_avg = sum(batch_avg_times) / len(batch_avg_times)
    overall_comp = sum(batch_completed) / len(batch_completed)
    
    return overall_avg, overall_comp

# ==========================================
# 3. THE BRAESS PARADOX DETECTOR
# ==========================================
if __name__ == "__main__":
    # A. Setup

    G = prep_graph(place) 
    
    # Generate 10 different demand profiles for robust testing
    num_sims = int(input("Enter number of simulations to run (e.g., 10): ") or "10")
    print(f"\nGenerating {num_sims} distinct demand profiles...")
    demand_batches = [generate_demand(G, total_cars=1000) for _ in range(num_sims)]

    # B. Baseline Run (Averaged across 10 sims)
    print(f"\nRunning Baseline across {num_sims} simulations...")
    baseline_avg, baseline_completed = run_batch_simulations(G, demand_batches)
    print(f"Baseline Grand Average: {baseline_avg:.2f} mins/trip ({baseline_completed:.0f} finished on average)")

        # C. Find Top Suspects (Targeting the actual bottlenecks)
    edges = list(G.edges(keys=True, data=True))
    
    # Sort all edges by how many cars were on them at the end of the baseline
    sorted_edges = sorted(edges, key=lambda x: x[3].get('current_volume', 0), reverse=True)
    
    # Filter for roads that are busy, but try to avoid closing massive highways 
    # (closing a 4-lane highway usually just ruins the network).
    # We want to test the busy 1-to-2 lane "shortcuts"
    suspect_edges = []
    for e in sorted_edges:
        capacity = e[3].get('capacity', 900)
        # Look for busy arterial/collector streets (900 to 1800 capacity)
        if 900 <= capacity <= 1800: 
            suspect_edges.append(e)
                # Add this to stop after finding the top 10 suspects!
        if len(suspect_edges) >= 100: 
            break
    # --- SENSITIVITY CONTROLS ---
    min_time_saved = 0.01         
    completion_tolerance = 0   
    paradox_edges = []             

    # D. The A/B Test Loop
    print("\nCommencing Paradox Testing...")
    for u, v, k, data in suspect_edges:
        street_name = data.get("name", "Unnamed Street")
        print(f"\nTesting closure of: {street_name} (Nodes: {u} -> {v})")
        
        # CLOSE THE ROAD
        G[u][v][k]['t0_minutes'] = float('inf')
        
        # RUN TEST BATCH
        test_avg, test_completed = run_batch_simulations(G, demand_batches)
        
        # RE-OPEN THE ROAD
        G[u][v][k]['t0_minutes'] = data['original_t0']
        
        # ANALYZE WITH SENSITIVITY
        time_saved = baseline_avg - test_avg
        completion_ratio = test_completed / baseline_completed if baseline_completed > 0 else 0
        
        print(f"Result: {test_avg:.2f} mins/trip ({test_completed:.0f} finished on average)")
        
        if time_saved >= min_time_saved:
            print(f"🚨 PARADOX DETECTED! Closing {street_name} saved {time_saved:.2f} mins/driver across 10 simulations.")
            paradox_edges.append((u, v, k))
        elif time_saved > 0:
            print(f"Noise: Closing {street_name} saved {time_saved:.2f} mins (Below threshold).")
        else:
            print(f"Standard: Closing {street_name} made things worse or had no effect.")

    # ==========================================
    # 4. VISUALIZE THE PARADOX
    # ==========================================
    if paradox_edges:
        print("\nGenerating map...")
        
        edge_colors = []
        edge_widths = []
        
        for u, v, k, data in G.edges(keys=True, data=True):
            if (u, v, k) in paradox_edges:
                edge_colors.append('red')       
                edge_widths.append(4)           
            else:
                edge_colors.append('#cccccc')   
                edge_widths.append(0.5)         
                
        fig, ax = ox.plot_graph(
            G,
            node_size=0,
            edge_color=edge_colors,
            edge_linewidth=edge_widths,
            bgcolor='white',
            show=False,
            close=False
        )
        
        plt.title(f"Braess's Paradox Detected! ({len(paradox_edges)} segments found)", fontsize=14, color='black')
        plt.show()
    else:
        print("\nNo paradoxes found that met the sensitivity thresholds.")