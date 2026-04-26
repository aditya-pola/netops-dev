"""BGP Control Plane faults (F17-F20): session kill, route withdrawal, session flood, prefix filter."""

from __future__ import annotations

import os
import time

from server.constants import GroundTruth


def inject_bgp_session_kill(injector, router: str) -> GroundTruth:
    """F17 — Kill bgpd process on a router."""
    node = injector._nm.get_router(router)
    pid = injector._find_daemon_pid(node, "bgpd")
    if pid:
        os.kill(pid, 9)

    def undo():
        node.cmd("/usr/lib/frr/bgpd -d -A 127.0.0.1")

    return injector._register(GroundTruth(
        fault_type="bgp_session_kill", component=router,
        details={"router": router, "daemon": "bgpd", "killed_pid": pid},
    ), undo)


def inject_bgp_route_withdrawal(injector, router: str) -> GroundTruth:
    """F18 — Remove redistribution so router stops advertising routes."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    node.cmd(
        f'vtysh -c "conf t" -c "router bgp {asn}" '
        f'-c "address-family ipv4 unicast" '
        f'-c "no redistribute connected" -c "no redistribute ospf" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" -c "router bgp {asn}" '
            f'-c "address-family ipv4 unicast" '
            f'-c "redistribute connected" -c "redistribute ospf" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="bgp_route_withdrawal", component=router,
        details={"router": router, "asn": asn},
    ), undo)


def inject_bgp_session_flood(injector, router: str, num_prefixes: int = 100) -> GroundTruth:
    """F19 — Inject many prefixes to overwhelm BGP processing."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    for i in range(num_prefixes):
        prefix = f"10.{100 + i // 256}.{i % 256}.0/24"
        node.cmd(f"ip route add blackhole {prefix}")
    time.sleep(2)
    for i in range(num_prefixes):
        prefix = f"10.{100 + i // 256}.{i % 256}.0/24"
        node.cmd(
            f'vtysh -c "conf t" -c "router bgp {asn}" '
            f'-c "network {prefix}" -c "end"'
        )

    def undo():
        for i in range(num_prefixes):
            prefix = f"10.{100 + i // 256}.{i % 256}.0/24"
            node.cmd(
                f'vtysh -c "conf t" -c "router bgp {asn}" '
                f'-c "no network {prefix}" -c "end"'
            )
            node.cmd(f"ip route del blackhole {prefix}")

    return injector._register(GroundTruth(
        fault_type="bgp_session_flood", component=router,
        details={"router": router, "asn": asn, "num_prefixes": num_prefixes},
    ), undo)


def inject_bgp_prefix_filter(injector, router: str, peer: str) -> GroundTruth:
    """F20 — Apply a deny-all prefix filter to a BGP peer."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    peer_node = injector._nm.get_router(peer)
    peer_side_intf = injector._get_link_intf(peer, router)
    peer_ip = peer_side_intf.IP() if hasattr(peer_side_intf, 'IP') else peer_node.IP()

    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "ip prefix-list BLOCK_ALL deny any" '
        f'-c "router bgp {asn}" '
        f'-c "address-family ipv4 unicast" '
        f'-c "neighbor {peer_ip} prefix-list BLOCK_ALL in" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router bgp {asn}" '
            f'-c "address-family ipv4 unicast" '
            f'-c "no neighbor {peer_ip} prefix-list BLOCK_ALL in" '
            f'-c "exit" -c "exit" '
            f'-c "no ip prefix-list BLOCK_ALL" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="bgp_prefix_filter", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "peer_ip": peer_ip,
                 "asn": asn},
    ), undo)


FAULTS = {
    "bgp_session_kill":     {"fn": inject_bgp_session_kill,     "difficulty": "medium", "needs": "border"},
    "bgp_route_withdrawal": {"fn": inject_bgp_route_withdrawal, "difficulty": "medium", "needs": "border"},
    "bgp_session_flood":    {"fn": inject_bgp_session_flood,    "difficulty": "hard",   "needs": "border"},
    "bgp_prefix_filter":    {"fn": inject_bgp_prefix_filter,    "difficulty": "hard",   "needs": "border"},
}
