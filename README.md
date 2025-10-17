# MCS Stress Test Generator for AMHS

A test sequence generator for semiconductor fab Automated Material Handling Systems (AMHS). Generates realistic 24-hour stress tests that validate stocker-to-stocker carrier movement in closed-loop systems with limited carriers and Overhead Vehicles (OHVs).

## Overview

This tool solves a critical challenge in fab automation testing: **how to stress-test a material handling system with a fixed pool of carriers moving between storage locations (stockers)**. Real production traffic patterns cause carriers to accumulate at some stockers and deplete at others, making sustained testing impossible without intelligent traffic balancing and carrier management.

### Key Features

- **Two-Phase Testing Strategy**
  - Phase 1: Round-robin isolated pair testing (tests maximum stocker throughput)
  - Phase 2: Production pattern simulation (tests realistic traffic patterns)

- **Intelligent Carrier Management**
  - Calculates minimum inventory requirements to prevent stockers from running out
  - Generates transition moves to reposition carriers between test scenarios
  - Ensures sustainable testing in closed-loop systems

- **Traffic Matrix Balancing**
  - Uses Iterative Proportional Fitting (RAS algorithm) to balance asymmetric production patterns
  - Preserves relative traffic weights while ensuring inbound = outbound for each stocker
  - Prevents carrier accumulation/depletion issues

- **Realistic Timing**
  - Poisson arrival process for random job inter-arrival times
  - Creates traffic bursts and gaps that stress the system realistically
  - More challenging than uniform job spacing

## Quick Start

### 1. Configure Your Test

Edit `config.json` with your system parameters:

```json
{
  "stockers": ["STKR31N", "STKR33N", "STKR34N", "STKR35S", "STKR35N"],
  "phase1_jobs_per_hour": 200,
  "ohv_count": 13,
  "ohv_moves_per_hour": 30,
  "phase1_duration_hours": 12,
  "phase2_duration_hours": 12,
  "traffic_ratios_file": "traffic_ratios.csv",
  "output_files": {
    "phase1": "phase1_jobs.csv",
    "phase2": "phase2_jobs.csv",
    "summary": "test_summary.txt"
  }
}
```

### 2. Provide Production Traffic Data

Create `traffic_ratios.csv` with your production traffic patterns (5×5 matrix):

```csv
,STKR31N,STKR33N,STKR34N,STKR35S,STKR35N
STKR31N,0,0,0,10.1,9.5
STKR33N,0,0,0,15.7,4.5
STKR34N,0,0,0,2.1,22.7
STKR35S,8.4,10.3,10.0,0,13.5
STKR35N,3.6,1.7,4.0,21.0,0
```

- Rows = source stockers
- Columns = destination stockers
- Values = relative traffic weights (not percentages)
- Diagonal = 0 (no self-transfers)
- Asymmetric patterns are OK (will be balanced automatically)

### 3. Generate Test Sequences

```bash
python generate_mcs_test.py
```

### 4. Review Outputs

**phase1_jobs.csv** - Phase 1 job sequence
```csv
JobID,SourceStockerID,DestStockerID,RequestTime
P1-0001,STKR31N,STKR33N,15
P1-0002,STKR33N,STKR31N,42
...
```

**phase2_jobs.csv** - Phase 2 job sequence
```csv
JobID,SourceStockerID,DestStockerID,RequestTime
P2-000001,STKR35S,STKR31N,43215
P2-000002,STKR31N,STKR35N,43227
...
```

**test_summary.txt** - Comprehensive test analysis
- Carrier requirements and placement
- Phase 1 round-robin schedule
- Phase 2 job distribution
- Traffic matrix balancing analysis
- Stocker utilization statistics

**⚠️ IMPORTANT**: Review `test_summary.txt` before running the test. Verify:
- Balanced traffic shows all stockers with ≈0.0 balance
- Total carrier count is feasible
- Job rates match expectations

## Understanding the Two Phases

### Phase 1: Round-Robin Isolated Pair Testing (12 hours)

**Goal**: Test maximum stocker I/O throughput without OHV congestion

**Strategy**:
- Tests each unique stocker pair individually in dedicated time blocks
- 5 stockers → 10 unique pairs → 1.2 hours per pair
- Each pair gets bidirectional traffic (A→B and B→A)
- Only 2 stockers active at a time (no OHV bottleneck)

**Example Schedule**:
```
Block 1 (00:00-01:12): STKR34N ↔ STKR35S  (240 jobs)
Block 2 (01:12-02:24): STKR31N ↔ STKR35S  (224 jobs)
Block 3 (02:24-03:36): STKR31N ↔ STKR33N  (240 jobs)
...
```

**Job Rate**: Configurable via `phase1_jobs_per_hour` (default: 200)

**Benefits**:
- Tests maximum stocker throughput capability
- Avoids OHV resource contention
- Systematic coverage of all pair combinations

### Phase 2: Production Pattern Simulation (12 hours)

**Goal**: Test realistic production traffic patterns under OHV capacity constraints

**Strategy**:
- All 5 stockers active simultaneously
- Weighted job distribution based on production traffic data
- Traffic matrix balanced to prevent carrier accumulation
- Job rate tied to OHV capacity

**Job Rate**: Automatically calculated as `ohv_count × ohv_moves_per_hour`
- Example: 13 OHVs × 30 moves/hr = 390 jobs/hr

**Benefits**:
- Validates system under actual production conditions
- Tests OHV coordination and routing
- Ensures sustainable operation with balanced traffic

## How It Works

### 1. Traffic Matrix Balancing

Production patterns are asymmetric (e.g., 20 moves A→B but only 8 moves B→A). In a closed-loop system, this causes B to accumulate carriers while A runs out.

**Solution**: RAS (Iterative Proportional Fitting) algorithm
- Adjusts traffic weights to ensure `inbound = outbound` for each stocker
- Preserves relative traffic patterns (if route X is 2× route Y, stays 2×)
- Iteratively scales rows (outbound) and columns (inbound) until convergence

**Example**:
```
Before balancing:
  STKR31N: Outbound=19.6, Inbound=12.0, Balance=-7.6 ❌

After balancing:
  STKR31N: Outbound=15.2, Inbound=15.2, Balance=0.0 ✓
```

### 2. Minimum Inventory Calculation

**Problem**: How many carriers do we need at each stocker at the start?

**Solution**: Simulate the job sequence and track minimum inventory
- Start with 0 carriers everywhere
- Execute each job (decrement source, increment destination)
- Track minimum seen at each stocker
- If minimum = -5, need at least 5 carriers at start
- Add safety buffer based on OHV count

**Example**:
```
Jobs: [A→B, A→B, B→A, A→B]
Simulation:
  After job 1: A=-1, B=+1  (min_A = -1)
  After job 2: A=-2, B=+2  (min_A = -2)
  After job 3: A=-1, B=+1
  After job 4: A=-2, B=+2

Result: Start with at least 2+buffer carriers at A
```

### 3. Poisson Arrival Process

Jobs don't arrive at perfectly uniform intervals. Real traffic has variability.

**Implementation**: Exponential inter-arrival times
- `lambda = jobs_per_hour / 3600` (rate in jobs/second)
- `inter_arrival_time = random.expovariate(lambda)`
- Creates realistic bursts and gaps

**Comparison**:
```
Uniform (boring):    0s, 18s, 36s, 54s, 72s, 90s
Poisson (realistic): 0s,  3s,  8s, 45s, 51s, 105s
                           ↑burst    ↑gap
```

### 4. Block Chaining Optimization

Round-robin blocks are ordered to minimize carrier repositioning.

**Algorithm**:
1. Start with block requiring most carriers
2. Chain subsequent blocks that share stockers with previous block
3. Among matches, pick highest carrier demand

**Example**:
```
Random order:    C↔D → A↔B → E↔F → ...
Chained order:   A↔B → A↔C → C↔D → ...
                    ↑shares A  ↑shares C
```

Fewer transition moves = more efficient testing

## Configuration Reference

### Core Parameters

| Parameter | Description | Example |
|-----------|-------------|---------|
| `stockers` | List of stocker IDs | `["STKR31N", "STKR33N", ...]` |
| `phase1_jobs_per_hour` | Phase 1 job rate (direct control) | `200` |
| `ohv_count` | Number of overhead vehicles | `13` |
| `ohv_moves_per_hour` | Average moves per OHV | `30` |
| `phase1_duration_hours` | Phase 1 duration | `12` |
| `phase2_duration_hours` | Phase 2 duration | `12` |

### Calculated Values

- **Phase 2 job rate** = `ohv_count × ohv_moves_per_hour` (e.g., 390 jobs/hr)
- **Time per pair** = `phase1_duration_hours / num_unique_pairs` (e.g., 1.2 hrs)
- **Total carriers** = max(Phase 1 needs, Phase 2 needs) + buffers

## Output File Formats

### Job CSV Files (phase1_jobs.csv, phase2_jobs.csv)

```csv
JobID,SourceStockerID,DestStockerID,RequestTime
P1-0001,STKR31N,STKR33N,15
P2-000001,STKR35S,STKR31N,43215
```

- **JobID**: Unique identifier (P1-XXXX = Phase 1, P2-XXXXXX = Phase 2)
- **RequestTime**: Seconds from test start
- Jobs sorted chronologically

### Summary Report (test_summary.txt)

Comprehensive analysis including:
1. **Test Configuration**: Durations, job rates
2. **Carrier Requirements**: Total needed, initial placement
3. **Phase 1 Details**: Round-robin schedule, job distribution
4. **Phase 2 Details**: Job distribution by pair
5. **Traffic Balancing Analysis**: Before/after balancing, scaling factors
6. **Stocker Utilization**: Jobs per stocker per phase

## Advanced Topics

### Modifying Phase Duration Split

Change the `phase1_duration_hours` and `phase2_duration_hours` for different testing priorities:

```json
# More emphasis on production patterns
"phase1_duration_hours": 8,
"phase2_duration_hours": 16

# Phase 2 only (production pattern testing)
"phase1_duration_hours": 0,
"phase2_duration_hours": 24
```

### Adjusting Safety Buffers

Edit `calculate_starting_inventory()` to modify carrier safety margins:
- Phase 1 buffer: `ohv_count // 2` (default: 6-7 carriers)
- Phase 2 buffer: `int(1 + 1.2 × (ohv_count / stocker_count))`

### Reproducibility

The generator uses `random.seed(42)` for deterministic output. Change or remove the seed in `main()` for different test sequences with the same parameters.

### Adding More Stockers

For N stockers:
- Unique pairs = N × (N-1) / 2
- Update `stockers` list in config.json
- Update traffic_ratios.csv to N×N matrix
- Time per pair automatically adjusts

## Troubleshooting

### "Stockers in traffic ratios file do not match config"
- Ensure stocker names in traffic_ratios.csv match config.json exactly
- Verify CSV has correct header row and column structure

### "Traffic matrix not converging"
- Check traffic_ratios.csv for extreme imbalances
- Verify no routes have zero traffic in both directions
- Increase `max_iterations` in `balance_traffic_matrix()`

### Excessive carrier requirements
- Review traffic_ratios.csv for unusually high values
- Adjust safety buffers in inventory calculations

### Phase 2 job rate unexpected
- Remember: Phase 2 rate = `ohv_count × ohv_moves_per_hour`
- This is automatic (not from config)
- Adjust `ohv_count` or `ohv_moves_per_hour` to change rate

## Documentation

- **CLAUDE.md** - Technical implementation guide for developers
- **mcs_test_generator_v2_explained.ipynb** - Comprehensive Jupyter notebook with:
  - Algorithm explanations with mathematical derivations
  - Step-by-step code walkthrough
  - Interactive examples and demonstrations
  - Architecture diagrams and decision rationales

## Requirements

- Python 3.6+
- Standard library only (no external dependencies)
- CSV-formatted production traffic data
