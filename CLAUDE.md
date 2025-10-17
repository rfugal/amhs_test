# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is an **MCS (Material Control System) Stress Test Generator** for semiconductor fab AMHS (Automated Material Handling Systems). It generates realistic 24-hour test sequences for validating stocker-to-stocker carrier movement in a closed-loop system with limited carriers and OHVs (Overhead Vehicles).

The generator creates two distinct test phases:
- **Phase 1 (12 hrs)**: Round-robin isolated pair testing - tests maximum throughput for each stocker pair individually
- **Phase 2 (12 hrs)**: Production pattern simulation - tests realistic traffic patterns based on actual fab data

## Running the Generator

```bash
# Generate test sequences
python generate_mcs_test.py

# Output files:
# - phase1_jobs.csv: Phase 1 job sequence (round-robin pairs)
# - phase2_jobs.csv: Phase 2 job sequence (production pattern)
# - test_summary.txt: Comprehensive test analysis and statistics
```

The generator reads:
- `config.json`: Test parameters (durations, job rates, OHV count, stockers)
- `traffic_ratios.csv`: 5×5 matrix of production traffic weights (rows=source, cols=destination)

## Core Architecture

### Critical Constraint: Closed-Loop Carrier System
This system has **no external carrier sources**. All carriers exist in a fixed pool and move between stockers. The entire architecture is built around this constraint:

1. **Inventory Management**: Every job sequence requires calculating minimum starting inventory to ensure no stocker ever runs out of carriers during execution
2. **Traffic Balancing**: Production patterns are asymmetric (more A→B than B→A), causing carrier accumulation. Must balance traffic matrix to ensure `inbound_flow = outbound_flow` for each stocker
3. **Transition Jobs**: When switching test scenarios (between round-robin blocks or phases), carriers must be repositioned to match new requirements

### Two-Phase Testing Strategy

**Phase 1: Round-Robin Isolated Pair Testing**
- **Why**: With only 13 OHVs, testing all 10 stocker pairs simultaneously creates severe congestion
- **How**: Test each unique pair sequentially in dedicated time blocks (1.2 hours each)
- **Benefit**: Tests maximum stocker I/O throughput without OHV bottleneck
- **Implementation**:
  - Generate 10 unique bidirectional pairs from 5 stockers
  - Each pair gets balanced bidirectional traffic (A→B and B→A)
  - Blocks are chained to minimize carrier repositioning (shared stockers)
  - Job rate: 200 jobs/hour (configurable via `phase1_jobs_per_hour`)

**Phase 2: Production Pattern Simulation**
- **Why**: Test realistic fab traffic patterns under OHV capacity constraints
- **How**: Weighted job distribution based on balanced production traffic matrix
- **Benefit**: Validates system behavior under actual production conditions
- **Implementation**:
  - Job rate: `ohv_count × ohv_moves_per_hour` (e.g., 13 OHVs × 30 moves/hr = 390 jobs/hr)
  - All stockers active simultaneously (unlike Phase 1's isolation)
  - Uses pre-balanced traffic matrix from Phase 1 calculation

### Key Algorithms

**1. Iterative Proportional Fitting (RAS Algorithm)** - `balance_traffic_matrix()`
- Balances asymmetric traffic to prevent carrier accumulation
- Preserves relative traffic patterns (if route X is 2× route Y, stays 2×)
- Uses square root scaling for stable convergence: `scale_factor = (target/current)^0.5`
- Iterates row scaling (outbound) and column scaling (inbound) until convergence
- Critical for Phase 2 sustainability in closed-loop system

**2. Minimum Inventory Calculation** - `calculate_starting_inventory()`
- Simulates job sequence starting with 0 carriers at each stocker
- Tracks minimum inventory seen (can go negative during simulation)
- If minimum = -5, need at least 5 carriers at start
- Adds safety buffer: `ohv_count // 2` for Phase 1, `1.2 × (ohv_count / stocker_count)` for Phase 2
- Ensures no stocker ever runs out during execution

**3. Block Chaining Optimization** - `sort_blocks_by_chaining()`
- Orders round-robin blocks to minimize transition moves
- Greedy algorithm: start with highest-demand block, chain blocks sharing stockers
- Example: A↔B → A↔C → C↔D (shares A, then C) vs random order
- Significantly reduces carrier repositioning overhead

**4. Poisson Arrival Process** - Job timestamp assignment
- Jobs use exponential inter-arrival times: `random.expovariate(lambda_rate)`
- Lambda (λ) = jobs_per_hour / 3600 (converts to jobs/second)
- Creates realistic traffic variability (bursts and gaps) vs uniform spacing
- More stressful than uniform timing - tests system under realistic conditions

**5. Transition Job Generation** - `generate_transition_jobs()`
- Repositions carriers between test scenarios
- Identifies excess sources (current > target) and needy destinations (target > current)
- Generates moves to balance inventory, then shuffles for random ordering
- Mixed with production jobs using Poisson timing

### Data Flow

```
config.json + traffic_ratios.csv
    ↓
load_config() + load_traffic_ratios()
    ↓
balance_traffic_matrix() ← RAS algorithm ensures sustainability
    ↓
generate_phase1_jobs():
    1. Generate 10 unique pairs
    2. Create bidirectional jobs for each pair
    3. Calculate minimum inventory per block
    4. Pre-calculate Phase 2 requirements (ensure enough total carriers)
    5. Chain blocks by shared stockers
    6. Generate transitions + assign Poisson timestamps
    ↓
generate_phase2_jobs():
    1. Use pre-balanced traffic from Phase 1
    2. Generate transition from Phase 1 ending inventory
    3. Weighted distribution based on balanced ratios
    4. Assign Poisson timestamps (offset by 12 hours)
    ↓
write_jobs_csv() → phase1_jobs.csv, phase2_jobs.csv
generate_summary() → test_summary.txt
```

## Configuration Details

**config.json structure:**
```json
{
  "stockers": ["STKR31N", "STKR33N", "STKR34N", "STKR35S", "STKR35N"],
  "phase1_jobs_per_hour": 200,           // Direct control of Phase 1 rate
  "ohv_count": 14,                        // Number of overhead vehicles
  "ohv_moves_per_hour": 25,               // Average moves per OHV
  "phase1_duration_hours": 12,            // Can adjust phase split
  "phase2_duration_hours": 12,
  "traffic_ratios_file": "traffic_ratios.csv",
  "output_files": {
    "phase1": "phase1_jobs.csv",
    "phase2": "phase2_jobs.csv",
    "summary": "test_summary.txt"
  }
}
```

**Key relationships:**
- Phase 2 job rate = `ohv_count × ohv_moves_per_hour` (automatically calculated)
- Round-robin time per pair = `phase1_duration_hours / 10` (for 5 stockers)
- Total carriers needed = max(Phase 1 requirements, Phase 2 requirements)

**traffic_ratios.csv format:**
- 5×5 matrix with stocker names as row/column headers
- Values are relative weights (not percentages or absolute counts)
- Diagonal should be 0 (no self-transfers)
- Asymmetric patterns are expected (will be balanced by RAS algorithm)

## Job ID Conventions

- **Phase 1 Production**: `P1-XXXX` (4-digit hex, e.g., P1-0001, P1-00ff)
- **Phase 1 Transitions**: `T1-XXXX` (4-digit hex)
- **Phase 2 All Jobs**: `P2-XXXXXX` (6-digit decimal, e.g., P2-000001)

## Output CSV Format

```csv
JobID,SourceStockerID,DestStockerID,RequestTime
P1-0001,STKR31N,STKR33N,15
P1-0002,STKR33N,STKR31N,42
T1-0012,STKR31N,STKR34N,4387
P2-000001,STKR35S,STKR31N,43215
```

- **RequestTime**: Seconds from test start (Phase 2 offset by Phase 1 duration)
- Jobs sorted chronologically by timestamp
- Transitions marked in job tracking (internal flag, not in CSV)

## Important Implementation Notes

### When Modifying Traffic Balancing
- The RAS algorithm convergence depends on moderate scaling (square root)
- Full correction (`scale_factor = target/current`) causes oscillation
- Tolerance of 0.001 is appropriate for relative imbalance detection
- Always verify balanced traffic shows ≈0 balance in test_summary.txt

### When Modifying Inventory Calculations
- Phase 1 buffer = `ohv_count // 2` (half of OHV count)
- Phase 2 buffer = `int(1 + 1.2 × (ohv_count / stocker_count))` (per-stocker average)
- Must call `generate_phase2_job_list()` during Phase 1 to ensure adequate total carriers
- Inventory tracking uses dict mutations - be careful with copies

### When Modifying Block Chaining
- First block is always highest carrier demand (ensures enough total carriers)
- Subsequent blocks prefer shared stockers, fallback to highest demand
- Chaining order affects transition count but not correctness
- Balance quality verified in summary report

### Random Seed
- Set to 42 in `main()` for reproducible test sequences
- Affects: Poisson timestamps, transition job shuffling, weighted distribution sampling
- Remove or change seed for different test sequences with same parameters

## Validation Checklist

When reviewing test_summary.txt before running test:
1. ✓ Balanced traffic shows all stockers with ≈0.0 balance
2. ✓ Total carriers is feasible for your system
3. ✓ Phase 1 blocks cover all 10 unique pairs
4. ✓ Job rates match expectations (Phase 1 ≈ config value, Phase 2 ≈ OHV capacity)
5. ✓ Initial carrier placement sums to total carriers
6. ✓ No stocker shows extreme carrier accumulation at phase transitions

## Reference Documentation

See `mcs_test_generator_v2_explained.ipynb` for comprehensive algorithm explanations, mathematical derivations, and step-by-step examples of:
- RAS balancing algorithm with convergence analysis
- Poisson arrival process demonstration
- Inventory calculation examples
- Block chaining optimization logic
- Complete code walkthrough with inline explanations
