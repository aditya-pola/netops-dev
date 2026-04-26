"""SimFaultInjector — overrides OS-level helpers from FaultInjector.

The base FaultInjector works through node.cmd() which SimNode handles.
We only override _find_daemon_pid, _find_bg_pids, and os.kill() calls.
"""

import os

from server.fault_injector import FaultInjector


_real_kill = os.kill

_pid_registry: dict[int, tuple[str, str]] = {}
_pid_counter = 90000


class SimFaultInjector(FaultInjector):

    def __init__(self, network_manager):
        super().__init__(network_manager)
        os.kill = self._sim_kill

    @staticmethod
    def _find_daemon_pid(node, daemon_name: str):
        global _pid_counter
        engine = node._engine
        topo = engine.topo
        router = topo.routers.get(node.name)
        if not router:
            return None
        if daemon_name == "ospfd" and router.ospf_daemon_alive:
            _pid_counter += 1
            _pid_registry[_pid_counter] = (node.name, "ospfd")
            return _pid_counter
        if daemon_name == "bgpd" and router.bgp_daemon_alive:
            _pid_counter += 1
            _pid_registry[_pid_counter] = (node.name, "bgpd")
            return _pid_counter
        return None

    @staticmethod
    def _find_bg_pids(node, pattern: str):
        global _pid_counter
        engine = node._engine
        topo = engine.topo
        router = topo.routers.get(node.name)
        if not router:
            return []

        pids = []
        if "ip link set" in pattern:
            for intf_name, active in router.bg_flapping.items():
                if active:
                    _pid_counter += 1
                    _pid_registry[_pid_counter] = (node.name, f"flap:{intf_name}")
                    pids.append(_pid_counter)
        if "iperf" in pattern and router.bg_iperf:
            _pid_counter += 1
            _pid_registry[_pid_counter] = (node.name, "iperf")
            pids.append(_pid_counter)
        if ("gzip" in pattern or "dd if=/dev" in pattern or "yes" in pattern) and router.bg_cpu_hog:
            _pid_counter += 1
            _pid_registry[_pid_counter] = (node.name, "cpu_hog")
            pids.append(_pid_counter)
        return pids

    def _sim_kill(self, pid, sig):
        if pid not in _pid_registry:
            try:
                _real_kill(pid, sig)
            except ProcessLookupError:
                pass
            return

        router_name, what = _pid_registry.pop(pid)
        topo = self._nm._engine.topo
        router = topo.routers.get(router_name)
        if not router:
            return

        if what == "ospfd":
            router.ospf_daemon_alive = False
        elif what == "bgpd":
            router.bgp_daemon_alive = False
        elif what.startswith("flap:"):
            intf_name = what.split(":", 1)[1]
            router.bg_flapping[intf_name] = False
            if intf_name in router.interfaces:
                router.interfaces[intf_name].up = True
        elif what == "iperf":
            router.bg_iperf = False
        elif what == "cpu_hog":
            router.bg_cpu_hog = False
            router.cpu_exhausted = False

    def undo_all(self):
        os.kill = self._sim_kill
        super().undo_all()
        os.kill = self._sim_kill

    def clear(self):
        super().clear()
