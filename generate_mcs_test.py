#!/usr/bin/env python3
"""
MCS Stress Test Sequence Generator for AMHS
Generates two-phase test sequences for semiconductor material handling system validation
"""

import json
import csv
from typing import List, Dict, Tuple
import random


def load_config(config_path: str = "config.json") -> dict:
    """Load configuration from JSON file"""
    with open(config_path, "r") as f:
        assert f is not None, "Configuration file not found."
        config = json.load(f)
    # assert the correct items are present
    for key in [
        "stockers",
        "phase1_jobs_per_hour",
        "phase1_duration_hours",
        "ohv_count",
        "ohv_moves_per_hour",
        "phase2_duration_hours",
        "traffic_ratios_file",
        "output_files",
    ]:
        assert key in config, f"Missing required config key: {key}"
    for key in ["phase1", "phase2", "summary"]:
        assert key in config["output_files"], f"Missing required output file key: {key}"
    with open(config["traffic_ratios_file"], "r") as f:
        assert f is not None, "Traffic ratios file not found."
        reader = csv.reader(f)
        headers = next(reader)  # First row is headers
        stockers = [row[0] for row in reader]
        assert set(headers[1:]) == set(config["stockers"]), (
            "Stockers in traffic ratios file do not match config."
        )
        assert set(stockers) == set(headers[1:]), (
            "Stockers in traffic ratios file columns do not match rows."
        )
    return config


def load_traffic_ratios(
    filepath: str, stockers: List[str]
) -> Dict[Tuple[str, str], float]:
    """
    Load traffic ratios from CSV file
    Returns a dictionary mapping (source, dest) -> ratio
    """
    ratios = {}
    with open(filepath, "r") as f:
        reader = csv.reader(f)
        headers = next(reader)  # Skip header row

        for row in reader:
            source = row[0]
            # Skip first column (row label), start from index 1
            for j, value in enumerate(row):
                if j == 0:
                    continue  # Skip row label
                dest = headers[j]
                if source != dest:  # Skip self-transfers
                    ratios[(source, dest)] = float(value)

    return ratios


def balance_traffic_matrix(
    traffic_ratios: Dict[Tuple[str, str], float],
    stockers: List[str],
    max_iterations: int = 100,
    tolerance: float = 0.001,
) -> Dict[Tuple[str, str], float]:
    """
    Balance traffic matrix using iterative proportional fitting (RAS algorithm)
    Ensures that for each stocker: total_inbound = total_outbound
    Preserves relative traffic patterns while achieving balance

    Returns balanced traffic ratios dictionary
    """
    # Create initial matrix (dict for sparse representation)
    matrix = traffic_ratios.copy()

    for _ in range(max_iterations):
        # Calculate row sums (outbound) and column sums (inbound) for each stocker
        row_sums = {s: 0 for s in stockers}
        col_sums = {s: 0 for s in stockers}

        for (src, dst), value in matrix.items():
            row_sums[src] += value
            col_sums[dst] += value

        # Check convergence: all stockers should have balanced in/out
        max_imbalance = max(abs(row_sums[s] - col_sums[s]) for s in stockers)
        total_flow = sum(row_sums.values())
        relative_imbalance = (
            max_imbalance / (total_flow / len(stockers)) if total_flow > 0 else 0
        )

        if relative_imbalance < tolerance:
            break

        # Scale rows: adjust outbound flows
        for s in stockers:
            if row_sums[s] > 0:
                target = (row_sums[s] + col_sums[s]) / 2
                # use square root to moderate scaling
                scale_factor = (target / row_sums[s]) ** 0.5
                for dst in stockers:
                    if s != dst and (s, dst) in matrix:
                        matrix[(s, dst)] *= scale_factor

        # Recalculate after row scaling
        row_sums = {s: 0 for s in stockers}
        col_sums = {s: 0 for s in stockers}
        for (src, dst), value in matrix.items():
            row_sums[src] += value
            col_sums[dst] += value

        # Scale columns: adjust inbound flows
        for s in stockers:
            if col_sums[s] > 0:
                target = (row_sums[s] + col_sums[s]) / 2
                # use square root to moderate scaling
                scale_factor = (target / col_sums[s]) ** 0.5
                for src in stockers:
                    if src != s and (src, s) in matrix:
                        matrix[(src, s)] *= scale_factor

    return matrix


def generate_unique_pairs(stockers: List[str]) -> List[Tuple[str, str]]:
    """
    Generate unique bidirectional pairs (unordered)
    Each pair represents bidirectional traffic: (A, B) means A↔B
    """
    pairs = []
    for i, src in enumerate(stockers):
        for dest in stockers[i + 1 :]:
            pairs.append((src, dest))
    return pairs


def simulate_inventory(
    jobs: List[Dict], initial_inventory: Dict[str, int], stockers: List[str]
) -> Dict[str, int]:
    """
    Simulate carrier inventory through a set of jobs

    Args:
        jobs: List of jobs sorted by timestamp
        initial_inventory: Starting carrier count at each stocker
        stockers: List of stocker IDs

    Returns:
        Final inventory state after all jobs
    """
    inventory = initial_inventory.copy()

    for job in sorted(jobs, key=lambda x: x["timestamp"]):
        source = job["source"]
        dest = job["dest"]

        # Move carrier: leave source, arrive at destination
        inventory[source] = inventory.get(source, 0) - 1
        inventory[dest] = inventory.get(dest, 0) + 1

    return inventory


def calculate_starting_inventory(
    jobs: List[Dict], stockers: List[str], min_buffer: int = 5
) -> Dict[str, int]:
    """
    Calculate minimum starting inventory needed at each stocker
    Works backwards from requirements to determine starting positions

    Args:
        jobs: List of jobs sorted by timestamp
        stockers: List of stocker IDs

    Returns:
        Minimum starting inventory needed at each stocker
    """
    # Track minimum inventory seen at each stocker (can go negative during simulation)
    inventory = {s: 0 for s in stockers}
    min_inventory = {s: 0 for s in stockers}

    for job in sorted(jobs, key=lambda x: x["timestamp"]):
        source = job["source"]
        dest = job["dest"]

        # Carrier leaves source
        inventory[source] -= 1
        if inventory[source] < min_inventory[source]:
            min_inventory[source] = inventory[source]

        # Carrier arrives at destination
        inventory[dest] += 1

    # Convert negative minimums to positive starting requirements
    starting_inventory = {}
    for stocker in stockers:
        starting_inventory[stocker] = (
            -min_inventory[stocker] + min_buffer if min_inventory[stocker] < 0 else 0
        )

    return starting_inventory


def sort_blocks_by_chaining(block_inventory_states: List[Dict]) -> List[Dict]:
    """
    Sort blocks to minimize carrier repositioning by chaining shared stockers.

    Places the block with highest carriers_needed first, then chains subsequent
    blocks such that each shares at least one stocker with the previous block.

    Args:
        block_inventory_states: List of block dictionaries with 'pair' and 'carriers_needed'

    Returns:
        Sorted list of blocks
    """
    sorted_blocks = []
    remaining_blocks = block_inventory_states.copy()

    # Find and place the block with maximum carriers_needed first
    max_block = max(remaining_blocks, key=lambda x: x["carriers_needed"])
    sorted_blocks.append(max_block)
    remaining_blocks.remove(max_block)

    # Chain subsequent blocks by finding ones that share at least one stocker
    while remaining_blocks:
        prev_pair = sorted_blocks[-1]["pair"]

        # Find blocks that share at least one stocker with the previous block
        matching_blocks = [
            block for block in remaining_blocks
            if any(stocker in block["pair"] for stocker in prev_pair)
        ]

        if matching_blocks:
            # Among matching blocks, pick the one with highest carriers_needed
            next_block = max(matching_blocks, key=lambda x: x["carriers_needed"])
        else:
            # No matches found, fall back to highest carriers_needed
            next_block = max(remaining_blocks, key=lambda x: x["carriers_needed"])

        sorted_blocks.append(next_block)
        remaining_blocks.remove(next_block)

    return sorted_blocks


def generate_transition_jobs(
    current_inventory: Dict[str, int], target_inventory: Dict[str, int]
) -> List[Dict]:
    """
    Generate transition moves to reposition carriers between round-robin blocks

    Args:
        current_inventory: Current carrier counts at each stocker
        target_inventory: Desired carrier counts at each stocker

    Returns:
        List of transition job dictionaries
    """
    transition_jobs = []

    assert set(current_inventory.keys()) == set(target_inventory.keys()), (
        "Current and target inventory must have the same stockers."
    )
    
    inventory = current_inventory.copy()

    # Compare per-stocker counts to avoid issues with dict identity or subtle type differences
    while any(inventory[s] < target_inventory[s] for s in inventory):
        job = {
            "source": None,
            "dest": None,
            "is_transition": True,
        }
        # Find a stocker that needs a carrier (target > current)
        for stocker, target_count in target_inventory.items():
            current_count = inventory.get(stocker, 0)
            if target_count > current_count:
                job["dest"] = stocker
                break
        # Find a stocker that has excess carriers (current > target)
        for stocker, current_count in inventory.items():
            target_count = target_inventory.get(stocker, 0)
            if current_count > target_count:
                job["source"] = stocker
                break
        assert job["source"] is not None and job["dest"] is not None, (
            "Could not find valid source and destination for transition."
        )
        # Update inventories
        inventory[job["source"]] -= 1
        inventory[job["dest"]] += 1
        transition_jobs.append(job)

    random.shuffle(transition_jobs)  # Randomize order of transitions

    return transition_jobs


def generate_phase1_jobs(config: dict) -> Tuple[List[Dict], Dict]:
    """
    Phase 1: Round-robin isolated pair testing with inventory tracking
    Tests each unique stocker pair in isolation (sequentially) to avoid OHV bottleneck
    Each pair gets bidirectional traffic for a dedicated time block
    Generates transition moves between blocks to reposition carriers

    Returns:
        - List of all jobs (including transitions)
        - Dict with inventory metadata
    """
    stockers = config["stockers"]
    phase_duration_hours = config["phase1_duration_hours"]
    phase1_jobs_per_hour = config["phase1_jobs_per_hour"]
    ohv_count = config["ohv_count"]

    # Get unique bidirectional pairs (10 pairs for 5 stockers)
    unique_pairs = generate_unique_pairs(stockers)
    num_pairs = len(unique_pairs)

    phase_duration_seconds = phase_duration_hours * 3600

    # Time allocated per pair (equal division)
    time_per_pair = phase_duration_seconds / num_pairs

    # Jobs per time block
    jobs_per_block = int((time_per_pair / 3600.0) * phase1_jobs_per_hour)

    # Lambda rate for Poisson arrivals
    lambda_rate = phase1_jobs_per_hour / 3600.0

    all_jobs = []
    job_id = 1

    # Inventory tracking
    block_inventory_states = []
    transition_count = 0

    # Process each unique pair in round-robin fashion
    for block_idx, (stocker_a, stocker_b) in enumerate(unique_pairs):
        # Create jobs for this pair (bidirectional: A→B and B→A)
        pair_jobs = []

        # Create A→B jobs
        for _ in range(jobs_per_block // 2):
            pair_jobs.append(
                {
                    "pair": (stocker_a, stocker_b),
                    "source": stocker_a,
                    "dest": stocker_b,
                    "job_id": f"P1-{job_id:04x}",
                    "block_idx": block_idx,
                    "timestamp": random.randint(
                        0, int(time_per_pair)
                    ),  # Placeholder, will be set later
                    "is_transition": False,
                }
            )
            job_id += 1
            pair_jobs.append(
                {
                    "pair": (stocker_b, stocker_a),
                    "source": stocker_b,
                    "dest": stocker_a,
                    "job_id": f"P1-{job_id:04x}",
                    "block_idx": block_idx,
                    "timestamp": random.randint(
                        0, int(time_per_pair)
                    ),  # Placeholder, will be set later
                    "is_transition": False,
                }
            )
            job_id += 1

        starting_inventory = calculate_starting_inventory(pair_jobs, stockers, ohv_count // 2)

        block_inventory_states.append(
            {
                "pair": (stocker_a, stocker_b),
                "jobs": sorted(pair_jobs, key=lambda x: x["timestamp"]),
                "carriers_needed": sum(starting_inventory.values()),
                "starting_inventory": starting_inventory,
                "ending_inventory": {},
            }
        )

    phase2_job_list, job_id, phase2_min_inventory, phase2_traffic_ratios = generate_phase2_job_list(config, job_id)

    block_inventory_states = sort_blocks_by_chaining(block_inventory_states)
    inventory = block_inventory_states[0]["starting_inventory"].copy()
    if sum(inventory.values()) < sum(phase2_min_inventory.values()):
        transition_moves = generate_transition_jobs(phase2_min_inventory, inventory)
        inventory = phase2_min_inventory.copy()
        for move in transition_moves:
            inventory[move["source"]] -= 1
            inventory[move["dest"]] += 1
    
    initial_inventory = inventory.copy()

    for block_idx, block in enumerate(block_inventory_states):
        # Determine transition moves needed to set up this block
        transition_jobs = generate_transition_jobs(
            inventory, block["starting_inventory"]
        )

        # Assign Poisson timestamps within this time block
        block_start_time = block_idx * time_per_pair
        current_time = 0.0
        for job in transition_jobs + block["jobs"]:
            # Generate inter-arrival time
            inter_arrival = random.expovariate(lambda_rate)
            current_time += inter_arrival

            # Keep within the time block
            if current_time > time_per_pair:
                break

            # Offset by block start time
            job["timestamp"] = int(block_start_time + current_time)
            if job.get("is_transition", False):
                job["block_idx"] = block_idx
                job["job_id"] = f"T1-{job_id:04x}"
                job_id += 1
                transition_count += 1
            all_jobs.append(job)
            inventory[job["source"]] -= 1
            inventory[job["dest"]] += 1

        block_inventory_states[block_idx]["ending_inventory"] = inventory.copy()

    # Prepare metadata
    metadata = {
        "initial_inventory": initial_inventory,
        "final_inventory": inventory.copy(),
        "total_carriers": sum(initial_inventory.values()),
        "block_inventory_states": block_inventory_states,
        "transition_count": transition_count,
        "unique_pairs": unique_pairs,
        "last_job_id": job_id,
        "phase2_job_list": phase2_job_list,
        "phase2_min_inventory": phase2_min_inventory,
        "phase2_traffic_ratios": phase2_traffic_ratios,
    }

    return all_jobs, metadata

def generate_phase2_job_list(config: dict, job_id: int) -> List[Dict]:
    stockers = config["stockers"]
    phase2_duration_hours = config["phase2_duration_hours"]
    ohv_count = config["ohv_count"]
    ohv_moves_per_hour = config["ohv_moves_per_hour"]
    phase2_jobs_per_hour = ohv_count * ohv_moves_per_hour

    # Load original traffic ratios
    original_ratios = load_traffic_ratios(config["traffic_ratios_file"], stockers)

    # Balance the traffic matrix to ensure carrier equilibrium
    traffic_ratios = balance_traffic_matrix(original_ratios, stockers)

    phase_duration_seconds = phase2_duration_hours * 3600

    # Normalize balanced ratios to get probabilities
    total_ratio = sum(traffic_ratios.values())
    probabilities = {
        pair: ratio / total_ratio for pair, ratio in traffic_ratios.items()
    }

    phase2_job_list = []

    # Generate jobs based on weighted distribution
    total_jobs = int(phase2_duration_hours * phase2_jobs_per_hour)
    for (source, dest), prob in probabilities.items():
        job_count = int(total_jobs * prob)

        for _ in range(job_count):
            phase2_job_list.append(
                {
                    "pair": (source, dest),
                    "source": source,
                    "dest": dest,
                    "job_id": job_id,
                    "timestamp": random.randint(0, phase_duration_seconds),  # Placeholder, will be set later
                    "is_transition": False,
                }
            )
            job_id += 1

    # Shuffle production jobs (not transitions) to randomize timing
    phase2_job_list.sort(key=lambda x: x["timestamp"])
    
    min_inventory = calculate_starting_inventory(phase2_job_list, stockers, int(1 + 1.2 * (ohv_count / len(stockers))))
    
    return phase2_job_list, job_id, min_inventory, traffic_ratios
    

def generate_phase2_jobs(
    config: dict, phase1_metadata: Dict
) -> Tuple[
    List[Dict], Dict[Tuple[str, str], float], Dict[Tuple[str, str], float], Dict
]:
    """
    Phase 2: Production pattern simulation with Phase 1→Phase 2 transitions
    Weighted distribution based on balanced traffic ratios with Poisson arrival timing

    Returns:
        - List of job dictionaries (including transitions)
        - Original (unbalanced) traffic ratios
        - Balanced traffic ratios
        - Phase 2 metadata
    """
    phase2_duration_hours = config["phase2_duration_hours"]
    ohv_count = config["ohv_count"]
    ohv_moves_per_hour = config["ohv_moves_per_hour"]
    phase2_jobs_per_hour = ohv_count * ohv_moves_per_hour
    phase_duration_seconds = phase2_duration_hours * 3600
    phase1_duration_seconds = config["phase1_duration_hours"] * 3600
    
    # Load original traffic ratios
    original_ratios = load_traffic_ratios(config["traffic_ratios_file"], config["stockers"])
    traffic_ratios = phase1_metadata["phase2_traffic_ratios"]

    # # Start with Phase 1 ending inventory
    inventory = phase1_metadata["final_inventory"].copy()

    jobs = phase1_metadata["phase2_job_list"]
    job_id = phase1_metadata["last_job_id"]

    min_inventory = phase1_metadata["phase2_min_inventory"]
    transition_jobs = generate_transition_jobs(
        inventory, min_inventory
    )
    
    for job in transition_jobs:
        job["job_id"] = job_id
        job_id += 1

    # Assign timestamps using Poisson arrival process, offset by Phase 1 duration
    # Lambda (rate) = jobs per second
    lambda_rate = phase2_jobs_per_hour / 3600.0

    current_time = 0.0
    phase2_jobs = []
    for job in transition_jobs + jobs:
        # Generate inter-arrival time from exponential distribution
        inter_arrival = random.expovariate(lambda_rate)
        current_time += inter_arrival

        # Stop if we exceed phase duration
        if current_time > phase_duration_seconds:
            break

        # Add Phase 1 duration to offset into Phase 2 (after transitions)
        job["timestamp"] = phase1_duration_seconds + int(current_time)
        job["job_id"] = f"P2-{job['job_id']:06d}"
        job["is_transition"] = job.get("is_transition", False)
        phase2_jobs.append(job)
        inventory[job["source"]] -= 1
        inventory[job["dest"]] += 1

    # Prepare metadata
    metadata = {
        "transition_count": len(transition_jobs),
        "initial_inventory": phase1_metadata["final_inventory"].copy(),  # At start of Phase 2 (after Phase 1)
        "final_inventory": inventory.copy(),  # At end of Phase 2
        "total_carriers": phase1_metadata["total_carriers"],  # Same as Phase 1
        "phase2_jobs_generated": [],
    }

    return phase2_jobs, original_ratios, traffic_ratios, metadata


def write_jobs_csv(jobs: List[Dict], filepath: str):
    """Write jobs to CSV file"""
    with open(filepath, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["JobID", "SourceStockerID", "DestStockerID", "RequestTime"])

        for job in sorted(jobs, key=lambda x: x["timestamp"]):
            writer.writerow(
                [job["job_id"], job["source"], job["dest"], job["timestamp"]]
            )


def generate_summary(
    config: dict,
    phase1_jobs: List[Dict],
    phase2_jobs: List[Dict],
    original_ratios: Dict[Tuple[str, str], float],
    balanced_ratios: Dict[Tuple[str, str], float],
    phase1_metadata: Dict,
    phase2_metadata: Dict,
) -> str:
    """Generate test summary report with inventory tracking"""
    stockers = config["stockers"]

    # Count jobs per pair for each phase (excluding transitions)
    def count_pairs(jobs):
        counts = {}
        for job in jobs:
            if not job.get("is_transition", False):
                pair = (job["source"], job["dest"])
                counts[pair] = counts.get(pair, 0) + 1
        return counts

    phase1_counts = count_pairs(phase1_jobs)
    phase2_counts = count_pairs(phase2_jobs)

    summary = []
    summary.append("=" * 80)
    summary.append("MCS STRESS TEST SUMMARY")
    summary.append("=" * 80)
    summary.append("")
    summary.append(f"Test Duration: {config['test_duration_hours']} hours")
    summary.append(f"Phase 1 Duration: {config['phase1_duration_hours']} hours")
    summary.append(f"Phase 2 Duration: {config['phase2_duration_hours']} hours")
    summary.append("")

    # Carrier Requirements
    summary.append("CARRIER REQUIREMENTS")
    summary.append("-" * 80)
    summary.append(f"Total Carriers Needed: {phase1_metadata['total_carriers']}")
    summary.append("")
    summary.append("Initial Carrier Placement (Phase 1 Start):")
    for stocker in stockers:
        count = phase1_metadata["initial_inventory"].get(stocker, 0)
        if count > 0:
            summary.append(f"  {stocker}: {count} carriers")
    summary.append("")
    summary.append("Carrier Distribution at Phase Transitions:")
    summary.append(f"  Phase 1 End: {list(phase1_metadata['final_inventory'].items())}")
    summary.append(f"  Phase 2 End: {list(phase2_metadata['final_inventory'].items())}")
    summary.append("")

    summary.append("PHASE 1 - ROUND-ROBIN ISOLATED PAIR TESTING")
    summary.append("-" * 80)
    summary.append(f"Total Jobs: {len(phase1_jobs)}")
    summary.append(
        f"Average Rate: {len(phase1_jobs) / config['phase1_duration_hours']:.1f} jobs/hour"
    )
    summary.append("")
    summary.append(
        "Testing Strategy: Each unique stocker pair tested in isolation (sequentially)"
    )
    summary.append(
        "This avoids OHV bottleneck and tests maximum stocker I/O throughput"
    )
    summary.append("")

    # Generate round-robin schedule using actual block execution order
    block_inventory_states = phase1_metadata["block_inventory_states"]
    phase_duration_seconds = config["phase1_duration_hours"] * 3600
    time_per_pair = phase_duration_seconds / len(block_inventory_states)

    summary.append("Round-Robin Schedule:")
    summary.append(f"{'Block':<7} {'Time Range':<25} {'Pair':<25} {'Jobs':<10}")
    summary.append("-" * 80)

    for idx, block in enumerate(block_inventory_states):
        stocker_a, stocker_b = block["pair"]
        start_seconds = idx * time_per_pair
        end_seconds = (idx + 1) * time_per_pair

        # Format time as HH:MM:SS
        start_hours = int(start_seconds // 3600)
        start_mins = int((start_seconds % 3600) // 60)
        end_hours = int(end_seconds // 3600)
        end_mins = int((end_seconds % 3600) // 60)

        time_range = (
            f"{start_hours:02d}:{start_mins:02d} - {end_hours:02d}:{end_mins:02d}"
        )
        pair_name = f"{stocker_a} ↔ {stocker_b}"

        # Count jobs for this pair (both directions)
        job_count = phase1_counts.get((stocker_a, stocker_b), 0) + phase1_counts.get(
            (stocker_b, stocker_a), 0
        )

        summary.append(f"{idx + 1:<7} {time_range:<25} {pair_name:<25} {job_count:<10}")

    summary.append("")

    # Count production vs transition jobs
    p1_production = sum(1 for j in phase1_jobs if not j.get("is_transition", False))
    p1_transitions = phase1_metadata["transition_count"]

    summary.append(f"Production Jobs: {p1_production}")
    summary.append(f"Transition Moves: {p1_transitions} (between round-robin blocks)")
    summary.append(f"Total Jobs: {len(phase1_jobs)}")
    summary.append("")
    # summary.append("Job Distribution by Stocker Pair (Production Jobs Only):")
    # for (src, dst), count in sorted(phase1_counts.items()):
    #     percentage = (count / p1_production) * 100
    #     summary.append(f"  {src} -> {dst}: {count:4d} jobs ({percentage:5.2f}%)")
    # summary.append("")

    summary.append("PHASE 2 - PRODUCTION PATTERN SIMULATION")
    summary.append("-" * 80)

    # Count production vs transition jobs
    p2_production = sum(1 for j in phase2_jobs if not j.get("is_transition", False))
    p2_transitions = phase2_metadata["transition_count"]

    summary.append(f"Production Jobs: {p2_production}")
    summary.append(
        f"Transition Moves: {p2_transitions} (Phase 1→Phase 2 carrier redistribution)"
    )
    summary.append(f"Total Jobs: {len(phase2_jobs)}")
    summary.append(
        f"Average Rate: {p2_production / config['phase2_duration_hours']:.1f} jobs/hour"
    )
    summary.append("")
    summary.append("Job Distribution by Stocker Pair (Production Jobs Only):")
    for (src, dst), count in sorted(phase2_counts.items()):
        percentage = (count / p2_production) * 100
        summary.append(f"  {src} -> {dst}: {count:4d} jobs ({percentage:5.2f}%)")
    summary.append("")

    # Traffic matrix balancing analysis
    summary.append("TRAFFIC MATRIX BALANCING ANALYSIS")
    summary.append("-" * 80)
    summary.append("")

    # Calculate original flow balance
    summary.append("Original (Unbalanced) Traffic Ratios:")
    orig_row_sums = {s: 0 for s in stockers}
    orig_col_sums = {s: 0 for s in stockers}
    for (src, dst), value in original_ratios.items():
        orig_row_sums[src] += value
        orig_col_sums[dst] += value

    summary.append(f"{'Stocker':<10} {'Out':<10} {'In':<10} {'Balance':<10}")
    for stocker in stockers:
        out_flow = orig_row_sums[stocker]
        in_flow = orig_col_sums[stocker]
        balance = out_flow - in_flow
        summary.append(
            f"{stocker:<10} {out_flow:<10.1f} {in_flow:<10.1f} {balance:+10.1f}"
        )
    summary.append("")

    # Calculate balanced flow
    summary.append("Balanced Traffic Ratios (Applied to Phase 2):")
    bal_row_sums = {s: 0 for s in stockers}
    bal_col_sums = {s: 0 for s in stockers}
    for (src, dst), value in balanced_ratios.items():
        bal_row_sums[src] += value
        bal_col_sums[dst] += value

    summary.append(f"{'Stocker':<10} {'Out':<10} {'In':<10} {'Balance':<10}")
    for stocker in stockers:
        out_flow = bal_row_sums[stocker]
        in_flow = bal_col_sums[stocker]
        balance = out_flow - in_flow
        summary.append(
            f"{stocker:<10} {out_flow:<10.1f} {in_flow:<10.1f} {balance:+10.1f}"
        )
    summary.append("")

    # Show scaling factors
    summary.append("Relative Traffic Changes (Balanced / Original):")
    summary.append(
        f"{'From':<10} {'To':<10} {'Original':<12} {'Balanced':<12} {'Scale':<10}"
    )
    for src, dst in sorted(original_ratios.keys()):
        orig_val = original_ratios[(src, dst)]
        bal_val = balanced_ratios[(src, dst)]
        scale = bal_val / orig_val if orig_val > 0 else 0
        summary.append(
            f"{src:<10} {dst:<10} {orig_val:<12.2f} {bal_val:<12.2f} {scale:<10.3f}"
        )
    summary.append("")

    # Stocker utilization summary
    summary.append("STOCKER UTILIZATION (Total jobs touching each stocker)")
    summary.append("-" * 80)

    def stocker_utilization(jobs):
        util = {s: 0 for s in stockers}
        for job in jobs:
            util[job["source"]] += 1
            util[job["dest"]] += 1
        return util

    phase1_util = stocker_utilization(phase1_jobs)
    phase2_util = stocker_utilization(phase2_jobs)

    summary.append(f"{'Stocker':<10} {'Phase 1':<15} {'Phase 2':<15} {'Total':<15}")
    for stocker in stockers:
        p1 = phase1_util[stocker]
        p2 = phase2_util[stocker]
        total = p1 + p2
        summary.append(f"{stocker:<10} {p1:<15} {p2:<15} {total:<15}")

    summary.append("")
    summary.append("=" * 80)
    summary.append(
        f"Output Files: {config['output_files']['phase1']}, {config['output_files']['phase2']}"
    )
    summary.append("=" * 80)

    return "\n".join(summary)


def main():
    """Main execution"""
    # Set random seed for reproducibility
    random.seed(42)

    # Load configuration
    config = load_config()

    print("Generating Phase 1 jobs (Round-Robin Isolated Pair Testing)...")
    phase1_jobs, phase1_metadata = generate_phase1_jobs(config)
    write_jobs_csv(phase1_jobs, config["output_files"]["phase1"])
    print(f"  Generated {len(phase1_jobs)} jobs -> {config['output_files']['phase1']}")
    print(f"  Includes {phase1_metadata['transition_count']} transition moves")
    print(f"  Total carriers needed: {phase1_metadata['total_carriers']}")

    print("\nGenerating Phase 2 jobs (Production Pattern Simulation)...")
    phase2_jobs, original_ratios, balanced_ratios, phase2_metadata = (
        generate_phase2_jobs(config, phase1_metadata)
    )
    write_jobs_csv(phase2_jobs, config["output_files"]["phase2"])
    print(f"  Generated {len(phase2_jobs)} jobs -> {config['output_files']['phase2']}")

    print("\nGenerating summary report...")
    summary = generate_summary(
        config,
        phase1_jobs,
        phase2_jobs,
        original_ratios,
        balanced_ratios,
        phase1_metadata,
        phase2_metadata,
    )
    with open(config["output_files"]["summary"], "w") as f:
        f.write(summary)
    print(f"  Summary saved to {config['output_files']['summary']}")

    print("\n" + summary)
    print("\nTest sequence generation complete!")


if __name__ == "__main__":
    main()
