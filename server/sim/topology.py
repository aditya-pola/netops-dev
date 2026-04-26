"""Mutable network topology state — extracted from IPMininet's IPTopo graph.

Provides dataclasses for routers, hosts, links, and interfaces. The Topology
class builds the state model from a NetOpsTopo (or any IPTopo subclass) using
IPMininet's broadcast-domain IP allocation, producing the same IPs, interface
names, and link structure as real Mininet.
"""

import ipaddress
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SimInterface:
    name: str
    node: str
    peer_intf: Optional[str] = None
    ip: str = ""
    mask: int = 24
    up: bool = True
    mtu: int = 1500
    # netem params (set by tc qdisc add ... netem)
    netem_delay_ms: int = 0
    netem_jitter_ms: int = 0
    netem_loss_pct: float = 0.0
    netem_corrupt_pct: float = 0.0
    netem_reorder_pct: float = 0.0
    netem_dup_pct: float = 0.0
    # tbf params (set by tc qdisc add ... tbf)
    tbf_rate_kbit: Optional[int] = None
    # iptables
    iptables_output_drop: bool = False
    iptables_input_rules: list = field(default_factory=list)
    iptables_forward_rules: list = field(default_factory=list)
    # accumulated counters
    tx_bytes: int = 0
    tx_pkts: int = 0
    rx_bytes: int = 0
    rx_pkts: int = 0
    rx_errors: int = 0
    rx_dropped: int = 0
    tx_dropped: int = 0

    @property
    def subnet(self) -> str:
        if not self.ip:
            return ""
        net = ipaddress.ip_network(f"{self.ip}/{self.mask}", strict=False)
        return str(net)

    @property
    def has_netem(self) -> bool:
        return (self.netem_delay_ms > 0 or self.netem_loss_pct > 0
                or self.netem_corrupt_pct > 0 or self.netem_reorder_pct > 0
                or self.netem_dup_pct > 0 or self.netem_jitter_ms > 0)

    @property
    def has_tbf(self) -> bool:
        return self.tbf_rate_kbit is not None

    def reset_counters(self):
        self.tx_bytes = 0
        self.tx_pkts = 0
        self.rx_bytes = 0
        self.rx_pkts = 0
        self.rx_errors = 0
        self.rx_dropped = 0
        self.tx_dropped = 0

    def clear_netem(self):
        self.netem_delay_ms = 0
        self.netem_jitter_ms = 0
        self.netem_loss_pct = 0.0
        self.netem_corrupt_pct = 0.0
        self.netem_reorder_pct = 0.0
        self.netem_dup_pct = 0.0
        self.tbf_rate_kbit = None


@dataclass
class SimRouter:
    name: str
    asn: int
    loopback: str
    interfaces: dict[str, SimInterface] = field(default_factory=dict)
    # OSPF state
    ospf_daemon_alive: bool = True
    ospf_costs: dict[str, int] = field(default_factory=dict)
    ospf_hello: dict[str, int] = field(default_factory=dict)
    ospf_dead: dict[str, int] = field(default_factory=dict)
    ospf_area: dict[str, str] = field(default_factory=dict)
    # BGP state
    bgp_daemon_alive: bool = True
    bgp_peers: list[str] = field(default_factory=list)
    bgp_redistribute_connected: bool = True
    bgp_redistribute_ospf: bool = True
    bgp_redistribute_static: bool = False
    bgp_networks: set = field(default_factory=set)
    bgp_peer_config: dict[str, dict] = field(default_factory=dict)
    # Static routes: prefix -> nexthop_ip or "blackhole"
    static_routes: dict[str, str] = field(default_factory=dict)
    # System
    cpu_exhausted: bool = False
    recent_cpu_spike: bool = False
    bg_flapping: dict[str, bool] = field(default_factory=dict)
    bg_iperf: bool = False
    bg_cpu_hog: bool = False


@dataclass
class SimHost:
    name: str
    interfaces: dict[str, SimInterface] = field(default_factory=dict)
    gateway: str = ""


@dataclass
class SimLink:
    intf_a: str
    intf_b: str
    igp_passive: bool = False

    def is_up(self, topo: "Topology") -> bool:
        a = topo.get_interface(self.intf_a)
        b = topo.get_interface(self.intf_b)
        return a.up and b.up if (a and b) else False


class Topology:
    """Mutable network topology. Built from an IPTopo subclass."""

    def __init__(self):
        self.routers: dict[str, SimRouter] = {}
        self.hosts: dict[str, SimHost] = {}
        self.links: list[SimLink] = []
        self._all_interfaces: dict[str, SimInterface] = {}
        self._peer_map: dict[str, str] = {}

    def reset_all_counters(self):
        for intf in self._all_interfaces.values():
            intf.reset_counters()

    def get_interface(self, name: str) -> Optional[SimInterface]:
        return self._all_interfaces.get(name)

    def get_peer_interface(self, intf_name: str) -> Optional[SimInterface]:
        peer_name = self._peer_map.get(intf_name)
        return self._all_interfaces.get(peer_name) if peer_name else None

    def get_link_for_interface(self, intf_name: str) -> Optional[SimLink]:
        for link in self.links:
            if link.intf_a == intf_name or link.intf_b == intf_name:
                return link
        return None

    def get_router_links(self, router_name: str) -> list[SimLink]:
        result = []
        router = self.routers.get(router_name)
        if not router:
            return result
        for intf_name in router.interfaces:
            link = self.get_link_for_interface(intf_name)
            if link:
                result.append(link)
        return result

    def find_link_interface(self, router_name: str, peer_name: str) -> Optional[str]:
        router = self.routers.get(router_name)
        if not router:
            return None
        for intf_name, intf in router.interfaces.items():
            peer = self.get_peer_interface(intf_name)
            if peer and peer.node == peer_name:
                return intf_name
        return None

    def ip_to_node(self, ip: str) -> Optional[str]:
        for intf in self._all_interfaces.values():
            if intf.ip == ip:
                return intf.node
        return None

    @classmethod
    def build_from_iptopo(cls, topo_class) -> "Topology":
        """Build topology from an IPTopo subclass, replicating IPMininet's IP allocation."""
        from server.constants import AS_CONFIGS, EBGP_PEERS

        iptopo = topo_class()
        topo = cls()

        router_names = set(iptopo.routers())
        host_names = set(iptopo.hosts())

        # Build ASN lookup
        asn_map = {}
        for asn, cfg in AS_CONFIGS.items():
            for r in cfg["routers"]:
                asn_map[r] = asn

        # Collect links with interface names
        link_subnets = {}
        subnet_counter = 9  # IPMininet starts around 192.168.9.0/24 for this topo

        for src, dst, info in iptopo.links(withInfo=True):
            p1 = info.get("port1", 0)
            p2 = info.get("port2", 0)
            intf1_name = f"{src}-eth{p1}"
            intf2_name = f"{dst}-eth{p2}"
            passive = info.get("igp_passive", False)

            subnet = f"192.168.{subnet_counter}.0/24"
            ip1 = f"192.168.{subnet_counter}.1"
            ip2 = f"192.168.{subnet_counter}.2"
            subnet_counter += 1

            link_subnets[(intf1_name, intf2_name)] = (ip1, ip2, subnet, passive)

        # Create routers
        for rname in sorted(router_names):
            info = iptopo.nodeInfo(rname)
            asn = info.get("asn", asn_map.get(rname, 0))
            lo_addrs = info.get("lo_addresses", [])
            loopback = lo_addrs[0].split("/")[0] if lo_addrs else ""

            bgp_peers = info.get("bgp_peers", [])

            router = SimRouter(
                name=rname,
                asn=asn,
                loopback=loopback,
                bgp_peers=bgp_peers,
            )

            # Create interfaces
            for (intf1, intf2), (ip1, ip2, subnet, passive) in link_subnets.items():
                if intf1.startswith(f"{rname}-"):
                    intf = SimInterface(name=intf1, node=rname, peer_intf=intf2, ip=ip1, mask=24)
                    router.interfaces[intf1] = intf
                    router.ospf_costs[intf1] = 10
                    router.ospf_hello[intf1] = 10
                    router.ospf_dead[intf1] = 40
                    router.ospf_area[intf1] = "0.0.0.0"
                    topo._all_interfaces[intf1] = intf
                    topo._peer_map[intf1] = intf2
                elif intf2.startswith(f"{rname}-"):
                    intf = SimInterface(name=intf2, node=rname, peer_intf=intf1, ip=ip2, mask=24)
                    router.interfaces[intf2] = intf
                    router.ospf_costs[intf2] = 10
                    router.ospf_hello[intf2] = 10
                    router.ospf_dead[intf2] = 40
                    router.ospf_area[intf2] = "0.0.0.0"
                    topo._all_interfaces[intf2] = intf
                    topo._peer_map[intf2] = intf1

            topo.routers[rname] = router

        # Create hosts
        for hname in sorted(host_names):
            host = SimHost(name=hname)

            for (intf1, intf2), (ip1, ip2, subnet, passive) in link_subnets.items():
                if intf1.startswith(f"{hname}-"):
                    intf = SimInterface(name=intf1, node=hname, peer_intf=intf2, ip=ip1, mask=24)
                    host.interfaces[intf1] = intf
                    topo._all_interfaces[intf1] = intf
                    topo._peer_map[intf1] = intf2
                    # Gateway is the peer router's IP
                    host.gateway = ip2
                elif intf2.startswith(f"{hname}-"):
                    intf = SimInterface(name=intf2, node=hname, peer_intf=intf1, ip=ip2, mask=24)
                    host.interfaces[intf2] = intf
                    topo._all_interfaces[intf2] = intf
                    topo._peer_map[intf2] = intf1
                    host.gateway = ip1

            topo.hosts[hname] = host

        # Create links
        for (intf1, intf2), (ip1, ip2, subnet, passive) in link_subnets.items():
            topo.links.append(SimLink(intf_a=intf1, intf_b=intf2, igp_passive=passive))

        # Initialize BGP peer configs with peer IPs
        for rname, router in topo.routers.items():
            for peer_name in router.bgp_peers:
                intf_name = topo.find_link_interface(rname, peer_name)
                if intf_name:
                    peer_intf = topo.get_peer_interface(intf_name)
                    if peer_intf:
                        router.bgp_peer_config[peer_intf.ip] = {
                            "remote_as": topo.routers[peer_name].asn,
                            "peer_name": peer_name,
                        }

        return topo
