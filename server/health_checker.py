"""Check network invariants and compute a health score.

Reads telemetry via telemetry.py, returns a HealthReport.
No fault injection, no reward logic, no side effects beyond reading.
"""

import time
from dataclasses import dataclass, field

from server import telemetry
from server.constants import AS_CONFIGS, INTRA_AS_LINKS, EBGP_PEERS


@dataclass
class HealthReport:
    score: float
    timestamp: float
    bgp_health: float = 1.0
    ospf_health: float = 1.0
    reachability: float = 1.0
    drops_health: float = 1.0
    latency_health: float = 1.0
    issues: list[str] = field(default_factory=list)


WEIGHTS = {
    "bgp": 0.30,
    "ospf": 0.25,
    "reachability": 0.25,
    "drops": 0.12,
    "latency": 0.08,
}


class HealthChecker:

    def __init__(self, network_manager):
        self._nm = network_manager
        self._baseline_rtt = {}

    def check_network_health(self) -> HealthReport:
        bgp_score, bgp_issues = self._check_bgp()
        ospf_score, ospf_issues = self._check_ospf()
        reach_score, reach_issues = self._check_reachability()
        drops_score, drops_issues = self._check_drops()
        latency_score, latency_issues = self._check_latency()

        all_issues = bgp_issues + ospf_issues + reach_issues + drops_issues + latency_issues

        aggregate = (
            WEIGHTS["bgp"] * bgp_score
            + WEIGHTS["ospf"] * ospf_score
            + WEIGHTS["reachability"] * reach_score
            + WEIGHTS["drops"] * drops_score
            + WEIGHTS["latency"] * latency_score
        )
        aggregate = max(0.0, min(1.0, aggregate))

        return HealthReport(
            score=aggregate,
            timestamp=time.time(),
            bgp_health=bgp_score,
            ospf_health=ospf_score,
            reachability=reach_score,
            drops_health=drops_score,
            latency_health=latency_score,
            issues=all_issues,
        )

    def _check_bgp(self) -> tuple[float, list[str]]:
        issues = []
        scores = []

        ebgp_routers = set()
        for ra, rb in EBGP_PEERS:
            ebgp_routers.add(ra)
            ebgp_routers.add(rb)

        for rname in ebgp_routers:
            router = self._nm.get_router(rname)
            if router is None:
                issues.append(f"BGP check: router {rname} not found")
                scores.append(0.0)
                continue

            try:
                bgp = telemetry.read_bgp_summary(router)
            except Exception as e:
                issues.append(f"BGP check {rname}: read failed — {e}")
                scores.append(0.0)
                continue

            peers = bgp.get("ipv4Unicast", {}).get("peers", {})
            if not peers:
                issues.append(f"{rname}: no BGP peers visible")
                scores.append(0.0)
                continue

            for pip, pdata in peers.items():
                state = pdata.get("state", "Unknown")
                pfx_rcvd = pdata.get("pfxRcd", 0)
                pfx_sent = pdata.get("pfxSnt", 0)
                remote_as = pdata.get("remoteAs", "?")

                peer_score = 0.0
                if state == "Established":
                    peer_score += 0.5
                else:
                    issues.append(f"{rname}: BGP peer {pip} (AS {remote_as}) state {state} — not Established")

                if pfx_rcvd > 0:
                    peer_score += 0.25
                elif state == "Established":
                    issues.append(f"{rname}: BGP peer {pip} Established but pfxRcd=0 — no routes received")

                if pfx_sent > 0:
                    peer_score += 0.25
                elif state == "Established":
                    issues.append(f"{rname}: BGP peer {pip} Established but pfxSnt=0 — no routes advertised")

                scores.append(peer_score)

        if not scores:
            return 1.0, issues
        return sum(scores) / len(scores), issues

    def _check_ospf(self) -> tuple[float, list[str]]:
        issues = []
        scores = []

        all_routers = set()
        for asn, cfg in AS_CONFIGS.items():
            all_routers.update(cfg["routers"])

        for rname in sorted(all_routers):
            router = self._nm.get_router(rname)
            if router is None:
                continue

            try:
                ospf = telemetry.read_ospf_neighbors(router)
            except Exception as e:
                issues.append(f"OSPF check {rname}: read failed — {e}")
                scores.append(0.0)
                continue

            neighbors = ospf.get("neighbors", ospf)
            if not neighbors:
                issues.append(f"{rname}: no OSPF neighbors visible (daemon down?)")
                scores.append(0.0)
                continue

            for nid, ndata_wrap in neighbors.items():
                entries = ndata_wrap if isinstance(ndata_wrap, list) else [ndata_wrap]
                for ndata in entries:
                    state = ndata.get("nbrState", ndata.get("state", "Unknown"))
                    if "/" in state:
                        state = state.split("/")[0]

                    if state == "Full":
                        scores.append(1.0)
                    elif state in ("2-Way", "Init"):
                        scores.append(0.3)
                        issues.append(f"{rname}: OSPF neighbor {nid} stuck in {state}")
                    elif state in ("ExStart", "Exchange", "Loading"):
                        scores.append(0.2)
                        issues.append(f"{rname}: OSPF neighbor {nid} stuck in {state} (possible MTU/timer mismatch)")
                    else:
                        scores.append(0.0)
                        issues.append(f"{rname}: OSPF neighbor {nid} state {state} — adjacency lost")

            try:
                ospf_if = telemetry.read_ospf_interface(router)
            except Exception:
                continue

            ifaces = ospf_if.get("interfaces", ospf_if)
            for ifname, idata in ifaces.items():
                cost = idata.get("cost", 10)
                if cost > 100:
                    issues.append(f"{rname}: OSPF interface {ifname} cost {cost} (suspicious)")

        if not scores:
            return 1.0, issues
        return sum(scores) / len(scores), issues

    def _check_reachability(self) -> tuple[float, list[str]]:
        issues = []
        pairs = self._representative_ping_pairs()
        if not pairs:
            return 1.0, issues

        loss_values = []
        for src, dst in pairs:
            try:
                result = self._nm.ping(src, dst, count=3, timeout=5)
                loss = result.get("loss_pct", 100)
            except Exception:
                loss = 100

            loss_values.append(loss)
            if loss == 100:
                issues.append(f"Ping {src} → {dst}: 100% loss — unreachable")
            elif loss > 0:
                issues.append(f"Ping {src} → {dst}: {loss:.0f}% loss")

        if not loss_values:
            return 1.0, issues

        avg_loss = sum(loss_values) / len(loss_values)
        score = 1.0 - (avg_loss / 100.0)
        return max(0.0, min(1.0, score)), issues

    def _representative_ping_pairs(self) -> list[tuple[str, str]]:
        pairs = []
        as_list = sorted(AS_CONFIGS.keys())
        for i, asn in enumerate(as_list):
            hosts = AS_CONFIGS[asn]["hosts"]
            if len(hosts) >= 2:
                pairs.append((hosts[0], hosts[1]))
            next_asn = as_list[(i + 1) % len(as_list)]
            next_hosts = AS_CONFIGS[next_asn]["hosts"]
            if hosts and next_hosts:
                pairs.append((hosts[0], next_hosts[0]))
        return pairs

    def _check_drops(self) -> tuple[float, list[str]]:
        issues = []
        total_rx_pkts = 0
        total_drops = 0

        all_routers = set()
        for asn, cfg in AS_CONFIGS.items():
            all_routers.update(cfg["routers"])

        for rname in sorted(all_routers):
            router = self._nm.get_router(rname)
            if router is None:
                continue

            try:
                ifaces = telemetry.read_interfaces(router)
            except Exception:
                continue

            for iface in ifaces:
                ifname = iface.get("ifname", "")
                if ifname == "lo":
                    continue
                stats = iface.get("stats64", iface.get("stats", {}))
                rx = stats.get("rx", {})
                rx_pkts = rx.get("packets", 0)
                rx_drops = rx.get("dropped", 0)
                total_rx_pkts += rx_pkts
                total_drops += rx_drops

                if rx_pkts > 0 and rx_drops > 0:
                    drop_pct = rx_drops / rx_pkts * 100
                    if drop_pct > 0.1:
                        issues.append(f"{rname} {ifname}: {rx_drops} packets dropped ({drop_pct:.2f}%)")

        if total_rx_pkts == 0:
            return 1.0, issues

        drop_rate = total_drops / total_rx_pkts
        if drop_rate == 0:
            score = 1.0
        elif drop_rate < 0.001:
            score = 0.95
        elif drop_rate < 0.01:
            score = 0.7
        else:
            score = max(0.0, 1.0 - drop_rate * 10)

        return score, issues

    def _check_latency(self) -> tuple[float, list[str]]:
        issues = []
        pairs = self._representative_ping_pairs()
        if not pairs:
            return 1.0, issues

        ratios = []
        for src, dst in pairs:
            try:
                result = self._nm.ping(src, dst, count=3, timeout=5)
            except Exception:
                continue

            raw = result.get("raw", "")
            rtt = self._parse_avg_rtt(raw)
            if rtt is None:
                continue

            key = (src, dst)
            if key not in self._baseline_rtt:
                self._baseline_rtt[key] = rtt

            baseline = self._baseline_rtt[key]
            if baseline > 0:
                ratio = rtt / baseline
                ratios.append(ratio)
                if ratio > 2.0:
                    issues.append(f"Latency {src} → {dst}: {rtt:.1f}ms (baseline {baseline:.1f}ms, +{(ratio - 1) * 100:.0f}%)")

        if not ratios:
            return 1.0, issues

        avg_ratio = sum(ratios) / len(ratios)
        if avg_ratio <= 1.1:
            score = 1.0
        elif avg_ratio <= 1.5:
            score = 0.8
        elif avg_ratio <= 2.0:
            score = 0.5
        else:
            score = max(0.0, 1.0 - avg_ratio / 10)

        return score, issues

    @staticmethod
    def _parse_avg_rtt(ping_output: str) -> float | None:
        for line in ping_output.split("\n"):
            if "avg" in line and "/" in line:
                parts = line.split("=")
                if len(parts) >= 2:
                    vals = parts[-1].strip().split("/")
                    if len(vals) >= 2:
                        try:
                            return float(vals[1])
                        except ValueError:
                            pass
        return None
