"""QoS/Traffic faults (F09-F11): bandwidth throttle, saturation, jitter."""

from __future__ import annotations

import os
import time

from server.constants import GroundTruth


def inject_bandwidth_throttle(injector, router: str, peer: str,
                               rate_kbit: int = 100) -> GroundTruth:
    """F09 — Rate-limit a link using token bucket filter."""
    intf = injector._get_link_intf(router, peer)
    node = injector._nm.get_router(router)
    node.cmd(f"tc qdisc add dev {intf.name} root tbf rate {rate_kbit}kbit burst 10kb latency 50ms")

    def undo():
        node.cmd(f"tc qdisc del dev {intf.name} root")

    return injector._register(GroundTruth(
        fault_type="bandwidth_throttle", component=f"{router}-{peer}",
        details={"router": router, "peer": peer,
                 "interface": intf.name, "rate_kbit": rate_kbit},
    ), undo)


def inject_bandwidth_saturation(injector, router: str, peer: str,
                                 bandwidth: str = "50M", duration: int = 60) -> GroundTruth:
    """F10 — Flood a link with iperf traffic."""
    intf = injector._get_link_intf(router, peer)
    node = injector._nm.get_router(router)
    peer_node = injector._nm.get_router(peer)
    peer_intf = injector._get_link_intf(peer, router)
    peer_ip = peer_intf.IP() if hasattr(peer_intf, 'IP') else peer_node.IP()

    peer_node.cmd("iperf -s -p 5001 &")
    time.sleep(0.5)
    node.cmd(f"iperf -c {peer_ip} -p 5001 -t {duration} -b {bandwidth} &")

    def undo():
        for n in [node, peer_node]:
            for pid in injector._find_bg_pids(n, "iperf"):
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass

    return injector._register(GroundTruth(
        fault_type="bandwidth_saturation", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "interface": intf.name,
                 "bandwidth": bandwidth, "duration": duration},
    ), undo)


def inject_jitter(injector, router: str, peer: str,
                   base_ms: int = 50, jitter_ms: int = 45) -> GroundTruth:
    """F11 — Variable latency (mean looks OK, tail latency is terrible)."""
    intf = injector._get_link_intf(router, peer)
    node = injector._nm.get_router(router)
    node.cmd(f"tc qdisc add dev {intf.name} root netem delay {base_ms}ms {jitter_ms}ms distribution normal")

    def undo():
        node.cmd(f"tc qdisc del dev {intf.name} root")

    return injector._register(GroundTruth(
        fault_type="jitter", component=f"{router}-{peer}",
        details={"router": router, "peer": peer, "interface": intf.name,
                 "base_ms": base_ms, "jitter_ms": jitter_ms},
    ), undo)


FAULTS = {
    "bandwidth_throttle":   {"fn": inject_bandwidth_throttle,   "difficulty": "medium", "needs": "link"},
    "bandwidth_saturation": {"fn": inject_bandwidth_saturation, "difficulty": "medium", "needs": "link"},
    "jitter":               {"fn": inject_jitter,               "difficulty": "hard",   "needs": "link"},
}
