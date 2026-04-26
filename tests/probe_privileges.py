"""Probe which Mininet operations work at the current privilege level.

Run this inside Docker with different --cap-add flags to find the minimum set.
"""

import subprocess
import os
import sys


def run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "TIMEOUT"
    except Exception as e:
        return -1, "", str(e)


def probe(name, cmd):
    rc, out, err = run(cmd)
    status = "OK" if rc == 0 else "FAIL"
    print(f"  [{status}] {name}")
    if rc != 0 and err:
        print(f"         cmd: {cmd}")
        print(f"         err: {err[:200]}")
    return rc == 0


def main():
    print(f"=== Privilege Probe ===")
    print(f"UID: {os.getuid()}, EUID: {os.geteuid()}")
    print(f"Groups: {os.getgroups()}")

    # Check capabilities
    rc, out, _ = run("cat /proc/self/status | grep Cap")
    print(f"Capabilities:\n{out}\n")

    results = {}

    # 1. Network namespace creation
    print("--- Network Namespaces ---")
    results["netns_create"] = probe(
        "Create network namespace",
        "ip netns add test_ns_1"
    )
    results["netns_list"] = probe(
        "List network namespaces",
        "ip netns list"
    )

    # 2. Veth pair creation
    print("\n--- Veth Pairs ---")
    results["veth_create"] = probe(
        "Create veth pair",
        "ip link add test_veth0 type veth peer name test_veth1"
    )

    # 3. Move interface to namespace
    print("\n--- Cross-namespace Interface ---")
    if results["netns_create"] and results["veth_create"]:
        results["veth_move"] = probe(
            "Move veth to namespace",
            "ip link set test_veth1 netns test_ns_1"
        )
    else:
        print("  [SKIP] Requires netns + veth")
        results["veth_move"] = False

    # 4. Interface configuration
    print("\n--- Interface Config ---")
    results["ip_addr"] = probe(
        "Assign IP to interface",
        "ip addr add 10.99.99.1/24 dev test_veth0 2>/dev/null || "
        "ip addr add 10.99.99.1/24 dev lo"
    )
    results["ip_link_up"] = probe(
        "Bring interface up",
        "ip link set test_veth0 up 2>/dev/null || true"
    )

    # 5. OVS bridge
    print("\n--- Open vSwitch ---")
    results["ovs_server"] = probe(
        "Start ovsdb-server",
        "ovsdb-server --remote=punix:/var/run/openvswitch/db.sock "
        "--pidfile=/tmp/ovs-probe.pid --detach --no-chdir 2>/dev/null; "
        "ovs-vswitchd --pidfile=/tmp/ovs-vs-probe.pid --detach --no-chdir 2>/dev/null; "
        "sleep 1; ovs-vsctl show"
    )
    if results["ovs_server"]:
        results["ovs_bridge"] = probe(
            "Create OVS bridge",
            "ovs-vsctl add-br test_br0"
        )
    else:
        print("  [SKIP] OVS not running")
        results["ovs_bridge"] = False

    # 6. Linux bridge (alternative to OVS)
    print("\n--- Linux Bridge (OVS alternative) ---")
    results["linux_bridge"] = probe(
        "Create Linux bridge",
        "ip link add test_lbr0 type bridge"
    )

    # 7. iptables
    print("\n--- iptables ---")
    results["iptables"] = probe(
        "List iptables rules",
        "iptables -L -n"
    )

    # 8. tc (traffic control)
    print("\n--- Traffic Control ---")
    results["tc_show"] = probe(
        "Show tc qdisc",
        "tc qdisc show"
    )
    results["tc_add"] = probe(
        "Add tc netem",
        "tc qdisc add dev lo root netem delay 10ms 2>/dev/null; "
        "tc qdisc del dev lo root 2>/dev/null; echo ok"
    )

    # 9. Process in namespace
    print("\n--- Process Execution in Namespace ---")
    if results["netns_create"]:
        results["nsenter"] = probe(
            "Run command in namespace",
            "ip netns exec test_ns_1 ip addr show"
        )
    else:
        print("  [SKIP] No namespace available")
        results["nsenter"] = False

    # 10. FRR daemons
    print("\n--- FRR ---")
    results["frr_zebra"] = probe(
        "Start zebra daemon",
        "zebra -d 2>/dev/null; sleep 1; pgrep zebra"
    )
    results["frr_vtysh"] = probe(
        "vtysh show version",
        "vtysh -c 'show version' 2>/dev/null"
    )

    # 11. Mininet itself
    print("\n--- Mininet Direct ---")
    results["mn_import"] = probe(
        "Import mininet",
        "python3 -c 'from mininet.net import Mininet; print(\"OK\")'"
    )
    results["mn_topo"] = probe(
        "Create minimal Mininet topology",
        "python3 -c '"
        "from mininet.net import Mininet; "
        "from mininet.topo import SingleSwitchTopo; "
        "net = Mininet(topo=SingleSwitchTopo(2)); "
        "net.start(); "
        "print(\"Hosts:\", [h.name for h in net.hosts]); "
        "net.stop(); "
        "print(\"OK\")'"
    )

    # 12. unshare (user namespace trick)
    print("\n--- User Namespace Workaround ---")
    results["unshare_user_net"] = probe(
        "unshare --user --net (unprivileged netns)",
        "unshare --user --net ip addr show"
    )

    # Cleanup
    print("\n--- Cleanup ---")
    run("ip netns del test_ns_1 2>/dev/null")
    run("ip link del test_veth0 2>/dev/null")
    run("ip link del test_lbr0 2>/dev/null")
    run("ovs-vsctl del-br test_br0 2>/dev/null")
    run("tc qdisc del dev lo root 2>/dev/null")
    print("  Done")

    # Summary
    print("\n=== SUMMARY ===")
    ok = sum(1 for v in results.values() if v)
    total = len(results)
    print(f"Passed: {ok}/{total}")
    print()
    for k, v in results.items():
        print(f"  {'OK  ' if v else 'FAIL'} {k}")

    critical = ["netns_create", "veth_create", "veth_move", "ovs_bridge", "mn_topo"]
    critical_ok = all(results.get(k, False) for k in critical)
    print(f"\nMininet viable: {'YES' if critical_ok else 'NO'}")
    if not critical_ok:
        missing = [k for k in critical if not results.get(k, False)]
        print(f"Missing critical: {missing}")


if __name__ == "__main__":
    main()
