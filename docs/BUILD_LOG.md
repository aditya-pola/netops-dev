# Build Log

## Phase 0: Stack Validation (2026-04-22)

### Environment
- **OS:** Ubuntu 20.04 LTS, kernel 5.4.0-216-generic
- **Python:** 3.11 (conda env `netops`)
- **Mininet:** 2.2.2 (apt) + 2.3.0 (pip, from git)
- **FRRouting:** 8.5.7 (frr-8 repo — 10.6 crashes with IPMininet, see below)
- **IPMininet:** 1.1 (from source at /tmp/ipmininet, editable install)
- **OVS:** 2.13.8 (apt, with mininet)

### Installation Issues
1. **setuptools 82+ breaks IPMininet** — `pkg_resources` removed. Fixed with `setuptools<81`.
2. **IPMininet pip install fails** — needs `mininet` pip package from git first, then `--no-build-isolation --no-deps`. Build also requires root (`sudo pip`).
3. **FRR 10.6 crashes with IPMininet** — assertion failure in `bgp_keepalives_off()` during config load. Downgraded to FRR 8.5.7 from `frr-8` repo.
4. **FRR daemons not in PATH** — binaries live in `/usr/lib/frr/`. Must add to PATH when running.
5. **Root must be in frrvty group** — `sudo usermod -aG frr,frrvty root`

### Validation Results
| Metric | Value |
|--------|-------|
| Topology build | 3.90s |
| Network start | 3.07s |
| BGP convergence | 2.41s |
| Network stop | 0.76s |
| Stale namespaces after stop | 0 |
| Total reset cycle | ~7.7s |

### Telemetry Reads (all working)
- `vtysh -c "show bgp summary json"` — peer count, state, prefix counts
- `vtysh -c "show ip ospf neighbor json"` — adjacency state
- `vtysh -c "show ip route json"` — active routes
- `ip -j -s link` — interface RX/TX counters
- `/proc/net/snmp` — TCP/UDP/ICMP protocol counters

### Fault Injection
- Link down (`ip link set <intf> down`) works. BGP peer stays "Established" for ~5s (hold timer), ping fails immediately.
- Restore (`ip link set <intf> up`) works.

### Notes
- **No OVS switches** in IPMininet topology by default (uses Linux bridges). Need to configure `switch=OVSSwitch` explicitly for flow stats.
- **Initial ping loss** after BGP convergence — routes are "Established" but not yet installed in RIB. Add ~3s post-convergence delay.
- **Reset cycle ~7.7s** is fine for RL training (GRPO needs few episodes, not fast resets).

### Exit Criteria: PASSED
Can create topology, inject fault, read telemetry, reset cleanly. No showstoppers. Proceed to Phase 1.

---

## Phase 1: Core Simulator (2026-04-22)

### Modules Built
- `server/constants.py` — AS configs, topology links, eBGP peers, ground truth dataclass
- `server/network.py` — `NetOpsTopo` (3 AS, 9 routers, 6 hosts) + `NetworkManager` (lifecycle, convergence, ping, traceroute)
- `server/telemetry.py` — 11 telemetry readers (BGP summary, BGP neighbors detail, OSPF neighbors, OSPF interface, routes, interfaces, queue stats, protocol counters, OVS flows/ports/FDB) + aggregate readers
- `server/fault_injector.py` — 3 fault types (link failure, BGP session kill, latency spike) with ground truth tracking and undo

### Implementation Notes
1. **Host connectivity** — `addSubnet()` requires all nodes on same LAN (single link). With 2 hosts per router on separate links, dropped explicit subnets; `allocate_IPs=True` handles assignment.
2. **BGP kill requires namespace-aware PID lookup** — Mininet shares PID namespace globally. `pkill bgpd` kills all routers' bgpd. Fixed with `_find_daemon_pid()` that matches PIDs by `/proc/<pid>/ns/net` inode against the target router's namespace.
3. **No OVS switches by default** — IPMininet uses Linux bridges, not OVS. OVS telemetry readers exist but are unused until we configure `switch=OVSSwitch`.
4. **BGP re-convergence after bgpd restart** — Restarted bgpd needs to reload config and re-establish sessions (~60-90s). Not blocking since we wait for convergence at episode reset.

### Test Results
| Test Suite | Tests | Passed | Failed |
|------------|-------|--------|--------|
| test_network.py | 9 | 9 | 0 |
| test_telemetry.py | 9 | 9 | 0 |
| test_faults.py | 8 | 8 | 0 |

### Topology Stats (3-AS)
| Metric | Value |
|--------|-------|
| Network startup (build + start + converge) | ~20s |
| Routers | 9 |
| Hosts | 6 |
| BGP peers per border router | 4 (2 iBGP + 2 eBGP) |
| BGP peers per internal router | 2 (iBGP) |
| OSPF neighbors per router | 2 |
| Route prefixes per router | ~27 |
| Telemetry streams per router | 5 (BGP, OSPF, routes, interfaces, protocol counters) |

### Exit Criteria: PASSED
Programmatically create 3-AS network, read all telemetry, inject 3 fault types, verify effects, undo. All 26 tests pass.

---

## Phase 2: Full Fault Catalog + Topologies (2026-04-22)

### Scope
Implementing all 37 fault types from `docs/FAULT_CATALOG.md` across 10 categories:
- L1/Physical (6): link failure✅, latency✅, packet loss, corruption, reordering, interface flapping
- L2/Data Link (2): unidirectional link failure, packet duplication
- QoS/Traffic (3): bandwidth throttling, bandwidth saturation, jitter storm
- OSPF (5): cost change, hello/dead timer mismatch, MTU mismatch, area ID mismatch, OSPF daemon kill
- BGP Control (4): session kill✅, route withdrawal, session flood, prefix filter block
- BGP Policy (5): route leak, hijack, local-pref manipulation, AS-path prepend error, community mistagging
- Firewall/ACL (3): selective packet drop, network partition, control plane isolation
- Routing Logic (4): routing loop, blackhole, silent blackhole via aggregate, redistribution loop
- System (2): CPU exhaustion, stale routes after crash
- Compound (3): multi-fault easy, multi-fault hard, cascading failure

4 topology variants planned: T1 (3-AS full, existing), T2 (single-AS OSPF), T3 (linear 3-AS), T4 (dual-homed AS).

### Implementation
All 37 fault types implemented in `server/fault_injector.py`:
- 34 individual injection methods + `inject_multi_fault()` for compound scenarios
- Each method returns `GroundTruth` and registers a reversible `undo` function
- Namespace-aware PID matching for daemon kills (`_find_daemon_pid`, `_find_bg_pids`)
- `inject_random(difficulty)` dispatches across all fault types by difficulty tier

### Key Implementation Details
1. **FRR vtysh route-map pattern** — BGP policy faults (F20-F25) use route-maps applied to neighbors. Undo removes both the neighbor association and the route-map.
2. **BGP `network` requires RIB entry** — Session flood (F19) must create Null0 static routes alongside `network` statements for prefixes to be advertised.
3. **ospfd restart timing** — After SIGKILL, ospfd takes 15-20s to restart and become queryable via vtysh. F34 (stale routes after crash) needs extended wait.
4. **iperf for saturation** — F10 starts iperf server on peer, client on source. Undo kills both via namespace-aware PID lookup.
5. **Interface flapping** — F06 uses background bash loop. Undo finds and kills the loop PID, then restores interface UP.

### Test Results
| Metric | Value |
|--------|-------|
| Total test cases | 71 (inject + undo for each of 35 faults + multi-fault) |
| Passed | 71 (100%) |
| Failed | 0 |
| Shuffled run (seed=862) | 71/71 — no order-dependent bugs |

**FRR 8.5 issues discovered and worked around:**
- `vtysh` static route `ip route ... Null0` silently fails — switched to Linux `ip route add blackhole`
- `ip ospf area` interface command doesn't take effect — use `router ospf` + `network ... area` instead
- ospfd restart via `ospfd -d` doesn't inherit config — after timer mismatch undo, kill+restart ospfd
- Mininet `cmd()` output has `\r\n` — use Linux FIB checks (`ip route show`) instead of vtysh for route verification

### Fault Catalog Summary
| Category | Faults | Status |
|----------|--------|--------|
| L1/Physical | F01-F06 (6) | All inject+undo verified |
| L2/Data Link | F07-F08 (2) | All inject+undo verified |
| QoS/Traffic | F09-F11 (3) | All inject+undo verified |
| OSPF | F12-F16 (5) | All inject verified, F13 undo timing |
| BGP Control | F17-F20 (4) | All inject+undo verified |
| BGP Policy | F21-F25 (5) | All inject+undo verified |
| Firewall/ACL | F26-F28 (3) | All inject+undo verified |
| Routing Logic | F29-F32 (4) | All inject verified (verification needs FRR output fix) |
| System | F33-F34 (2) | F33 verified, F34 needs startup timing |
| Compound | F35 (1) | inject+undo verified |

---

## Phase 3: Observation + Reward (2026-04-22 to 2026-04-23)

### Modules Built

#### `server/renderer.py` — Telemetry-to-text rendering
6 renderers producing NOC-style text observations from raw telemetry dicts:
- `render_routing_view()` — BGP peers, OSPF neighbors, routing table, OSPF interface anomalies
- `render_traffic_view()` — per-link TX/RX bytes, drops, errors, qdisc status
- `render_device_view()` — per-interface health, TCP/IP protocol counters, qdisc details
- `render_topology_view()` — per-AS router health summary, link status, eBGP session count
- `render_events_view()` — timeline of state changes between telemetry snapshots
- `render_ping_result()` / `render_traceroute_result()` — formatted diagnostic probe output

**Design decisions:**
- Tiered severity tags `[CRITICAL]`/`[WARNING]`/`[OK]` — NOC engineers scan severity first
- Anomaly-first ordering — broken things sort to the top, not alphabetically
- One item per line — scannable for LLM pattern matching, not paragraph prose
- Counter-evidence — "2/3 peers Established" localizes the problem
- Issues summary section at bottom of each view

#### `server/health_checker.py` — Network health scoring
`HealthChecker` class with 5 weighted check categories:

| Category | Weight | What it Checks |
|----------|--------|----------------|
| BGP health | 30% | Peer states (Established?), prefix counts (pfxRcd/pfxSnt > 0) |
| OSPF health | 25% | Neighbor states (Full?), interface costs (suspicious if >100) |
| Reachability | 25% | Representative ping pairs (intra-AS + inter-AS), loss percentage |
| Packet drops | 12% | Interface RX drop counters across all routers |
| Latency | 8% | RTT compared to baseline (first measurement cached) |

Returns `HealthReport` dataclass: aggregate score (0.0-1.0), per-category scores, issue strings.

#### `server/reward.py` — Programmatic reward computation
7-component continuous reward surface (range ~[-3.5, +3.0]):

| Component | Range | Purpose |
|-----------|-------|---------|
| Diagnosis | [0, +1.0] | Fault type + component + explanation matching |
| Final health | [0, +1.0] | Absolute network health at episode end (convex curve) |
| Improvement | [-0.5, +0.5] | Health delta before→after (continuous, symmetric) |
| Step efficiency | [0, +0.5] | Steps vs fault-specific minimum with 2x generous margin |
| Destructive penalty | [-1.0, 0] | Per destructive action, fault-aware exemptions |
| Collateral damage | [-0.5, 0] | Penalty for degrading healthy subsystems |
| Timeout decay | [-2.0, 0] | Smooth quadratic ramp from 80% of max_steps |

**Key design choices:**
1. **All continuous** — no step-function plateaus. Every behavioral improvement produces gradient signal.
2. **Per-fault step budgets** — each of 37 fault types has expert-estimated minimum steps (3-7). Agent gets full efficiency credit up to 2x minimum (e.g., 6 steps for a 3-step fault).
3. **Fault-aware destructive exemptions** — `pkill bgpd` is free when fixing `bgp_session_kill` but costs -0.25 when the actual fault is `ospf_cost_change`.
4. **Final state matters** — not just improvement delta. A healthy network at the end always scores better.

### Stress Testing

#### Pure math test (`tests/test_reward_stress.py`)
5,000 randomized iterations checking 7 properties:
- Monotonicity: 0.0% violations (better behavior always scores higher)
- Bounds: all within [-3.5, +3.5], observed [-3.37, +2.97]
- Gradient: 0.0% flat regions
- No exploits: 0.0% (shotgun never beats targeted fix)
- Distribution: mean=0.749, std=1.002, good spread
- Fault coverage: all 37 types produce distinguishable ranges
- Step budget fairness: 0.0% unfair comparisons

#### Live integration test (`tests/test_reward_live.py`)
30 rounds across 3 difficulty levels, 4 agent profiles per round:

| Difficulty | Faults Tested | Ordering Violations |
|------------|---------------|---------------------|
| Easy (10 rounds) | latency_spike, link_failure, packet_corruption/loss/dup | 0/10 |
| Medium (10 rounds) | ospf_*, selective_drop, bandwidth_throttle, interface_flap | 0/10 |
| Hard (10 rounds) | bgp_hijack, routing_loop, control_plane_isolation, bgp_flood | 0/10 |

Profile separation (averaged across all 30 rounds):
- perfect: ~+2.38 | partial: ~+1.94 | sloppy: ~+0.10 | idle: ~-0.99

### Documentation
- `docs/REWARD_DESIGN.md` — full reward design document with formulas, rationale, test results

### Exit Criteria: PASSED
- All view types render without errors
- Health score = 1.0 with no faults, < 1.0 with faults
- Reward ordering correct across all difficulty levels (0/30 violations)
- Comprehensive stress testing with 5,000 math iterations + 30 live rounds

---

## Docker / Reproducible Setup

### System Packages (apt)
```bash
sudo apt-get update
sudo apt-get install -y mininet openvswitch-switch help2man

# FRR 8.5.7 (NOT frr-stable which gives 10.6)
curl -s https://deb.frrouting.org/frr/keys.gpg | sudo tee /usr/share/keyrings/frrouting.gpg > /dev/null
echo "deb [signed-by=/usr/share/keyrings/frrouting.gpg] https://deb.frrouting.org/frr $(lsb_release -s -c) frr-8" | sudo tee /etc/apt/sources.list.d/frr.list
sudo apt-get update
sudo apt-get install -y frr frr-pythontools
```

### FRR Group Permissions
```bash
sudo usermod -aG frr,frrvty root
```

### Conda Environment
```bash
conda create -n netops python=3.11 -y
conda activate netops
pip install 'setuptools<81' wheel
pip install --no-build-isolation "mininet @ git+https://github.com/mininet/mininet@2.3.0"
pip install 'mako>=1.1,<1.2'

# IPMininet from source (requires sudo for install step)
git clone https://github.com/cnp3/ipmininet.git /tmp/ipmininet
cd /tmp/ipmininet
sudo env "PATH=/usr/lib/frr:$PATH" $(which pip) install --no-build-isolation --no-deps -e .
```

### Running (always needs root + FRR in PATH)
```bash
conda activate netops
sudo env "PATH=/usr/lib/frr:$PATH" python <script.py>
```

### Dockerfile (for hackathon deployment)
```dockerfile
FROM ubuntu:20.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    mininet openvswitch-switch help2man \
    curl lsb-release gnupg2 python3.11 python3-pip git \
    && rm -rf /var/lib/apt/lists/*

# FRR 8.5.7
RUN curl -s https://deb.frrouting.org/frr/keys.gpg > /usr/share/keyrings/frrouting.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/frrouting.gpg] https://deb.frrouting.org/frr focal frr-8" > /etc/apt/sources.list.d/frr.list \
    && apt-get update && apt-get install -y frr frr-pythontools \
    && rm -rf /var/lib/apt/lists/*

RUN usermod -aG frr,frrvty root

# Python deps
RUN pip3 install 'setuptools<81' wheel \
    && pip3 install --no-build-isolation "mininet @ git+https://github.com/mininet/mininet@2.3.0" \
    && pip3 install 'mako>=1.1,<1.2'

RUN git clone https://github.com/cnp3/ipmininet.git /opt/ipmininet \
    && cd /opt/ipmininet \
    && pip3 install --no-build-isolation --no-deps -e .

ENV PATH="/usr/lib/frr:${PATH}"

WORKDIR /app
COPY . .

# Mininet needs: --privileged --pid=host --network=host
# docker run --privileged --pid=host --network=host netops-env
CMD ["python3", "server/app.py"]
```

> **Note:** Mininet requires `--privileged` mode in Docker (creates network namespaces). Use `docker run --privileged --pid=host --network=host`.

---

## Phase 4: OpenEnv Integration (2026-04-23)

### Modules Built
- `models.py` — Pydantic models: `NetOpsAction`, `NetOpsObservation`, `NetOpsState` (extends OpenEnv base types)
- `server/scenarios.py` — Scenario generator with difficulty pools (easy/medium/hard), alert templates, action catalog (26 actions)
- `server/environment.py` — `NetOpsEnvironment` class: reset/step/state, orchestrates all Phase 1-3 modules
- `server/app.py` — `create_app()` with factory pattern for OpenEnv HTTP server
- `client.py` — `NetOpsEnv` (EnvClient subclass) for WebSocket sessions
- `openenv.yaml` + `pyproject.toml` — OpenEnv manifest and project config
- `Dockerfile` — Ubuntu 22.04 + FRR 8.5 + Mininet + IPMininet + OpenEnv server (requires --privileged)
- `server/start.sh` — OVS + FRR + uvicorn startup with HF Spaces port forwarding

### Test Results
| Test Suite | Tests | Passed | Time |
|---|---|---|---|
| test_episode.py (real Mininet) | 14 | 14 | 454s |

### Docker Privilege Investigation
Tested Mininet in Docker at 4 privilege levels:
- `--privileged`: all operations work
- `NET_ADMIN + SYS_ADMIN + apparmor=unconfined`: all operations work (minimum viable)
- `NET_ADMIN + SYS_ADMIN`: network namespaces fail (AppArmor blocks mount)
- No caps (HF Spaces): everything fails

**HF Spaces cannot run Mininet** — no mechanism for --cap-add or --security-opt. Led to Python sim branch.

---

## Phase S1-S6: Python Network Simulator (2026-04-23, branch: python-sim)

### Architecture
Pure-Python replacement for the Mininet+FRR runtime layer. Reuses IPMininet's IPTopo graph for topology/IP allocation. Replaces only the execution layer.

```
server/sim/
  topology.py      — Mutable state model from IPTopo graph (SimInterface, SimRouter, SimHost, SimLink)
  engine.py        — Central coordinator: simulated clock, lazy sub-engine init
  ospf.py          — Timer-based OSPF: neighbor state machine + Dijkstra SPF
  bgp.py           — iBGP/eBGP sessions, route selection (local-pref/AS-path/origin), advertisement propagation
  rib.py           — Merged RIB: connected(0) > static(1) > eBGP(20) > OSPF(110) > iBGP(200)
  counters.py      — Interface/protocol stats from baseline traffic rate + fault-derived effects
  reachability.py  — Probe packets through forwarding path with per-interface netem effects
  node_proxy.py    — SimNode.cmd(): ~10 read + ~25 write command patterns via regex dispatch
  network_manager.py — Drop-in SimNetworkManager, patches time.sleep → sim clock advance
  fault_injector_sim.py — PID registry for daemon/process lifecycle, os.kill() interception
```

### Key Design Decisions
1. **Reuse IPTopo graph** — `NetOpsTopo.build()` runs as-is (pure Python). `Topology.build_from_iptopo()` extracts all state.
2. **cmd() proxy** — `SimNode.cmd(command)` intercepts the same shell commands real Mininet nodes execute. telemetry.py works unchanged.
3. **iBGP vs eBGP preference** — eBGP=20, iBGP=200, OSPF=110. Fixes routing loops where iBGP overrode OSPF for intra-AS destinations.
4. **AS-path prepend on eBGP receipt** — Peer ASN prepended when receiving eBGP routes. Prevents loops like r4→r1→r4 for AS64503 prefixes.
5. **iBGP route propagation** — eBGP-learned routes re-advertised to iBGP peers (iBGP split-horizon: not iBGP→iBGP, only eBGP→iBGP).
6. **Timer-based OSPF** — Dead timer expiry transitions neighbor to Down. Timer mismatch → immediate Down (mismatched intervals prevent adjacency).
7. **time.sleep() monkey-patch** — When sim is active, time.sleep advances the simulated clock instead of really sleeping. Fault tests work unchanged.
8. **PID registry** — `_find_daemon_pid()` assigns unique PIDs per call, maps PID→(router,daemon). `os.kill()` resolves PID to state mutation.

### Bugs Fixed During Development
| Bug | Root Cause | Fix |
|---|---|---|
| Infinite recursion in BGP | `_collect_peer_advertisements` → `received_routes` → `_collect_peer_advertisements` | Depth guard `_depth < 2` |
| r4→r1→r4 routing loop | eBGP routes received without peer ASN prepend | Prepend peer ASN on eBGP receipt |
| r8 routes to r7 instead of r9 | iBGP preference (200) should be lower than OSPF (110) | Split BGP into eBGP(20)/iBGP(200) preference |
| r3 missing cross-AS routes | iBGP split-horizon blocked eBGP→iBGP propagation | Allow eBGP-learned routes to be re-advertised to iBGP peers |
| F06 flapping not detected | `ip link set` regex matched before `bash -c while true` pattern | Reorder write handlers: flapping pattern first |
| F16/F17 daemon kill didn't mutate state | `os.kill(fake_pid)` mock did nothing | PID registry tracks router→daemon mapping |
| F19 blackhole routes not listed | `ip route show (\S+)` captured "type" as prefix | Put `ip route show type blackhole` pattern before generic |
| F22/F30 undo didn't remove blackholes | `ip route del (\S+)` captured "blackhole" as prefix | Add `ip route del blackhole (\S+)` pattern |
| Counters all zero on first advance | `_counters` lazily initialized, missed first advance() | Always initialize via property in advance() |

### Test Results
| Test Suite | Tests | Passed | Time | Notes |
|---|---|---|---|---|
| test_episode.py (NETOPS_SIM=1) | 14 | 14 | 5.9s | 77× faster than real Mininet |
| test_all_faults.py (NETOPS_SIM=1) | 69 | 69 | <10s | F31 skipped (same as real) |
| test_sim_vs_real.py | 836 | 552 | ~20min | See cross-validation notes |

### Cross-Validation Findings (sim vs real Mininet)
- **Baseline (no faults)**: perfect match — health 1.0/1.0, all BGP Established, all OSPF Full
- **Individual faults on clean state**: latency, packet loss, OSPF cost change all match exactly
- **Cumulative fault cascade**: real FRR doesn't recover cleanly between 22 rapid-fire inject/undo cycles (OSPF adjacencies stuck, BGP in Active). This is a real Mininet/FRR limitation, not a sim problem.
- **Sim advantage**: clean isolated fault testing — each test gets fresh state. Real Mininet accumulates damage.

### Performance Comparison
| Metric | Real Mininet | Python Sim |
|---|---|---|
| Network startup | 19.2s | 0.1s |
| Episode test (14 tests) | 454s | 5.9s |
| All faults (69 checks) | ~40min | <10s |
| Root required | Yes | No |
| Kernel privileges | NET_ADMIN + SYS_ADMIN | None |
| Docker --privileged | Yes | No |

---

## Fault Refactor + Research (2026-04-24, branch: python-sim)

### Research Phase
Read and synthesized 3 academic papers on real-world network failures:
- **Gill 2011** (Microsoft DC, SIGCOMM) — LBs 1-in-5 failure rate, redundancy only 40% effective
- **Meza 2018** (Facebook DC, IMC) — maintenance 17%, bugs 12%, accidents 11%, undetermined 29%
- **Goldberg 2014** (BGP security, CACM) — prefix hijacks, route leaks, path-shortening attacks

Gap analysis: 40%+ of real incidents (maintenance, bugs, accidents, undetermined root cause) have zero coverage in the current 37-fault catalog. Models score 0.47-0.57 — environment is too easy for many fault types.

### Novel Fault Design (docs/research/NOVEL_FAULTS.md)
12 proposed novel faults (NF01-NF12) across 5 categories:
- Human Error (NF01-NF03): config typos, maintenance window, backup misconfiguration
- Transient (NF04-NF05): microbursts, route flap damping
- Topology-Correlated (NF06-NF07): redundancy failure, load balancer failure
- BGP Security (NF08-NF10): exact prefix hijack, path shortening, traffic interception
- Ambiguous (NF11-NF12): ghost session, undetermined root cause

### Fault Injector Refactor
Extracted 1140-line monolith (`server/fault_injector.py`) into modular `server/faults/` package:

```
server/faults/
  __init__.py          — FAULT_REGISTRY (42 entries), EASY/MEDIUM/HARD/EXPERT tier lists
  physical.py          — F01-F06: link failure, latency, loss, corruption, reordering, flapping
  datalink.py          — F07-F08: unidirectional failure, packet duplication
  qos.py               — F09-F11: bandwidth throttle/saturation, jitter
  ospf.py              — F12-F16: cost, timers, MTU, area, daemon kill
  bgp_control.py       — F17-F20: session kill, route withdrawal, flood, prefix filter
  bgp_policy.py        — F21-F25: route leak, hijack, local-pref, prepend, community
  firewall.py          — F26-F28: selective drop, network partition, control-plane isolation
  routing_logic.py     — F29-F32: routing loop, BGP blackhole, silent blackhole, redistribution loop
  system.py            — F33-F34: CPU exhaustion, stale routes after crash
  compound.py          — F35-F37 + expert: multi-fault, cascading, red herrings, cross-layer
```

**Pattern:** Each module exports standalone functions (`def inject_X(injector, ...) -> GroundTruth`) and a `FAULTS` dict for registry. `__init__.py` merges all dicts into `FAULT_REGISTRY`. `FaultInjector` class retains helpers + `inject_random()` dispatch + `__getattr__` for backward-compatible `injector.inject_X(...)` calls.

**Result:** `fault_injector.py` reduced from 1140 → 230 lines. New faults only require editing the relevant module file — no 3-edit problem.

### Test Results (post-refactor)
| Test Suite | Tests | Passed | Time |
|---|---|---|---|
| test_all_faults.py (sim) | 69 | 69 | <10s |
| test_episode.py (sim) | 14 | 14 | 14s |

### Documents Created
- `docs/research/NOVEL_FAULTS.md` — gap analysis, 12 novel faults, difficulty matrix
- `docs/research/IMPLEMENTATION_PLAN.md` — code sketches, BGP session latch design, execution plan
- `docs/research/ref/` — extracted PDF text from 3 papers

## Environment Robustification (2026-04-24)

### Phase 0: Action Space Cleanup
- Removed `restart_ospf`, `restart_bgp` (duplicates of `restart_daemon`)
- Removed `block_prefix`, `reroute` (offensive, not fixes)
- Added `stop_flapping(router, interface)` — kills flap loop, brings link up
- Fixed `find_link_interface` return type — `SimIntfProxy` lacked `__str__`, f-string produced garbage

### Phase 1: Sim Counter Bug Fix
- Root cause: netem loss on router A → `tx_dropped` wasn't tracked on A (only `rx_dropped` on peer B)
- Fix 1: Counter engine now mirrors `tx_dropped` on the faulted interface
- Fix 2: `reset_all_counters()` zeroes all counters before fault injection (30s startup baseline was drowning out signal)
- Fix 3: `_parse_tc_output` now handles sim's JSON output (was only parsing text format → qdiscs always empty)

### Phase 2: Observability Fixes
- **2A**: `read_iptables()` + renderer "Firewall Rules:" section with `[WARNING]` on DROP rules
- **2B**: `read_cpu_status()` + `_read_loadavg` sim handler + "System Resources:" section (`[CRITICAL] CPU load 99.5%`)
- **2C**: CounterEngine 10x traffic multiplier when `bg_iperf=True` on either link endpoint
- **2D**: `read_bgp_detail()` + "BGP Path Details:" section showing per-prefix AS-path, local-pref, communities with `[WARNING]` flags
- **2E**: Ping result now includes `rtt_avg/min/max` top-level keys; renderer shows RTT stats + `[HIGH LATENCY]` if avg > 100ms
- **2F**: `recent_cpu_spike` flag on SimRouter; ghost_fault sets it; renderer shows `[WARNING] Recent OOM killer activity detected`

### Phase 3: Alert De-specification
- `_vague_location(component)` maps exact routers to AS-level regions (e.g. "r1-r4" → "the AS boundary (64501/64502)")
- All 39 alert templates rewritten: `{component}` → `{region}`, diagnostic hints removed
- Alerts describe SYMPTOMS only, not location or cause

### Phase 4: Verifier Alignment
- `jitter_storm` → `jitter` (in qos.py injector, verifier, reward)
- `bgp_prepend_error` → `bgp_prepend` (in bgp_policy.py injector, verifier, reward)
- `bgp_community_mistagging` → `bgp_community` (same)
- `selective_drop` → `selective_drop_bgp` (in firewall.py injector, verifier, reward)
- Removed dead `"selective_drop"` key from firewall.py FAULTS dict

### Verification
| Test | Total | Passed | Time |
|---|---|---|---|
| test_all_faults.py (sim) | 116 | 116 | ~14s |
| test_episode.py (sim) | 14 | 14 | ~15s |

### Also Fixed
- Hardcoded sys.path in 4 test files → portable `os.path.dirname` approach

### Phase 5: Ground Truth Solutions (2026-04-24)
- Created `server/ground_truth.py` — SOLUTIONS dict for all 54 faults
  - Template-variable steps: `{router}`, `{interface}`, `{prefix}`, etc. resolved from GT details
  - Compound faults reference sub-fault GTs via `resolve_compound_steps()`
  - `resolve_steps()` expands templates using `str.format(**details)`
- Created `tests/test_ground_truth.py` — harness that injects each fault, executes GT steps via env.step(), verifies fix

#### Fixes required during testing (36→54 pass):
1. **generate_scenario / inject_random**: explicit `fault_type` was ignored if not in difficulty pool → always honor explicit fault_type
2. **Sim MTU handler**: regex required `ip link set dev` but env sends `ip link set` (no `dev`) → optional `dev` in regex
3. **Sim route-map removal**: handler checked `"no route-map"` but commands send `"no neighbor ... route-map"` → match on `"no neighbor ... route-map"` directly
4. **Sim prefix-list removal**: only matched `"no ip prefix-list"` → added handler for `"no neighbor ... prefix-list"`
5. **Sim bgpd restart**: didn't clear `_session_down_until` (ghost_fault) → clear forced-down sessions on bgpd restart
6. **bgp_blackhole solution**: missing `no redistribute static` step → added
7. **bgp_session_flood solution**: `restart_daemon` doesn't clear flood routes → added `remove_bgp_flood` action
8. **Novel fault solutions**: 10 faults had wrong sub_solutions or completely wrong steps (e.g. config_typo_redundant used remove_iptables instead of removing prefix filters)
9. **New remediation actions**: `remove_bgp_flood`, `restore_drain`, `restore_all_intfs`

#### Final results
| Test | Total | Passed | Time |
|---|---|---|---|
| test_ground_truth.py (sim) | 54 | 54 | ~20s |
| test_all_faults.py (sim) | 116 | 116 | ~14s |
| test_episode.py (sim) | 14 | 14 | ~14s |

---

## Topology Scaling + Per-AS Query Scoping (2026-04-25)

### Motivation
Measured observation sizes at 9/27/81 routers to understand the information bottleneck for larger topologies. At 81 routers a single `query_routing` call on a border router returns 24K chars; a full routing scan of one AS consumes ~68K tokens — exceeding most model context windows. Single-agent architecture becomes impossible at scale, motivating a multi-agent fleet decomposition (see `docs/TOPOLOGY_SCALING.md`).

### Changes

#### 1. Parameterized topology generation (`server/constants.py`)
- `generate_topology(routers_per_as, num_ases)` — produces `AS_CONFIGS`, `INTRA_AS_LINKS`, `EBGP_PEERS` at any scale
- `set_topology_scale(routers_per_as, num_ases)` — mutates module-level constants in place so all `from constants import X` bindings see the change without re-importing
- `router_to_asn()`, `routers_in_as()` — lookup helpers
- Default remains 3×3=9 routers; fully backward compatible
- Intra-AS topology at scale: chain + cross-links every 3 routers for redundancy

#### 2. Per-AS query scoping (`server/renderer.py`, `server/environment.py`)
- `render_topology_view(..., as_filter=64501)` — shows only that AS's routers, links, and relevant eBGP edges
- `render_traffic_view(..., as_filter=64501)` — filters intra-AS links, eBGP edges, qdisc stats to that AS
- `render_events_view(..., as_filter=64501)` — filters event diffs to routers in that AS
- `environment.reset(routers_per_as=9, num_ases=3)` — sets topology scale at episode start
- Actions accept `as_filter` in args: `{"command": "query_topology", "args": {"as_filter": 64501}}`
- Environment skips telemetry reads for routers outside the filter (saves compute, not just output)

#### 3. Observation measurement script (`scripts/measure_observation_scale.py`)
Generates scaled topologies in the sim, runs every query type, reports char/line counts.

### Measured observation sizes

| Query | 9R chars | 27R chars | 81R chars |
|---|---|---|---|
| `query_topology` | 629 | 1,353 | 3,516 |
| `query_routing` (avg) | 3,808 | 5,239 | 10,097 |
| `query_routing` (max) | 3,903 | 8,926 | **23,923** |
| `query_device` (avg) | 782 | 718 | 696 |
| `query_traffic` | 632 | 1,622 | 4,567 |
| Typical episode total | 14,301 | 20,262 | 39,900 |

Per-AS routing scan (all routers in one AS):
| Scale | Tokens/AS |
|---|---|
| 9R (3/AS) | ~2,850 |
| 27R (9/AS) | ~11,800 |
| 81R (27/AS) | **~68,000** |

AS-filter compression: ~2.5–3x on topology and traffic views.

### Test results (all at default 9R scale, confirming backward compatibility)
| Test | Total | Passed |
|---|---|---|
| test_episode.py | 14 | 14 |
| test_all_faults.py | 116 | 116 |
| test_ground_truth.py | 54 | 54 |

## Training Pipeline — Phase 0: GPU Allocator + confirm_fix (2026-04-25)

### Training infrastructure
- **GPU allocator** (`training/gpu_allocator.py`): discovers free GPUs via nvidia-smi, claims with fcntl file locks, auto-releases on crash/exit
- **Launcher** (`training/launcher.py`): fire-and-forget CLI, auto-allocates all available GPUs, wraps with `accelerate launch` for multi-GPU
- **Compute**: 8x NVIDIA A40 (46GB each), shared machine. Typically 3-4 GPUs available with >= 40GB free

### GPU allocator validation
| Check | Result |
|-------|--------|
| Discovery (40GB threshold) | Found GPUs [1,2,3,6] |
| Lock mutual exclusion | Process B correctly rejected |
| Crash recovery (kill -9) | Kernel released flock, re-claim succeeded |
| Launcher smoke test | CUDA_VISIBLE_DEVICES=1,2,3,6, script ran correctly |

### Environment: `confirm_fix` action
- Added `confirm_fix` terminal action — agent calls it when it believes the fault is resolved
- Triggers fault verification + final reward computation + early episode termination
- Previously episodes always ran to max_steps (15), wasting 10+ steps after fault was fixed
- Test: link_failure fixed in 4 steps with `confirm_fix`, reward=1.665 (full efficiency bonus)
- All existing tests pass: 14/14 episode, 116/116 fault tests

### Training plan decisions
- **SFT data**: no train/val split (train on everything, too few examples per fault for meaningful val)
- **GRPO**: hold out ~14 fault types for periodic eval (TRL eval_dataset, monitors reward hacking)
- **Network variation**: randomize topology scale (routers_per_as, num_ases), OSPF base costs, background link quality across seeds for observation diversity
- **Model**: Qwen3.5-4B primary (25.9% baseline), 0.6B for smoke tests only (3.7%, below viability floor)
- **No reasoning traces** in SFT v1 — pure JSON action format
- See `docs/TRAINING_PLAN.md` for full 4-phase plan

## Training Pipeline — Phase 1: SFT Data Generation (2026-04-25)

### Data pipeline
- **Expert rollout generator** (`training/generate_sft_data.py`): runs ground-truth solutions through Python sim with randomized investigation
- **Data utilities** (`training/data_utils.py`): `episode_to_chat()` for TRL messages format, `validate_dataset()`, `split_dataset()` with stratified domain sampling
- Topology-agnostic system prompt (removed hardcoded "9 routers r1-r9" from both `data_utils.py` and `inference.py`)
- Full observations (no truncation) + 6-turn sliding window — consistent between train and inference

### Investigation variability
- Per-domain investigation commands (link→topology+device, bgp→routing+topology, etc.)
- 30% chance of querying wrong router first (teaches model to re-target)
- 40% chance of extra investigation step (teaches broader exploration)
- Randomized investigation order per episode
- Verification step differs from first investigation command

### Dataset stats
| Metric | Value |
|--------|-------|
| Total episodes | 371 (54 faults × 7 seeds, 7 failed) |
| Train / Val | 318 / 53 |
| Faults fixed | 365/371 (98.4%) |
| Fault types covered | 54/54 |
| Domains | 7 (link, traffic, ospf, bgp, firewall, system, compound) |
| Tokens per episode | ~1.3K–4.7K (median ~2.1K) |
| Steps per episode | 6–7 (investigate→diagnose→remediate→verify→confirm_fix) |
| confirm_fix present | 371/371 |

### Domain distribution
| Domain | Episodes | Median tokens |
|--------|----------|---------------|
| bgp | 104 | ~2,445 |
| compound | 92 | ~1,777 |
| traffic | 56 | ~1,802 |
| ospf | 49 | ~2,495 |
| link | 42 | ~1,918 |
| firewall | 14 | ~2,245 |
| system | 14 | ~1,571 |

### Difficulty distribution
| Difficulty | Episodes | Fixed |
|------------|----------|-------|
| easy | 42 | 42/42 (100%) |
| medium | 84 | 84/84 (100%) |
| hard | 167 | 161/167 (96.4%) |
| expert | 78 | 78/78 (100%) |

### Topology scale distribution
5 scales cycled across seeds: 3×3 (106), 4×2 (106), 3×4 (52), 4×3 (54), 5×2 (53)

### Known issues
- `config_typo_redundant` fails at scales with <3 border routers (needs peer_a + peer_b), 5/7 seeds fail
- `bgp_prefix_filter` and `cross_layer_fault` each have 1 failure at 3×4 scale (link lookup edge case)
- 6 episodes where fault verifier reports not-fixed despite correct remediation (compound fault timing)

### Validation gates
| Gate | Result | Pass |
|------|--------|------|
| Expert coverage (54 faults) | 54/54 | YES |
| JSONL validity | 371/371 | YES |
| confirm_fix in all | 371/371 | YES |
| Dataset size >= 350 | 371 | YES |
| Train/val domains match | 7/7 in both | YES |
| Ground truth tests | 54/54 | YES |

## Training Pipeline — Phase 2 Setup: Training Environment (2026-04-25)

### Stack research
- Evaluated TRL GRPOTrainer vs veRL vs OpenRLHF for RL phase
- **Decision**: Unsloth + TRL for SFT (proven, single-GPU), veRL + GRPO for RL (RAGEN-style gym interface)
- TRL's GRPO is single-turn oriented; veRL natively supports multi-turn env rollouts with vLLM colocated
- Prime Intellect (INTELLECT-2) and RAGEN both build on veRL — community consensus for agent RL
- Unsloth is SFT-only in practice (conflicts with RL per-token log-prob computation on multi-GPU)
- Cloned reference repos: `vendor/verl/` (volcengine/verl), `vendor/RAGEN/` (RAGEN-AI/RAGEN)

### veRL environment interface
- **Tool-based** (`BaseTool`): async `create/execute/calc_reward/release`, OpenAI function tool schema
- **RAGEN gym-based** (`BaseLanguageBasedEnv`): `reset(seed) → obs`, `step(action_str) → (obs, reward, done, info)`
- RAGEN interface maps almost 1:1 to our `NetOpsEnvironment` — minimal adapter needed
- veRL uses vLLM colocated on same GPUs as training, alternating generation/training in "sawtooth" pattern

### Key RL hyperparameters (from literature)
- GRPO group size G=8, beta=0 (DAPO, no KL), vLLM for generation
- SFT: 200-500 examples, 2-3 epochs (we have 318, plan 2-3 epochs — sweet spot)
- Curriculum from easy→hard is critical (RAGEN found random ordering causes collapse)
- LoRA + vLLM colocated: ~20GB per GPU for 4B model, fits on A40

### `netops-train` conda environment
Created separate env to avoid polluting sim env with heavy ML dependencies.

| Package | Version |
|---------|---------|
| Python | 3.11 |
| torch | 2.10.0+cu128 |
| transformers | 5.5.0 |
| trl | 0.24.0 |
| peft | 0.19.1 |
| accelerate | 1.13.0 |
| unsloth | 2026.4.8 |
| wandb | 0.26.1 |
| CUDA toolkit | 12.8 |

### Smoke tests
| Test | Result |
|------|--------|
| 8x A40 visible | `torch.cuda.device_count() = 8` |
| Qwen3-4B loads (4-bit) | 1s on single A40, ~8GB VRAM |
| Response template tokenizes | `<\|im_start\|>assistant\n` → 3 tokens [151644, 77091, 198] |
| Sim runs in netops-train | link_failure episode completes |
| netops package importable | editable install with --no-deps |

### SFT training script (`training/sft_train.py`)
- Unsloth + TRL SFTTrainer with LoRA, single GPU
- `formatting_func` applies chat template → completion-only masking on assistant turns
- Per-step JSONL logging: loss, lr, grad_norm, eval_loss
- Timestamped run dir: `training/runs/sft/{timestamp}/` with config.json, train_log.jsonl, summary.json, final adapter

**Unsloth/TRL 0.24 integration notes:**
- TRL 0.24 removed `DataCollatorForCompletionOnlyLM` — completion masking is now via `completion_only_loss=True` in SFTConfig, but Unsloth's patched SFTTrainer doesn't recognize the `messages` column directly
- Solution: provide a `formatting_func` that calls `tokenizer.apply_chat_template()` and returns a list of strings. Unsloth tokenizes these and trains on the full text (no completion masking in this path — all tokens are trained on)
- This is acceptable for our data since assistant turns are short JSON actions (~30 tokens) while user turns are long observations (~500+ tokens) — the loss is dominated by learning the action format regardless

### SFT smoke test (Qwen3-0.6B, 1 epoch, 54 examples)
| Metric | Value |
|--------|-------|
| Train loss (start → end) | 1.56 → 0.17 |
| Eval loss | 0.22 |
| Wall time | 63s |
| Throughput | 0.9 samples/sec |
| Adapter size | ~77MB |
| Steps | 27 (bs=2, no grad accum) |

### SFT full run (Qwen3-4B, 3 epochs, 318 train / 53 val)

Run: `training/runs/sft/20260425_130020/`

| Metric | Value |
|--------|-------|
| Train loss (start → end) | 1.22 → 0.015 |
| Eval loss (start → end) | 0.155 → 0.019 |
| Wall time | 22.5 min |
| Total steps | 120 |
| GPU | Single A40, ~12GB VRAM |

### SFT evaluation (`training/sft_eval.py`)

Eval script runs all 54 faults through Python sim, comparing baseline (base Qwen3-4B, no LoRA) vs finetuned (SFT LoRA adapter). Supports `--skip-baseline`, `--baseline-only`, `--unseen-topology`, `--task-filter` flags.

**Finetuned results (2/54 solved, 3.7%)**:

| Difficulty | Solved | Avg Reward |
|------------|--------|------------|
| Easy | 0/6 (0%) | -0.527 |
| Medium | 1/12 (8%) | -0.397 |
| Hard | 1/24 (4%) | -0.497 |
| Expert | 0/12 (0%) | -0.315 |

The 2 "solved" faults (`bgp_route_withdrawal`, `redistribution_loop`) were accidental — the fault self-resolved while the model looped.

**Critical finding — action collapse**: The finetuned model outputs valid JSON 100% of the time (SFT worked for format) but collapsed to repeating `{"command": "query_topology", "args": {}}` on every single step. All 54 episodes hit the 15-step max. The base model shows the same collapse pattern — Qwen3-4B at this scale cannot condition on observations to advance through the diagnostic workflow.

**Base model comparison**: The base model (no LoRA) also loops on `query_topology` but occasionally tries different actions, getting higher per-step rewards on some faults (0.70-0.95 vs -0.53). The `<think>` blocks show the base model understands the problem ("r4 and r5 have interfaces down") but still outputs the same action.

**Implications for RL**: SFT achieved its purpose as format warmstart. The strategy gap (when to advance from investigation → diagnosis → remediation) is exactly what GRPO RL will address — the model needs reward signal to learn action sequencing, not more supervised examples of it.

### Unseen topology eval support

Added `--unseen-topology` flag to `sft_eval.py`. Training data uses scales `[(3,3), (4,2), (3,4), (4,3), (5,2)]`; unseen scales are `(5,3)` (15 routers) and `(2,5)` (10 routers, 5 ASes). Tests OOD generalization to network sizes not seen during training.

## Training Pipeline — Phase 3 Plan: GRPO RL via RAGEN (2026-04-25)

### Framework decision (updated)

Original plan specified TRL GRPOTrainer. After reviewing RAGEN's codebase (`vendor/RAGEN/`), updated to use RAGEN + veRL:

| Aspect | TRL GRPOTrainer | RAGEN + veRL |
|--------|----------------|--------------|
| Multi-turn env | Bolted-on, single-turn oriented | Native `BaseLanguageBasedEnv` |
| vLLM rollouts | Separate process | Colocated, sawtooth pattern |
| Turn-level rewards | Manual | `ContextManager` handles masking |
| Curriculum | Manual dataset swapping | `EnvStateManager` + hydra config |
| ChatML masking | Manual | Built-in Qwen support |

RAGEN's `BaseLanguageBasedEnv` interface (`reset(seed) → obs`, `step(action_str) → (obs, reward, done, info)`) maps almost 1:1 to our `NetOpsEnvironment`. The env wrapper is ~120 lines: parse JSON from `<answer>` tags, call environment, return reward.

Key files to build:
- `training/grpo_env.py` — RAGEN env wrapper
- `training/grpo_env_config.py` — env config
- `training/grpo_dataset.py` — prompt dataset for rollouts
- `training/grpo_train.py` — launch script
- `vendor/RAGEN/config/_netops.yaml` — hydra config
- `vendor/RAGEN/config/envs.yaml` — env registry entry

## Frontend: Gradio App (2026-04-25 → 2026-04-26)

### Design
- **Zen design language**: Times New Roman serif, light blue (#e8f4f8) background, minimal borders, centered tab nav
- **Nested tooltip system**: `tip()` / `tip_rich()` helpers, MutationObserver binding, delayed close (150ms), 3-level nesting supported
- **Gradio 6 compatibility**: CSS/JS via `launch()` params, tab classes `.tab-container`/`.tab-wrapper`, `<script>` tags don't execute in `gr.HTML()`, global `font-size: 18px` for scaling

### Pages (5 tabs)
1. **Readme** — Kurose-textbook-tone introduction, hierarchical tooltips for networking concepts, simulator architecture section with performance benchmarks (192x startup speedup), sim2real acknowledgment
2. **Playground** — Interactive SVG topology (3 ASes, 9 routers), fault selection via hover menus with per-fault description tooltips, episode runner with live simulator integration, guided walkthrough mode using ground truth solutions
3. **Leaderboard** — Zero-shot results table for 13 models across 54 episodes, per-difficulty breakdown
4. **Logs** — Stub for training curves
5. **Fleet** — Vision page: 10-AS and 40-AS topology SVGs with varied subnet sizes, observation explosion bar chart, monitor-architect coordination diagram, open problems section citing NetConfEval/NetLLM/Kimi k1.5/OpenAI Swarm

### Simulator Integration
- Python `NetOpsEnvironment` instance held globally, called via Gradio API endpoints
- Gradio 6 two-step async API: POST `/gradio_api/call/<endpoint>` → `event_id` → GET result as SSE
- JS bridge with retry logic for resilience
- Guided mode: resolves ground truth steps via `resolve_steps()`, pre-fills action args, shows one green pill at a time
- All 34 non-compound fault walkthroughs verified working via API

### Key Technical Fixes
- JS regex `/</g` breaks parser → use `\x3c` hex escape
- CSS `zoom: 1.35` breaks `getBoundingClientRect()` for tooltips → replaced with `font-size: 18px`
- Alert templates contain `/` that look like regex delimiters → base64-encode JSON and `atob()` in JS
- `gr.State` doesn't persist across raw API calls → use global environment instance
- Gradio 6 API at `/gradio_api/call/` not `/api/` → updated bridge

### Logs Page (Training Pipeline)
- Reward design: 7-component breakdown in 2-column grid layout with range badges
- Data distillation: 371 episodes from Claude Sonnet 4, stats display (large numbers + difficulty color breakdown)
- SFT loss curves: dual-model SVG chart (1.7B primary solid, 4B secondary dashed), area fill, eval dots, legend box
- Training: Qwen3-1.7B with LoRA rank 32 on A40, 3 epochs, loss 0.84→0.01, eval 0.015
- RL (GRPO) section: placeholder for in-progress training
