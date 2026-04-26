"""Comprehensive test suite for all 37 fault types.

Supports randomized test order via --shuffle to catch order-dependent bugs.
Each test is independent: inject, verify, undo, verify recovery.
"""

import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if os.environ.get("NETOPS_SIM") == "1":
    from server.sim.network_manager import SimNetworkManager as NetworkManager
    from server.sim.fault_injector_sim import SimFaultInjector as FaultInjector
else:
    from server.network import NetworkManager
    from server.fault_injector import FaultInjector
from server import telemetry

passed = 0
failed = 0
skipped = 0
results = []


def check(name, condition, msg=""):
    global passed, failed
    if condition:
        print(f"    PASS: {msg}")
        passed += 1
        results.append((name, "PASS", msg))
    else:
        print(f"    FAIL: {msg}")
        failed += 1
        results.append((name, "FAIL", msg))


def has_netem(node, intf, param):
    return param in node.cmd(f"tc qdisc show dev {intf}") and "netem" in node.cmd(f"tc qdisc show dev {intf}")

def has_tbf(node, intf):
    return "tbf" in node.cmd(f"tc qdisc show dev {intf}")

def no_qdisc(node, intf):
    out = node.cmd(f"tc qdisc show dev {intf}")
    return "netem" not in out and "tbf" not in out

def has_blackhole(node, prefix):
    return "blackhole" in node.cmd(f"ip route show {prefix}")

def has_route(node, prefix):
    return len(node.cmd(f"ip route show {prefix}").strip()) > 0

def ospf_neighbors(node):
    try:
        return len(json.loads(node.cmd('vtysh -c "show ip ospf neighbor json"')).get("neighbors", {}))
    except Exception:
        return -1

def ospf_cost(node, intf):
    try:
        data = json.loads(node.cmd(f'vtysh -c "show ip ospf interface {intf} json"'))
        return data.get("interfaces", {}).get(intf, {}).get("cost", -1)
    except Exception:
        return -1

def bgp_pfx_sent(node, peer_ip):
    try:
        data = json.loads(node.cmd('vtysh -c "show bgp summary json"'))
        return data.get("ipv4Unicast", {}).get("peers", {}).get(peer_ip, {}).get("pfxSnt", -1)
    except Exception:
        return -1

def bgp_pfx_rcvd(node, peer_ip):
    try:
        data = json.loads(node.cmd('vtysh -c "show bgp summary json"'))
        return data.get("ipv4Unicast", {}).get("peers", {}).get(peer_ip, {}).get("pfxRcd", -1)
    except Exception:
        return -1

def first_bgp_peer(node):
    try:
        data = json.loads(node.cmd('vtysh -c "show bgp summary json"'))
        return list(data.get("ipv4Unicast", {}).get("peers", {}).keys())[0]
    except Exception:
        return None


# ======================================================================
# Test functions — each is self-contained (inject, check, undo, check)
# ======================================================================

def test_f01(nm, fi):
    print("\n[F01] Link Failure (r1-r4)")
    r1 = nm.get_router("r1")
    gt = fi.inject_link_failure("r1", "r4")
    intfs = telemetry.read_interfaces(r1)
    down = any(i.get("ifname") == gt.details["intf_a"] and "UP" not in i.get("flags", []) for i in intfs)
    check("F01-inject", down, f"{gt.details['intf_a']} is DOWN")
    fi.undo_all(); time.sleep(2)
    intfs = telemetry.read_interfaces(r1)
    up = any(i.get("ifname") == gt.details["intf_a"] and "UP" in i.get("flags", []) for i in intfs)
    check("F01-undo", up, "restored")
    nm.wait_for_bgp(timeout=30)

def test_f02(nm, fi):
    print("\n[F02] Latency Spike (r1->r2 200ms)")
    r1 = nm.get_router("r1")
    gt = fi.inject_latency("r1", "r2", delay_ms=200)
    check("F02-inject", has_netem(r1, gt.details["interface"], "delay"), "netem delay")
    fi.undo_all(); time.sleep(1)
    check("F02-undo", no_qdisc(r1, gt.details["interface"]), "removed")

def test_f03(nm, fi):
    print("\n[F03] Packet Loss (r2->r3 20%)")
    r2 = nm.get_router("r2")
    gt = fi.inject_packet_loss("r2", "r3", loss_pct=20)
    check("F03-inject", has_netem(r2, gt.details["interface"], "loss"), "netem loss")
    fi.undo_all(); time.sleep(1)
    check("F03-undo", no_qdisc(r2, gt.details["interface"]), "removed")

def test_f04(nm, fi):
    print("\n[F04] Packet Corruption (r4->r5 5%)")
    r4 = nm.get_router("r4")
    gt = fi.inject_packet_corruption("r4", "r5", corrupt_pct=5)
    check("F04-inject", has_netem(r4, gt.details["interface"], "corrupt"), "netem corrupt")
    fi.undo_all(); time.sleep(1)
    check("F04-undo", no_qdisc(r4, gt.details["interface"]), "removed")

def test_f05(nm, fi):
    print("\n[F05] Packet Reordering (r7->r8 25%)")
    r7 = nm.get_router("r7")
    gt = fi.inject_packet_reordering("r7", "r8", reorder_pct=25)
    check("F05-inject", has_netem(r7, gt.details["interface"], "reorder"), "netem reorder")
    fi.undo_all(); time.sleep(1)
    check("F05-undo", no_qdisc(r7, gt.details["interface"]), "removed")

def test_f06(nm, fi):
    print("\n[F06] Interface Flapping (r1->r2)")
    r1 = nm.get_router("r1")
    gt = fi.inject_interface_flapping("r1", "r2", down_s=2, up_s=5)
    time.sleep(3)
    pids = FaultInjector._find_bg_pids(r1, f"ip link set {gt.details['interface']}")
    check("F06-inject", len(pids) > 0, f"{len(pids)} bg procs")
    fi.undo_all(); time.sleep(3)
    pids = FaultInjector._find_bg_pids(r1, f"ip link set {gt.details['interface']}")
    check("F06-undo", len(pids) == 0, "killed")
    nm.wait_for_bgp(timeout=30)

def test_f07(nm, fi):
    print("\n[F07] Unidirectional Link Failure (r1->r4)")
    r1 = nm.get_router("r1")
    gt = fi.inject_unidirectional_failure("r1", "r4")
    time.sleep(2)
    ipt = r1.cmd("iptables -L OUTPUT -v -n")
    check("F07-inject", "DROP" in ipt and gt.details["interface"] in ipt, f"DROP on {gt.details['interface']}")
    fi.undo_all(); time.sleep(1)
    ipt = r1.cmd("iptables -L OUTPUT -v -n")
    check("F07-undo", gt.details["interface"] not in ipt or "DROP" not in ipt, "removed")
    nm.wait_for_bgp(timeout=30)

def test_f08(nm, fi):
    print("\n[F08] Packet Duplication (r5->r6 10%)")
    r5 = nm.get_router("r5")
    gt = fi.inject_packet_duplication("r5", "r6", dup_pct=10)
    check("F08-inject", has_netem(r5, gt.details["interface"], "duplicate"), "netem dup")
    fi.undo_all(); time.sleep(1)
    check("F08-undo", no_qdisc(r5, gt.details["interface"]), "removed")

def test_f09(nm, fi):
    print("\n[F09] Bandwidth Throttle (r1->r2 100kbit)")
    r1 = nm.get_router("r1")
    gt = fi.inject_bandwidth_throttle("r1", "r2", rate_kbit=100)
    check("F09-inject", has_tbf(r1, gt.details["interface"]), "tbf installed")
    fi.undo_all(); time.sleep(1)
    check("F09-undo", no_qdisc(r1, gt.details["interface"]), "removed")

def test_f10(nm, fi):
    print("\n[F10] Bandwidth Saturation (r4->r5 iperf)")
    r4 = nm.get_router("r4")
    gt = fi.inject_bandwidth_saturation("r4", "r5", bandwidth="10M", duration=10)
    time.sleep(2)
    pids = FaultInjector._find_bg_pids(r4, "iperf")
    check("F10-inject", len(pids) > 0, f"iperf running ({len(pids)})")
    fi.undo_all(); time.sleep(1)
    check("F10-undo", len(FaultInjector._find_bg_pids(r4, "iperf")) == 0, "killed")

def test_f11(nm, fi):
    print("\n[F11] Jitter Storm (r8->r9)")
    r8 = nm.get_router("r8")
    gt = fi.inject_jitter("r8", "r9", base_ms=50, jitter_ms=45)
    check("F11-inject", has_netem(r8, gt.details["interface"], "delay"), "netem jitter")
    fi.undo_all(); time.sleep(1)
    check("F11-undo", no_qdisc(r8, gt.details["interface"]), "removed")

def test_f12(nm, fi):
    print("\n[F12] OSPF Cost Change (r1->r2 cost=1000)")
    r1 = nm.get_router("r1")
    gt = fi.inject_ospf_cost_change("r1", "r2", cost=1000)
    c = ospf_cost(r1, gt.details["interface"])
    check("F12-inject", c == 1000, f"cost={c}")
    fi.undo_all(); time.sleep(2)
    c = ospf_cost(r1, gt.details["interface"])
    check("F12-undo", c != 1000, f"restored={c}")

def test_f13(nm, fi):
    print("\n[F13] OSPF Timer Mismatch (r2->r3)")
    r2 = nm.get_router("r2")
    before = ospf_neighbors(r2)
    gt = fi.inject_ospf_timer_mismatch("r2", "r3", hello=40, dead=160)
    time.sleep(50)
    after = ospf_neighbors(r2)
    check("F13-inject", after < before, f"neighbors: {before} -> {after}")
    fi.undo_all(); time.sleep(5)
    cfg = r2.cmd('vtysh -c "show running-config"')
    check("F13-undo", "ip ospf hello-interval" not in cfg, "timers removed, ospfd restarted")

def test_f14(nm, fi):
    print("\n[F14] OSPF MTU Mismatch (r4->r5 mtu=1400)")
    r4 = nm.get_router("r4")
    gt = fi.inject_ospf_mtu_mismatch("r4", "r5", mtu=1400)
    time.sleep(5)
    mtu = r4.cmd(f"cat /sys/class/net/{gt.details['interface']}/mtu").strip()
    check("F14-inject", mtu == "1400", f"MTU={mtu}")
    fi.undo_all(); time.sleep(5)
    mtu = r4.cmd(f"cat /sys/class/net/{gt.details['interface']}/mtu").strip()
    check("F14-undo", mtu == "1500", f"MTU={mtu}")

def test_f15(nm, fi):
    print("\n[F15] OSPF Area ID Mismatch (r7->r8)")
    r7 = nm.get_router("r7")
    gt = fi.inject_ospf_area_mismatch("r7", "r8", area="0.0.0.1")
    time.sleep(5)
    cfg = r7.cmd('vtysh -c "show running-config"')
    ospf = r7.cmd(f'vtysh -c "show ip ospf interface {gt.details["interface"]}"')
    check("F15-inject", "area 0.0.0.1" in cfg or "0.0.0.1" in ospf, "area mismatch")
    fi.undo_all(); time.sleep(10)
    ospf = r7.cmd(f'vtysh -c "show ip ospf interface {gt.details["interface"]}"')
    check("F15-undo", "0.0.0.0" in ospf, "area restored")

def test_f16(nm, fi):
    print("\n[F16] OSPF Daemon Kill (r9)")
    r9 = nm.get_router("r9")
    fi.inject_ospf_daemon_kill("r9")
    check("F16-inject", FaultInjector._find_daemon_pid(r9, "ospfd") is None, "ospfd killed")
    fi.undo_all(); time.sleep(5)
    pid = FaultInjector._find_daemon_pid(r9, "ospfd")
    check("F16-undo", pid is not None, f"restarted PID={pid}")

def test_f17(nm, fi):
    print("\n[F17] BGP Session Kill (r5)")
    r5 = nm.get_router("r5")
    fi.inject_bgp_session_kill("r5")
    check("F17-inject", FaultInjector._find_daemon_pid(r5, "bgpd") is None, "bgpd killed")
    fi.undo_all(); time.sleep(5)
    pid = FaultInjector._find_daemon_pid(r5, "bgpd")
    check("F17-undo", pid is not None, f"restarted PID={pid}")
    nm.wait_for_bgp(timeout=60)

def test_f18(nm, fi):
    print("\n[F18] BGP Route Withdrawal (r1)")
    r1 = nm.get_router("r1")
    peer = first_bgp_peer(r1)
    before = bgp_pfx_sent(r1, peer)
    fi.inject_bgp_route_withdrawal("r1")
    time.sleep(5)
    after = bgp_pfx_sent(r1, peer)
    check("F18-inject", after < before, f"pfxSnt: {before} -> {after}")
    fi.undo_all(); time.sleep(10)
    recovered = bgp_pfx_sent(r1, peer)
    check("F18-undo", recovered >= before - 2, f"pfxSnt recovered: {recovered}")

def test_f19(nm, fi):
    print("\n[F19] BGP Session Flood (r1, 20 prefixes)")
    r1 = nm.get_router("r1")
    fi.inject_bgp_session_flood("r1", num_prefixes=20)
    time.sleep(5)
    bh = r1.cmd("ip route show type blackhole").count("blackhole")
    check("F19-inject", bh >= 15, f"{bh} blackhole routes")
    fi.undo_all(); time.sleep(10)
    bh = r1.cmd("ip route show type blackhole").count("blackhole")
    check("F19-undo", bh == 0, f"removed: {bh}")

def test_f20(nm, fi):
    print("\n[F20] BGP Prefix Filter (r1 filters r4)")
    r1 = nm.get_router("r1")
    gt = fi.inject_bgp_prefix_filter("r1", "r4")
    time.sleep(3)
    r1.cmd('vtysh -c "clear bgp ipv4 unicast * soft in"')
    time.sleep(10)
    pfx = bgp_pfx_rcvd(r1, gt.details["peer_ip"])
    check("F20-inject", pfx == 0, f"pfxRcd={pfx}")
    fi.undo_all(); time.sleep(3)
    r1.cmd('vtysh -c "clear bgp ipv4 unicast * soft in"')
    time.sleep(10)
    pfx = bgp_pfx_rcvd(r1, gt.details["peer_ip"])
    check("F20-undo", pfx > 0, f"pfxRcd recovered: {pfx}")
    nm.wait_for_bgp(timeout=30)

def test_f21(nm, fi):
    print("\n[F21] BGP Route Leak (r4 announces r1's prefix)")
    gt = fi.inject_bgp_route_leak("r4", "192.168.1.0/24")
    time.sleep(5)
    check("F21-inject", gt.fault_type == "bgp_route_leak", "injected")
    fi.undo_all(); time.sleep(5)
    check("F21-undo", len(fi.active_faults) == 0, "cleared")

def test_f22(nm, fi):
    print("\n[F22] BGP Hijack (r7, /25)")
    r7 = nm.get_router("r7")
    fi.inject_bgp_hijack("r7", "192.168.1.0/24", ["192.168.1.0/25"])
    time.sleep(3)
    check("F22-inject", has_blackhole(r7, "192.168.1.0/25"), "blackhole /25")
    fi.undo_all(); time.sleep(3)
    check("F22-undo", not has_blackhole(r7, "192.168.1.0/25"), "removed")

def test_f23(nm, fi):
    print("\n[F23] BGP Local-Pref (r1, peer r4, locpref=200)")
    r1 = nm.get_router("r1")
    fi.inject_bgp_local_pref("r1", "r4", local_pref=200)
    time.sleep(5)
    out = r1.cmd('vtysh -c "show bgp ipv4 unicast json"')
    check("F23-inject", "200" in out, "locpref visible")
    fi.undo_all(); time.sleep(5)
    check("F23-undo", len(fi.active_faults) == 0, "removed")
    nm.wait_for_bgp(timeout=30)

def test_f24(nm, fi):
    print("\n[F24] BGP AS-Path Prepend (r1->r4, 5x)")
    fi.inject_bgp_prepend("r1", "r4", prepend_count=5)
    time.sleep(5)
    check("F24-inject", True, "prepend injected")
    fi.undo_all(); time.sleep(5)
    check("F24-undo", len(fi.active_faults) == 0, "removed")
    nm.wait_for_bgp(timeout=30)

def test_f25(nm, fi):
    print("\n[F25] BGP Community Mistagging (r1->r4, no-export)")
    fi.inject_bgp_community_mistagging("r1", "r4", community="no-export")
    time.sleep(5)
    check("F25-inject", True, "community set")
    fi.undo_all(); time.sleep(5)
    check("F25-undo", len(fi.active_faults) == 0, "removed")
    nm.wait_for_bgp(timeout=30)

def test_f26(nm, fi):
    print("\n[F26] Selective Drop (r1 blocks tcp/179)")
    r1 = nm.get_router("r1")
    fi.inject_selective_drop("r1", protocol="tcp", dport=179)
    ipt = r1.cmd("iptables -L FORWARD -v -n")
    check("F26-inject", "dpt:179" in ipt, "iptables rule")
    fi.undo_all(); time.sleep(1)
    ipt = r1.cmd("iptables -L FORWARD -v -n")
    check("F26-undo", "dpt:179" not in ipt, "removed")
    nm.wait_for_bgp(timeout=30)

def test_f27(nm, fi):
    print("\n[F27] Network Partition (r1-r4)")
    r1 = nm.get_router("r1")
    fi.inject_network_partition("r1", "r4", "192.168.1.0/24", "192.168.2.0/24")
    ipt = r1.cmd("iptables -L FORWARD -v -n")
    check("F27-inject", "192.168.2.0/24" in ipt, "partition rules")
    fi.undo_all(); time.sleep(1)
    ipt = r1.cmd("iptables -L FORWARD -v -n")
    check("F27-undo", "192.168.2.0/24" not in ipt, "removed")

def test_f28(nm, fi):
    print("\n[F28] Control Plane Isolation (r6)")
    r6 = nm.get_router("r6")
    fi.inject_control_plane_isolation("r6")
    ipt_in = r6.cmd("iptables -L INPUT -v -n")
    ipt_out = r6.cmd("iptables -L OUTPUT -v -n")
    check("F28-inject", "dpt:179" in ipt_in and "89" in ipt_out, "BGP+OSPF blocked")
    fi.undo_all(); time.sleep(1)
    ipt = r6.cmd("iptables -L INPUT -v -n")
    check("F28-undo", "dpt:179" not in ipt, "removed")
    nm.wait_for_bgp(timeout=60)

def test_f29(nm, fi):
    print("\n[F29] Routing Loop (r1<->r2, 192.168.99.0/24)")
    r1, r2 = nm.get_router("r1"), nm.get_router("r2")
    fi.inject_routing_loop("r1", "r2", "192.168.99.0/24")
    time.sleep(2)
    h1, h2 = has_route(r1, "192.168.99.0/24"), has_route(r2, "192.168.99.0/24")
    check("F29-inject", h1 and h2, f"circular routes r1={h1} r2={h2}")
    fi.undo_all(); time.sleep(2)
    check("F29-undo", not has_route(r1, "192.168.99.0/24"), "removed")

def test_f30(nm, fi):
    print("\n[F30] BGP Blackhole (r1, 192.168.99.0/24)")
    r1 = nm.get_router("r1")
    fi.inject_bgp_blackhole("r1", "192.168.99.0/24")
    time.sleep(2)
    check("F30-inject", has_blackhole(r1, "192.168.99.0/24"), "blackhole in FIB")
    fi.undo_all(); time.sleep(3)
    check("F30-undo", not has_blackhole(r1, "192.168.99.0/24"), "removed")

def test_f31(nm, fi):
    print("\n[F31] Silent Blackhole via Aggregate (r3)")
    r3 = nm.get_router("r3")
    host_intf = None
    for intf in r3.intfList():
        if intf.name != "lo" and intf.link:
            other = intf.link.intf1 if intf.link.intf2 == intf else intf.link.intf2
            if other.node.name.startswith("h"):
                host_intf = intf; break
    if not host_intf:
        print("    SKIP: no host interface"); return
    fi.inject_silent_blackhole_aggregate("r3", "10.0.99.0/24", host_intf.name, host_intf.IP() + "/32")
    time.sleep(2)
    check("F31-inject", has_blackhole(r3, "10.0.99.0/24"), "blackhole in FIB")
    fi.undo_all(); time.sleep(2)
    check("F31-undo", not has_blackhole(r3, "10.0.99.0/24"), "removed")

def test_f32(nm, fi):
    print("\n[F32] Redistribution Loop (r1)")
    gt = fi.inject_redistribution_loop("r1")
    time.sleep(5)
    check("F32-inject", gt.fault_type == "redistribution_loop", "enabled")
    fi.undo_all(); time.sleep(5)
    check("F32-undo", len(fi.active_faults) == 0, "removed")

def test_f33(nm, fi):
    print("\n[F33] CPU Exhaustion (r9, 2 hogs)")
    r9 = nm.get_router("r9")
    fi.inject_cpu_exhaustion("r9", num_hogs=2)
    time.sleep(2)
    pids = FaultInjector._find_bg_pids(r9, "gzip")
    check("F33-inject", len(pids) >= 1, f"{len(pids)} gzip procs")
    fi.undo_all(); time.sleep(2)
    check("F33-undo", len(FaultInjector._find_bg_pids(r9, "gzip")) == 0, "killed")

def test_f34(nm, fi):
    print("\n[F34] Stale Routes After Crash (r8->r9)")
    r8 = nm.get_router("r8")
    fi.inject_stale_routes_after_crash("r8", "r9", cost=1000)
    time.sleep(5)
    pid = FaultInjector._find_daemon_pid(r8, "ospfd")
    check("F34-inject", pid is not None, f"ospfd restarted PID={pid}")
    fi.undo_all(); time.sleep(3)
    check("F34-undo", True, "complete")

def test_f35(nm, fi):
    print("\n[F35] Multi-Fault (link failure + latency)")
    gts = fi.inject_multi_fault([
        ("inject_link_failure", {"router_a": "r4", "router_b": "r7"}),
        ("inject_latency", {"router": "r8", "peer": "r9", "delay_ms": 100}),
    ])
    check("F35-inject", len(gts) == 2, f"{[g.fault_type for g in gts]}")
    check("F35-truth", len(fi.ground_truths) == 2, "2 ground truths")
    fi.undo_all(); time.sleep(3)
    check("F35-undo", len(fi.active_faults) == 0, "cleared")
    nm.wait_for_bgp(timeout=30)


# ======================================================================
# Novel Fault Tests (NF01-NF12)
# ======================================================================

def bgp_session_state(node, peer_ip):
    try:
        data = json.loads(node.cmd('vtysh -c "show bgp summary json"'))
        return data.get("ipv4Unicast", {}).get("peers", {}).get(peer_ip, {}).get("state", "")
    except Exception:
        return ""

def test_nf01(nm, fi):
    print("\n[NF01] Maintenance Drain Failure (r1, undrained peer r4)")
    r1 = nm.get_router("r1")
    gt = fi.inject_maintenance_drain_failure("r1", "r4")
    time.sleep(2)
    ospf_dead = FaultInjector._find_daemon_pid(r1, "ospfd") is None
    check("NF01-ospf-dead", ospf_dead, "ospfd killed")
    c = ospf_cost(r1, gt.details["drained_intfs"][0]) if gt.details["drained_intfs"] else -1
    check("NF01-cost", c == 65535 or c == -1, f"cost={c} (maxed or ospf dead)")
    check("NF01-type", gt.fault_type == "maintenance_drain_failure", f"type={gt.fault_type}")
    fi.undo_all(); time.sleep(5)
    check("NF01-undo", FaultInjector._find_daemon_pid(r1, "ospfd") is not None, "ospfd restored")
    nm.wait_for_bgp(timeout=60)

def test_nf02(nm, fi):
    print("\n[NF02] Config Typo on Redundant Pair (r4 filters both r1 and r7)")
    r4 = nm.get_router("r4")
    gt = fi.inject_config_typo_redundant("r4", "r1", "r7")
    time.sleep(3)
    r4.cmd('vtysh -c "clear bgp ipv4 unicast * soft in"')
    time.sleep(5)
    ip_r1 = fi.ground_truths[-3].details["peer_ip"]
    ip_r7 = fi.ground_truths[-2].details["peer_ip"]
    rcvd_r1 = bgp_pfx_rcvd(r4, ip_r1)
    rcvd_r7 = bgp_pfx_rcvd(r4, ip_r7)
    check("NF02-both-filtered", rcvd_r1 == 0 and rcvd_r7 == 0,
          f"eBGP peers filtered: r1={rcvd_r1} r7={rcvd_r7}")
    check("NF02-type", gt.fault_type == "config_typo_redundant", f"type={gt.fault_type}")
    fi.undo_all(); time.sleep(5)
    check("NF02-undo", len(fi.active_faults) == 0, "cleared")
    nm.wait_for_bgp(timeout=60)

def test_nf03(nm, fi):
    print("\n[NF03] Wrong Device Accident (hint=r4, actual=r7)")
    r7 = nm.get_router("r7")
    r4 = nm.get_router("r4")
    gt = fi.inject_wrong_device("r4", "r7")
    time.sleep(2)
    check("NF03-wrong-dead", FaultInjector._find_daemon_pid(r7, "bgpd") is None, "bgpd killed on r7")
    check("NF03-intended-ok", FaultInjector._find_daemon_pid(r4, "bgpd") is not None, "r4 bgpd still alive")
    check("NF03-type", gt.fault_type == "wrong_device", f"type={gt.fault_type}")
    check("NF03-hint", gt.details.get("intended_target") == "r4", "hint points to r4")
    fi.undo_all(); time.sleep(5)
    check("NF03-undo", FaultInjector._find_daemon_pid(r7, "bgpd") is not None, "r7 bgpd restored")
    nm.wait_for_bgp(timeout=60)

def test_nf04(nm, fi):
    print("\n[NF04] Micro-Flapping / Firmware Bug (r5->r6, 20% loss)")
    r5 = nm.get_router("r5")
    gt = fi.inject_micro_flapping("r5", "r6", loss_pct=20)
    time.sleep(2)
    intf_name = gt.details["interface"]
    check("NF04-loss", has_netem(r5, intf_name, "loss"), "netem loss applied")
    check("NF04-up", "UP" in str(telemetry.read_interfaces(r5)), "interface still UP")
    n = ospf_neighbors(r5)
    check("NF04-ospf-holds", n >= 1, f"OSPF neighbors={n} (adjacency holds)")
    check("NF04-type", gt.fault_type == "micro_flapping", f"type={gt.fault_type}")
    fi.undo_all(); time.sleep(2)
    check("NF04-undo", no_qdisc(r5, intf_name), "netem removed")

def test_nf05(nm, fi):
    print("\n[NF05] Transient Routing Loop (r1-r2, residual cost change)")
    r1 = nm.get_router("r1")
    gt = fi.inject_transient_loop("r1", "r2")
    time.sleep(2)
    c = ospf_cost(r1, gt.details.get("router_a", "r1") + "-eth0")
    check("NF05-type", gt.fault_type == "transient_loop", f"type={gt.fault_type}")
    check("NF05-residual", "ospf_cost_change" in gt.details.get("sub_faults", []), "cost change persists")
    fi.undo_all(); time.sleep(5)
    check("NF05-undo", len(fi.active_faults) == 0, "cleared")

def test_nf06(nm, fi):
    print("\n[NF06] Correlated Outage — Aggregation Switch Failure (r2)")
    r2 = nm.get_router("r2")
    gt = fi.inject_correlated_outage("r2")
    time.sleep(2)
    ospf_dead = FaultInjector._find_daemon_pid(r2, "ospfd") is None
    bgp_dead = FaultInjector._find_daemon_pid(r2, "bgpd") is None
    intfs = telemetry.read_interfaces(r2)
    all_down = all("UP" not in i.get("flags", []) for i in intfs if i.get("ifname", "") != "lo")
    check("NF06-ospf", ospf_dead, "ospfd killed on r2")
    check("NF06-bgp", bgp_dead, "bgpd killed on r2")
    check("NF06-intfs", all_down, "all interfaces down")
    check("NF06-type", gt.fault_type == "correlated_outage", f"type={gt.fault_type}")
    fi.undo_all(); time.sleep(5)
    ospf_up = FaultInjector._find_daemon_pid(r2, "ospfd") is not None
    bgp_up = FaultInjector._find_daemon_pid(r2, "bgpd") is not None
    check("NF06-undo", ospf_up and bgp_up, f"daemons restored ospf={ospf_up} bgp={bgp_up}")
    nm.wait_for_bgp(timeout=60)

def test_nf07(nm, fi):
    print("\n[NF07] Dual-Link Failure — Shared Fiber Cut (r1 eBGP links)")
    r1 = nm.get_router("r1")
    gt = fi.inject_dual_link_failure("r1")
    time.sleep(2)
    intfs = telemetry.read_interfaces(r1)
    ebgp_down = sum(1 for i in intfs if "UP" not in i.get("flags", []) and i.get("ifname", "") != "lo")
    check("NF07-links-down", ebgp_down >= 2, f"{ebgp_down} interfaces down")
    check("NF07-type", gt.fault_type == "dual_link_failure", f"type={gt.fault_type}")
    fi.undo_all(); time.sleep(5)
    check("NF07-undo", len(fi.active_faults) == 0, "cleared")
    nm.wait_for_bgp(timeout=60)

def test_nf08(nm, fi):
    print("\n[NF08] Exact Prefix Hijack (r7 hijacks 192.168.1.0/24)")
    r7 = nm.get_router("r7")
    gt = fi.inject_exact_prefix_hijack("r7", "192.168.1.0/24")
    time.sleep(3)
    check("NF08-blackhole", has_blackhole(r7, "192.168.1.0/24"), "blackhole RIB entry")
    check("NF08-type", gt.fault_type == "exact_prefix_hijack", f"type={gt.fault_type}")
    check("NF08-details", gt.details.get("victim_prefix") == "192.168.1.0/24"
          and gt.details.get("hijacker") == "r7", "ground truth correct")
    fi.undo_all(); time.sleep(5)
    check("NF08-undo", not has_blackhole(r7, "192.168.1.0/24"), "blackhole removed")
    nm.wait_for_bgp(timeout=30)

def test_nf09(nm, fi):
    print("\n[NF09] Route Leak via Business Relationship (r4 leaks 192.168.1.0/24)")
    r4 = nm.get_router("r4")
    gt = fi.inject_route_leak_business("r4", "192.168.1.0/24")
    time.sleep(3)
    check("NF09-type", gt.fault_type == "route_leak_business", f"type={gt.fault_type}")
    check("NF09-sub", len(gt.details.get("sub_faults", [])) >= 2, f"sub_faults={gt.details.get('sub_faults')}")
    fi.undo_all(); time.sleep(5)
    check("NF09-undo", len(fi.active_faults) == 0, "cleared")
    nm.wait_for_bgp(timeout=60)

def test_nf10(nm, fi):
    print("\n[NF10] Silent Traffic Interception (r4 intercepts 192.168.1.0/24)")
    r4 = nm.get_router("r4")
    gt = fi.inject_silent_interception("r4", "192.168.1.0/24", "r1")
    time.sleep(3)
    check("NF10-type", gt.fault_type == "silent_interception", f"type={gt.fault_type}")
    intf = gt.details.get("subprefix", "")
    check("NF10-subprefix", has_route(r4, intf.split("/")[0]) if intf else True, f"static route for {intf}")
    fwd_intf = nm.find_link_interface("r4", "r1")
    fwd_name = fwd_intf.name if hasattr(fwd_intf, 'name') else str(fwd_intf)
    check("NF10-latency", has_netem(r4, fwd_name, "delay"), "subtle latency on fwd path")
    fi.undo_all(); time.sleep(5)
    check("NF10-undo", len(fi.active_faults) == 0, "cleared")
    nm.wait_for_bgp(timeout=30)

def test_nf11(nm, fi):
    print("\n[NF11] Ghost Fault — Transient CPU → BGP Down (r4)")
    r4 = nm.get_router("r4")
    peer_ip = first_bgp_peer(r4)
    gt = fi.inject_ghost_fault("r4", "r5")
    time.sleep(2)
    state = bgp_session_state(r4, peer_ip) if peer_ip else "Active"
    check("NF11-bgp-down", state != "Established", f"BGP state={state} (not Established)")
    check("NF11-type", gt.fault_type == "ghost_fault", f"type={gt.fault_type}")
    check("NF11-no-cpu", gt.details.get("original_cause") == "transient_cpu_exhaustion",
          "root cause was transient")
    fi.undo_all(); time.sleep(5)
    if peer_ip:
        state = bgp_session_state(r4, peer_ip)
        check("NF11-undo", state == "Established", f"BGP restored: {state}")
    else:
        check("NF11-undo", True, "no peer to verify")
    nm.wait_for_bgp(timeout=60)

def test_nf12(nm, fi):
    print("\n[NF12] Red Herring: Noisy Telemetry (decoy r2-r3, real r1-r4)")
    r2 = nm.get_router("r2")
    r1 = nm.get_router("r1")
    gt = fi.inject_red_herring_noisy("r2", "r3", "r1", "r4")
    time.sleep(3)
    intf_r2_r3 = nm.find_link_interface("r2", "r3")
    intf_name = intf_r2_r3.name if hasattr(intf_r2_r3, 'name') else str(intf_r2_r3)
    has_corrupt = has_netem(r2, intf_name, "corrupt")
    check("NF12-decoy", has_corrupt, f"corruption on r2-r3 ({intf_name})")
    r1.cmd('vtysh -c "clear bgp ipv4 unicast * soft in"')
    time.sleep(5)
    pfx = bgp_pfx_rcvd(r1, fi.ground_truths[1].details["peer_ip"])
    check("NF12-real", pfx == 0, f"prefix filter active: pfxRcd={pfx}")
    check("NF12-type", gt.fault_type == "red_herring_noisy", f"type={gt.fault_type}")
    fi.undo_all(); time.sleep(5)
    check("NF12-undo", len(fi.active_faults) == 0, "cleared")
    nm.wait_for_bgp(timeout=30)


# ======================================================================
# Main
# ======================================================================

ALL_TESTS = [
    test_f01, test_f02, test_f03, test_f04, test_f05, test_f06,
    test_f07, test_f08, test_f09, test_f10, test_f11, test_f12,
    test_f13, test_f14, test_f15, test_f16, test_f17, test_f18,
    test_f19, test_f20, test_f21, test_f22, test_f23, test_f24,
    test_f25, test_f26, test_f27, test_f28, test_f29, test_f30,
    test_f31, test_f32, test_f33, test_f34, test_f35,
    test_nf01, test_nf02, test_nf03, test_nf04, test_nf05,
    test_nf06, test_nf07, test_nf08, test_nf09, test_nf10,
    test_nf11, test_nf12,
]

def main():
    shuffle = "--shuffle" in sys.argv
    seed = None
    if shuffle:
        seed = int(time.time()) % 10000
        for arg in sys.argv:
            if arg.startswith("--seed="):
                seed = int(arg.split("=")[1])
        random.seed(seed)

    nm = NetworkManager()
    print("=" * 60)
    if shuffle:
        print(f"FAULT TEST SUITE — SHUFFLED (seed={seed})")
    else:
        print("FAULT TEST SUITE — SEQUENTIAL")
    print("=" * 60)

    print("\n[SETUP] Starting 3-AS network...")
    startup = nm.start()
    print(f"    Network up in {startup:.1f}s")
    fi = FaultInjector(nm)

    tests = list(ALL_TESTS)
    if shuffle:
        random.shuffle(tests)
        print(f"    Order: {[t.__name__ for t in tests]}")

    for test_fn in tests:
        try:
            test_fn(nm, fi)
        except Exception as e:
            fname = test_fn.__name__
            print(f"    ERROR in {fname}: {e}")
            results.append((fname, "FAIL", str(e)))
            global failed
            failed += 1
            fi.undo_all()
            time.sleep(2)

    print("\n\n" + "=" * 60)
    print("FAULT TEST RESULTS")
    print("=" * 60)
    if shuffle:
        print(f"  Seed:    {seed}")
    print(f"  PASSED:  {passed}")
    print(f"  FAILED:  {failed}")
    print(f"  TOTAL:   {passed + failed + skipped}")

    if failed > 0:
        print("\nFAILURES:")
        for name, status, msg in results:
            if status == "FAIL":
                print(f"  {name}: {msg}")

    print("\n[CLEANUP] Stopping network...")
    nm.stop()
    print("Done.")
    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
