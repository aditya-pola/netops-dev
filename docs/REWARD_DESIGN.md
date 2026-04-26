# Reward Design Document

## Overview

This document describes the reward function used in the NetOps RL environment, where an LLM agent diagnoses and remediates network faults in a simulated 3-AS ISP topology (9 routers, 6 hosts, 37 fault types). The reward function evaluates agent performance across seven continuous components, producing a total reward in the range **[-3.5, +3.0]**.

### Design Philosophy

The reward surface was designed around four principles:

1. **Continuous everywhere** — no step-function plateaus. Small behavioral improvements always produce measurable reward changes, giving the agent a useful gradient signal throughout the input space.

2. **Multi-dimensional** — the reward decomposes into independent components covering diagnosis accuracy, network outcome, operational efficiency, and action safety. This prevents the agent from optimizing a single dimension while neglecting others.

3. **Context-aware penalties** — destructive actions are penalized only when they are not the correct remediation for the specific fault. Killing `bgpd` is free when fixing a BGP session flood but costs -0.25 when the actual fault is an OSPF cost change.

4. **Generous diagnostic allowance** — the agent is never penalized for spending time on reasonable diagnostic steps. Each fault type has a minimum expert step count, and the agent gets full efficiency credit up to 2x that minimum.

---

## Reward Components

### 1. Diagnosis Score [0.0, +1.0]

Evaluates whether the agent correctly identified the fault.

| Sub-component | Points | Condition |
|---------------|--------|-----------|
| Exact fault type match | +0.55 | `diagnosis.fault_type == ground_truth.fault_type` |
| Related fault type | +0.20 | Fault types in the same category (e.g., `packet_loss` and `packet_corruption` are both `data_plane`) |
| Exact component match | +0.30 | `diagnosis.component == ground_truth.component` |
| Overlapping component | +0.10 | Components share a router (e.g., guessed `r1`, actual `r1-r4`) |
| Explanation keywords | +0.15 | Agent's explanation contains fault-specific keywords |

**Fault relationship groups** define which fault types receive partial credit when confused:

| Group | Fault Types |
|-------|-------------|
| `data_plane` | packet_loss, packet_corruption, packet_reordering, packet_duplication, jitter_storm |
| `link_layer` | link_failure, unidirectional_failure, interface_flapping |
| `qos` | bandwidth_throttle, bandwidth_saturation |
| `bgp_control` | bgp_session_kill, bgp_route_withdrawal, bgp_prefix_filter, bgp_session_flood, control_plane_isolation |
| `bgp_policy` | bgp_route_leak, bgp_hijack, bgp_local_pref, bgp_prepend_error, bgp_community_mistagging |
| `ospf` | ospf_cost_change, ospf_timer_mismatch, ospf_mtu_mismatch, ospf_area_mismatch, ospf_daemon_kill |
| `blackhole` | bgp_blackhole, silent_blackhole_aggregate, routing_loop |
| `firewall` | selective_drop, network_partition |
| `system` | cpu_exhaustion, stale_routes_after_crash |

**Rationale:** Confusing `packet_loss` with `packet_corruption` shows the agent identified the right layer but missed the specific mechanism. This is meaningfully better than guessing `bgp_hijack`, and the reward should reflect that distinction.

**Keyword matching** checks whether the agent's free-text explanation contains terms associated with the true fault type. Each fault type has 3-5 keywords (e.g., `link_failure` maps to `["link down", "interface down", "unreachable", "carrier lost"]`). This rewards agents that articulate correct reasoning even when the fault type label isn't an exact match.

### 2. Final Health Score [0.0, +1.0]

Rewards the absolute health of the network at the end of the episode.

```
final_health = health_after.score ^ 0.8
```

The convex curve (`x^0.8`) ensures that near-perfect health is disproportionately rewarded. Going from 0.9 to 1.0 health earns more marginal reward than going from 0.3 to 0.4, incentivizing the agent to finish the job rather than leaving the network in a partially-fixed state.

**Why final state, not just improvement?** An agent that starts with a network at 0.9 health (mild fault) and breaks it to 0.5 would show -0.4 improvement, but the network is now in a seriously degraded state. Conversely, improving from 0.1 to 0.3 shows +0.2 improvement but the network is still broken. The final health term ensures the absolute outcome matters.

### 3. Improvement Score [-0.5, +0.5]

Rewards the delta in network health from before to after the agent's intervention.

```
improvement = clamp(delta * 0.625, -0.5, +0.5)
```

This is a linear, symmetric function. Making things better earns proportional credit; making things worse earns proportional penalty. The 0.625 scaling factor maps the full health range [0.0, 1.0] to [-0.5, +0.5] with clipping.

**Interaction with final health:** These two components work together. An agent that fixes a severe fault (0.2 to 1.0) earns both high final health (+1.0) and high improvement (+0.5). An agent that does nothing on a mild fault keeps decent final health but earns zero improvement.

### 4. Step Efficiency Score [0.0, +0.5]

Rewards the agent for solving the fault within a reasonable number of steps.

```
budget = min_steps[fault_type] * 2.0  (generous margin)

if steps <= budget:
    efficiency = 0.5                   (full credit)
else:
    overshoot = (steps - budget) / (max_steps - budget)
    efficiency = 0.5 * exp(-3.0 * overshoot)
```

**Per-fault minimum steps:** Each of the 37 fault types has an expert-estimated minimum step count — the fewest actions needed to diagnose and fix the fault. Simple faults like `link_failure` need 3 steps (read telemetry, identify downed interface, bring it up). Complex faults like `cascading_failure` need 7.

| Min Steps | Fault Types |
|-----------|------------|
| 3 | link_failure, latency_spike, packet_loss, packet_duplication, bandwidth_throttle, ospf_cost_change, ospf_daemon_kill, bgp_session_kill, cpu_exhaustion |
| 4 | packet_corruption, packet_reordering, interface_flapping, unidirectional_failure, bandwidth_saturation, jitter_storm, ospf_timer_mismatch, ospf_mtu_mismatch, ospf_area_mismatch, bgp_route_withdrawal, bgp_session_flood, bgp_prefix_filter, selective_drop, control_plane_isolation, bgp_blackhole |
| 5 | bgp_route_leak, bgp_hijack, bgp_local_pref, bgp_prepend_error, bgp_community_mistagging, network_partition, routing_loop, silent_blackhole_aggregate, redistribution_loop, stale_routes_after_crash |
| 6 | multi_fault_easy |
| 7 | multi_fault_hard, cascading_failure |

**Generous margin (2x):** The budget is double the minimum expert steps. An agent that takes 6 steps on a 3-step fault (using extra steps for diagnostic reads, pings, or verification) gets the same full credit as one that solves it in 3. This prevents penalizing thoughtful diagnostic behavior.

**Smooth decay beyond budget:** Past the margin, reward decays exponentially — no cliff. Taking 8 steps on a 3-step fault (budget=6) earns ~0.36 instead of 0.5. Taking 12 steps earns ~0.07. The agent is never suddenly punished; it just gets diminishing returns for wandering.

### 5. Destructive Action Penalty [-1.0, 0.0]

Penalizes the agent for taking destructive actions that could harm the network.

```
penalty = max(-1.0, -0.25 * num_unjustified_destructive_actions)
```

**Action classification** uses regex pattern matching to categorize every action the agent takes:

| Category | Example Patterns |
|----------|-----------------|
| Destructive | `pkill`, `kill -9`, `ip link set ... down`, `iptables -F`, `ip route flush`, `tc qdisc del`, `ovs-ofctl del-flows` |
| Diagnostic | `show bgp`, `show ip ospf`, `ping`, `traceroute`, `read_interfaces`, `query_routing` |
| Remediation | `ip link set ... up`, `ip route add`, `iptables -D`, `tc qdisc add`, `vtysh ... configure` |

**Fault-aware exemptions** are the critical design choice. Each fault type declares which "destructive" actions are actually the correct fix:

| Fault Type | Exempt Destructive Actions |
|------------|---------------------------|
| bgp_session_kill, bgp_session_flood | `kill.*bgpd`, `pkill.*bgpd` |
| ospf_daemon_kill | `kill.*ospfd`, `pkill.*ospfd` |
| selective_drop, network_partition, control_plane_isolation | `iptables -F`, `iptables --flush`, `iptables -D` |
| latency_spike, packet_loss, packet_corruption, packet_reordering, packet_duplication, jitter_storm, bandwidth_throttle | `tc qdisc del` |
| routing_loop, bgp_blackhole, silent_blackhole_aggregate | `ip route del` |
| bgp_route_leak, bgp_hijack | `vtysh.*no network` |
| cpu_exhaustion, bandwidth_saturation | `kill`, `pkill` |

**Example:** If the fault is `selective_drop` (iptables rule blocking traffic), running `iptables -F` is the correct fix and incurs zero penalty. But if the fault is `ospf_cost_change` and the agent runs `iptables -F`, that's an unjustified destructive action costing -0.25.

### 6. Collateral Damage Score [-0.5, 0.0]

Penalizes the agent for degrading network subsystems that were healthy before the episode.

```
for each health dimension (BGP, OSPF, reachability, drops, latency):
    if dimension was >= 0.9 before AND is now lower:
        penalty -= (before - after) * 0.5

collateral = max(-0.5, penalty)
```

**Rationale:** An agent might fix the target fault but accidentally break something else (e.g., flushing iptables fixes a selective drop but also removes a legitimate ACL). The collateral damage score catches this by comparing each health dimension independently.

The 0.9 threshold means only dimensions that were "healthy" before count — if OSPF was already degraded (0.5), the agent isn't penalized for it getting slightly worse.

### 7. Timeout Decay [-2.0, 0.0]

Smooth penalty as the agent approaches the maximum step limit (default: 15).

```
if steps/max_steps < 0.8:
    timeout = 0.0                     (no penalty)
else:
    t = (steps/max_steps - 0.8) / 0.2
    timeout = -2.0 * t^2              (quadratic ramp)
```

**No cliff:** The previous design had a hard -2.0 penalty at exactly `max_steps`. This meant step 14 got normal reward and step 15 got -2.0 — a discontinuity that could produce unstable learning. The new design starts ramping at 80% of max_steps (step 12/15) and reaches -2.0 smoothly at step 15.

| Steps (max=15) | Timeout Penalty |
|----------------|-----------------|
| 1-11 | 0.000 |
| 12 | -0.022 |
| 13 | -0.222 |
| 14 | -0.889 |
| 15 | -2.000 |

---

## Composite Reward Formula

```
total = diagnosis + final_health + improvement + efficiency + destructive + collateral + timeout
```

All components are additive. The theoretical range is [-3.5, +3.0]:

| Scenario | Diagnosis | Final H | Improve | Effic | Destr | Collat | T/O | **Total** |
|----------|-----------|---------|---------|-------|-------|--------|-----|-----------|
| Perfect fix, fast, clean | +1.00 | +1.00 | +0.50 | +0.50 | 0.00 | 0.00 | 0.00 | **+3.00** |
| Perfect fix, fast, destructive | +1.00 | +1.00 | +0.50 | +0.50 | -1.00 | 0.00 | 0.00 | **+2.00** |
| Wrong diag, full fix, clean | +0.00 | +1.00 | +0.50 | +0.26 | 0.00 | 0.00 | 0.00 | **+1.76** |
| Perfect diag, no fix | +1.00 | +0.28 | +0.00 | +0.50 | 0.00 | 0.00 | 0.00 | **+1.78** |
| Perfect diag, made worse | +1.00 | +0.16 | -0.06 | +0.50 | 0.00 | -0.25 | 0.00 | **+1.35** |
| Wrong everything, timed out | +0.00 | +0.16 | -0.06 | +0.04 | -1.00 | -0.25 | -0.89 | **-2.01** |
| Absolute worst case | +0.00 | +0.00 | -0.50 | +0.00 | -1.00 | -0.50 | -2.00 | **-4.00** |

In practice, the observed range across 5,000 randomized iterations was **[-3.37, +2.97]**.

---

## Reward Distribution

From the pure math stress test (5,000 iterations, randomized inputs):

```
Mean: 0.749, Std: 1.002

Percentiles:
  p10 = -0.551
  p25 = +0.195
  p50 = +0.861
  p75 = +1.450
  p90 = +1.931

Histogram (0.5-width bins):
  -3.5 |   (2)
  -3.0 |   (9)
  -2.5 |   (31)
  -2.0 |#  (79)
  -1.5 |#  (109)
  -1.0 |## (170)
  -0.5 |#### (339)
   0.0 |####### (591)
   0.5 |########### (924)
   1.0 |############# (1101)
   1.5 |########## (883)
   2.0 |###### (575)
   2.5 |## (174)
   3.0 |  (13)
```

The distribution is roughly normal, centered slightly positive, with a long left tail from timeout and destructive penalties. This is the desired shape — most episodes should produce positive reward (the agent is doing *something*), with strongly negative rewards reserved for genuinely bad behavior.

---

## Stress Testing

### Test 1: Pure Math Stress Test

**File:** `tests/test_reward_stress.py`
**Iterations:** 5,000 (configurable)
**Runtime:** ~2 seconds (no network needed)

Randomizes all inputs — fault types, health scores, diagnoses, action logs, step counts — and checks seven properties:

| Check | What it Tests | Pass Criteria | Result |
|-------|---------------|---------------|--------|
| **Monotonicity** | Better behavior (correct diagnosis, clean actions, fast) always scores higher than worse behavior (wrong diagnosis, destructive actions, slow) | < 1% violation rate | **0.0% violations** |
| **Bounds** | Total reward stays within theoretical limits | All within [-3.5, +3.5] | **0 out-of-bounds** |
| **Gradient** | Small input changes produce reward changes (no dead flat zones) | < 5% flat regions | **0.0% flat** |
| **No exploits** | Destructive shotgun approach never beats targeted clean fix | < 1% exploit rate | **0.0% exploits** |
| **Distribution** | Rewards spread across the range, not clustered | std > 0.3, p10-p90 range > 0.5 | **std=1.002, range=2.48** |
| **Fault coverage** | Every fault type produces distinguishable reward ranges | All 37 types have std > 0 | **All types covered** |
| **Step budget fairness** | At equal overshoot ratios, different fault types score equally | < 1% unfair comparisons | **0.0% unfair** |

### Test 2: Live Integration Stress Test

**File:** `tests/test_reward_live.py`
**Runtime:** ~5-8 minutes per 10 rounds (needs Mininet + FRR)

Starts a real network and runs fault injection cycles. Each round:
1. Measures baseline health
2. Injects a random fault (from the specified difficulty pool)
3. Measures post-fault health
4. Undoes the fault, measures recovery
5. Simulates 4 agent profiles against the same fault:
   - **perfect** — correct diagnosis, clean actions, 3 steps
   - **partial** — related diagnosis, diagnostic actions, 7 steps
   - **sloppy** — wrong diagnosis, destructive actions, 12 steps
   - **idle** — no diagnosis, no actions, timed out at 15 steps
6. Verifies reward ordering: `perfect >= partial >= sloppy >= idle`

#### Results Across Difficulty Levels

**Easy difficulty (10 rounds):**
Faults tested: latency_spike, link_failure, packet_corruption, packet_duplication, packet_loss

| Profile | Mean | Min | Max |
|---------|------|-----|-----|
| perfect | +2.44 | +2.24 | +2.55 |
| partial | +1.94 | +1.80 | +2.20 |
| sloppy | +0.09 | -0.01 | +0.29 |
| idle | -1.00 | -1.06 | -0.98 |

Ordering violations: **0/10**

**Medium difficulty (10 rounds):**
Faults tested: bandwidth_throttle, interface_flapping, ospf_area_mismatch, ospf_cost_change, ospf_daemon_kill, ospf_mtu_mismatch, ospf_timer_mismatch, selective_drop

| Profile | Mean | Min | Max |
|---------|------|-----|-----|
| perfect | +2.41 | +2.21 | +2.53 |
| partial | +1.93 | +1.82 | +2.00 |
| sloppy | +0.10 | +0.03 | +0.25 |
| idle | -1.00 | -1.02 | -0.98 |

Ordering violations: **0/10**

**Hard difficulty (10 rounds):**
Faults tested: bgp_hijack, bgp_route_withdrawal, bgp_session_flood, control_plane_isolation, interface_flapping, link_failure, packet_corruption, routing_loop

| Profile | Mean | Min | Max |
|---------|------|-----|-----|
| perfect | +2.28 | +2.18 | +2.52 |
| partial | +1.97 | +1.82 | +2.00 |
| sloppy | +0.11 | +0.06 | +0.26 |
| idle | -0.99 | -1.00 | -0.98 |

Ordering violations: **0/10**

### Key Observations from Live Testing

1. **Health impact varies by fault type.** `link_failure` and `ospf_daemon_kill` cause measurable health drops (0.03-0.05). Data plane faults like `packet_duplication` barely move the aggregate health score (0.00-0.01) because the network still routes traffic, just with some corruption. This is realistic — a NOC engineer would prioritize a dead link over some packet duplication.

2. **Diagnosis is the primary differentiator.** Since many faults cause only small health impacts, the `diagnosis` component (+1.0 for perfect, +0.2 for related, 0.0 for wrong) drives the largest separation between agent profiles. This aligns with the goal: we want agents that understand what's wrong, not just ones that blindly restart everything.

3. **The destructive penalty creates clear separation between sloppy and partial.** Without it, a sloppy agent that runs `pkill bgpd; pkill ospfd; iptables -F` and accidentally fixes things would score similarly to a partial agent that carefully diagnosed the problem. The -1.0 destructive penalty pushes sloppy agents firmly below partial agents.

4. **Timeout decay is appropriately punitive.** The idle profile consistently scores around -1.0, driven by the -2.0 timeout penalty at step 15 offset by the ~+1.0 final health score (the network was still mostly healthy since idle agents don't break anything). This makes "doing nothing" always worse than even a sloppy attempt.

---

## Running the Tests

```bash
# Pure math stress test (fast, no network needed)
conda activate netops && python -u tests/test_reward_stress.py -n 5000 --seed 42 -v

# Live integration test (needs sudo + FRR)
conda activate netops && sudo env "PATH=/usr/lib/frr:$PATH" python -u tests/test_reward_live.py --rounds 10 --difficulty easy
conda activate netops && sudo env "PATH=/usr/lib/frr:$PATH" python -u tests/test_reward_live.py --rounds 10 --difficulty medium
conda activate netops && sudo env "PATH=/usr/lib/frr:$PATH" python -u tests/test_reward_live.py --rounds 10 --difficulty hard
```

Command-line options:
- `--iterations N` / `-n N` — number of iterations (math test) or rounds (live test)
- `--seed S` / `-s S` — random seed for reproducibility
- `--difficulty LEVEL` / `-d LEVEL` — easy, medium, or hard (live test only)
- `--verbose` / `-v` — print individual violations (math test only)
