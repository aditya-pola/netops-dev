"""Routing logic faults (F29-F32): routing loop, BGP blackhole, silent blackhole, redistribution loop."""

from __future__ import annotations

from server.constants import GroundTruth


def inject_routing_loop(injector, router_a: str, router_b: str,
                         target_prefix: str) -> GroundTruth:
    """F29 — Create circular static routes between two routers."""
    node_a = injector._nm.get_router(router_a)
    node_b = injector._nm.get_router(router_b)
    intf_a = injector._get_link_intf(router_a, router_b)
    intf_b = injector._get_link_intf(router_b, router_a)
    ip_b = intf_b.IP()
    ip_a = intf_a.IP()

    node_a.cmd(f"ip route add {target_prefix} via {ip_b}")
    node_b.cmd(f"ip route add {target_prefix} via {ip_a}")

    def undo():
        node_a.cmd(f"ip route del {target_prefix} via {ip_b}")
        node_b.cmd(f"ip route del {target_prefix} via {ip_a}")

    return injector._register(GroundTruth(
        fault_type="routing_loop", component=f"{router_a}-{router_b}",
        details={"router_a": router_a, "router_b": router_b,
                 "target_prefix": target_prefix, "nexthop_a": ip_b, "nexthop_b": ip_a},
    ), undo)


def inject_bgp_blackhole(injector, router: str, prefix: str) -> GroundTruth:
    """F30 — Blackhole a prefix and redistribute into BGP."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    node.cmd(f"ip route add blackhole {prefix}")
    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "router bgp {asn}" -c "redistribute static" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router bgp {asn}" -c "no redistribute static" -c "end"'
        )
        node.cmd(f"ip route del blackhole {prefix}")

    return injector._register(GroundTruth(
        fault_type="bgp_blackhole", component=router,
        details={"router": router, "asn": asn, "prefix": prefix},
    ), undo)


def inject_silent_blackhole_aggregate(injector, router: str, summary_prefix: str,
                                       host_intf: str, host_subnet: str) -> GroundTruth:
    """F31 — Summary blackhole route + remove component host route."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    node.cmd(f"ip route add blackhole {summary_prefix}")
    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "router bgp {asn}" -c "network {summary_prefix}" -c "end"'
    )
    saved_route = node.cmd(f"ip route show {host_subnet} dev {host_intf}").strip()
    node.cmd(f"ip route del {host_subnet} dev {host_intf}")

    def undo():
        if saved_route:
            node.cmd(f"ip route add {host_subnet} dev {host_intf}")
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router bgp {asn}" -c "no network {summary_prefix}" -c "end"'
        )
        node.cmd(f"ip route del blackhole {summary_prefix}")

    return injector._register(GroundTruth(
        fault_type="silent_blackhole_aggregate", component=router,
        details={"router": router, "asn": asn, "summary_prefix": summary_prefix,
                 "host_intf": host_intf, "host_subnet": host_subnet},
    ), undo)


def inject_redistribution_loop(injector, router: str) -> GroundTruth:
    """F32 — Create mutual OSPF<->BGP redistribution without filters."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "router ospf" -c "redistribute bgp" -c "exit" '
        f'-c "router bgp {asn}" -c "redistribute ospf" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router ospf" -c "no redistribute bgp" -c "exit" '
            f'-c "router bgp {asn}" -c "no redistribute ospf" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="redistribution_loop", component=router,
        details={"router": router, "asn": asn},
    ), undo)


FAULTS = {
    "routing_loop":                {"fn": inject_routing_loop,                "difficulty": "hard",   "needs": "link"},
    "bgp_blackhole":               {"fn": inject_bgp_blackhole,               "difficulty": "hard",   "needs": "border"},
    "silent_blackhole_aggregate":  {"fn": inject_silent_blackhole_aggregate,  "difficulty": "hard",   "needs": "border"},
    "redistribution_loop":         {"fn": inject_redistribution_loop,         "difficulty": "hard",   "needs": "border"},
}
