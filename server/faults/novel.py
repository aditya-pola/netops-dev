"""Research-grounded novel faults (NF01-NF12).

Targeting diagnostic gaps identified in:
- Gill et al. 2011 (SIGCOMM) — data center network failures
- Meza et al. 2018 (IMC) — data center reliability at scale
- Goldberg 2014 (CACM) — BGP security

See docs/research/NOVEL_FAULTS.md for full design rationale.
"""

from __future__ import annotations

import os
import random

from server.constants import GroundTruth, AS_CONFIGS, INTRA_AS_LINKS, EBGP_PEERS


# ── Category A: Human Error Faults ──────────────────────────────────


def inject_maintenance_drain_failure(injector, router: str, peer: str) -> GroundTruth:
    """NF01 — Incomplete maintenance drain + daemon kill.

    OSPF cost maxed on all interfaces (drain), but one BGP peer still sends
    traffic. Then OSPF daemon killed. Agent must recognize the incomplete drain
    is the root cause, not just the dead daemon. (Meza 2018: maintenance = 17%)
    """
    from server.faults.ospf import inject_ospf_cost_change, inject_ospf_daemon_kill

    node = injector._nm.get_router(router)
    drained_intfs = []
    for intf_proxy in node.intfList():
        if intf_proxy.name != "lo":
            node.cmd(
                f'vtysh -c "conf t" -c "interface {intf_proxy.name}" '
                f'-c "ip ospf cost 65535" -c "end"'
            )
            drained_intfs.append(intf_proxy.name)

    inject_ospf_daemon_kill(injector, router)

    def undo():
        pass  # ospf_daemon_kill undo already registered

    return injector._register(GroundTruth(
        fault_type="maintenance_drain_failure",
        component=router,
        details={"router": router, "drained_intfs": drained_intfs,
                 "undrained_bgp_peer": peer,
                 "sub_faults": ["ospf_cost_max_all", "ospf_daemon_kill"]},
    ), undo)


def inject_config_typo_redundant(injector, router: str, peer_a: str,
                                  peer_b: str) -> GroundTruth:
    """NF02 — Same prefix filter on both eBGP paths (redundancy defeated).

    Both inbound paths for a prefix are blocked by identical misconfiguration.
    All BGP sessions up, all links up, but one prefix unreachable from both
    directions. (Gill 2011: redundancy only 40% effective)
    """
    from server.faults.bgp_control import inject_bgp_prefix_filter

    inject_bgp_prefix_filter(injector, router, peer_a)
    inject_bgp_prefix_filter(injector, router, peer_b)

    return injector._register(GroundTruth(
        fault_type="config_typo_redundant",
        component=router,
        details={"router": router, "filtered_peers": [peer_a, peer_b],
                 "sub_faults": ["bgp_prefix_filter", "bgp_prefix_filter"]},
    ), lambda: None)


def inject_wrong_device(injector, intended: str, actual: str) -> GroundTruth:
    """NF03 — BGP daemon killed on wrong router during maintenance.

    Alert hints at maintenance on `intended`, but bgpd is killed on `actual`.
    Tests whether agent follows evidence vs. assumptions. (Meza 2018: accidents = 11%)
    """
    from server.faults.bgp_control import inject_bgp_session_kill

    inject_bgp_session_kill(injector, actual)

    return injector._register(GroundTruth(
        fault_type="wrong_device",
        component=actual,
        details={"intended_target": intended, "actual_target": actual,
                 "hint": f"Maintenance planned on {intended}",
                 "sub_faults": ["bgp_session_kill"]},
    ), lambda: None)


# ── Category B: Transient / Intermittent Faults ─────────────────────


def inject_micro_flapping(injector, router: str, peer: str,
                           loss_pct: int = 20) -> GroundTruth:
    """NF04 — Sub-second interface flapping (firmware bug pattern).

    Interface stays "up" but accumulates packet loss. OSPF adjacency holds
    (dead timer never expires). Agent sees elevated error counters + loss
    but interface shows UP. (Gill 2011: 250 link-down events/hour, no impact)

    Sim: netem loss without link down. Real: sub-second flap loop.
    """
    intf = injector._get_link_intf(router, peer)
    node = injector._nm.get_router(router)

    node.cmd(f"tc qdisc add dev {intf.name} root netem loss {loss_pct}% corrupt 1%")

    def undo():
        node.cmd(f"tc qdisc del dev {intf.name} root")

    return injector._register(GroundTruth(
        fault_type="micro_flapping",
        component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "interface": intf.name,
                 "loss_pct": loss_pct,
                 "visible_symptom": "elevated_errors_interface_up"},
    ), undo)


def inject_transient_loop(injector, router_a: str, router_b: str,
                           prefix: str = "192.168.99.0/24") -> GroundTruth:
    """NF05 — OSPF reconvergence creates temporary routing loop.

    Cost change triggers reconvergence; staggered FIB update creates a
    transient loop. By investigation time the loop has resolved, but counter
    evidence (TTL-exceeded) remains. (Gill 2011 + Meza 2018: transient/undetermined)

    Sim: cost change + static route loop + advance time + remove loop.
    """
    from server.faults.ospf import inject_ospf_cost_change

    node_a = injector._nm.get_router(router_a)
    node_b = injector._nm.get_router(router_b)
    intf_a = injector._get_link_intf(router_a, router_b)
    intf_b = injector._get_link_intf(router_b, router_a)

    inject_ospf_cost_change(injector, router_a, router_b, cost=1000)

    node_a.cmd(f"ip route add {prefix} via {intf_b.IP()}")
    node_b.cmd(f"ip route add {prefix} via {intf_a.IP()}")

    engine = getattr(injector._nm, '_engine', None)
    if engine:
        engine.advance(15)

    node_a.cmd(f"ip route del {prefix} via {intf_b.IP()}")
    node_b.cmd(f"ip route del {prefix} via {intf_a.IP()}")

    def undo():
        pass  # ospf_cost_change undo already registered; loop routes already removed

    return injector._register(GroundTruth(
        fault_type="transient_loop",
        component=f"{router_a}-{router_b}",
        details={"router_a": router_a, "router_b": router_b,
                 "prefix": prefix, "residual_cost": 1000,
                 "visible_symptom": "elevated_ttl_exceeded_counters",
                 "sub_faults": ["ospf_cost_change"]},
    ), undo)


# ── Category C: Topology-Correlated Failures ────────────────────────


def inject_correlated_outage(injector, router: str) -> GroundTruth:
    """NF06 — Kill all daemons + down all interfaces on a central router.

    Simulates aggregation switch failure (Gill 2011): single device failure
    cascades to all connected neighbors. Agent must identify one root cause
    among 3-4 simultaneous failures.
    """
    node = injector._nm.get_router(router)

    killed = []
    pid = injector._find_daemon_pid(node, "ospfd")
    if pid:
        os.kill(pid, 9)
        killed.append("ospfd")
    pid = injector._find_daemon_pid(node, "bgpd")
    if pid:
        os.kill(pid, 9)
        killed.append("bgpd")

    downed_intfs = []
    for intf_proxy in node.intfList():
        if intf_proxy.name != "lo":
            node.cmd(f"ip link set {intf_proxy.name} down")
            downed_intfs.append(intf_proxy.name)

    def undo():
        for intf_name in downed_intfs:
            node.cmd(f"ip link set {intf_name} up")
        node.cmd("/usr/lib/frr/ospfd -d -A 127.0.0.1")
        node.cmd("/usr/lib/frr/bgpd -d -A 127.0.0.1")

    neighbors = []
    for asn, links in INTRA_AS_LINKS.items():
        for a, b in links:
            if a == router:
                neighbors.append(b)
            elif b == router:
                neighbors.append(a)

    return injector._register(GroundTruth(
        fault_type="correlated_outage",
        component=router,
        details={"router": router, "killed_daemons": killed,
                 "downed_interfaces": downed_intfs,
                 "affected_neighbors": neighbors,
                 "sub_faults": ["ospf_daemon_kill", "bgp_session_kill", "all_links_down"]},
    ), undo)


def inject_dual_link_failure(injector, router: str) -> GroundTruth:
    """NF07 — Both eBGP links of a border router fail (shared fiber conduit).

    Partitions one AS from its two eBGP neighbors. The remaining third eBGP
    link (between the other two ASes) still works, so traffic can transit.
    Agent must recognize shared physical cause. (Meza 2018: fiber cuts;
    Gill 2011: IX links fail repeatedly)
    """
    from server.faults.physical import inject_link_failure

    ebgp_links = [(a, b) for a, b in EBGP_PEERS if a == router or b == router]
    gts = []
    for a, b in ebgp_links:
        gts.append(inject_link_failure(injector, a, b))

    partners = []
    for a, b in ebgp_links:
        partners.append(b if a == router else a)

    return injector._register(GroundTruth(
        fault_type="dual_link_failure",
        component=router,
        details={"router": router,
                 "failed_links": [f"{a}-{b}" for a, b in ebgp_links],
                 "isolated_partners": partners,
                 "sub_faults": ["link_failure"] * len(ebgp_links)},
    ), lambda: None)


# ── Category D: BGP Security Faults ─────────────────────────────────


def inject_exact_prefix_hijack(injector, hijacker: str, victim_prefix: str) -> GroundTruth:
    """NF08 — Announce another AS's prefix as your own (exact match).

    Unlike subprefix hijack (F22, always wins via longest-prefix), exact-prefix
    hijack creates a traffic split: some routers prefer hijacker, others prefer
    legitimate origin, based on AS-path length. (Goldberg 2014, China Telecom incident)
    """
    node = injector._nm.get_router(hijacker)
    asn = injector._router_asn(hijacker)

    node.cmd(f"ip route add blackhole {victim_prefix}")
    node.cmd(
        f'vtysh -c "conf t" -c "router bgp {asn}" '
        f'-c "network {victim_prefix}" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" -c "router bgp {asn}" '
            f'-c "no network {victim_prefix}" -c "end"'
        )
        node.cmd(f"ip route del blackhole {victim_prefix}")

    victim_asn = None
    for a, cfg in AS_CONFIGS.items():
        if cfg.get("host_subnet") == victim_prefix:
            victim_asn = a
            break

    return injector._register(GroundTruth(
        fault_type="exact_prefix_hijack",
        component=hijacker,
        details={"hijacker": hijacker, "hijacker_as": asn,
                 "victim_prefix": victim_prefix,
                 "victim_as": victim_asn},
    ), undo)


def inject_route_leak_business(injector, leaker: str, victim_prefix: str) -> GroundTruth:
    """NF09 — Route leak via business relationship violation.

    Router announces a learned route to a peer it shouldn't (valley-free
    violation). Receiving peer prefers it due to local-pref. Leaking router
    gets overwhelmed. No protocol errors — pure policy violation.
    (Goldberg 2014: Moratel/PCCW/Google incident)
    """
    from server.faults.bgp_policy import inject_bgp_route_leak, inject_bgp_local_pref
    from server.faults.qos import inject_bandwidth_throttle

    node = injector._nm.get_router(leaker)
    asn = injector._router_asn(leaker)

    inject_bgp_route_leak(injector, leaker, victim_prefix)

    ebgp_peers = [b if a == leaker else a
                  for a, b in EBGP_PEERS if a == leaker or b == leaker]
    if len(ebgp_peers) >= 2:
        inject_bgp_local_pref(injector, leaker, ebgp_peers[0], local_pref=200)

    intra_links = []
    for asn_id, links in INTRA_AS_LINKS.items():
        for a, b in links:
            if a == leaker or b == leaker:
                intra_links.append((a, b))
                break
        if intra_links:
            break
    if intra_links:
        a, b = intra_links[0]
        inject_bandwidth_throttle(injector, a, b, rate_kbit=100)

    return injector._register(GroundTruth(
        fault_type="route_leak_business",
        component=leaker,
        details={"leaker": leaker, "victim_prefix": victim_prefix,
                 "visible_symptom": "congestion_on_leaker",
                 "sub_faults": ["bgp_route_leak", "bgp_local_pref", "bandwidth_throttle"]},
    ), lambda: None)


def inject_silent_interception(injector, interceptor: str, victim_prefix: str,
                                forward_to: str) -> GroundTruth:
    """NF10 — Traffic interception with forwarding (MITM).

    Router hijacks a subprefix but forwards traffic onward to the legitimate
    destination. No blackhole, no packet loss — only detectable via traceroute
    anomaly or AS-path inspection + subtle latency increase.
    (Goldberg 2014: Iceland/Belarus incidents)
    """
    node = injector._nm.get_router(interceptor)
    asn = injector._router_asn(interceptor)

    base = victim_prefix.rsplit("/", 1)[0]
    mask = int(victim_prefix.rsplit("/", 1)[1])
    subprefix = f"{base}/{mask + 1}"

    fwd_intf = injector._get_link_intf(interceptor, forward_to)
    fwd_ip = injector._get_link_intf(forward_to, interceptor).IP()

    node.cmd(f"ip route add {subprefix} via {fwd_ip}")
    node.cmd(
        f'vtysh -c "conf t" -c "router bgp {asn}" '
        f'-c "redistribute static" -c "end"'
    )

    node.cmd(f"tc qdisc add dev {fwd_intf.name} root netem delay 8ms")

    def undo():
        node.cmd(f"tc qdisc del dev {fwd_intf.name} root")
        node.cmd(
            f'vtysh -c "conf t" -c "router bgp {asn}" '
            f'-c "no redistribute static" -c "end"'
        )
        node.cmd(f"ip route del {subprefix}")

    return injector._register(GroundTruth(
        fault_type="silent_interception",
        component=interceptor,
        details={"interceptor": interceptor, "interceptor_as": asn,
                 "victim_prefix": victim_prefix, "subprefix": subprefix,
                 "forward_to": forward_to,
                 "visible_symptom": "traceroute_detour_and_latency"},
    ), undo)


# ── Category E: Ambiguous / Undetermined Faults ─────────────────────


def inject_ghost_fault(injector, router: str, peer: str) -> GroundTruth:
    """NF11 — Transient CPU spike causes BGP drop, then clears.

    The agent enters to find BGP sessions down with no visible active fault.
    The original cause (CPU exhaustion) has already resolved. Tests temporal
    reasoning. (Meza 2018: 29% of incidents have undetermined root cause)

    Requires BGP session latch in sim/bgp.py.
    """
    node = injector._nm.get_router(router)

    engine = getattr(injector._nm, '_engine', None)
    if engine:
        topo_router = engine.topo.routers.get(router)
        if topo_router:
            topo_router.cpu_exhausted = True
            engine.advance(2)
            for peer_ip in topo_router.bgp_peer_config:
                engine.bgp.force_session_down(router, peer_ip, 120.0)
            topo_router.cpu_exhausted = False
            topo_router.recent_cpu_spike = True
    else:
        node.cmd("dd if=/dev/urandom | gzip > /dev/null &")
        import time
        time.sleep(3)
        for pid_val in injector._find_bg_pids(node, "gzip"):
            try:
                os.kill(pid_val, 9)
            except ProcessLookupError:
                pass
        for pid_val in injector._find_bg_pids(node, "dd if=/dev/urandom"):
            try:
                os.kill(pid_val, 9)
            except ProcessLookupError:
                pass
        pid = injector._find_daemon_pid(node, "bgpd")
        if pid:
            os.kill(pid, 9)

    def undo():
        if engine:
            engine.bgp._session_down_until.clear()
        else:
            node.cmd("/usr/lib/frr/bgpd -d -A 127.0.0.1")

    return injector._register(GroundTruth(
        fault_type="ghost_fault",
        component=router,
        details={"router": router,
                 "original_cause": "transient_cpu_exhaustion",
                 "visible_symptom": "bgp_sessions_down"},
    ), undo)


def inject_red_herring_noisy(injector, decoy_router: str, decoy_peer: str,
                              real_router: str, real_peer: str) -> GroundTruth:
    """NF12 — Noisy telemetry on one router masks real fault on another.

    Decoy: high packet corruption on decoy link (counters scream, but traffic
    has alternate paths). Real fault: BGP prefix filter on a different router
    (quiet but causes actual unreachability). (Gill 2011: device sending 250
    spurious link-down events/hour)
    """
    from server.faults.physical import inject_packet_corruption
    from server.faults.bgp_control import inject_bgp_prefix_filter

    inject_packet_corruption(injector, decoy_router, decoy_peer, corrupt_pct=3)
    gt_real = inject_bgp_prefix_filter(injector, real_router, real_peer)

    return injector._register(GroundTruth(
        fault_type="red_herring_noisy",
        component=gt_real.component,
        details={"real_fault": "bgp_prefix_filter",
                 "real_component": gt_real.component,
                 "decoy": f"{decoy_router}-{decoy_peer} (packet_corruption)",
                 "sub_faults": ["packet_corruption", "bgp_prefix_filter"]},
    ), lambda: None)


FAULTS = {
    # Category A: Human Error
    "maintenance_drain_failure": {"fn": inject_maintenance_drain_failure, "difficulty": "expert",  "needs": "link"},
    "config_typo_redundant":     {"fn": inject_config_typo_redundant,     "difficulty": "expert",  "needs": "compound"},
    "wrong_device":              {"fn": inject_wrong_device,              "difficulty": "hard",    "needs": "compound"},
    # Category B: Transient
    "micro_flapping":            {"fn": inject_micro_flapping,            "difficulty": "hard",    "needs": "link"},
    "transient_loop":            {"fn": inject_transient_loop,            "difficulty": "expert",  "needs": "link"},
    # Category C: Topology-Correlated
    "correlated_outage":         {"fn": inject_correlated_outage,         "difficulty": "hard",    "needs": "router"},
    "dual_link_failure":         {"fn": inject_dual_link_failure,         "difficulty": "hard",    "needs": "border"},
    # Category D: BGP Security
    "exact_prefix_hijack":       {"fn": inject_exact_prefix_hijack,       "difficulty": "hard",    "needs": "border"},
    "route_leak_business":       {"fn": inject_route_leak_business,       "difficulty": "expert",  "needs": "border"},
    "silent_interception":       {"fn": inject_silent_interception,       "difficulty": "expert",  "needs": "border"},
    # Category E: Ambiguous
    "ghost_fault":               {"fn": inject_ghost_fault,               "difficulty": "expert",  "needs": "link"},
    "red_herring_noisy":         {"fn": inject_red_herring_noisy,         "difficulty": "expert",  "needs": "compound"},
}
