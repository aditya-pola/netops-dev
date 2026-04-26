"""
TRL environment_factory wrapper for NetOps RL training.

Each public method (except reset) becomes a tool the model can call.
The trainer handles multi-turn loop, tool-call parsing, and generation.

Usage:
    NETOPS_SIM=1 python training/grpo_train.py
"""
import json
import os
import random

os.environ.setdefault("NETOPS_SIM", "1")

from server.environment import NetOpsEnvironment
from models import NetOpsAction


_ENV_CONFIG = {
    "difficulty": "easy",
    "topology_scales": [[3, 3], [4, 2], [3, 4]],
}


def configure_env(**kwargs):
    _ENV_CONFIG.update(kwargs)


class NetOpsToolEnv:
    """TRL environment_factory class for NetOps multi-turn RL."""

    def __init__(self):
        self._env = NetOpsEnvironment()
        self.reward = 0.0
        self.cumulative_reward = 0.0
        self.done = False
        self.fault_fixed = False
        self.steps = 0

    def reset(self, fault_type=None, difficulty=None, seed=None, **kwargs) -> str:
        """Called at episode start. Returns initial alert + observation."""
        difficulty = difficulty or _ENV_CONFIG.get("difficulty", "easy")
        scale = random.choice(_ENV_CONFIG.get("topology_scales", [[3, 3]]))

        obs = self._env.reset(
            seed=int(seed) if seed is not None else None,
            difficulty=difficulty,
            fault_type=fault_type,
            routers_per_as=scale[0],
            num_ases=scale[1],
        )
        self.reward = 0.0
        self.cumulative_reward = 0.0
        self.done = False
        self.fault_fixed = False
        self.steps = 0
        return f"ALERT: {obs.alert}\n\nOBSERVATION:\n{obs.observation}"

    def _step(self, command: str, args: dict) -> str:
        action = NetOpsAction(command=command, args=args)
        obs = self._env.step(action)
        self.steps += 1
        self.cumulative_reward += obs.reward
        self.done = obs.done

        if obs.done:
            self.fault_fixed = "Fault fixed: True" in obs.observation
            self.reward = 1.0 if self.fault_fixed else 0.0
            raise ValueError(obs.observation)

        return obs.observation

    # === INVESTIGATION ===

    def query_topology(self) -> str:
        """Show all routers' BGP, OSPF, and interface status across the network.

        Returns:
            Network topology overview with router states.
        """
        return self._step("query_topology", {})

    def query_routing(self, router: str = "r1") -> str:
        """Show BGP summary, OSPF neighbors, and routes for a specific router.

        Args:
            router: Router name (e.g. "r1", "r4", "r7")

        Returns:
            Routing information for the specified router.
        """
        return self._step("query_routing", {"router": router})

    def query_device(self, router: str = "r1") -> str:
        """Show interface stats, counters, and tc rules for a router.

        Args:
            router: Router name (e.g. "r1", "r4")

        Returns:
            Device-level information for the router.
        """
        return self._step("query_device", {"router": router})

    def query_traffic(self) -> str:
        """Show traffic stats and flow summaries across the network.

        Returns:
            Traffic statistics and flow information.
        """
        return self._step("query_traffic", {})

    def query_events(self) -> str:
        """Show recent network events and alerts.

        Returns:
            Recent event log entries.
        """
        return self._step("query_events", {})

    def ping(self, src: str, dst: str) -> str:
        """Ping between two hosts or routers to test connectivity.

        Args:
            src: Source host or router (e.g. "h1", "r1")
            dst: Destination host or router (e.g. "h5", "r4")

        Returns:
            Ping results showing reachability and latency.
        """
        return self._step("ping", {"src": src, "dst": dst})

    def traceroute(self, src: str, dst: str) -> str:
        """Trace the network path between two hosts or routers.

        Args:
            src: Source host or router (e.g. "h1", "r1")
            dst: Destination host or router (e.g. "h5", "r4")

        Returns:
            Hop-by-hop path trace.
        """
        return self._step("traceroute", {"src": src, "dst": dst})

    # === DIAGNOSIS ===

    def diagnose(self, fault_type: str, component: str, explanation: str = "") -> str:
        """Submit a diagnosis identifying the fault type and affected component.

        Args:
            fault_type: The identified fault (e.g. "link_failure", "bgp_peer_down", "ospf_cost_manipulation")
            component: Affected component (e.g. "r1-r4" for a link, "r1" for a router)
            explanation: Brief explanation of the diagnosis

        Returns:
            Confirmation of recorded diagnosis.
        """
        return self._step("diagnose", {
            "fault_type": fault_type,
            "component": component,
            "explanation": explanation,
        })

    # === REMEDIATION ===

    def restore_link(self, router1: str, router2: str) -> str:
        """Bring a downed link back up between two routers.

        Args:
            router1: First router (e.g. "r1")
            router2: Second router (e.g. "r4")

        Returns:
            Result of link restoration and network health.
        """
        return self._step("restore_link", {"router1": router1, "router2": router2})

    def restart_daemon(self, router: str, daemon: str) -> str:
        """Restart a routing daemon on a router.

        Args:
            router: Router name (e.g. "r1")
            daemon: Daemon name (e.g. "ospfd", "bgpd")

        Returns:
            Result of daemon restart and network health.
        """
        return self._step("restart_daemon", {"router": router, "daemon": daemon})

    def adjust_cost(self, router: str, interface: str, cost: int = 10) -> str:
        """Set OSPF interface cost on a router.

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")
            cost: OSPF cost value (default 10)

        Returns:
            Result of cost adjustment and network health.
        """
        return self._step("adjust_cost", {"router": router, "interface": interface, "cost": cost})

    def rate_limit(self, router: str, interface: str, bandwidth: str = "10mbit") -> str:
        """Apply traffic rate limiting to an interface.

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")
            bandwidth: Bandwidth limit (e.g. "10mbit")

        Returns:
            Result of rate limiting and network health.
        """
        return self._step("rate_limit", {"router": router, "interface": interface, "bandwidth": bandwidth})

    def remove_tc(self, router: str, interface: str) -> str:
        """Remove traffic control (netem) rules from an interface. Fixes latency, loss, corruption, reorder, jitter, duplication.

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")

        Returns:
            Result of TC removal and network health.
        """
        return self._step("remove_tc", {"router": router, "interface": interface})

    def remove_iptables(self, router: str) -> str:
        """Flush all iptables firewall rules on a router.

        Args:
            router: Router name (e.g. "r1")

        Returns:
            Result of iptables flush and network health.
        """
        return self._step("remove_iptables", {"router": router})

    def restore_mtu(self, router: str, interface: str) -> str:
        """Restore default MTU (1500) on a router interface.

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")

        Returns:
            Result of MTU restoration and network health.
        """
        return self._step("restore_mtu", {"router": router, "interface": interface})

    def restore_ospf_timers(self, router: str, interface: str) -> str:
        """Restore default OSPF hello/dead timers on an interface (hello=10, dead=40).

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")

        Returns:
            Result of timer restoration and network health.
        """
        return self._step("restore_ospf_timers", {"router": router, "interface": interface})

    def restore_ospf_area(self, router: str, interface: str) -> str:
        """Restore correct OSPF area assignment on an interface.

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")

        Returns:
            Result of area restoration and network health.
        """
        return self._step("restore_ospf_area", {"router": router, "interface": interface})

    def remove_route(self, router: str, prefix: str) -> str:
        """Remove a static or blackhole route from a router.

        Args:
            router: Router name (e.g. "r1")
            prefix: Route prefix to remove (e.g. "10.100.0.0/24")

        Returns:
            Result of route removal and network health.
        """
        return self._step("remove_route", {"router": router, "prefix": prefix})

    def remove_bgp_config(self, router: str, config: str) -> str:
        """Remove or undo injected BGP policy/configuration changes.

        Args:
            router: Router name (e.g. "r1")
            config: vtysh config command to apply (e.g. 'router bgp 64501\\nno route-map BLOCK in')

        Returns:
            Result of BGP config change and network health.
        """
        return self._step("remove_bgp_config", {"router": router, "config": config})

    def kill_traffic(self, router: str) -> str:
        """Stop traffic generators (iperf, etc.) on a router.

        Args:
            router: Router name (e.g. "r1")

        Returns:
            Result of killing traffic and network health.
        """
        return self._step("kill_traffic", {"router": router})

    def remove_cpu_hog(self, router: str) -> str:
        """Stop CPU-exhausting processes on a router.

        Args:
            router: Router name (e.g. "r1")

        Returns:
            Result of killing CPU hog and network health.
        """
        return self._step("remove_cpu_hog", {"router": router})

    def stop_flapping(self, router: str, interface: str) -> str:
        """Kill interface flapping loop and bring the link up.

        Args:
            router: Router name (e.g. "r1")
            interface: Interface name (e.g. "r1-eth0")

        Returns:
            Result of stopping flap and network health.
        """
        return self._step("stop_flapping", {"router": router, "interface": interface})

    def remove_bgp_flood(self, router: str, num_prefixes: int = 50) -> str:
        """Remove flood-injected BGP prefixes and routes.

        Args:
            router: Router name (e.g. "r1")
            num_prefixes: Number of flood prefixes to remove (default 50)

        Returns:
            Result of flood removal and network health.
        """
        return self._step("remove_bgp_flood", {"router": router, "num_prefixes": num_prefixes})

    def restore_drain(self, router: str) -> str:
        """Restore all OSPF costs to default on a router, undoing a maintenance drain.

        Args:
            router: Router name (e.g. "r1")

        Returns:
            Result of drain restoration and network health.
        """
        return self._step("restore_drain", {"router": router})

    def restore_all_intfs(self, router: str) -> str:
        """Bring all interfaces up on a router.

        Args:
            router: Router name (e.g. "r1")

        Returns:
            Result of bringing interfaces up and network health.
        """
        return self._step("restore_all_intfs", {"router": router})

    def noop(self) -> str:
        """Do nothing. Use when no action is needed this step.

        Returns:
            Confirmation that no action was taken.
        """
        return self._step("noop", {})

    # === TERMINAL ===

    def confirm_fix(self) -> str:
        """Declare the fault fixed and end the episode. Call this after verifying your remediation worked.

        Returns:
            Episode results with verification outcome.
        """
        return self._step("confirm_fix", {})
