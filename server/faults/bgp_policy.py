"""BGP Policy faults (F21-F25): route leak, hijack, local-pref, prepend, community mistagging."""

from __future__ import annotations

import time

from server.constants import GroundTruth


def inject_bgp_route_leak(injector, router: str, victim_prefix: str) -> GroundTruth:
    """F21 — Announce a prefix belonging to another AS."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    node.cmd(
        f'vtysh -c "conf t" -c "router bgp {asn}" '
        f'-c "network {victim_prefix}" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" -c "router bgp {asn}" '
            f'-c "no network {victim_prefix}" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="bgp_route_leak", component=router,
        details={"router": router, "asn": asn,
                 "victim_prefix": victim_prefix},
    ), undo)


def inject_bgp_hijack(injector, router: str, victim_prefix: str,
                       specifics: list[str] | None = None) -> GroundTruth:
    """F22 — Announce more-specific prefixes to hijack traffic (blackhole)."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    if specifics is None:
        base = victim_prefix.rsplit("/", 1)[0]
        mask = int(victim_prefix.rsplit("/", 1)[1])
        specifics = [f"{base}/{mask + 1}"]

    for prefix in specifics:
        node.cmd(f"ip route add blackhole {prefix}")
    time.sleep(1)
    for prefix in specifics:
        node.cmd(
            f'vtysh -c "conf t" -c "router bgp {asn}" '
            f'-c "network {prefix}" -c "end"'
        )

    def undo():
        for prefix in specifics:
            node.cmd(
                f'vtysh -c "conf t" -c "router bgp {asn}" '
                f'-c "no network {prefix}" -c "end"'
            )
            node.cmd(f"ip route del blackhole {prefix}")

    return injector._register(GroundTruth(
        fault_type="bgp_hijack", component=router,
        details={"router": router, "asn": asn,
                 "victim_prefix": victim_prefix, "specifics": specifics},
    ), undo)


def inject_bgp_local_pref(injector, router: str, peer: str,
                           local_pref: int = 200) -> GroundTruth:
    """F23 — Set high local-preference on a peer to force suboptimal path."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    peer_side_intf = injector._get_link_intf(peer, router)
    peer_ip = peer_side_intf.IP()

    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "route-map HIGH_LOCPREF permit 10" '
        f'-c "set local-preference {local_pref}" -c "exit" '
        f'-c "router bgp {asn}" '
        f'-c "address-family ipv4 unicast" '
        f'-c "neighbor {peer_ip} route-map HIGH_LOCPREF in" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router bgp {asn}" '
            f'-c "address-family ipv4 unicast" '
            f'-c "no neighbor {peer_ip} route-map HIGH_LOCPREF in" '
            f'-c "exit" -c "exit" '
            f'-c "no route-map HIGH_LOCPREF" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="bgp_local_pref", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "peer_ip": peer_ip,
                 "asn": asn, "local_pref": local_pref},
    ), undo)


def inject_bgp_prepend(injector, router: str, peer: str, prepend_count: int = 5) -> GroundTruth:
    """F24 — Excessive AS-path prepending on outbound to a peer."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    peer_side_intf = injector._get_link_intf(peer, router)
    peer_ip = peer_side_intf.IP()
    prepend_str = " ".join([str(asn)] * prepend_count)

    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "route-map PREPEND permit 10" '
        f'-c "set as-path prepend {prepend_str}" -c "exit" '
        f'-c "router bgp {asn}" '
        f'-c "address-family ipv4 unicast" '
        f'-c "neighbor {peer_ip} route-map PREPEND out" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router bgp {asn}" '
            f'-c "address-family ipv4 unicast" '
            f'-c "no neighbor {peer_ip} route-map PREPEND out" '
            f'-c "exit" -c "exit" '
            f'-c "no route-map PREPEND" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="bgp_prepend", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "peer_ip": peer_ip,
                 "asn": asn, "prepend_count": prepend_count},
    ), undo)


def inject_bgp_community_mistagging(injector, router: str, peer: str,
                                     community: str = "no-export") -> GroundTruth:
    """F25 — Tag routes with no-export/no-advertise community."""
    node = injector._nm.get_router(router)
    asn = injector._router_asn(router)
    peer_side_intf = injector._get_link_intf(peer, router)
    peer_ip = peer_side_intf.IP()

    node.cmd(
        f'vtysh -c "conf t" '
        f'-c "route-map BAD_COMMUNITY permit 10" '
        f'-c "set community {community}" -c "exit" '
        f'-c "router bgp {asn}" '
        f'-c "address-family ipv4 unicast" '
        f'-c "neighbor {peer_ip} route-map BAD_COMMUNITY out" -c "end"'
    )

    def undo():
        node.cmd(
            f'vtysh -c "conf t" '
            f'-c "router bgp {asn}" '
            f'-c "address-family ipv4 unicast" '
            f'-c "no neighbor {peer_ip} route-map BAD_COMMUNITY out" '
            f'-c "exit" -c "exit" '
            f'-c "no route-map BAD_COMMUNITY" -c "end"'
        )

    return injector._register(GroundTruth(
        fault_type="bgp_community", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "peer_ip": peer_ip,
                 "asn": asn, "community": community},
    ), undo)


FAULTS = {
    "bgp_route_leak":          {"fn": inject_bgp_route_leak,          "difficulty": "hard",   "needs": "border"},
    "bgp_hijack":              {"fn": inject_bgp_hijack,              "difficulty": "hard",   "needs": "border"},
    "bgp_local_pref":          {"fn": inject_bgp_local_pref,          "difficulty": "hard",   "needs": "border"},
    "bgp_prepend":             {"fn": inject_bgp_prepend,             "difficulty": "hard",   "needs": "border"},
    "bgp_community":           {"fn": inject_bgp_community_mistagging, "difficulty": "hard",   "needs": "border"},
}
