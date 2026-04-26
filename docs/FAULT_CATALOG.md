# Fault Catalog — NetOps RL Environment

> Complete catalog of injectable network faults, organized by category and difficulty.
> Each fault includes injection method, telemetry signature, verification test, remediation, and real-world context.

---

## Overview

| Category | Count | Faults |
|----------|-------|--------|
| L1/Physical | 6 | Link failure, latency spike, packet loss, corruption, reordering, interface flapping |
| L2/Data Link | 2 | Unidirectional link failure, packet duplication |
| QoS/Traffic | 3 | Bandwidth throttling, bandwidth saturation, jitter storm |
| OSPF | 5 | Cost change, hello/dead timer mismatch, MTU mismatch, area ID mismatch, OSPF daemon kill |
| BGP Control | 4 | Session kill, route withdrawal, session flood, prefix filter block |
| BGP Policy | 5 | Route leak, hijack (more-specific), local-pref manipulation, AS-path prepend error, community mistagging |
| Firewall/ACL | 3 | Selective packet drop, network partition, control plane isolation |
| Routing Logic | 4 | Routing loop, blackhole (null route), silent blackhole via aggregate, redistribution loop |
| System | 2 | CPU exhaustion, stale routes after crash |
| Compound | 3 | Multi-fault easy, multi-fault hard, cascading failure |

**Total: 37 fault types** across 10 categories, 3 difficulty tiers.

---

## Topology Variants for Testing

Each fault should be tested on at least one topology. Some faults only manifest on specific topologies.

| Topology | Routers | Hosts | Protocols | Use |
|----------|---------|-------|-----------|-----|
| **T1: 3-AS Full** (default) | 9 | 6 | eBGP + OSPF | All faults |
| **T2: Single-AS OSPF** | 4 | 4 | OSPF only | OSPF faults, intra-AS path faults |
| **T3: Linear 3-AS** | 6 | 4 | eBGP + OSPF | No redundant eBGP paths — single link failures are fatal |
| **T4: Dual-homed AS** | 6 | 4 | eBGP + OSPF | Multiple eBGP links between same AS pair — tests failover |

```
T1: 3-AS Full (current)              T2: Single-AS OSPF
AS64501    AS64502    AS64503         ┌───────────────────┐
r1──r2     r4──r5     r7──r8         │ r1──r2──r3──r4    │
│╲  │      │╲  │      │╲  │          │ │   │   │   │     │
r3 h1,h2   r6 h3,h4   r9 h5,h6      │ h1  h2  h3  h4   │
eBGP: r1↔r4, r4↔r7, r7↔r1           │ (OSPF area 0)     │
                                      └───────────────────┘

T3: Linear 3-AS                       T4: Dual-homed AS
AS64501     AS64502     AS64503       AS64501      AS64502
r1──r2 ── r3──r4 ── r5──r6           r1──r2  ──  r3──r4
│    │      │    │      │    │        │    │  ══  │    │
h1   h2     h3   h4     h5   h6      h1   h2     h3   h4
(single eBGP links, no triangle)      (dual eBGP links between AS pair)
```

---

## Fault Specifications

### Convention

Each fault entry follows this structure:
- **ID**: `F{NN}` — stable identifier for code/test references
- **Injection**: exact commands via `node.cmd()` or `vtysh`
- **Telemetry Signature**: what the agent should observe
- **Verification Test**: how the test suite confirms the fault took effect
- **Remediation**: the action that fixes it (what the agent must learn)
- **Undo**: how `fault_injector.py` reverses it programmatically
- **Parameters**: tunable values (delay amount, loss %, etc.)
- **Applicable Topologies**: which topologies exercise the fault meaningfully

---

## Category 1: L1/Physical Faults

### F01 — Link Failure ✅ IMPLEMENTED
**Difficulty:** Easy
**Injection:**
```python
node_a.cmd(f"ip link set {intf_a} down")
node_b.cmd(f"ip link set {intf_b} down")
```
**Telemetry Signature:**
- `ip -j -s link`: interface flags missing `UP`, `LOWER_UP`
- `show ip ospf neighbor json`: neighbor disappears (dead timer expires)
- `show bgp summary json`: peer state changes from `Established` to `Connect`/`Active` (after hold timer ~90s default, ~180s with FRR defaults)
- Ping through that link: 100% loss

**Verification Test:**
1. Check interface flags lack `UP` on both sides
2. Wait 5s, confirm OSPF neighbor gone
3. Ping across affected path fails

**Remediation:** `restore_link(router_a, router_b)` → `ip link set {intf} up`
**Undo:** Same as remediation
**Parameters:** Which link (intra-AS or eBGP)
**Applicable Topologies:** All. On T3 (linear), single eBGP link failure partitions the network.
**Real-world:** Fiber cut, power loss to switch, cable pull during maintenance.

---

### F02 — Latency Spike ✅ IMPLEMENTED
**Difficulty:** Easy
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root netem delay {delay_ms}ms")
```
**Telemetry Signature:**
- `tc -s qdisc show dev {intf}`: netem qdisc present with delay value
- Ping RTT increases by ~`delay_ms` per hop through the link
- If delay > BGP hold timer / 3 (~60s default), BGP keepalives fail → session drops
- Throughput drops (TCP congestion window shrinks with high RTT)

**Verification Test:**
1. Confirm netem qdisc installed (`tc -s qdisc`)
2. Ping through link shows elevated RTT

**Remediation:** `adjust_cost(router, intf, cost)` or physical fix → `tc qdisc del dev {intf} root`
**Undo:** `tc qdisc del dev {intf} root`
**Parameters:** `delay_ms` (50, 100, 200, 500)
**Applicable Topologies:** All
**Real-world:** Congested WAN link, satellite backhaul, misconfigured QoS policer, failing transceiver.

---

### F03 — Packet Loss
**Difficulty:** Easy
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root netem loss {loss_pct}%")
```
**Telemetry Signature:**
- `tc -s qdisc show dev {intf}`: netem with loss parameter
- `/proc/net/snmp` → TCP RetransSegs increases
- `ip -j -s link`: TX packets on sender ≠ RX packets on peer
- Ping shows intermittent drops (not 100% like link failure)
- Throughput degrades proportionally to loss rate

**Verification Test:**
1. Confirm netem qdisc installed with loss
2. Ping 20 packets, verify loss % ≈ configured %
3. Check TCP retransmit counter increased

**Remediation:** `tc qdisc del dev {intf} root`
**Undo:** Same
**Parameters:** `loss_pct` (1, 5, 10, 20, 50)
**Applicable Topologies:** All
**Real-world:** Failing NIC, congested buffer, wireless interference, lossy fiber.

---

### F04 — Packet Corruption
**Difficulty:** Easy
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root netem corrupt {corrupt_pct}%")
```
**Telemetry Signature:**
- `ip -j -s link`: `rx_crc_errors` or `rx_frame_errors` may increase (depends on where checksum is checked)
- `/proc/net/snmp` → TCP InErrs increases (checksum failures)
- Retransmits happen but differ from loss: some bad packets arrive and are discarded at TCP layer
- Link stays UP (distinguishes from link failure)

**Verification Test:**
1. Confirm netem qdisc with corrupt parameter
2. TCP transfer shows errors in `/proc/net/snmp`
3. Link is still UP

**Remediation:** `tc qdisc del dev {intf} root`
**Undo:** Same
**Parameters:** `corrupt_pct` (1, 5, 10)
**Applicable Topologies:** All
**Real-world:** EMI on copper, failing NIC, damaged fiber. Subtle — link appears up but data is garbled.

---

### F05 — Packet Reordering
**Difficulty:** Easy-Medium
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root netem delay 50ms reorder {reorder_pct}% 50%")
```
**Telemetry Signature:**
- `/proc/net/netstat` → TCPSACKReorder increases
- Average latency looks normal but jitter is high
- TCP throughput degrades despite low loss
- SACK blocks in TCP stats

**Verification Test:**
1. Confirm netem with reorder parameter
2. Check TCPSACKReorder counter before and after traffic generation

**Remediation:** `tc qdisc del dev {intf} root`
**Undo:** Same
**Parameters:** `reorder_pct` (10, 25, 50), base delay (50ms)
**Applicable Topologies:** All
**Real-world:** ECMP with asymmetric path latencies, LAG hashing issues in spine-leaf fabrics.

---

### F06 — Interface Flapping
**Difficulty:** Medium
**Injection:**
```python
# Start background flapping process in the node's namespace
node.cmd(f"bash -c 'while true; do ip link set {intf} down; sleep {down_s}; ip link set {intf} up; sleep {up_s}; done' &")
# Store the background PID for undo
flap_pid = node.cmd("echo $!").strip()
```
**Telemetry Signature:**
- OSPF neighbor oscillates: Full → Down → Init → Full (repeated)
- BGP `show bgp summary json`: uptime keeps resetting, state flaps between Established and Connect
- Interface counters show increasing carrier transitions
- Routes appear and disappear periodically
- Multiple telemetry reads at different times show different states

**Verification Test:**
1. Read OSPF neighbor state at t=0, t=5, t=12 — should show different states
2. BGP uptime < 10s after multiple cycles
3. Interface carrier count increases

**Remediation:** Physical fix (replace cable/transceiver). Agent should diagnose which link is flapping.
**Undo:** Kill the background process, bring interface up
**Parameters:** `down_s` (1-3), `up_s` (5-10)
**Applicable Topologies:** All. Particularly interesting on eBGP links (flapping triggers BGP route dampening in real networks).
**Real-world:** Loose fiber, failing transceiver, auto-negotiation loop. One of the most common NOC tickets. Facebook 2021 outage started with backbone link flapping.

---

## Category 2: L2/Data Link Faults

### F07 — Unidirectional Link Failure
**Difficulty:** Medium-Hard
**Injection:**
```python
node.cmd(f"iptables -A OUTPUT -o {intf} -j DROP")
```
**Telemetry Signature:**
- Affected node can receive but not send on that interface
- OSPF: peer declares neighbor dead (no hellos received), but local node still sees peer's hellos → asymmetric state
- BGP session drops (TCP requires bidirectional)
- `show ip ospf neighbor` shows different states on each side of the link
- Link is physically UP on both sides (`ip link` shows UP)
- This is notoriously hard to diagnose because one side looks healthy

**Verification Test:**
1. From fault-injected side: link shows UP, can see peer's OSPF hellos
2. From peer side: OSPF neighbor drops to Down
3. Ping from injected→peer fails, but ping peer→injected also fails (TCP handshake broken)

**Remediation:** Physical fix. Agent must identify which direction is broken.
**Undo:** `iptables -D OUTPUT -o {intf} -j DROP`
**Parameters:** Which direction (one-way or the other)
**Applicable Topologies:** All
**Real-world:** TX fiber cut with RX intact, UDLD failure, one-way spanning-tree misconfiguration. Major cause of L2 loops.

---

### F08 — Packet Duplication
**Difficulty:** Easy
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root netem duplicate {dup_pct}%")
```
**Telemetry Signature:**
- RX packet count on peer > TX packet count on sender
- TCP retransmit counter stays normal (distinguishes from loss)
- Possible out-of-order delivery
- Throughput may increase slightly (TCP handles dups) or applications may see duplicate requests

**Verification Test:**
1. Confirm netem with duplicate parameter
2. Send known number of packets, verify peer receives more

**Remediation:** `tc qdisc del dev {intf} root`
**Undo:** Same
**Parameters:** `dup_pct` (5, 10, 25)
**Applicable Topologies:** All
**Real-world:** Port mirroring misconfiguration, SPAN session errors, buggy NIC driver.

---

## Category 3: QoS/Traffic Faults

### F09 — Bandwidth Throttling
**Difficulty:** Medium
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root tbf rate {rate_kbit}kbit burst 10kb latency 50ms")
```
**Telemetry Signature:**
- `tc -s qdisc show dev {intf}`: tbf qdisc with dropped counter increasing
- Throughput drops to `rate_kbit` under load
- Latency increases under load (queuing delay)
- BGP keepalives still pass (small packets) — session stays up
- Silent degradation: everything "works" but slowly

**Verification Test:**
1. Confirm tbf qdisc installed
2. iperf through link shows throughput ≈ rate_kbit

**Remediation:** `tc qdisc del dev {intf} root`
**Undo:** Same
**Parameters:** `rate_kbit` (50, 100, 500, 1000)
**Applicable Topologies:** All
**Real-world:** ISP rate-limiting, link auto-negotiating at wrong speed (1G → 10M), QoS misconfiguration.

---

### F10 — Bandwidth Saturation
**Difficulty:** Medium
**Injection:**
```python
# Start iperf server on one end
peer_node.cmd("iperf -s -p 5001 &")
# Flood from the other
node.cmd(f"iperf -c {peer_ip} -p 5001 -t {duration} -b {bandwidth} &")
```
**Telemetry Signature:**
- `tc -s qdisc show`: dropped packets increase (queue overflow)
- `ip -j -s link`: TX bytes spike on sender
- Latency increases for all traffic sharing the link
- Possible BGP/OSPF keepalive failures under extreme saturation
- `/proc/net/snmp`: TCP retransmits increase for other flows

**Verification Test:**
1. Confirm iperf processes running
2. Measure latency increase for non-iperf traffic

**Remediation:** `rate_limit(router, intf, bw)` or identify and stop the flood source
**Undo:** Kill iperf processes
**Parameters:** `bandwidth` (10M, 50M, 100M), `duration` (30, 60, 120)
**Applicable Topologies:** All
**Real-world:** DDoS attack, backup job saturating WAN link, elephant flow.

---

### F11 — Jitter Storm
**Difficulty:** Medium-Hard
**Injection:**
```python
node.cmd(f"tc qdisc add dev {intf} root netem delay {base_ms}ms {jitter_ms}ms distribution normal")
```
**Telemetry Signature:**
- Average ping latency looks acceptable (~base_ms)
- But variance is extreme (p99 = base + 3*jitter)
- TCP throughput degrades due to RTO spikes
- BGP keepalives occasionally miss → brief session flaps
- OSPF dead timer may briefly expire
- Subtle: mean looks fine, tail latency is terrible

**Verification Test:**
1. Confirm netem with delay and jitter
2. Ping 50 packets, verify stddev is high relative to mean

**Remediation:** `tc qdisc del dev {intf} root`
**Undo:** Same
**Parameters:** `base_ms` (20, 50), `jitter_ms` (40, 80)
**Applicable Topologies:** All
**Real-world:** Wireless backhaul, satellite hops, congested IXP. Jitter is often more damaging than consistent high latency.

---

## Category 4: OSPF Faults

### F12 — OSPF Cost Change
**Difficulty:** Medium
**Injection:**
```python
node.cmd(f'vtysh -c "conf t" -c "interface {intf}" -c "ip ospf cost {cost}" -c "end"')
```
**Telemetry Signature:**
- `show ip ospf interface json`: cost changed on the interface
- `show ip route json`: traffic shifts to alternative paths
- Traceroute shows different path than before
- Subtle: no link down, no session loss, just suboptimal routing
- If cost is very high (65535), effectively removes the link from OSPF

**Verification Test:**
1. Traceroute before and after — path changes
2. `show ip ospf interface` confirms new cost

**Remediation:** `adjust_cost(router, intf, cost)` → restore original cost (default 10)
**Undo:** `vtysh -c "conf t" -c "interface {intf}" -c "ip ospf cost 10" -c "end"`
**Parameters:** `cost` (100, 1000, 65535)
**Applicable Topologies:** All. Best on T1/T2 where OSPF has multiple paths.
**Real-world:** Traffic engineering gone wrong, misconfigured cost during maintenance window.

---

### F13 — OSPF Hello/Dead Timer Mismatch
**Difficulty:** Medium
**Injection:**
```python
# Change timers on ONE side of an OSPF adjacency
node.cmd(f'vtysh -c "conf t" -c "interface {intf}" -c "ip ospf hello-interval 40" -c "ip ospf dead-interval 160" -c "end"')
```
**Telemetry Signature:**
- `show ip ospf neighbor json`: neighbor stuck in Init or Down (never reaches Full)
- `show ip ospf interface {intf} json`: shows mismatched hello/dead intervals
- OSPF routes through that link disappear from routing table
- Link is physically UP, BGP (if on same link) may still work
- Peers show each other in different states

**Verification Test:**
1. Wait 60s for adjacency to break
2. OSPF neighbor missing or stuck in Init
3. Routes through that link gone

**Remediation:** Fix timers: `vtysh -c "conf t" -c "interface {intf}" -c "ip ospf hello-interval 10" -c "ip ospf dead-interval 40" -c "end"`
**Undo:** Restore default timers (hello 10, dead 40)
**Parameters:** hello-interval (30, 40, 60), dead-interval (4x hello)
**Applicable Topologies:** All. On T2 (single AS), all routes go through OSPF so impact is maximal.
**Real-world:** One of the most common OSPF troubleshooting issues. Happens during router replacement or template errors. Every CCNA/CCNP covers this.

---

### F14 — OSPF MTU Mismatch
**Difficulty:** Medium
**Injection:**
```python
node.cmd(f"ip link set dev {intf} mtu 1400")
```
**Telemetry Signature:**
- `show ip ospf neighbor json`: neighbor stuck in ExStart/Exchange (DBD packets rejected)
- Link is physically UP, ping with small packets works
- Large pings (`ping -s 1400`) fail
- OSPF routes through that adjacency are lost
- Different from timer mismatch: stuck state is ExStart, not Init

**Verification Test:**
1. Wait 30s for adjacency to break
2. OSPF neighbor in ExStart state
3. Small ping works, large ping fails
4. `ip link show {intf}`: MTU shows 1400

**Remediation:** Fix MTU: `ip link set dev {intf} mtu 1500` or `vtysh -c "conf t" -c "interface {intf}" -c "ip ospf mtu-ignore" -c "end"`
**Undo:** `ip link set dev {intf} mtu 1500`
**Parameters:** mtu (1200, 1400)
**Applicable Topologies:** All
**Real-world:** Jumbo frame mismatch, tunnel encapsulation changing effective MTU. Top OSPF failure mode per Cisco docs.

---

### F15 — OSPF Area ID Mismatch
**Difficulty:** Medium
**Injection:**
```python
# Move interface from area 0 to area 1 on one side
node.cmd(f'vtysh -c "conf t" -c "interface {intf}" -c "ip ospf area 0.0.0.1" -c "end"')
```
**Telemetry Signature:**
- `show ip ospf neighbor json`: peer drops to Down immediately
- `show ip ospf interface {intf} json`: area ID differs from peer's
- Routes through that link disappear
- Link physically UP, BGP still works if present

**Verification Test:**
1. OSPF neighbor drops
2. `show ip ospf interface` shows area 0.0.0.1 on one side

**Remediation:** Restore area: `vtysh -c "conf t" -c "interface {intf}" -c "ip ospf area 0.0.0.0" -c "end"`
**Undo:** Same
**Parameters:** area ID to set (0.0.0.1, 0.0.0.2)
**Applicable Topologies:** All
**Real-world:** Config copy-paste errors during network expansion, area boundary changes.

---

### F16 — OSPF Daemon Kill
**Difficulty:** Medium
**Injection:**
```python
pid = FaultInjector._find_daemon_pid(node, "ospfd")
os.kill(pid, 9)
```
**Telemetry Signature:**
- OSPF neighbors on adjacent routers: peer goes Down (dead timer expires)
- BGP sessions stay up (bgpd still running)
- Routes learned via OSPF disappear from routing table
- `show ip route json`: only directly connected and BGP routes remain
- Intra-AS reachability may break if OSPF was the only path

**Verification Test:**
1. No ospfd PID in node's namespace
2. Adjacent routers' OSPF neighbors drop
3. OSPF routes gone from routing table

**Remediation:** `restart_daemon(router, "ospfd")` → `/usr/lib/frr/ospfd -d -A 127.0.0.1`
**Undo:** Same
**Parameters:** Which router
**Applicable Topologies:** All. On T2 (OSPF-only), this is devastating.
**Real-world:** Daemon crash, OOM kill, process segfault. FRR ospfd has had stability issues in older versions.

---

## Category 5: BGP Control Plane Faults

### F17 — BGP Session Kill ✅ IMPLEMENTED
**Difficulty:** Medium
**Injection:**
```python
pid = FaultInjector._find_daemon_pid(node, "bgpd")
os.kill(pid, 9)
```
**Telemetry Signature:**
- All BGP sessions on that router drop (peers show state != Established)
- Peers withdraw routes learned from this router
- Traffic shifts to alternative paths (if available)
- OSPF still works — intra-AS routing unaffected

**Verification Test:**
1. No bgpd PID in node's namespace
2. Peer routers show BGP session down

**Remediation:** `restart_daemon(router, "bgpd")`
**Undo:** `/usr/lib/frr/bgpd -d -A 127.0.0.1`
**Parameters:** Which router (border vs internal)
**Applicable Topologies:** All
**Real-world:** Daemon crash, memory exhaustion, misconfigured update causing assertion failure.

---

### F18 — BGP Route Withdrawal
**Difficulty:** Medium
**Injection:**
```python
# Remove redistribution so no routes are advertised
node.cmd(f'vtysh -c "conf t" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "no redistribute connected" -c "no redistribute ospf" -c "end"')
```
**Telemetry Signature:**
- `show bgp summary json`: peer sessions stay Established but pfxRcd drops to 0
- Routes to this AS's subnets disappear from remote routers
- Hosts in other ASes cannot reach hosts in the affected AS
- All links up, all sessions up — the "Facebook 2021" scenario

**Verification Test:**
1. BGP sessions still Established
2. pfxRcd = 0 on neighboring peers
3. Cross-AS ping fails, intra-AS ping still works

**Remediation:** Restore redistribution: `vtysh -c "conf t" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "redistribute connected" -c "redistribute ospf" -c "end"`
**Undo:** Same
**Parameters:** Which router, which redistribute to remove
**Applicable Topologies:** All. On T3 (linear), affects reachability to all downstream ASes.
**Real-world:** Facebook Oct 2021 outage — automated tool withdrew all BGP routes. Also: premature decommissioning of a prefix during migration.

---

### F19 — BGP Session Flood (Prefix Explosion)
**Difficulty:** Hard
**Injection:**
```python
for i in range(num_prefixes):
    node.cmd(f'vtysh -c "conf t" -c "router bgp {asn}" -c "network 10.{100+i}.0.0/16" -c "end"')
```
**Telemetry Signature:**
- `show bgp summary json`: MsgSent spikes, pfxRcd grows large on peers
- Convergence slows (route processing backlog)
- Memory usage increases
- Other BGP sessions may flap (keepalives delayed while processing flood)
- Route table grows abnormally: `show ip route json` has many more entries

**Verification Test:**
1. Route count before vs after (should increase by num_prefixes)
2. BGP message counters elevated

**Remediation:** Remove injected prefixes, clear BGP
**Undo:** Loop removing `no network 10.{100+i}.0.0/16`
**Parameters:** `num_prefixes` (50, 100, 200)
**Applicable Topologies:** All
**Real-world:** Route table explosion, BGP optimizer bugs, full-table leak from upstream. Global BGP table exceeding 1M routes is a recurring NANOG concern.

---

### F20 — BGP Prefix Filter (Accidental Block)
**Difficulty:** Hard
**Injection:**
```python
node.cmd(f'vtysh -c "conf t" -c "ip prefix-list BLOCK_ALL deny any" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "neighbor {peer_ip} prefix-list BLOCK_ALL in" -c "end"')
```
**Telemetry Signature:**
- `show bgp summary json`: session Established but pfxRcd = 0 from that peer
- Routes from that peer disappear
- May have alternate paths via other peers (partial impact)
- Tricky: looks similar to route withdrawal (F18) but cause is a filter, not missing redistribution

**Verification Test:**
1. BGP session up, pfxRcd = 0
2. `show bgp neighbors {peer} received-prefix-filter` shows filtered prefixes

**Remediation:** Remove filter: `vtysh -c "conf t" -c "no ip prefix-list BLOCK_ALL" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "no neighbor {peer_ip} prefix-list BLOCK_ALL in" -c "end"`
**Undo:** Same
**Parameters:** Which peer to filter
**Applicable Topologies:** All
**Real-world:** Overly restrictive prefix filters, `deny any` without permit clause. FRR has had bugs around prefix-list handling.

---

## Category 6: BGP Policy Faults

### F21 — BGP Route Leak
**Difficulty:** Medium-Hard
**Injection:**
```python
# Announce a prefix belonging to another AS
node.cmd(f'vtysh -c "conf t" -c "router bgp {asn}" -c "network {victim_prefix}" -c "end"')
```
**Telemetry Signature:**
- `show bgp ipv4 unicast {prefix}`: multiple paths from different ASes
- The leaked route may be preferred (shorter AS path from the leaker)
- Traffic to the victim prefix gets misdirected to the leaker
- Traceroute shows unexpected path
- Subtle: everything "works" but traffic goes to the wrong place

**Verification Test:**
1. Two different origins for the same prefix in BGP table
2. Traceroute from remote AS shows path through leaker, not originator

**Remediation:** `block_prefix(router, prefix)` → remove the unauthorized network statement
**Undo:** `vtysh -c "conf t" -c "router bgp {asn}" -c "no network {victim_prefix}" -c "end"`
**Parameters:** Which prefix to leak, from which AS
**Applicable Topologies:** All (need ≥2 ASes)
**Real-world:** Pakistan Telecom accidentally hijacking YouTube (2008), numerous route leak incidents documented by BGPStream.

---

### F22 — BGP Hijack (More-Specific Prefix)
**Difficulty:** Hard
**Injection:**
```python
# Announce a more-specific prefix to attract traffic
# If victim has 192.168.1.0/24, announce 192.168.1.0/25 and 192.168.1.128/25
node.cmd(f'vtysh -c "conf t" -c "ip route 192.168.1.0/25 Null0" -c "ip route 192.168.1.128/25 Null0" -c "router bgp {asn}" -c "network 192.168.1.0/25" -c "network 192.168.1.128/25" -c "end"')
```
**Telemetry Signature:**
- `show bgp`: more-specific prefixes appear from unexpected origin AS
- Longest-prefix match means these ALWAYS win over the /24
- Traffic to the victim's hosts gets blackholed (routed to Null0 on hijacker)
- All BGP sessions healthy, no link failures — pure control plane attack

**Verification Test:**
1. /25 prefixes in BGP table from hijacker AS
2. Ping to victim hosts fails (blackholed)
3. Traceroute shows path ending at hijacker

**Remediation:** `block_prefix(router, prefix)` on the hijacker, or apply prefix filters on peers
**Undo:** Remove the static routes and network statements
**Parameters:** Which prefix to hijack, how specific (/25, /26)
**Applicable Topologies:** All (need ≥2 ASes)
**Real-world:** Numerous BGP hijacking incidents. Pakistan/YouTube (2008), Amazon Route 53 hijack (2018), cryptocurrency theft via BGP hijack.

---

### F23 — BGP Local-Preference Manipulation
**Difficulty:** Medium
**Injection:**
```python
node.cmd(f'vtysh -c "conf t" -c "route-map HIGH_LOCPREF permit 10" -c "set local-preference 200" -c "exit" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "neighbor {peer_ip} route-map HIGH_LOCPREF in" -c "end"')
```
**Telemetry Signature:**
- `show bgp ipv4 unicast`: routes via that peer have locprf=200 (default is 100)
- Traffic shifts to suboptimal path (local-pref overrides AS-path length)
- Latency may increase for cross-AS traffic
- No sessions drop, no links down — just wrong path selection

**Verification Test:**
1. `show bgp` confirms locprf=200 on affected routes
2. Traceroute shows different (suboptimal) path

**Remediation:** Remove route-map: `vtysh -c "conf t" -c "no route-map HIGH_LOCPREF" -c "end"` and clear BGP soft in
**Undo:** Same
**Parameters:** local-pref value (150, 200, 300), which peer
**Applicable Topologies:** T1, T4 (need multiple paths for local-pref to matter)
**Real-world:** Traffic engineering misconfiguration. Local-pref overrides everything else, so one wrong value redirects all traffic.

---

### F24 — BGP AS-Path Prepending Error
**Difficulty:** Medium-Hard
**Injection:**
```python
node.cmd(f'vtysh -c "conf t" -c "route-map PREPEND permit 10" -c "set as-path prepend {asn} {asn} {asn} {asn} {asn}" -c "exit" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "neighbor {peer_ip} route-map PREPEND out" -c "end"')
```
**Telemetry Signature:**
- `show bgp neighbors {peer} advertised-routes`: shows prepended AS path
- Neighboring AS stops preferring this path (longer AS path)
- Traffic asymmetry: outbound follows one path, return traffic follows another
- May cause traffic to take a much longer physical path

**Verification Test:**
1. Advertised routes show extended AS path
2. Return path (traceroute from remote) avoids prepended link

**Remediation:** Remove route-map: `vtysh -c "conf t" -c "no route-map PREPEND" -c "end"`
**Undo:** Same
**Parameters:** Number of prepends (3, 5, 10), which peer
**Applicable Topologies:** T1, T4 (need alternate paths)
**Real-world:** Operators add prepends too broadly (all prefixes instead of one), or forget to remove after maintenance. Cloudflare has written about prepend abuse.

---

### F25 — BGP Community Mistagging
**Difficulty:** Hard
**Injection:**
```python
node.cmd(f'vtysh -c "conf t" -c "route-map NO_EXPORT permit 10" -c "set community no-export" -c "exit" -c "router bgp {asn}" -c "address-family ipv4 unicast" -c "neighbor {peer_ip} route-map NO_EXPORT out" -c "end"')
```
**Telemetry Signature:**
- Peer receives routes but does NOT re-advertise them (no-export prevents eBGP re-advertisement)
- Third AS loses routes to the originator
- `show bgp community no-export` on the neighbor shows tagged routes
- Two-AS hop reachability works, three-AS hop fails
- Partial connectivity: some paths work, others don't

**Verification Test:**
1. Neighbor has routes with no-export community
2. Third AS has no routes to originator
3. Cross-AS ping: direct neighbor works, remote AS fails

**Remediation:** Remove community tag: `vtysh -c "conf t" -c "no route-map NO_EXPORT" -c "end"`
**Undo:** Same
**Parameters:** Community type (no-export, no-advertise), which peer
**Applicable Topologies:** T1 (need ≥3 ASes for no-export to matter)
**Real-world:** Community mistagging is a leading cause of partial Internet outages. ISPs use communities heavily for traffic engineering.

---

## Category 7: Firewall/ACL Faults

### F26 — Selective Packet Drop (ACL)
**Difficulty:** Medium
**Injection:**
```python
# Block specific protocol or subnet
node.cmd(f"iptables -A FORWARD -p tcp --dport 179 -j DROP")  # blocks BGP
# OR
node.cmd(f"iptables -A FORWARD -s {subnet} -j DROP")  # blocks subnet
```
**Telemetry Signature:**
- If blocking BGP (tcp/179): BGP hold timer expires (~90s), session drops, but OSPF/ping may still work
- If blocking subnet: partial reachability loss, specific hosts unreachable
- `iptables -L -v -n`: drop counter incrementing on the rule
- Tricky: looks different depending on what's blocked

**Verification Test:**
1. iptables rule present with incrementing counter
2. Affected protocol/subnet unreachable
3. Unblocked traffic still works

**Remediation:** Remove the iptables rule
**Undo:** `iptables -D FORWARD ...` or `iptables -F FORWARD`
**Parameters:** What to block (tcp/179, specific subnet, icmp)
**Applicable Topologies:** All
**Real-world:** Firewall rule mistakes after maintenance. One of the top causes of network downtime per Noction research.

---

### F27 — Network Partition (Selective Isolation)
**Difficulty:** Hard
**Injection:**
```python
# Block all data-plane traffic between two ASes on both border routers
node_a.cmd(f"iptables -A FORWARD -d {as_b_subnet} -j DROP")
node_a.cmd(f"iptables -A FORWARD -s {as_b_subnet} -j DROP")
node_b.cmd(f"iptables -A FORWARD -d {as_a_subnet} -j DROP")
node_b.cmd(f"iptables -A FORWARD -s {as_a_subnet} -j DROP")
```
**Telemetry Signature:**
- BGP sessions may stay up (control plane on loopback IPs)
- Data plane traffic between the two ASes is dropped
- Partial reachability: h1→h5 works (via third AS), h1→h3 fails
- Asymmetric impact makes diagnosis hard

**Verification Test:**
1. Ping between isolated subnets fails
2. Ping to third AS still works
3. BGP sessions remain up (control plane unaffected)

**Remediation:** `iptables -F FORWARD` on affected routers
**Undo:** Same
**Parameters:** Which AS pair to isolate
**Applicable Topologies:** T1 (need ≥3 ASes for partial partition). On T3 (linear), partition is total.
**Real-world:** Firewall rule errors, VLAN misconfiguration, split-brain scenarios.

---

### F28 — Control Plane Isolation
**Difficulty:** Hard
**Injection:**
```python
# Block only BGP and OSPF control plane, let data plane pass
node.cmd("iptables -A INPUT -p tcp --dport 179 -j DROP")   # incoming BGP
node.cmd("iptables -A OUTPUT -p tcp --dport 179 -j DROP")  # outgoing BGP
node.cmd("iptables -A INPUT -p 89 -j DROP")                # OSPF (protocol 89)
node.cmd("iptables -A OUTPUT -p 89 -j DROP")
```
**Telemetry Signature:**
- BGP and OSPF sessions drop on this router
- But existing data-plane forwarding continues (FIB entries persist until they age out)
- Network initially works, then gradually breaks as routes expire
- `show bgp summary`: all peers down. `show ip ospf neighbor`: empty
- Stale forwarding creates "it works for some traffic" confusion

**Verification Test:**
1. BGP and OSPF sessions down
2. Data forwarding works initially (stale FIB)
3. After route timeout, forwarding breaks

**Remediation:** `iptables -F INPUT; iptables -F OUTPUT`
**Undo:** Same
**Parameters:** Which router
**Applicable Topologies:** All
**Real-world:** Host firewall accidentally blocking routing protocols, security hardening gone wrong.

---

## Category 8: Routing Logic Faults

### F29 — Routing Loop
**Difficulty:** Hard
**Injection:**
```python
# Create circular static routes that override dynamic routing
node_a.cmd(f'vtysh -c "conf t" -c "ip route {target_prefix} {node_b_ip}" -c "end"')
node_b.cmd(f'vtysh -c "conf t" -c "ip route {target_prefix} {node_a_ip}" -c "end"')
```
**Telemetry Signature:**
- `/proc/net/snmp`: OutTimeExcds (ICMP TTL exceeded) increases
- Traceroute shows packets bouncing between the two routers
- Ping: 100% loss with TTL exceeded errors
- `ip -j -s link` on both routers: high TX/RX traffic between them (loop amplifies)
- Routes in `show ip route` show static route overriding dynamic

**Verification Test:**
1. Traceroute shows oscillating between two hops
2. ICMP TTL exceeded counter increases
3. Ping to target fails

**Remediation:** Remove static routes: `vtysh -c "conf t" -c "no ip route {target_prefix} {next_hop}" -c "end"`
**Undo:** Same
**Parameters:** Which prefix, which two routers
**Applicable Topologies:** All
**Real-world:** Static route misconfiguration during failover, redistribution between protocols creating loops. Classic routing textbook scenario that happens regularly.

---

### F30 — BGP Blackhole (Null Route)
**Difficulty:** Hard
**Injection:**
```python
node.cmd(f'vtysh -c "conf t" -c "ip route {prefix} Null0" -c "router bgp {asn}" -c "redistribute static" -c "end"')
```
**Telemetry Signature:**
- `show ip route {prefix}`: "directly connected, Null0"
- Traffic reaches the router, then is silently dropped (no ICMP unreachable)
- Ping from remote hosts: 100% loss with no error messages
- BGP sessions all Established, routes look valid
- Control plane completely healthy — data plane broken

**Verification Test:**
1. Route to target prefix points to Null0
2. Ping from remote fails with no ICMP error (silent drop)
3. All BGP sessions up

**Remediation:** Remove null route and static redistribution
**Undo:** `vtysh -c "conf t" -c "no ip route {prefix} Null0" -c "router bgp {asn}" -c "no redistribute static" -c "end"`
**Parameters:** Which prefix, which router
**Applicable Topologies:** All
**Real-world:** RTBH (Remotely Triggered Black Hole) misconfiguration. RTBH is a legitimate DDoS mitigation technique (RFC 7999) — when misconfigured, it blackholes legitimate traffic. Used by Cloudflare, Akamai extensively.

---

### F31 — Silent Blackhole via Aggregate Route
**Difficulty:** Very Hard
**Injection:**
```python
# Create summary route to Null0, remove the actual host route component
node.cmd(f'vtysh -c "conf t" -c "ip route {summary_prefix} Null0" -c "router bgp {asn}" -c "network {summary_prefix}" -c "end"')
# Delete the specific host-facing route
node.cmd(f"ip route del {host_subnet} dev {host_intf}")
```
**Telemetry Signature:**
- BGP advertises the summary prefix globally — looks valid everywhere
- Remote routers have a valid route → control plane says "reachable"
- Traffic arrives at the aggregating router, matches Null0 → silently dropped
- `show bgp` on every router looks correct
- Only detectable by end-to-end reachability test (ping) or checking local routing table on the aggregator

**Verification Test:**
1. Remote BGP tables show the prefix as valid
2. Ping from remote host fails
3. Local `show ip route` on aggregator shows Null0

**Remediation:** Restore the host route or remove the Null0 discard
**Undo:** Restore routes
**Parameters:** Which summary prefix
**Applicable Topologies:** All
**Real-world:** Route aggregation misconfiguration in ISP networks. When a component route is lost but the aggregate persists, traffic silently drops.

---

### F32 — OSPF-BGP Redistribution Loop
**Difficulty:** Very Hard
**Injection:**
```python
# Create mutual redistribution without filters
node.cmd(f'vtysh -c "conf t" -c "router ospf" -c "redistribute bgp" -c "exit" -c "router bgp {asn}" -c "redistribute ospf" -c "end"')
```
**Telemetry Signature:**
- Route count in `show ip route json` grows unexpectedly
- Routes appear with wrong protocol origin (BGP routes showing as OSPF)
- Administrative distance battles cause route flapping
- CPU usage increases on the redistributing router
- Potential routing loops

**Verification Test:**
1. Route count before vs after increases
2. Routes show wrong originating protocol
3. Route flapping visible in consecutive reads

**Remediation:** Remove mutual redistribution, add route-maps to filter
**Undo:** `vtysh -c "conf t" -c "router ospf" -c "no redistribute bgp" -c "exit" -c "router bgp {asn}" -c "no redistribute ospf" -c "end"`
**Parameters:** Which router (border routers are most dangerous)
**Applicable Topologies:** T1 (need both OSPF and BGP)
**Real-world:** Redistribution without filtering is one of the most dangerous misconfigurations. Happens during IGP migration or connecting legacy segments. Every CCNP covers this.

---

## Category 9: System Faults

### F33 — Control Plane CPU Exhaustion
**Difficulty:** Medium
**Injection:**
```python
# CPU hog in the router's namespace
node.cmd("dd if=/dev/urandom | gzip > /dev/null &")
node.cmd("dd if=/dev/urandom | gzip > /dev/null &")
cpu_pids = node.cmd("jobs -p").strip()
```
**Telemetry Signature:**
- Routing protocol timers start expiring: OSPF dead-interval breached, BGP holdtimer expiry
- `vtysh` commands respond slowly
- Packet forwarding slows (higher latency on all interfaces)
- Protocol sessions flap intermittently
- Unlike link faults, ALL interfaces/sessions on this router are affected

**Verification Test:**
1. vtysh response time > 5s
2. OSPF/BGP sessions flapping on this router
3. CPU-hogging processes running

**Remediation:** Kill the CPU-hogging processes
**Undo:** `kill` the background PIDs
**Parameters:** Number of CPU-hog processes (1-4)
**Applicable Topologies:** All
**Real-world:** Crypto mining malware on routers, route table explosion causing CPU exhaustion, software bugs in routing daemons.

---

### F34 — Stale Routes After Daemon Crash
**Difficulty:** Hard
**Injection:**
```python
# Kill ospfd without graceful shutdown
pid = FaultInjector._find_daemon_pid(node, "ospfd")
os.kill(pid, 9)  # SIGKILL
time.sleep(5)
# Restart with wrong cost
node.cmd("/usr/lib/frr/ospfd -d -A 127.0.0.1")
time.sleep(2)
node.cmd(f'vtysh -c "conf t" -c "interface {intf}" -c "ip ospf cost 1000" -c "end"')
```
**Telemetry Signature:**
- During restart: stale routes on neighbors (or routes withdrawn)
- After restart: new cost causes suboptimal path
- `show ip ospf database`: LSA age anomalies
- Compound fault: transient outage + persistent misconfiguration
- Agent must detect both the recovery AND the lingering misconfig

**Verification Test:**
1. OSPF adjacency re-established after restart
2. Cost is wrong on the interface
3. Traffic takes suboptimal path

**Remediation:** Fix OSPF cost back to default
**Undo:** Correct the cost
**Parameters:** Which router, which interface, wrong cost value
**Applicable Topologies:** All
**Real-world:** Daemon crashes followed by restart with stale config. OSPF graceful restart (RFC 3623) is supposed to handle this but often fails.

---

## Category 10: Compound Faults

### F35 — Multi-Fault Easy (2 independent faults)
**Difficulty:** Hard
**Injection:** Combine 2 faults from Easy/Medium tiers:
- Example: F01 (link failure on r1-r4) + F02 (latency on r7-r8)
- Example: F03 (packet loss on r2-r3) + F17 (BGP kill on r5)

**Telemetry Signature:**
- Two independent anomalies visible in different parts of the network
- Agent must identify BOTH root causes, not just the more obvious one
- Remediation of one doesn't fix the other

**Verification Test:**
1. Both fault signatures independently verifiable
2. Fixing one still leaves the other
3. Only full remediation resolves all issues

**Parameters:** Which 2 faults to combine, which locations
**Applicable Topologies:** T1 (largest topology, most room for independent faults)

---

### F36 — Multi-Fault Hard (2-3 interacting faults)
**Difficulty:** Very Hard
**Injection:** Combine 2-3 faults that interact:
- Example: F12 (OSPF cost change forcing traffic through r1-r4) + F09 (bandwidth throttle on r1-r4)
- Example: F23 (local-pref manipulation) + F07 (unidirectional failure on the now-preferred path)
- Example: F18 (route withdrawal on r4) + F22 (hijack from r7) + F02 (latency on remaining path)

**Telemetry Signature:**
- Faults mask or amplify each other
- One fault may look like the root cause, but fixing it reveals the second
- Red herrings: one symptom may be a side effect of the other fault

**Verification Test:**
1. Multiple independent fault signatures
2. Partial remediation may worsen the situation
3. Correct ordering of fixes matters

**Parameters:** Which faults, which locations, ordering
**Applicable Topologies:** T1

---

### F37 — Cascading Failure
**Difficulty:** Very Hard
**Injection:** One fault triggers a chain reaction:
- Example: F10 (bandwidth saturation on r1-r4) → causes BGP holdtimer expiry → routes shift → overloads alternate link → more sessions drop
- Example: F06 (interface flapping on eBGP link) → route dampening removes path → traffic shifts → congests alternate path

**Telemetry Signature:**
- Initial fault is visible
- Secondary effects appear 30-90s later
- By the time agent investigates, multiple things are broken
- Root cause is NOT the most visible symptom

**Verification Test:**
1. Initial fault injected
2. Wait for cascade
3. Multiple secondary symptoms observable
4. Fixing root cause resolves cascading effects

**Parameters:** Initial fault, timing
**Applicable Topologies:** T1 (need redundant paths for cascading behavior)

---

## Implementation Checklist

### Tier 1 — Implement First (unique diagnostic signatures)
| ID | Fault | Status |
|----|-------|--------|
| F01 | Link failure | ✅ Done |
| F02 | Latency spike | ✅ Done |
| F17 | BGP session kill | ✅ Done |
| F03 | Packet loss | ⬜ |
| F06 | Interface flapping | ⬜ |
| F07 | Unidirectional link failure | ⬜ |
| F12 | OSPF cost change | ⬜ |
| F13 | OSPF hello/dead timer mismatch | ⬜ |
| F18 | BGP route withdrawal | ⬜ |
| F26 | Selective ACL drop | ⬜ |
| F30 | BGP blackhole | ⬜ |

### Tier 2 — Expand Coverage
| ID | Fault | Status |
|----|-------|--------|
| F04 | Packet corruption | ⬜ |
| F05 | Packet reordering | ⬜ |
| F08 | Packet duplication | ⬜ |
| F09 | Bandwidth throttling | ⬜ |
| F10 | Bandwidth saturation | ⬜ |
| F14 | OSPF MTU mismatch | ⬜ |
| F15 | OSPF area ID mismatch | ⬜ |
| F16 | OSPF daemon kill | ⬜ |
| F21 | BGP route leak | ⬜ |
| F23 | BGP local-pref manipulation | ⬜ |
| F29 | Routing loop | ⬜ |
| F33 | CPU exhaustion | ⬜ |

### Tier 3 — Hard/Compound
| ID | Fault | Status |
|----|-------|--------|
| F11 | Jitter storm | ⬜ |
| F19 | BGP session flood | ⬜ |
| F20 | BGP prefix filter block | ⬜ |
| F22 | BGP hijack | ⬜ |
| F24 | AS-path prepending error | ⬜ |
| F25 | BGP community mistagging | ⬜ |
| F27 | Network partition | ⬜ |
| F28 | Control plane isolation | ⬜ |
| F31 | Silent blackhole via aggregate | ⬜ |
| F32 | Redistribution loop | ⬜ |
| F34 | Stale routes after crash | ⬜ |
| F35 | Multi-fault easy | ⬜ |
| F36 | Multi-fault hard | ⬜ |
| F37 | Cascading failure | ⬜ |

---

## Testing Protocol

Each fault test follows this sequence:

```
1. Start topology (T1 by default)
2. Verify baseline health (all BGP/OSPF up, full reachability)
3. Record baseline telemetry snapshot
4. Inject fault
5. Wait for fault to manifest (varies: 0s for tc, 60s for timer mismatch)
6. Verify fault effect:
   a. Primary signature present (e.g., interface down)
   b. Secondary effects observable (e.g., OSPF neighbor lost)
   c. Telemetry delta from baseline is as expected
7. Verify ground truth is correctly recorded
8. Undo fault
9. Wait for recovery
10. Verify recovery:
    a. Primary signature resolved
    b. Full reachability restored (ping all)
    c. BGP/OSPF convergence complete
11. Stop topology, check no stale state
```

For compound faults (F35-F37), step 6 includes verifying each sub-fault independently, and step 8 tests partial undo (fixing one fault while the other persists).
