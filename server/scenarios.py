import random
from dataclasses import dataclass, field

from server.constants import GroundTruth, AS_CONFIGS, MAX_EPISODE_STEPS
from server.reward import MIN_STEPS, STEP_MARGIN_MULTIPLIER


def _vague_location(component: str) -> str:
    """Map exact component (e.g. 'r1-r4') to AS-level region description."""
    _ROUTER_AS = {}
    for asn, cfg in AS_CONFIGS.items():
        for r in cfg["routers"]:
            _ROUTER_AS[r] = asn
    routers = [r.strip() for r in component.replace("-", " ").split() if r.startswith("r")]
    asns = set(_ROUTER_AS.get(r) for r in routers if r in _ROUTER_AS)
    asns.discard(None)
    if len(asns) == 0:
        return "the network"
    if len(asns) == 1:
        asn = asns.pop()
        return f"the AS {asn} region"
    return f"the AS boundary ({'/'.join(str(a) for a in sorted(asns))})"


EASY_FAULTS = [
    "link_failure", "latency_spike", "packet_loss",
    "packet_corruption", "packet_duplication", "packet_reordering",
]

MEDIUM_FAULTS = EASY_FAULTS + [
    "interface_flapping", "ospf_cost_change", "ospf_timer_mismatch",
    "bgp_route_withdrawal", "selective_drop_bgp", "bandwidth_throttle",
    "unidirectional_failure", "ospf_mtu_mismatch", "ospf_area_mismatch",
    "ospf_daemon_kill", "bandwidth_saturation", "bgp_session_kill",
]

HARD_FAULTS = MEDIUM_FAULTS + [
    "bgp_blackhole", "bgp_hijack", "bgp_local_pref", "bgp_prepend",
    "bgp_community", "routing_loop", "bgp_prefix_filter",
    "bgp_session_flood", "cpu_exhaustion", "control_plane_isolation",
    "redistribution_loop", "jitter", "bgp_route_leak",
    "network_partition", "stale_routes_after_crash",
    "silent_blackhole_aggregate", "multi_fault_easy",
    "multi_fault_hard", "cascading_failure",
]

EXPERT_FAULTS = HARD_FAULTS + [
    "red_herring_cpu",
    "red_herring_flap",
    "triple_fault",
    "cross_layer_fault",
    "cascading_reveal",
]

DIFFICULTY_POOLS = {
    "easy": EASY_FAULTS,
    "medium": MEDIUM_FAULTS,
    "hard": HARD_FAULTS,
    "expert": EXPERT_FAULTS,
}

ALERT_TEMPLATES = {
    "link_failure": (
        "PagerDuty Incident #{{id}} | SEV1\n"
        "Service: ICMP Reachability\n"
        "Multiple hosts reporting 100% packet loss to destinations in {region}.\n"
        "Nagios: 4 CRITICAL checks on connectivity. Uptime monitors show no response since {{ts}}.\n"
        "On-call action required."
    ),
    "latency_spike": (
        "Datadog Alert | p99 latency > SLA threshold\n"
        "Affected region: {region} | Duration: {{dur}}m\n"
        "Smokeping: RTT jumped from ~2ms to >{{lat}}ms. SLA breach imminent.\n"
        "Application team reports timeouts on API calls."
    ),
    "packet_loss": (
        "Grafana Alert: packet_loss_rate > 3%\n"
        "Anomalous TX/RX delta observed in {region}. "
        "TCP retransmissions up {{retrans}}x. Application layer seeing intermittent 504s.\n"
        "Investigate path quality."
    ),
    "packet_corruption": (
        "NOC Ticket #{{id}} | Network Quality Degradation\n"
        "Checksum errors detected in {region}. "
        "Error rate: {{errs}}/min. Application checksums failing intermittently.\n"
        "Unknown cause. Investigate forwarding path."
    ),
    "packet_duplication": (
        "Monitoring Alert: Anomalous traffic volume\n"
        "RX byte count ~2x expected in {region}. "
        "TCP stack reporting duplicate ACKs. No new traffic sources identified.\n"
        "Investigate forwarding plane."
    ),
    "interface_flapping": (
        "SNMP Trap Storm | {region}\n"
        "linkDown/linkUp traps received {{count}} times in last {{window}}min. "
        "Routing protocol adjacencies cycling.\n"
        "Carrier reports no maintenance window active."
    ),
    "ospf_cost_change": (
        "Observability: Traffic shift detected\n"
        "Unexpected path change in {region}. "
        "Throughput on primary path dropped 60%. Secondary path utilization spiked.\n"
        "No planned maintenance."
    ),
    "ospf_timer_mismatch": (
        "NOC Dashboard: IGP adjacency degraded\n"
        "Neighbor state oscillation in {region}. "
        "Adjacency not stabilizing.\n"
        "Reachability to connected subnets intermittent."
    ),
    "ospf_mtu_mismatch": (
        "NOC Alert: IGP adjacency stuck\n"
        "Database exchange failing in {region}. "
        "Partial reachability loss to downstream subnets."
    ),
    "ospf_area_mismatch": (
        "Routing Alert: Adjacency failure\n"
        "IGP neighbor in {region} dropped and not recovering. "
        "No physical layer issues detected.\n"
        "Connected subnets becoming unreachable."
    ),
    "ospf_daemon_kill": (
        "PagerDuty Incident #{{id}} | SEV1\n"
        "Routing protocol anomaly in {region}. "
        "All IGP adjacencies down. Connected subnets isolated.\n"
        "On-call action required."
    ),
    "bgp_session_kill": (
        "PagerDuty Incident #{{id}} | SEV1\n"
        "BGP anomaly in {region}. Peering sessions not establishing. "
        "Prefix count dropped to 0. Inter-AS traffic blackholed.\n"
        "On-call action required."
    ),
    "bgp_route_withdrawal": (
        "BGP Monitoring (RIPE RIS): Route withdrawal event\n"
        "Prefixes no longer visible from {region}. "
        "Upstream peers report 0 received prefixes. Affected services: multiple.\n"
        "Investigate routing state."
    ),
    "bgp_session_flood": (
        "Capacity Alert: BGP RIB growth anomaly\n"
        "Unexpected prefix advertisements in {region}. {{count}} additional routes appeared. "
        "RIB memory utilization increasing.\n"
        "FIB convergence delayed."
    ),
    "bgp_prefix_filter": (
        "BGP Session Alert: Prefix anomaly\n"
        "BGP session anomaly in {region}. "
        "Previously healthy session behavior changed.\n"
        "Dependent routes missing from FIB."
    ),
    "bgp_route_leak": (
        "BGP Anomaly Detection: Unexpected route propagation\n"
        "Prefixes advertised through unexpected path in {region}. "
        "Route origin validation concerns. Traffic may be transiting unexpected AS.\n"
        "Investigate routing policy."
    ),
    "bgp_hijack": (
        "RPKI/BGP Alert: Route origin anomaly\n"
        "More-specific prefix appeared in {region} conflicting with existing allocation. "
        "Traffic diversion possible.\n"
        "Investigate routing and forwarding."
    ),
    "bgp_local_pref": (
        "Traffic Engineering Alert: Path selection change\n"
        "Outbound traffic in {region} shifted to non-preferred exit. "
        "Latency increased for affected prefixes. No external AS changes detected.\n"
        "Investigate routing policy."
    ),
    "bgp_prepend": (
        "Traffic Engineering Alert: Inbound traffic shift\n"
        "Inbound traffic volume decreased in {region}. "
        "Peer preference shifting away. No provider depeering reported."
    ),
    "bgp_community": (
        "BGP Monitoring: Route attribute anomaly\n"
        "Route advertisements from {region} carrying unexpected attributes. "
        "Downstream filtering may be affected.\n"
        "Investigate routing policy."
    ),
    "selective_drop_bgp": (
        "NOC Alert: Selective connectivity failure\n"
        "Some protocols failing while others succeed in {region}. "
        "Asymmetric behavior across protocol types.\n"
        "Unknown cause. Investigate routing and forwarding."
    ),
    "bandwidth_throttle": (
        "SLA Alert: Throughput below committed rate\n"
        "Sustained throughput degradation in {region}. "
        "No CRC errors detected.\n"
        "Investigate forwarding path."
    ),
    "unidirectional_failure": (
        "NOC Alert: Asymmetric path failure\n"
        "Connectivity in {region} working in one direction only. "
        "Traceroute shows asymmetric behavior.\n"
        "Investigate forwarding path."
    ),
    "bgp_blackhole": (
        "NOC Ticket #{{id}} | Customer complaint\n"
        "Specific destination prefixes unreachable via {region}. "
        "Ping to affected destinations times out. Other prefixes work fine.\n"
        "Unknown cause. Investigate routing and forwarding."
    ),
    "routing_loop": (
        "Monitoring Alert: TTL exceeded storm\n"
        "ICMP TTL-exceeded messages flooding from {region}. "
        "Affected traffic never reaching destination.\n"
        "Investigate routing state."
    ),
    "cpu_exhaustion": (
        "SNMP Alert: Device health degradation\n"
        "Device health degradation detected in {region}. SNMP response times >5s. "
        "CLI access sluggish. Routing protocol adjacencies may be affected.\n"
        "Investigate device state."
    ),
    "control_plane_isolation": (
        "PagerDuty Incident #{{id}} | SEV1\n"
        "Routing protocol sessions timing out in {region}. "
        "Data plane forwarding still works for cached routes.\n"
        "Investigate control plane."
    ),
    "redistribution_loop": (
        "Routing Alert: Route table instability\n"
        "Route table growing unexpectedly in {region}. Route count oscillating.\n"
        "SPF recalculations spiking."
    ),
    "jitter": (
        "VoIP/Monitoring Alert: Quality degradation\n"
        "Jitter measurements in {region} exceeding {{jitter}}ms threshold. "
        "Real-time applications reporting quality issues. Mean latency stable but variance high.\n"
        "Investigate path quality."
    ),
    "silent_blackhole_aggregate": (
        "NOC Ticket #{{id}} | Partial reachability failure\n"
        "Subset of prefixes unreachable via {region}. "
        "Some routes present but traffic silently dropped.\n"
        "Investigate routing state."
    ),
    "stale_routes_after_crash": (
        "NOC Alert: Post-recovery routing inconsistency\n"
        "Device in {region} recovered from restart but routing appears stale. "
        "Some neighbors report adjacency up but routes not refreshed.\n"
        "Investigate routing state."
    ),
    "packet_reordering": (
        "Application Alert: TCP performance degradation\n"
        "TCP reordering metrics elevated in {region}. Fast retransmits increasing. "
        "Application throughput degraded despite no packet loss.\n"
        "Investigate path quality."
    ),
    "bandwidth_saturation": (
        "Capacity Alert: Interface utilization critical\n"
        "Link utilization >95% in {region}. Queue drops increasing. "
        "Traffic exceeds provisioned capacity.\n"
        "Investigate traffic and device state."
    ),
    "network_partition": (
        "PagerDuty Incident #{{id}} | SEV1\n"
        "Complete reachability loss between network segments in {region}. "
        "Multiple paths affected simultaneously.\n"
        "Traceroute fails in both directions."
    ),
    "multi_fault_easy": (
        "NOC Escalation | Multiple alerts firing\n"
        "Concurrent anomalies detected in {region}. "
        "Multiple SLA breaches. Correlation unclear.\n"
        "Triage and prioritize."
    ),
    "multi_fault_hard": (
        "NOC Escalation | Complex incident\n"
        "Multiple subsystems degraded in {region}. "
        "Performance baseline violated across metrics.\n"
        "Root cause unclear. Systematic investigation required."
    ),
    "cascading_failure": (
        "PagerDuty Incident #{{id}} | SEV1 Major Outage\n"
        "Cascading alerts from multiple systems in {region}. "
        "Initial trigger unknown. Secondary failures compounding impact.\n"
        "All hands on deck. Establish timeline and isolate blast radius."
    ),
    "red_herring_cpu": (
        "NOC Dashboard: Multiple alerts\n"
        "Device health anomaly detected. Separately, connectivity complaints "
        "from users in {region}. "
        "Unclear if related. Prioritize based on impact."
    ),
    "red_herring_flap": (
        "NOC Dashboard: Multiple alerts\n"
        "Interface instability detected. "
        "Additionally, application team reports degraded throughput in {region}.\n"
        "Two issues may be independent. Investigate both."
    ),
    "triple_fault": (
        "PagerDuty Incident #{{id}} | SEV1 Multi-system failure\n"
        "Three concurrent SLA breaches detected in {region}.\n"
        "Monitoring shows anomalies across multiple layers simultaneously.\n"
        "Full triage required — resolve ALL issues to restore service."
    ),
    "cross_layer_fault": (
        "NOC Escalation: Cross-layer incident\n"
        "Data plane degradation AND control plane anomaly in {region}. "
        "Symptoms span multiple layers.\n"
        "Investigate systematically."
    ),
    "cascading_reveal": (
        "PagerDuty Incident #{{id}} | SEV2 Evolving incident\n"
        "Initial alert: connectivity issues in {region}. "
        "Situation may be more complex than it appears.\n"
        "Investigate thoroughly and verify after each fix."
    ),
}

DEFAULT_ALERT = (
    "NOC Alert: Network anomaly detected\n"
    "Monitoring systems flagging issues in {region}. "
    "Impact assessment pending. Investigation required."
)


@dataclass
class Scenario:
    fault_type: str
    difficulty: str
    alert: str
    max_steps: int
    ground_truth: GroundTruth = field(default=None)


def generate_scenario(difficulty: str = "easy", fault_type: str = None, seed: int = None) -> Scenario:
    if seed is not None:
        random.seed(seed)

    pool = DIFFICULTY_POOLS.get(difficulty, EASY_FAULTS)
    chosen = fault_type if fault_type else random.choice(pool)

    base_steps = MIN_STEPS.get(chosen, 4)
    max_steps = max(int(base_steps * STEP_MARGIN_MULTIPLIER), MAX_EPISODE_STEPS)

    return Scenario(
        fault_type=chosen,
        difficulty=difficulty,
        alert="",
        max_steps=max_steps,
    )


def _pick_red_herring(component: str) -> str:
    all_routers = ["r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9"]
    candidates = [r for r in all_routers if r not in component]
    return random.choice(candidates) if candidates else "r9"


def make_alert(ground_truth: GroundTruth) -> str:
    template = ALERT_TEMPLATES.get(ground_truth.fault_type, DEFAULT_ALERT)
    fillers = {
        "{{id}}": str(random.randint(10000, 99999)),
        "{{ts}}": f"0{random.randint(0,9)}:{random.randint(10,59)}:{random.randint(10,59)} UTC",
        "{{dur}}": str(random.randint(2, 45)),
        "{{lat}}": str(random.choice([150, 200, 350, 500, 800])),
        "{{retrans}}": str(random.choice([3, 5, 8, 12])),
        "{{errs}}": str(random.choice([47, 120, 380, 1200])),
        "{{count}}": str(random.choice([50, 120, 500, 2000])),
        "{{window}}": str(random.choice([5, 10, 15])),
        "{{days}}": str(random.randint(14, 90)),
        "{{jitter}}": str(random.choice([15, 30, 50, 80])),
    }
    for placeholder, value in fillers.items():
        template = template.replace(placeholder, value)
    region = _vague_location(ground_truth.component)
    return template.format(region=region)


INVESTIGATION_ACTIONS = [
    "query_routing", "query_traffic", "query_device",
    "query_events", "query_topology", "traceroute", "ping",
]

DIAGNOSIS_ACTIONS = ["diagnose"]

REMEDIATION_ACTIONS = [
    "restore_link", "restart_daemon", "adjust_cost",
    "rate_limit",
    "remove_tc", "remove_iptables", "restore_mtu",
    "restore_ospf_timers", "restore_ospf_area",
    "remove_route",
    "remove_bgp_config", "kill_traffic",
    "remove_cpu_hog", "stop_flapping", "remove_bgp_flood",
    "restore_drain", "restore_all_intfs", "noop",
]

TERMINAL_ACTIONS = ["confirm_fix"]

ALL_ACTIONS = INVESTIGATION_ACTIONS + DIAGNOSIS_ACTIONS + REMEDIATION_ACTIONS + TERMINAL_ACTIONS
