"""Cross-validation: run the same faults on real Mininet and Python sim, compare results.

For each fault:
1. Inject in real Mininet → capture health report + protocol states
2. Undo, inject same fault in sim → capture same outputs
3. Compare: health scores, BGP/OSPF states, reachability, interface flags

Requires root (Mininet) + NETOPS_SIM support (sim).
Run: conda activate netops && sudo env "PATH=/usr/lib/frr:$PATH" python -u tests/test_sim_vs_real.py
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.network import NetworkManager
from server.fault_injector import FaultInjector
from server.health_checker import HealthChecker
from server import telemetry

from server.sim.network_manager import SimNetworkManager
from server.sim.fault_injector_sim import SimFaultInjector
from server.sim.node_proxy import SimNode

HEALTH_TOLERANCE = 0.20
LOSS_TOLERANCE = 15.0

passed = 0
failed = 0
results = []


def check(name, condition, msg=""):
    global passed, failed
    if condition:
        passed += 1
        results.append((name, "PASS", msg))
    else:
        print(f"    MISMATCH: {msg}")
        failed += 1
        results.append((name, "FAIL", msg))


def collect_protocol_states(nm, hc):
    """Collect BGP session states, OSPF neighbor states, health report.

    BGP states keyed by peer AS (not IP) for cross-platform comparison.
    """
    report = hc.check_network_health()

    bgp_states = {}
    for rname in ["r1", "r4", "r7"]:
        router = nm.get_router(rname)
        if router is None:
            continue
        try:
            bgp = telemetry.read_bgp_summary(router)
            peers = bgp.get("ipv4Unicast", {}).get("peers", {})
            for pip, pdata in peers.items():
                remote_as = pdata.get("remoteAs", "?")
                state = pdata.get("state", "Unknown")
                key = f"{rname}->AS{remote_as}"
                if key in bgp_states:
                    if state == "Established":
                        bgp_states[key] = state
                else:
                    bgp_states[key] = state
        except Exception:
            pass

    ospf_full_counts = {}
    for rname in ["r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9"]:
        router = nm.get_router(rname)
        if router is None:
            continue
        full_count = 0
        try:
            ospf = telemetry.read_ospf_neighbors(router)
            nbrs = ospf.get("neighbors", ospf)
            for nid, ndata_wrap in nbrs.items():
                entries = ndata_wrap if isinstance(ndata_wrap, list) else [ndata_wrap]
                for ndata in entries:
                    state = ndata.get("nbrState", ndata.get("state", "Unknown"))
                    if "/" in state:
                        state = state.split("/")[0]
                    if state == "Full":
                        full_count += 1
        except Exception:
            pass
        ospf_full_counts[rname] = full_count

    intf_up_count = {}
    for rname in ["r1", "r4", "r7"]:
        router = nm.get_router(rname)
        if router is None:
            continue
        up = 0
        total = 0
        try:
            intfs = telemetry.read_interfaces(router)
            for intf in intfs:
                ifname = intf.get("ifname", "")
                if ifname and ifname != "lo":
                    total += 1
                    if "UP" in intf.get("flags", []):
                        up += 1
        except Exception:
            pass
        intf_up_count[rname] = (up, total)

    ping_results = {}
    pairs = [("h1", "h3"), ("h1", "h5"), ("h3", "h5")]
    for src, dst in pairs:
        try:
            r = nm.ping(src, dst, count=5, timeout=5)
            ping_results[f"{src}->{dst}"] = r.get("loss_pct", 100)
        except Exception:
            ping_results[f"{src}->{dst}"] = 100

    return {
        "health": report,
        "bgp_states": bgp_states,
        "ospf_full": ospf_full_counts,
        "intf_up": intf_up_count,
        "ping_loss": ping_results,
    }


def compare(fault_name, real_data, sim_data):
    """Compare real vs sim results for one fault."""
    print(f"  Comparing {fault_name}:")

    rh = real_data["health"]
    sh = sim_data["health"]
    diff = abs(rh.score - sh.score)
    check(f"{fault_name}-health",
          diff <= HEALTH_TOLERANCE,
          f"health real={rh.score:.2f} sim={sh.score:.2f} diff={diff:.2f}")

    check(f"{fault_name}-bgp-health",
          abs(rh.bgp_health - sh.bgp_health) <= HEALTH_TOLERANCE,
          f"bgp_health real={rh.bgp_health:.2f} sim={sh.bgp_health:.2f}")

    check(f"{fault_name}-ospf-health",
          abs(rh.ospf_health - sh.ospf_health) <= HEALTH_TOLERANCE,
          f"ospf_health real={rh.ospf_health:.2f} sim={sh.ospf_health:.2f}")

    for key in real_data["bgp_states"]:
        rs = real_data["bgp_states"].get(key, "?")
        ss = sim_data["bgp_states"].get(key, "?")
        if ss == "?":
            continue
        check(f"{fault_name}-bgp-{key}", rs == ss,
              f"BGP {key}: real={rs} sim={ss}")

    for rname in real_data["ospf_full"]:
        rf = real_data["ospf_full"].get(rname, 0)
        sf = sim_data["ospf_full"].get(rname, 0)
        check(f"{fault_name}-ospf-{rname}",
              rf == sf,
              f"OSPF Full {rname}: real={rf} sim={sf}")

    for rname in real_data["intf_up"]:
        r_up, r_total = real_data["intf_up"].get(rname, (0, 0))
        s_up, s_total = sim_data["intf_up"].get(rname, (0, 0))
        check(f"{fault_name}-intf-{rname}",
              r_up == s_up,
              f"Interfaces UP {rname}: real={r_up}/{r_total} sim={s_up}/{s_total}")

    for key in real_data["ping_loss"]:
        rl = real_data["ping_loss"].get(key, 100)
        sl = sim_data["ping_loss"].get(key, 100)
        both_reachable = (rl < 100 and sl < 100)
        both_unreachable = (rl == 100 and sl == 100)
        close_enough = abs(rl - sl) <= LOSS_TOLERANCE
        check(f"{fault_name}-ping-{key}",
              both_reachable or both_unreachable or close_enough,
              f"Ping {key}: real={rl:.0f}% sim={sl:.0f}%")


FAULT_TESTS = [
    ("link_failure", lambda fi: fi.inject_link_failure("r1", "r4")),
    ("latency_spike", lambda fi: fi.inject_latency("r1", "r4", delay_ms=200)),
    ("packet_loss", lambda fi: fi.inject_packet_loss("r1", "r4", loss_pct=20)),
    ("ospf_cost_change", lambda fi: fi.inject_ospf_cost_change("r1", "r2", cost=1000)),
    ("ospf_daemon_kill", lambda fi: fi.inject_ospf_daemon_kill("r1")),
    ("bgp_session_kill", lambda fi: fi.inject_bgp_session_kill("r1")),
    ("bgp_route_withdrawal", lambda fi: fi.inject_bgp_route_withdrawal("r1")),
    ("bgp_prefix_filter", lambda fi: fi.inject_bgp_prefix_filter("r1", "r4")),
    ("bgp_blackhole", lambda fi: fi.inject_bgp_blackhole("r1", "192.168.99.0/24")),
    ("selective_drop", lambda fi: fi.inject_selective_drop("r1", protocol="tcp", dport=179)),
    ("unidirectional_failure", lambda fi: fi.inject_unidirectional_failure("r1", "r4")),
    ("interface_flapping", lambda fi: fi.inject_interface_flapping("r1", "r4", down_s=2, up_s=5)),
    ("ospf_mtu_mismatch", lambda fi: fi.inject_ospf_mtu_mismatch("r4", "r5", mtu=1400)),
    ("ospf_timer_mismatch", lambda fi: fi.inject_ospf_timer_mismatch("r4", "r5", hello=40, dead=160)),
    ("ospf_area_mismatch", lambda fi: fi.inject_ospf_area_mismatch("r7", "r8", area="0.0.0.1")),
    ("bandwidth_throttle", lambda fi: fi.inject_bandwidth_throttle("r1", "r2", rate_kbit=100)),
    ("bgp_route_leak", lambda fi: fi.inject_bgp_route_leak("r4", "192.168.1.0/24")),
    ("bgp_local_pref", lambda fi: fi.inject_bgp_local_pref("r1", "r4", local_pref=200)),
    ("routing_loop", lambda fi: fi.inject_routing_loop("r1", "r2", "192.168.99.0/24")),
    ("control_plane_isolation", lambda fi: fi.inject_control_plane_isolation("r1")),
    ("cpu_exhaustion", lambda fi: fi.inject_cpu_exhaustion("r1", num_hogs=2)),
    ("network_partition", lambda fi: fi.inject_network_partition("r1", "r4", "192.168.1.0/24", "192.168.2.0/24")),
]


def main():
    global passed, failed

    print("=" * 70)
    print("CROSS-VALIDATION: Real Mininet vs Python Sim")
    print("=" * 70)

    # Start real Mininet
    print("\n[SETUP] Starting real Mininet network...")
    real_nm = NetworkManager()
    real_startup = real_nm.start()
    print(f"  Real network up in {real_startup:.1f}s")
    real_fi = FaultInjector(real_nm)
    real_hc = HealthChecker(real_nm)

    # Start sim
    print("[SETUP] Starting sim network...")
    sim_nm = SimNetworkManager()
    sim_startup = sim_nm.start()
    print(f"  Sim network up in {sim_startup:.3f}s")
    sim_fi = SimFaultInjector(sim_nm)
    sim_hc = HealthChecker(sim_nm)

    # Baseline comparison (no faults)
    print("\n--- BASELINE (no faults) ---")
    real_baseline = collect_protocol_states(real_nm, real_hc)
    sim_baseline = collect_protocol_states(sim_nm, sim_hc)
    compare("baseline", real_baseline, sim_baseline)

    # Per-fault comparison
    for fault_name, inject_fn in FAULT_TESTS:
        print(f"\n--- {fault_name.upper()} ---")

        # Inject in real
        try:
            inject_fn(real_fi)
            if fault_name in ("interface_flapping",):
                time.sleep(5)
            elif fault_name in ("ospf_timer_mismatch", "ospf_area_mismatch", "control_plane_isolation"):
                time.sleep(50)
            elif fault_name in ("ospf_daemon_kill", "bgp_session_kill"):
                time.sleep(10)
            else:
                time.sleep(5)
            real_data = collect_protocol_states(real_nm, real_hc)
        except Exception as e:
            print(f"  Real inject failed: {e}")
            real_fi.undo_all()
            time.sleep(5)
            continue

        real_fi.undo_all()
        time.sleep(15)
        real_nm.wait_for_bgp(timeout=90)

        # Inject same fault in sim (fresh sim each time for clean state)
        sim_nm.stop()
        sim_nm = SimNetworkManager()
        sim_nm.start()
        sim_fi = SimFaultInjector(sim_nm)
        sim_hc = HealthChecker(sim_nm)
        try:
            inject_fn(sim_fi)
            time.sleep(5)
            sim_data = collect_protocol_states(sim_nm, sim_hc)
        except Exception as e:
            print(f"  Sim inject failed: {e}")
            sim_fi.undo_all()
            continue

        sim_fi.undo_all()
        time.sleep(5)

        compare(fault_name, real_data, sim_data)

    # Recovery comparison
    print(f"\n--- RECOVERY (after all undone) ---")
    time.sleep(10)
    real_nm.wait_for_bgp(timeout=60)
    real_recovery = collect_protocol_states(real_nm, real_hc)
    sim_recovery = collect_protocol_states(sim_nm, sim_hc)
    compare("recovery", real_recovery, sim_recovery)

    # Cleanup
    print("\n[CLEANUP] Stopping networks...")
    sim_nm.stop()
    real_nm.stop()

    print("\n" + "=" * 70)
    print(f"CROSS-VALIDATION RESULTS: {passed} passed, {failed} failed, {passed + failed} total")
    print("=" * 70)

    if failed > 0:
        print("\nMISMATCHES:")
        for name, status, msg in results:
            if status == "FAIL":
                print(f"  {name}: {msg}")

    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
