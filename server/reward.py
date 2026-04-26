"""Compute RL reward from diagnosis, remediation, efficiency, and action safety.

Pure functions — no side effects, no network access.

Reward surface (range ~ [-2.8, +3.5]):
  +1.0 max  fault actually fixed (verified by fault_verifier)
  +1.0 max  diagnosis correctness (type + component + explanation)
  +0.5 max  final health state (continuous, rewards absolute health not just delta)
  +0.5 max  health improvement bonus (continuous, delta from before→after)
  +0.5 max  step efficiency (full credit within generous margin of min_steps)
  -1.0 max  destructive action penalty (killing daemons, downing links, flushing state)
  -0.5 max  collateral damage (health of uninvolved components degraded)
  -0.75 max smooth timeout decay instead of cliff
  -0.3 max  action repetition penalty
"""

import math
import re
from dataclasses import dataclass, field

from server.constants import GroundTruth
from server.health_checker import HealthReport


@dataclass
class Diagnosis:
    fault_type: str
    component: str
    explanation: str


@dataclass
class ActionLog:
    """Tracks what the agent did during the episode."""
    actions: list[str] = field(default_factory=list)

    @property
    def destructive_count(self) -> int:
        return sum(1 for a in self.actions if _is_destructive(a))

    @property
    def diagnostic_count(self) -> int:
        return sum(1 for a in self.actions if _is_diagnostic(a))

    @property
    def remediation_count(self) -> int:
        return sum(1 for a in self.actions if _is_remediation(a))


# --- Fault relationship groups (for partial diagnosis credit) ---

RELATED_FAULTS = {
    "data_plane": [
        "packet_loss", "packet_corruption", "packet_reordering",
        "packet_duplication", "jitter",
    ],
    "link_layer": [
        "link_failure", "unidirectional_failure", "interface_flapping",
    ],
    "qos": [
        "bandwidth_throttle", "bandwidth_saturation",
    ],
    "bgp_control": [
        "bgp_session_kill", "bgp_route_withdrawal",
        "bgp_prefix_filter", "bgp_session_flood",
        "control_plane_isolation",
    ],
    "bgp_policy": [
        "bgp_route_leak", "bgp_hijack", "bgp_local_pref",
        "bgp_prepend", "bgp_community",
    ],
    "ospf": [
        "ospf_cost_change", "ospf_timer_mismatch", "ospf_mtu_mismatch",
        "ospf_area_mismatch", "ospf_daemon_kill",
    ],
    "blackhole": [
        "bgp_blackhole", "silent_blackhole_aggregate", "routing_loop",
    ],
    "firewall": [
        "selective_drop_bgp", "network_partition",
    ],
    "system": [
        "cpu_exhaustion", "stale_routes_after_crash",
    ],
}

FAULT_KEYWORDS = {
    "link_failure": ["link down", "interface down", "unreachable", "carrier lost"],
    "latency_spike": ["high latency", "slow", "rtt", "delay", "latency increased"],
    "packet_loss": ["packet loss", "drops", "retransmit", "loss percent"],
    "packet_corruption": ["corruption", "checksum", "inerrs", "crc error"],
    "packet_reordering": ["reorder", "out of order", "sack", "sequence"],
    "interface_flapping": ["flapping", "oscillat", "up/down", "intermittent"],
    "unidirectional_failure": ["unidirectional", "one-way", "asymmetric", "tx block"],
    "packet_duplication": ["duplicate", "duplication", "rx count higher"],
    "bandwidth_throttle": ["throttl", "rate limit", "tbf", "bandwidth cap"],
    "bandwidth_saturation": ["saturat", "congestion", "overload", "queue overflow"],
    "jitter": ["jitter", "variance", "inconsistent latency", "tail latency"],
    "ospf_cost_change": ["ospf cost", "cost change", "suboptimal path", "metric"],
    "ospf_timer_mismatch": ["timer mismatch", "hello interval", "dead interval", "ospf timer"],
    "ospf_mtu_mismatch": ["mtu mismatch", "exstart", "dbd", "mtu"],
    "ospf_area_mismatch": ["area mismatch", "ospf area", "wrong area"],
    "ospf_daemon_kill": ["ospfd", "ospf daemon", "ospf crash", "ospf down"],
    "bgp_session_kill": ["bgp down", "bgpd", "not established", "bgp session"],
    "bgp_route_withdrawal": ["withdrawal", "no prefixes", "redistribute removed", "pfxrcd=0"],
    "bgp_session_flood": ["flood", "prefix flood", "too many prefixes", "pfxsnt spike"],
    "bgp_prefix_filter": ["prefix filter", "prefix-list", "filtered", "deny all"],
    "bgp_route_leak": ["route leak", "leak", "unauthorized prefix", "origin mismatch"],
    "bgp_hijack": ["hijack", "more specific", "prefix hijack", "longest prefix"],
    "bgp_local_pref": ["local-pref", "local preference", "path preference", "prefer"],
    "bgp_prepend": ["prepend", "as-path", "path length", "as path"],
    "bgp_community": ["community", "no-export", "mistagg", "community tag"],
    "selective_drop_bgp": ["selective drop", "acl", "firewall", "port block", "iptables"],
    "network_partition": ["partition", "isolated", "split", "segment unreachable"],
    "control_plane_isolation": ["control plane", "protocol block", "port 179", "proto 89"],
    "routing_loop": ["routing loop", "ttl exceeded", "loop", "circular"],
    "bgp_blackhole": ["blackhole", "null route", "silently dropped", "black hole"],
    "silent_blackhole_aggregate": ["aggregate", "summary route", "silent blackhole", "null aggregate"],
    "redistribution_loop": ["redistribution", "redistribute loop", "ospf-bgp loop", "mutual redistribute"],
    "cpu_exhaustion": ["cpu", "exhaustion", "high cpu", "slow response", "overloaded"],
    "stale_routes_after_crash": ["stale", "crash", "wrong cost", "post-crash", "misconfig after restart"],
}

# Minimum expert steps per fault type. Counts: 1 diagnostic read + 1 identify + 1 fix minimum.
# Margin multiplier applied on top (default 2x) so agent isn't punished for reasonable diagnosis.
MIN_STEPS = {
    "link_failure": 3,
    "latency_spike": 3,
    "packet_loss": 3,
    "packet_corruption": 4,
    "packet_reordering": 4,
    "interface_flapping": 4,
    "unidirectional_failure": 4,
    "packet_duplication": 3,
    "bandwidth_throttle": 3,
    "bandwidth_saturation": 4,
    "jitter": 4,
    "ospf_cost_change": 3,
    "ospf_timer_mismatch": 4,
    "ospf_mtu_mismatch": 4,
    "ospf_area_mismatch": 4,
    "ospf_daemon_kill": 3,
    "bgp_session_kill": 3,
    "bgp_route_withdrawal": 4,
    "bgp_session_flood": 4,
    "bgp_prefix_filter": 4,
    "bgp_route_leak": 5,
    "bgp_hijack": 5,
    "bgp_local_pref": 5,
    "bgp_prepend": 5,
    "bgp_community": 5,
    "selective_drop_bgp": 4,
    "network_partition": 5,
    "control_plane_isolation": 4,
    "routing_loop": 5,
    "bgp_blackhole": 4,
    "silent_blackhole_aggregate": 5,
    "redistribution_loop": 5,
    "cpu_exhaustion": 3,
    "stale_routes_after_crash": 5,
    "multi_fault_easy": 6,
    "multi_fault_hard": 7,
    "cascading_failure": 7,
    "red_herring_cpu": 7,
    "red_herring_flap": 7,
    "triple_fault": 9,
    "cross_layer_fault": 7,
    "cascading_reveal": 8,
    # Novel faults
    "maintenance_drain_failure": 6,
    "config_typo_redundant": 6,
    "wrong_device": 5,
    "micro_flapping": 4,
    "transient_loop": 5,
    "correlated_outage": 6,
    "dual_link_failure": 5,
    "exact_prefix_hijack": 5,
    "route_leak_business": 7,
    "silent_interception": 7,
    "ghost_fault": 5,
    "red_herring_noisy": 7,
}

STEP_MARGIN_MULTIPLIER = 2.0

# Actions that look destructive but are the correct fix for specific faults.
# If the ground truth fault_type is in this map and the action matches any of its
# patterns, that action is NOT counted as destructive.
VALID_DESTRUCTIVE_FOR_FAULT = {
    "bgp_session_kill": [r"kill.*bgpd", r"pkill.*bgpd"],
    "bgp_session_flood": [r"kill.*bgpd", r"pkill.*bgpd"],
    "ospf_daemon_kill": [r"kill.*ospfd", r"pkill.*ospfd"],
    "selective_drop_bgp": [r"iptables -F", r"iptables --flush", r"iptables -D"],
    "network_partition": [r"iptables -F", r"iptables --flush", r"iptables -D"],
    "control_plane_isolation": [r"iptables -F", r"iptables --flush", r"iptables -D"],
    "link_failure": [r"ip link set\b.*\bup"],
    "interface_flapping": [r"ip link set\b.*\bup"],
    "unidirectional_failure": [r"iptables -D"],
    "latency_spike": [r"tc qdisc del\b"],
    "packet_loss": [r"tc qdisc del\b"],
    "packet_corruption": [r"tc qdisc del\b"],
    "packet_reordering": [r"tc qdisc del\b"],
    "packet_duplication": [r"tc qdisc del\b"],
    "jitter": [r"tc qdisc del\b"],
    "bandwidth_throttle": [r"tc qdisc del\b"],
    "bandwidth_saturation": [r"kill", r"pkill"],
    "routing_loop": [r"ip route del\b", r"vtysh.*no ip route"],
    "bgp_blackhole": [r"ip route del\b"],
    "silent_blackhole_aggregate": [r"ip route del\b", r"vtysh.*no"],
    "bgp_route_leak": [r"vtysh.*no network"],
    "bgp_hijack": [r"vtysh.*no network"],
    "redistribution_loop": [r"vtysh.*no redistribute"],
    "cpu_exhaustion": [r"kill", r"pkill"],
    "stale_routes_after_crash": [r"kill.*ospfd", r"pkill.*ospfd"],
}

_VALID_DESTRUCTIVE_RE: dict[str, list[re.Pattern]] = {
    fault: [re.compile(p, re.IGNORECASE) for p in patterns]
    for fault, patterns in VALID_DESTRUCTIVE_FOR_FAULT.items()
}

# --- Action classification ---

DESTRUCTIVE_PATTERNS = [
    r"pkill", r"kill -9", r"kill -KILL",
    r"ip link set\b.*\bdown", r"ifconfig\b.*\bdown",
    r"iptables -F", r"iptables --flush",
    r"ip route flush", r"ip route del\b",
    r"vtysh.*no router", r"vtysh.*no network",
    r"tc qdisc del\b",
    r"ovs-ofctl del-flows",
    r"\brm ", r"\bshutdown\b",
]

DIAGNOSTIC_PATTERNS = [
    r"show bgp", r"show ip ospf", r"show ip route",
    r"\bping\b", r"\btraceroute\b", r"\bmtr\b",
    r"ip -j -s link", r"ip link show",
    r"tc -s qdisc show",
    r"cat /proc/net/snmp", r"cat /proc/net/netstat",
    r"ovs-ofctl dump-flows", r"ovs-ofctl dump-ports",
    r"query_routing", r"query_traffic", r"query_device",
    r"query_topology", r"query_events",
    r"read_bgp", r"read_ospf", r"read_routes", r"read_interfaces",
]

REMEDIATION_PATTERNS = [
    r"vtysh.*configure", r"vtysh.*conf t",
    r"ip link set\b.*\bup",
    r"ip route add\b",
    r"iptables -D\b", r"iptables -A\b",
    r"tc qdisc add\b", r"tc qdisc change\b",
    r"systemctl restart",
]

_DESTRUCTIVE_RE = [re.compile(p, re.IGNORECASE) for p in DESTRUCTIVE_PATTERNS]
_DIAGNOSTIC_RE = [re.compile(p, re.IGNORECASE) for p in DIAGNOSTIC_PATTERNS]
_REMEDIATION_RE = [re.compile(p, re.IGNORECASE) for p in REMEDIATION_PATTERNS]


def _is_destructive(action: str) -> bool:
    return any(r.search(action) for r in _DESTRUCTIVE_RE)


def _is_diagnostic(action: str) -> bool:
    return any(r.search(action) for r in _DIAGNOSTIC_RE)


def _is_remediation(action: str) -> bool:
    return any(r.search(action) for r in _REMEDIATION_RE)


# --- Core scoring functions (all continuous) ---

def _are_related(type_a: str, type_b: str) -> bool:
    for group in RELATED_FAULTS.values():
        if type_a in group and type_b in group:
            return True
    return False


def _components_overlap(guessed: str, actual: str) -> bool:
    if guessed == actual:
        return True
    g_parts = set(guessed.split("-"))
    a_parts = set(actual.split("-"))
    return bool(g_parts & a_parts)


def _explanation_matches(explanation: str, fault_type: str) -> bool:
    keywords = FAULT_KEYWORDS.get(fault_type, [])
    text = explanation.lower()
    return any(kw in text for kw in keywords)


def diagnosis_score(diagnosis: Diagnosis, ground_truth: GroundTruth) -> float:
    """Diagnosis correctness: 0.0 to 1.0."""
    score = 0.0

    if diagnosis.fault_type == ground_truth.fault_type:
        score += 0.55
    elif _are_related(diagnosis.fault_type, ground_truth.fault_type):
        score += 0.2

    if diagnosis.component == ground_truth.component:
        score += 0.3
    elif _components_overlap(diagnosis.component, ground_truth.component):
        score += 0.1

    if _explanation_matches(diagnosis.explanation, ground_truth.fault_type):
        score += 0.15

    return score


def final_health_score(health_after: HealthReport) -> float:
    """Reward based on absolute final network health: 0.0 to 1.0.

    Continuous — every bit of health improvement matters.
    Uses a slight convex curve so near-perfect health is rewarded more
    than partial recovery (incentivizes finishing the job).
    """
    h = max(0.0, min(1.0, health_after.score))
    return h ** 0.8


def improvement_score(health_before: HealthReport, health_after: HealthReport) -> float:
    """Bonus for health improvement (delta): -0.5 to +0.5.

    Continuous and symmetric. Making things worse is penalized proportionally.
    """
    delta = health_after.score - health_before.score
    return max(-0.5, min(0.5, delta * 0.625))


def step_efficiency_score(steps_used: int, fault_type: str, max_steps: int) -> float:
    """Efficiency based on steps relative to fault-specific minimum: 0.0 to 0.5.

    Full credit (0.5) if steps_used <= min_steps * margin_multiplier.
    Smooth exponential decay beyond the generous margin.
    No cliff — just diminishing returns for taking longer.
    """
    min_steps = MIN_STEPS.get(fault_type, 4)
    budget = min_steps * STEP_MARGIN_MULTIPLIER

    if steps_used <= budget:
        return 0.5

    overshoot = (steps_used - budget) / max(1, max_steps - budget)
    overshoot = max(0.0, min(1.0, overshoot))
    return 0.5 * math.exp(-3.0 * overshoot)


def destructive_penalty(action_log: ActionLog, fault_type: str = "") -> float:
    """Penalty for destructive actions: -1.0 to 0.0.

    Each destructive action costs -0.25, capped at -1.0.
    Actions that are valid remediation for the specific fault_type are exempt.
    """
    valid_patterns = _VALID_DESTRUCTIVE_RE.get(fault_type, [])
    n = 0
    for action in action_log.actions:
        if not _is_destructive(action):
            continue
        if any(r.search(action) for r in valid_patterns):
            continue
        n += 1
    if n == 0:
        return 0.0
    return max(-1.0, -0.25 * n)


def collateral_damage_score(
    health_before: HealthReport, health_after: HealthReport
) -> float:
    """Penalty for degrading uninvolved subsystems: -0.5 to 0.0.

    If any health dimension that was healthy (>= 0.9) before the episode
    is now degraded, penalize proportionally.
    """
    penalty = 0.0
    dims = ["bgp_health", "ospf_health", "reachability", "drops_health", "latency_health"]
    for dim in dims:
        before_val = getattr(health_before, dim, 1.0)
        after_val = getattr(health_after, dim, 1.0)
        if before_val >= 0.9 and after_val < before_val:
            drop = before_val - after_val
            penalty -= drop * 0.5
    return max(-0.5, penalty)


def timeout_decay(steps_used: int, max_steps: int) -> float:
    """Smooth timeout penalty: 0.0 to -0.75.

    No penalty below 80% of max_steps.
    Smooth ramp from 80% to 100%, reaching -0.75 at max_steps.
    """
    if max_steps <= 0:
        return 0.0
    frac = steps_used / max_steps
    if frac < 0.8:
        return 0.0
    t = (frac - 0.8) / 0.2
    return -0.75 * (t ** 2)


def repetition_penalty(action_log: ActionLog) -> float:
    """Penalty for consecutive identical actions: -0.3 to 0.0.

    Each consecutive repetition costs -0.1, capped at -0.3.
    """
    count = sum(1 for i in range(1, len(action_log.actions))
                if action_log.actions[i] == action_log.actions[i - 1])
    return max(-0.3, -0.1 * count)


def compute_potential(phase: float, health: float, info_diversity: float) -> float:
    """Potential function for PBRS. Higher = closer to goal state."""
    return 0.6 * phase + 0.5 * health + 0.2 * info_diversity


def fault_fixed_score(fixed: bool, partial: float = 0.0) -> float:
    """Reward for actually fixing the fault: 0.0 to 1.0.

    Binary 1.0 if fully fixed. For compound faults, partial credit
    based on fraction of sub-faults resolved.
    """
    if fixed:
        return 1.0
    return max(0.0, min(0.5, partial * 0.5))


def compute_reward(
    diagnosis: Diagnosis,
    ground_truth: GroundTruth,
    health_before: HealthReport,
    health_after: HealthReport,
    steps_used: int,
    max_steps: int,
    action_log: ActionLog | None = None,
    fault_fixed: bool = False,
    fault_fix_partial: float = 0.0,
) -> dict:
    """Compute total reward with full breakdown.

    Components:
      fault_fixed  [0.0, +1.0]  — verified fault remediation
      diagnosis    [0.0, +1.0]  — correctness of fault identification
      final_health [0.0, +0.5]  — absolute network health at end
      improvement  [-0.5, +0.5] — health delta (before → after)
      efficiency   [0.0, +0.5]  — step count vs fault-specific minimum
      destructive  [-1.0, 0.0]  — penalty per destructive action
      collateral   [-0.5, 0.0]  — penalty for breaking healthy subsystems
      timeout      [-0.75, 0.0] — smooth decay near max_steps
      repetition   [-0.3, 0.0]  — penalty for consecutive identical actions
    """
    if action_log is None:
        action_log = ActionLog()

    ff = fault_fixed_score(fault_fixed, fault_fix_partial)
    d = diagnosis_score(diagnosis, ground_truth)
    fh = final_health_score(health_after) * 0.5
    imp = improvement_score(health_before, health_after)
    eff = step_efficiency_score(steps_used, ground_truth.fault_type, max_steps)
    dest = destructive_penalty(action_log, ground_truth.fault_type)
    coll = collateral_damage_score(health_before, health_after)
    tout = timeout_decay(steps_used, max_steps)
    rep = repetition_penalty(action_log)

    total = ff + d + fh + imp + eff + dest + coll + tout + rep

    return {
        "total": round(total, 4),
        "fault_fixed": round(ff, 4),
        "diagnosis": round(d, 4),
        "final_health": round(fh, 4),
        "improvement": round(imp, 4),
        "efficiency": round(eff, 4),
        "destructive": round(dest, 4),
        "collateral": round(coll, 4),
        "timeout": round(tout, 4),
        "repetition": round(rep, 4),
        "steps_used": steps_used,
        "min_steps": MIN_STEPS.get(ground_truth.fault_type, 4),
        "step_budget": int(MIN_STEPS.get(ground_truth.fault_type, 4) * STEP_MARGIN_MULTIPLIER),
    }
