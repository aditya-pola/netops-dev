"""Fault injection and ground truth tracking.

Injects faults into the live Mininet network and records what was done
so reward/health modules can verify diagnosis and remediation.

Fault implementations live in server/faults/ — see docs/FAULT_CATALOG.md for full specs.
"""

from __future__ import annotations

import os
import random
import subprocess
import time
from dataclasses import dataclass, field

from server.constants import GroundTruth, AS_CONFIGS, EBGP_PEERS, INTRA_AS_LINKS

from server.faults import EASY, MEDIUM, HARD, EXPERT

from server.faults.physical import (
    inject_link_failure, inject_latency, inject_packet_loss,
    inject_packet_corruption, inject_packet_reordering, inject_interface_flapping,
)
from server.faults.datalink import inject_unidirectional_failure, inject_packet_duplication
from server.faults.qos import inject_bandwidth_throttle, inject_bandwidth_saturation, inject_jitter
from server.faults.ospf import (
    inject_ospf_cost_change, inject_ospf_timer_mismatch,
    inject_ospf_mtu_mismatch, inject_ospf_area_mismatch, inject_ospf_daemon_kill,
)
from server.faults.bgp_control import (
    inject_bgp_session_kill, inject_bgp_route_withdrawal,
    inject_bgp_session_flood, inject_bgp_prefix_filter,
)
from server.faults.bgp_policy import (
    inject_bgp_route_leak, inject_bgp_hijack, inject_bgp_local_pref,
    inject_bgp_prepend, inject_bgp_community_mistagging,
)
from server.faults.firewall import (
    inject_selective_drop, inject_network_partition, inject_control_plane_isolation,
)
from server.faults.routing_logic import (
    inject_routing_loop, inject_bgp_blackhole,
    inject_silent_blackhole_aggregate, inject_redistribution_loop,
)
from server.faults.system import inject_cpu_exhaustion, inject_stale_routes_after_crash
from server.faults.compound import (
    inject_multi_fault, _inject_multi_as_single,
    _inject_stale_routes_random, _inject_silent_blackhole_random,
    inject_red_herring_cpu, inject_red_herring_flap,
    inject_triple_fault, inject_cross_layer_fault, inject_cascading_reveal,
)
from server.faults.novel import (
    inject_maintenance_drain_failure, inject_config_typo_redundant,
    inject_wrong_device, inject_micro_flapping, inject_transient_loop,
    inject_correlated_outage, inject_dual_link_failure,
    inject_exact_prefix_hijack, inject_route_leak_business,
    inject_silent_interception, inject_ghost_fault, inject_red_herring_noisy,
)


_INJECT_FN_MAP = {
    "inject_link_failure": inject_link_failure,
    "inject_latency": inject_latency,
    "inject_packet_loss": inject_packet_loss,
    "inject_packet_corruption": inject_packet_corruption,
    "inject_packet_reordering": inject_packet_reordering,
    "inject_interface_flapping": inject_interface_flapping,
    "inject_unidirectional_failure": inject_unidirectional_failure,
    "inject_packet_duplication": inject_packet_duplication,
    "inject_bandwidth_throttle": inject_bandwidth_throttle,
    "inject_bandwidth_saturation": inject_bandwidth_saturation,
    "inject_jitter": inject_jitter,
    "inject_ospf_cost_change": inject_ospf_cost_change,
    "inject_ospf_timer_mismatch": inject_ospf_timer_mismatch,
    "inject_ospf_mtu_mismatch": inject_ospf_mtu_mismatch,
    "inject_ospf_area_mismatch": inject_ospf_area_mismatch,
    "inject_ospf_daemon_kill": inject_ospf_daemon_kill,
    "inject_bgp_session_kill": inject_bgp_session_kill,
    "inject_bgp_route_withdrawal": inject_bgp_route_withdrawal,
    "inject_bgp_session_flood": inject_bgp_session_flood,
    "inject_bgp_prefix_filter": inject_bgp_prefix_filter,
    "inject_bgp_route_leak": inject_bgp_route_leak,
    "inject_bgp_hijack": inject_bgp_hijack,
    "inject_bgp_local_pref": inject_bgp_local_pref,
    "inject_bgp_prepend": inject_bgp_prepend,
    "inject_bgp_community_mistagging": inject_bgp_community_mistagging,
    "inject_selective_drop": inject_selective_drop,
    "inject_network_partition": inject_network_partition,
    "inject_control_plane_isolation": inject_control_plane_isolation,
    "inject_routing_loop": inject_routing_loop,
    "inject_bgp_blackhole": inject_bgp_blackhole,
    "inject_silent_blackhole_aggregate": inject_silent_blackhole_aggregate,
    "inject_redistribution_loop": inject_redistribution_loop,
    "inject_cpu_exhaustion": inject_cpu_exhaustion,
    "inject_stale_routes_after_crash": inject_stale_routes_after_crash,
    "inject_multi_fault": inject_multi_fault,
    "inject_maintenance_drain_failure": inject_maintenance_drain_failure,
    "inject_config_typo_redundant": inject_config_typo_redundant,
    "inject_wrong_device": inject_wrong_device,
    "inject_micro_flapping": inject_micro_flapping,
    "inject_transient_loop": inject_transient_loop,
    "inject_correlated_outage": inject_correlated_outage,
    "inject_dual_link_failure": inject_dual_link_failure,
    "inject_exact_prefix_hijack": inject_exact_prefix_hijack,
    "inject_route_leak_business": inject_route_leak_business,
    "inject_silent_interception": inject_silent_interception,
    "inject_ghost_fault": inject_ghost_fault,
    "inject_red_herring_noisy": inject_red_herring_noisy,
}


@dataclass
class InjectedFault:
    ground_truth: GroundTruth
    undo: callable


class FaultInjector:
    """Injects faults and tracks active injections for later verification/undo."""

    def __init__(self, network_manager):
        self._nm = network_manager
        self._active: list[InjectedFault] = []

    def __getattr__(self, name):
        if name in _INJECT_FN_MAP:
            import functools
            return functools.partial(_INJECT_FN_MAP[name], self)
        raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

    @property
    def active_faults(self) -> list[InjectedFault]:
        return list(self._active)

    @property
    def ground_truths(self) -> list[GroundTruth]:
        return [f.ground_truth for f in self._active]

    def clear(self):
        self._active.clear()

    def undo_all(self):
        for fault in reversed(self._active):
            try:
                fault.undo()
            except Exception:
                pass
        self._active.clear()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _register(self, gt: GroundTruth, undo) -> GroundTruth:
        self._active.append(InjectedFault(ground_truth=gt, undo=undo))
        return gt

    def _get_link_intf(self, router: str, peer: str):
        intf = self._nm.find_link_interface(router, peer)
        if intf is None:
            raise ValueError(f"No link found from {router} to {peer}")
        return intf

    def _router_asn(self, router: str) -> int:
        for asn, cfg in AS_CONFIGS.items():
            if router in cfg["routers"]:
                return asn
        raise ValueError(f"Router {router} not found in any AS")

    @staticmethod
    def _find_daemon_pid(node, daemon_name: str) -> int | None:
        """Find the PID of a daemon running in the node's network namespace."""
        node_ns = os.readlink(f"/proc/{node.pid}/ns/net")
        try:
            all_pids = subprocess.check_output(
                ["pgrep", "-x", daemon_name], text=True
            ).strip().split()
        except subprocess.CalledProcessError:
            return None
        for pid_str in all_pids:
            try:
                pid_ns = os.readlink(f"/proc/{pid_str}/ns/net")
                if pid_ns == node_ns:
                    return int(pid_str)
            except (FileNotFoundError, ProcessLookupError):
                continue
        return None

    @staticmethod
    def _find_bg_pids(node, pattern: str) -> list[int]:
        """Find background process PIDs matching a pattern in a node's namespace."""
        node_ns = os.readlink(f"/proc/{node.pid}/ns/net")
        try:
            all_pids = subprocess.check_output(
                ["pgrep", "-f", pattern], text=True
            ).strip().split()
        except subprocess.CalledProcessError:
            return []
        result = []
        for pid_str in all_pids:
            try:
                pid_ns = os.readlink(f"/proc/{pid_str}/ns/net")
                if pid_ns == node_ns:
                    result.append(int(pid_str))
            except (FileNotFoundError, ProcessLookupError):
                continue
        return result

    def _all_links(self) -> list[tuple[str, str]]:
        links = []
        for asn, ll in INTRA_AS_LINKS.items():
            links.extend(ll)
        links.extend(EBGP_PEERS)
        return links

    def _all_routers(self) -> list[str]:
        routers = []
        for cfg in AS_CONFIGS.values():
            routers.extend(cfg["routers"])
        return routers

    def _border_routers(self) -> list[str]:
        return list({r for pair in EBGP_PEERS for r in pair})

    # ==================================================================
    # Random injection for scenario generation
    # ==================================================================

    def inject_random(self, difficulty: str = "easy", fault_type: str = None) -> GroundTruth:
        """Inject a random fault appropriate for the given difficulty."""
        all_links = self._all_links()
        all_routers = self._all_routers()
        border = self._border_routers()

        if difficulty == "easy":
            choices = EASY
        elif difficulty == "medium":
            choices = MEDIUM
        elif difficulty == "expert":
            choices = EXPERT
        else:
            choices = HARD

        if fault_type is None:
            fault_type = random.choice(choices)
        a, b = random.choice(all_links)
        r = random.choice(all_routers)
        br = random.choice(border)

        dispatch = {
            "link_failure": lambda: inject_link_failure(self, a, b),
            "latency_spike": lambda: inject_latency(self, a, b, random.choice([100, 200, 500])),
            "packet_loss": lambda: inject_packet_loss(self, a, b, random.choice([5, 10, 20])),
            "packet_corruption": lambda: inject_packet_corruption(self, a, b, random.choice([1, 5, 10])),
            "packet_duplication": lambda: inject_packet_duplication(self, a, b, random.choice([5, 10, 25])),
            "interface_flapping": lambda: inject_interface_flapping(self, a, b),
            "ospf_cost_change": lambda: inject_ospf_cost_change(self, a, b, random.choice([100, 1000, 65535])),
            "ospf_timer_mismatch": lambda: inject_ospf_timer_mismatch(self, a, b),
            "bgp_route_withdrawal": lambda: inject_bgp_route_withdrawal(self, br),
            "selective_drop_bgp": lambda: inject_selective_drop(self, r, protocol="tcp", dport=179),
            "bandwidth_throttle": lambda: inject_bandwidth_throttle(self, a, b, random.choice([50, 100, 500])),
            "unidirectional_failure": lambda: inject_unidirectional_failure(self, a, b),
            "ospf_mtu_mismatch": lambda: inject_ospf_mtu_mismatch(self, a, b),
            "ospf_area_mismatch": lambda: inject_ospf_area_mismatch(self, a, b),
            "ospf_daemon_kill": lambda: inject_ospf_daemon_kill(self, r),
            "bgp_blackhole": lambda: inject_bgp_blackhole(self, br, "192.168.99.0/24"),
            "bgp_hijack": lambda: inject_bgp_hijack(self, br, "192.168.1.0/24", ["192.168.1.0/25"]),
            "bgp_local_pref": lambda: inject_bgp_local_pref(self, br, random.choice([x for x in self._border_routers() if x != br])),
            "bgp_prepend": lambda: inject_bgp_prepend(self, br, random.choice([x for x in self._border_routers() if x != br])),
            "bgp_community": lambda: inject_bgp_community_mistagging(self, br, random.choice([x for x in self._border_routers() if x != br])),
            "routing_loop": lambda: inject_routing_loop(self, a, b, "192.168.99.0/24"),
            "bgp_prefix_filter": lambda: inject_bgp_prefix_filter(self, br, random.choice([x for x in self._border_routers() if x != br])),
            "bgp_session_flood": lambda: inject_bgp_session_flood(self, br, 50),
            "cpu_exhaustion": lambda: inject_cpu_exhaustion(self, r),
            "control_plane_isolation": lambda: inject_control_plane_isolation(self, r),
            "redistribution_loop": lambda: inject_redistribution_loop(self, br),
            "jitter": lambda: inject_jitter(self, a, b),
            "bgp_session_kill": lambda: inject_bgp_session_kill(self, br),
            "bgp_route_leak": lambda: inject_bgp_route_leak(self, br, "192.168.1.0/24"),
            "packet_reordering": lambda: inject_packet_reordering(self, a, b),
            "bandwidth_saturation": lambda: inject_bandwidth_saturation(self, a, b),
            "network_partition": lambda: inject_network_partition(self, a, b, "192.168.1.0/24", "192.168.2.0/24"),
            "stale_routes_after_crash": lambda: _inject_stale_routes_random(self, all_links),
            "silent_blackhole_aggregate": lambda: _inject_silent_blackhole_random(self, random.choice(["r3", "r6", "r9"])),
            "multi_fault_easy": lambda: _inject_multi_as_single(self, "multi_fault_easy", [
                ("inject_link_failure", {"router_a": a, "router_b": b}),
                ("inject_latency", {"router": a, "peer": b, "delay_ms": 200}),
            ]),
            "multi_fault_hard": lambda: _inject_multi_as_single(self, "multi_fault_hard", [
                ("inject_bgp_session_kill", {"router": br}),
                ("inject_ospf_cost_change", {"router": a, "peer": b, "cost": 65535}),
            ]),
            "cascading_failure": lambda: _inject_multi_as_single(self, "cascading_failure", [
                ("inject_link_failure", {"router_a": a, "router_b": b}),
                ("inject_control_plane_isolation", {"router": br}),
            ]),
            "red_herring_cpu": lambda: inject_red_herring_cpu(self, a, b, br, all_routers),
            "red_herring_flap": lambda: inject_red_herring_flap(self, a, b, all_links),
            "triple_fault": lambda: inject_triple_fault(self, a, b, br, all_links, all_routers),
            "cross_layer_fault": lambda: inject_cross_layer_fault(self, a, b, br),
            "cascading_reveal": lambda: inject_cascading_reveal(self, a, b, br),
            "maintenance_drain_failure": lambda: inject_maintenance_drain_failure(self, br, random.choice([x for x in self._border_routers() if x != br])),
            "config_typo_redundant": lambda: inject_config_typo_redundant(self, br, *random.sample([x for x in self._border_routers() if x != br], min(2, len(self._border_routers()) - 1))),
            "wrong_device": lambda: inject_wrong_device(self, br, random.choice([x for x in self._border_routers() if x != br])),
            "micro_flapping": lambda: inject_micro_flapping(self, a, b),
            "transient_loop": lambda: inject_transient_loop(self, a, b),
            "correlated_outage": lambda: inject_correlated_outage(self, r),
            "dual_link_failure": lambda: inject_dual_link_failure(self, br),
            "exact_prefix_hijack": lambda: inject_exact_prefix_hijack(self, br, "192.168.1.0/24"),
            "route_leak_business": lambda: inject_route_leak_business(self, br, "192.168.1.0/24"),
            "silent_interception": lambda: inject_silent_interception(self, br, "192.168.1.0/24", random.choice([x for x in self._border_routers() if x != br])),
            "ghost_fault": lambda: inject_ghost_fault(self, a, b),
            "red_herring_noisy": lambda: inject_red_herring_noisy(
                self, a, b, br,
                random.choice([x for x in self._border_routers() if x != br])),
        }

        return dispatch[fault_type]()
