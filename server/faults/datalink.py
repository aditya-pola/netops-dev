"""L2/Data Link faults (F07-F08): unidirectional failure, packet duplication."""

from __future__ import annotations

from server.constants import GroundTruth


def inject_unidirectional_failure(injector, router: str, peer: str) -> GroundTruth:
    """F07 — Drop outgoing packets on one side only (TX fails, RX works)."""
    intf = injector._get_link_intf(router, peer)
    node = injector._nm.get_router(router)
    node.cmd(f"iptables -A OUTPUT -o {intf.name} -j DROP")

    def undo():
        node.cmd(f"iptables -D OUTPUT -o {intf.name} -j DROP")

    return injector._register(GroundTruth(
        fault_type="unidirectional_failure", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "interface": intf.name,
                 "direction": "tx_blocked"},
    ), undo)


def inject_packet_duplication(injector, router: str, peer: str, dup_pct: int = 10) -> GroundTruth:
    """F08 — Duplicate random packets on a link."""
    intf = injector._get_link_intf(router, peer)
    node = injector._nm.get_router(router)
    node.cmd(f"tc qdisc add dev {intf.name} root netem duplicate {dup_pct}%")

    def undo():
        node.cmd(f"tc qdisc del dev {intf.name} root")

    return injector._register(GroundTruth(
        fault_type="packet_duplication", component=f"{router}-{peer}",
        details={"router": router, "peer": peer,
                 "interface": intf.name, "dup_pct": dup_pct},
    ), undo)


FAULTS = {
    "unidirectional_failure": {"fn": inject_unidirectional_failure, "difficulty": "medium", "needs": "link"},
    "packet_duplication":     {"fn": inject_packet_duplication,     "difficulty": "easy",   "needs": "link"},
}
