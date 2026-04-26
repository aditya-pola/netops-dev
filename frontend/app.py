import os
import gradio as gr

# ── Gradio structural resets + zen design ────────────────────────────

CUSTOM_CSS = """
/* ── Base ── */
body, .gradio-container {
    background-color: #e8f4f8 !important;
    font-family: 'Times New Roman', Times, Georgia, serif !important;
    color: #2d3748 !important;
    max-width: 100% !important;
    padding: 0 !important;
    font-size: 18px !important;
}
.gradio-container {
    --body-text-color: #2d3748 !important;
    --body-text-color-subdued: #4a5568 !important;
    --block-label-text-color: #2d3748 !important;
}

/* ── Kill Gradio structural noise ── */
.form, .row, .column, .gap, .contain,
.html-container, .prose {
    border: none !important;
    background: transparent !important;
    box-shadow: none !important;
}
.block:has(.html-container) {
    border: none !important;
    background: transparent !important;
    box-shadow: none !important;
    padding: 0 !important;
}
.tabitem, .tab-content, [role="tabpanel"] {
    border: none !important;
    background: none !important;
    box-shadow: none !important;
}

/* ── Footer ── */
footer, .gradio-container > footer,
div[class*="footer"], .built-with {
    display: none !important;
}
.tab-container + button, .tab-container ~ button,
button[class*="overflow"], [class*="tab-nav"] > button:last-child:not([role="tab"]) {
    display: none !important;
}

/* ── Tab nav ── */
.tabs {
    background: transparent !important;
    border: none !important;
}
.tabs > div:first-child,
div[class*="tab-wrapper"],
div[class*="tab-container"] {
    height: auto !important;
    overflow: visible !important;
}
div[class*="tab-container"]::after,
.tabs > div:first-child > div::after {
    display: none !important;
    height: 0 !important;
}
/* ── Tab wrapper — push tabs down ── */
.tab-wrapper {
    padding-top: 18vh !important;
    padding-bottom: 3rem !important;
}
.tab-container {
    justify-content: center !important;
    border: none !important;
    gap: 0 !important;
    flex-wrap: wrap !important;
    overflow: visible !important;
}
.tab-container button {
    background: none !important;
    border: none !important;
    box-shadow: none !important;
    color: #2d3748 !important;
    font-size: 0.95rem !important;
    font-weight: 500 !important;
    font-family: 'Times New Roman', Times, Georgia, serif !important;
    letter-spacing: 0.03em;
    padding: 0.4rem 0.9rem !important;
    border-radius: 0 !important;
}
.tab-container button:hover { opacity: 0.6; }
.tab-container button.selected,
.tab-container button[class*="selected"] {
    font-weight: 700 !important;
    color: #1a202c !important;
    border: 1px solid #2d3748 !important;
    border-radius: 3px !important;
}
.tab-container button.selected::after,
.tab-container button[class*="selected"]::after {
    display: none !important;
    height: 0 !important;
    background: transparent !important;
}
"""

# ── Tooltip JS (passed via gr.Blocks js= so it actually executes) ───

TOOLTIP_JS = """
(function() {
    const DIAG_X = 28, DIAG_Y = 10;
    const CLOSE_DELAY = 150;
    let openPops = [];
    let closeTimer = null;

    function getDepth(el) {
        let d = 0, node = el.parentElement;
        while (node) {
            if (node.classList && node.classList.contains('ntip-pop')) d++;
            node = node.parentElement;
        }
        return d;
    }

    function closePopsAbove(depth) {
        while (openPops.length > depth) openPops.pop().remove();
    }

    function scheduleClose(depth) {
        clearTimeout(closeTimer);
        closeTimer = setTimeout(() => closePopsAbove(depth), CLOSE_DELAY);
    }

    function cancelClose() {
        clearTimeout(closeTimer);
    }

    function openTip(triggerEl) {
        cancelClose();
        let depth = getDepth(triggerEl);
        closePopsAbove(depth);
        let raw = triggerEl.getAttribute('data-tip');
        if (!raw) return;

        let pop = document.createElement('div');
        pop.className = 'ntip-pop';
        pop.innerHTML = raw;
        document.body.appendChild(pop);
        openPops.push(pop);

        let z = parseFloat(getComputedStyle(document.body).zoom) || 1;
        let rawRect = triggerEl.getBoundingClientRect();
        let rect = {left: rawRect.left / z, right: rawRect.right / z, top: rawRect.top / z, bottom: rawRect.bottom / z};
        let popW = pop.offsetWidth, popH = pop.offsetHeight;
        let winW = window.innerWidth / z, winH = window.innerHeight / z;
        let left, top;
        let inFixed = triggerEl.closest('.fault-desc') || triggerEl.closest('.ntip-pop');
        if (inFixed) {
            left = rect.left;
            top = rect.top - popH - 8;
            if (left + popW > winW - 20) left = winW - popW - 20;
            if (left < 20) left = 20;
            if (top < 20) top = rect.bottom + 8;
        } else {
            left = rect.left + depth * DIAG_X;
            top = rect.bottom + 8 + depth * DIAG_Y;
            if (left + popW > winW - 20) left = winW - popW - 20;
            if (left < 20) left = 20;
            if (top + popH > winH - 20) top = rect.top - popH - 8;
        }

        pop.style.left = left + 'px';
        pop.style.top = top + 'px';

        pop.addEventListener('mouseenter', cancelClose);

        pop.querySelectorAll('.ntip').forEach(child => {
            if (child._bound) return;
            child._bound = true;
            child.addEventListener('mouseenter', () => { cancelClose(); openTip(child); });
        });

        pop.addEventListener('mouseleave', (e) => {
            let related = e.relatedTarget;
            if (related && (related.closest('.ntip-pop') || related.closest('.ntip'))) return;
            let idx = openPops.indexOf(pop);
            if (idx >= 0) scheduleClose(idx);
        });
    }

    document.addEventListener('mouseover', (e) => {
        if (!e.target.closest('.ntip-pop') && !e.target.closest('.ntip')) scheduleClose(0);
    });

    function bindAll(root) {
        root.querySelectorAll('.ntip:not([data-bound])').forEach(el => {
            el.setAttribute('data-bound', '1');
            el.addEventListener('mouseenter', () => { cancelClose(); openTip(el); });
        });
    }
    window.ntipBind = bindAll;
    const obs = new MutationObserver(() => bindAll(document.body));
    obs.observe(document.body, {childList: true, subtree: true});
    bindAll(document.body);
})();
"""

# ── Page styles (injected as HTML since gr.Blocks css= is for overrides) ──

TOOLTIP_STYLES = """
<style>
.netops-page {
    max-width: 720px;
    margin: 0 auto;
    padding: 0 2rem 6rem 2rem;
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.netops-page h1 {
    font-size: 1.8rem;
    font-weight: 600;
    margin-bottom: 0.4rem;
    color: #1a202c;
}
.netops-page .subtitle {
    font-size: 1rem;
    color: #718096;
    font-style: italic;
    margin-bottom: 2.5rem;
}
.netops-page h2 {
    font-size: 1.25rem;
    font-weight: 600;
    color: #1a202c;
    margin-top: 2.8rem;
    margin-bottom: 0.6rem;
}
.netops-page p {
    font-size: 1.05rem;
    line-height: 1.9;
    color: #4a5568;
    margin-top: 1.2rem;
}
.netops-page ul {
    margin-top: 0.8rem;
    padding-left: 1.2rem;
}
.netops-page li {
    font-size: 1rem;
    line-height: 1.8;
    color: #4a5568;
    margin-bottom: 0.3rem;
}
.ntip {
    border-bottom: 1px solid #1a202c;
    color: #1a202c;
    cursor: default;
    font-weight: 500;
}
.ntip-pop {
    position: fixed;
    background: #fdfdfd;
    border: 0.75px solid #1a1a1a;
    padding: 0.85rem 1.05rem;
    min-width: 240px;
    max-width: 360px;
    font-family: 'Times New Roman', Times, Georgia, serif;
    color: #333;
    font-weight: 400;
    font-size: 0.88rem;
    line-height: 1.65;
    letter-spacing: 0.01em;
    pointer-events: auto;
    z-index: 10001;
}
.ntip-pop .ntip {
    border-bottom: 1px solid #1a202c;
    color: #1a202c;
    cursor: default;
    font-weight: 500;
}
.stub-page {
    text-align: center;
    padding-top: 8vh;
    color: #a0aec0;
    font-size: 1.1rem;
    font-style: italic;
}

/* Logs page components */
.logs-reward-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.8rem;
    margin: 1.2rem 0 1.8rem 0;
}
.logs-rw-item {
    padding: 0.7rem 0.9rem;
    border-left: 2px solid #8a9caa;
}
.logs-rw-name {
    font-weight: 600;
    font-size: 0.92rem;
    color: #1a202c;
    margin-bottom: 0.1rem;
}
.logs-rw-range {
    font-family: 'Courier New', Consolas, monospace;
    font-size: 0.82rem;
    color: #5a7888;
    margin-bottom: 0.2rem;
}
.logs-rw-desc {
    font-size: 0.85rem;
    color: #4a5568;
    line-height: 1.5;
}
.logs-data-stats {
    display: flex;
    justify-content: center;
    gap: 2.5rem;
    margin: 1.5rem 0 0.5rem 0;
}
.logs-stat {
    text-align: center;
}
.logs-stat-num {
    font-size: 1.5rem;
    font-weight: 600;
    color: #2d3748;
}
.logs-stat-label {
    font-size: 0.78rem;
    color: #718096;
    font-style: italic;
    margin-top: 0.1rem;
}
.logs-ceiling {
    margin: 1.2rem 0 1.5rem 0;
}
.logs-ceil-item {
    padding: 0.8rem 0;
    border-bottom: 0.5px solid #dce4ea;
}
.logs-ceil-item:last-child { border-bottom: none; }
.logs-ceil-name {
    font-weight: 600;
    font-size: 1.0rem;
    color: #1a202c;
}
.logs-ceil-rate {
    font-family: 'Courier New', Consolas, monospace;
    font-size: 0.85rem;
    color: #8b3a3a;
    font-weight: 600;
    margin: 0.15rem 0 0.3rem 0;
}
.logs-ceil-desc {
    font-size: 0.92rem;
    line-height: 1.7;
    color: #4a5568;
}
</style>
"""


def _esc(text):
    return (text
            .replace('&', '&amp;')
            .replace('"', '&quot;')
            .replace("'", '&#39;')
            .replace('<', '&lt;')
            .replace('>', '&gt;'))


def tip(label, content):
    return f'<span class="ntip" data-tip="{_esc(content)}">{label}</span>'


def tip_rich(label, content_html):
    """Tooltip whose content contains raw HTML (e.g. nested tips)."""
    safe = (content_html
            .replace('&', '&amp;')
            .replace('"', '&quot;')
            .replace("'", '&#39;')
            .replace('<', '&lt;')
            .replace('>', '&gt;'))
    return f'<span class="ntip" data-tip="{safe}">{label}</span>'


# ── Readme content with nested tooltips ─────────────────────────────

def _build_sim_section():
    t_mininet = tip("Mininet",
                    "A network emulator that creates virtual hosts, switches, and links "
                    "using Linux kernel namespaces. Produces real packet forwarding but "
                    "requires root privileges and NET_ADMIN capabilities.")
    t_ipmininet = tip("IPMininet",
                      "A layer on top of Mininet that configures FRRouting daemons "
                      "automatically, enabling OSPF and BGP experiments without manual "
                      "router configuration.")
    t_frr = tip("FRRouting",
                "An open-source routing suite providing production-grade implementations "
                "of OSPF, BGP, IS-IS, and other protocols. Runs as separate daemons "
                "(ospfd, bgpd, zebra) on each emulated router.")
    t_dijkstra = tip("Dijkstra SPF",
                     "Shortest Path First algorithm. Each router builds a graph of the "
                     "network from link-state advertisements and computes the shortest "
                     "path tree rooted at itself.")
    t_bgp_fsm = tip("BGP session state machine",
                    "Models the lifecycle of a BGP peering: Idle, Connect, Active, "
                    "OpenSent, OpenConfirm, Established. Session state depends on TCP "
                    "reachability, daemon health, and configuration compatibility.")
    t_rib = tip("RIB",
                "Routing Information Base. Merges routes from all sources (connected, "
                "static, OSPF, BGP) with administrative distance as tiebreaker. "
                "Longest prefix match determines the forwarding decision.")
    t_tc = tip("tc/netem",
               "Linux Traffic Control with the netem qdisc. Applies latency, loss, "
               "corruption, reordering, and bandwidth limits to individual interfaces.")
    t_iptables = tip("iptables",
                     "Linux packet filter. Rules match on protocol, port, source, "
                     "and destination to accept, drop, or reject packets at each interface.")
    t_cross_val = tip("cross-validation",
                      "A test suite that runs the same 69 fault scenarios on both the "
                      "real Mininet network and the Python simulator, comparing telemetry "
                      "output and health checker results to verify fidelity.")
    t_adjacency = tip("neighbor adjacencies",
                      "A relationship between two routers that have successfully exchanged "
                      "hello messages and synchronized their link-state databases. "
                      "Adjacency must be established before routers share routing information.")
    t_admin_dist = tip("administrative distance",
                       "A priority value assigned to each routing source. Lower values are preferred: "
                       "connected routes (0), static (1), eBGP (20), OSPF (110), iBGP (200).")
    t_lpm = tip("longest-prefix-match",
                "The forwarding rule: when multiple routes match a destination, "
                "the route with the longest subnet mask wins. A /32 beats a /24 beats a /0.")
    t_namespace = tip("Linux namespace",
                      "A kernel-level isolation mechanism that gives each emulated router "
                      "its own network stack, routing table, and set of interfaces.")
    t_ospf2 = tip("OSPF",
                  "Open Shortest Path First — a link-state routing protocol where "
                  "each router floods topology information and computes shortest paths "
                  "via Dijkstra's algorithm.")
    t_bgp2 = tip("BGP",
                 "Border Gateway Protocol — exchanges reachability information between "
                 "autonomous systems using path vectors and policy-based route selection.")
    t_mtu2 = tip("MTU",
                 "Maximum Transmission Unit — the largest packet size an interface "
                 "can transmit. Mismatched MTU values between neighbors prevent "
                 "OSPF database exchange from completing.")
    t_telemetry2 = tip("telemetry",
                       "Structured data read from routers: routing tables, interface counters, "
                       "protocol adjacency states, CPU/memory utilization, and event logs.")
    t_reward2 = tip("reward",
                    "A scalar signal computed from diagnostic accuracy, remediation correctness, "
                    "step efficiency, and format compliance. Shapes the agent's learning gradient.")
    t_ping = tip("ping",
                 "A probe that sends ICMP echo requests between two hosts and measures "
                 "round-trip time, packet loss, and reachability.")
    t_traceroute = tip("traceroute",
                       "A probe that traces the packet path hop-by-hop from source to "
                       "destination by incrementing TTL values, revealing each router along the way.")

    return (
        '<h2>The Simulator</h2>'

        f'<p>The environment needs a network that can be started, faulted, observed, and '
        f'repaired thousands of times during training. The standard tool for network emulation '
        f'is {t_mininet}, extended by {t_ipmininet} to configure {t_frr} daemons automatically. '
        f'This stack produces real packet forwarding and real routing protocol behavior. '
        f'It also requires root privileges, Linux kernel capabilities (NET_ADMIN, SYS_ADMIN), '
        f'and takes approximately 19 seconds to start a nine-router topology. None of these '
        f'properties are compatible with RL training at scale or deployment on HuggingFace Spaces.</p>'

        f'<p>The simulator replaces the kernel-level components with pure-Python equivalents. '
        f'{t_ospf2} is modeled as a timer-driven state machine: {t_adjacency} form or drop '
        f'based on link state, daemon health, area agreement, and {t_mtu2} compatibility. '
        f'When adjacencies change, {t_dijkstra} recomputes shortest paths within each area. '
        f'{t_bgp2} is modeled as a {t_bgp_fsm} with route selection (local preference, AS-path length, '
        f'origin type, peer IP) and policy enforcement (communities, prefix filters, prepending). '
        f'A merged {t_rib} combines connected, static, OSPF, and BGP routes by {t_admin_dist}, '
        f'with {t_lpm} forwarding for {t_ping} and {t_traceroute} probes.</p>'

        f'<p>Fault injection modifies simulator state directly. A link failure sets '
        f'<code>interface.up = False</code>. An OSPF cost change updates the metric used in SPF. '
        f'{t_tc} effects (latency, loss, corruption, bandwidth limits) are stored as per-interface '
        f'parameters and applied to probe results. {t_iptables} rules are maintained as lists per '
        f'interface, evaluated on each simulated packet. The same fault injector API drives both '
        f'the real and simulated networks — the only difference is whether the underlying '
        f'<code>node.cmd()</code> calls reach a {t_namespace} or a Python state machine.</p>'

        f'<p>The {t_telemetry2}, renderer, health checker, and {t_reward2} modules are identical '
        f'in both modes. They read state through the same interface and have no knowledge of whether '
        f'they are querying a real router or a simulated one. This separation was the central '
        f'design constraint.</p>'

        '<h2>Performance and Fidelity</h2>'

        '<p>Startup time drops from 19.2 seconds to 0.1 seconds. A full episode test suite '
        '(14 scenarios) completes in 5.9 seconds versus 454 seconds on real Mininet. All 69 '
        'fault injection and verification checks pass in under 10 seconds, compared to '
        'approximately 40 minutes on real infrastructure. No root privileges are required.</p>'

        f'<p>Fidelity is verified by a {t_cross_val} suite that runs the same scenarios on '
        f'both backends and compares outputs. The simulator does not model physical-layer timing, '
        f'vendor-specific CLI quirks, or actual packet-level forwarding. What it does model — '
        f'protocol state machines, routing table computation, and fault-induced state changes — '
        f'is sufficient for the training signal. The agent learns diagnostic reasoning patterns, '
        f'not packet timing.</p>'

        f'<p>The engineering of {t_mininet} and {t_ipmininet} made this project possible. '
        f'The simulator was built by studying their behavior, replicating their interfaces, and '
        f'validating against their output. The real network stack remains the ground truth; '
        f'the simulator is an approximation calibrated to it.</p>'
    )


def _build_readme():
    # ── L3: leaf tips ──
    t_ospf = tip("OSPF", "Open Shortest Path First — each router floods its link states to all others, "
                 "then every router independently computes shortest paths via Dijkstra's algorithm.")
    t_bgp = tip("BGP", "Border Gateway Protocol — a path-vector protocol where networks exchange "
                "reachability information: which destinations they can reach, and through which sequence of networks.")
    t_isis = tip("IS-IS", "Intermediate System to Intermediate System — an alternative link-state protocol to OSPF, "
                 "common in large service provider networks.")

    t_router = tip("routers", "Devices that sit at the boundary between links and decide where to send each packet. "
                   "A router examines the destination address, looks it up in its forwarding table, "
                   "and pushes the packet out the correct interface.")
    t_switch = tip("switches", "Link-layer devices that forward frames within a single network segment. "
                   "They operate on hardware addresses (MAC), not IP addresses, and are typically "
                   "invisible to the routing protocols above them.")
    t_host = tip("hosts", "The end systems — servers, laptops, phones, IoT devices — that originate "
                 "and consume traffic. They sit at the edges of the network; everything between them "
                 "is infrastructure for moving their packets.")
    t_link = tip("links", "The physical or virtual connections between devices — fiber optic cables, "
                 "copper wires, wireless channels. Each link has a transmission rate, a propagation delay, "
                 "and can fail independently.")
    t_interface = tip("interfaces", "The ports on a router or host where links attach. Each interface "
                      "has an IP address, a MAC address, an MTU setting, and counters tracking packets in and out.")
    t_packet = tip("packets", "Data is not sent as a continuous stream. It is broken into discrete chunks — "
                   "packets — each carrying a destination address and a payload. Each packet is forwarded independently.")

    t_cost = tip("path cost", "A numeric weight assigned to each link. Routing protocols sum these weights "
                 "to find the cheapest path. A misconfigured cost silently diverts traffic.")
    t_withdrawal = tip("route announcement", "A message from one network to its neighbors declaring "
                       "that a destination is reachable. Withdrawing it makes that destination disappear from their tables.")
    t_mtu = tip("parameter mismatch", "When two ends of a link disagree on settings like maximum packet size (MTU) "
                "or hello intervals, the link may appear up but silently discard traffic.")
    t_converge = tip("converge", "The process by which all routers in the network reach agreement on the current "
                     "topology and compute consistent forwarding paths. Takes milliseconds to minutes depending on the protocol.")

    t_fwd_table = tip("forwarding table", "A lookup structure at each router mapping destination addresses to "
                      "output interfaces. Built automatically by routing protocols, consulted for every packet.")

    t_ctrl_plane = tip("control plane", "The part of the network that decides where traffic should go. "
                       "Routing protocols (OSPF, BGP) run here, exchanging information between routers "
                       "to build forwarding tables. It does not carry user data — it computes the rules for how to carry it.")
    t_data_plane = tip("data plane", "The part of the network that actually moves packets. "
                       "Each router looks up the destination in its forwarding table and pushes the packet "
                       "out the correct interface. This happens at line rate, per packet, millions of times per second.")
    t_link_layer = tip("link layer", "The lowest protocol layer that handles transmission over a single link — "
                       "framing, error detection, MAC addressing. Ethernet, Wi-Fi, and fiber optics operate here. "
                       "A link-layer fault (bad cable, duplex mismatch, MTU disagreement) can look like a routing problem from above.")

    t_routing_state = tip("routing state", "The forwarding tables, protocol adjacencies, and path "
                          "preferences computed by OSPF, BGP, and static configuration at each router.")
    t_intf_counters = tip("interface counters", "Per-interface statistics: packets sent and received, "
                          "errors, drops, bandwidth utilization. A mismatch between TX on one side and RX on the other indicates loss.")
    t_adjacencies = tip("protocol adjacencies", "The neighbor relationships that routing protocols "
                        "maintain — OSPF neighborships, BGP sessions. A broken adjacency means routes learned from that neighbor are withdrawn.")
    t_reachability = tip("reachability tests", "Ping and traceroute — end-to-end probes that reveal "
                         "whether packets actually reach their destination, and the path they take.")

    t_phys = tip("physical damage", "Cable cuts, optic signal degradation, interface flaps — "
                 "the link reports errors or goes down entirely.")
    t_traffic = tip("traffic problems", "Congestion, bandwidth exhaustion, jitter — "
                    "the link works but cannot carry the offered load.")
    t_routing_fail = tip_rich("routing protocol failures",
                              f"The {t_ospf} or {t_bgp} process miscalculates paths due to "
                              f"misconfigured costs, timer mismatches, or crashed daemons.")
    t_policy = tip("policy mistakes", "Traffic intentionally steered the wrong way — "
                   "route leaks, prefix hijacks, bad access control rules.")
    t_logic = tip("logic errors", "Routing loops (packets circle forever), black holes "
                  "(packets forwarded into the void), redistribution feedback between protocols.")
    t_system = tip("system failures", "Daemon crashes, CPU exhaustion, stale state after restart — "
                   "the control plane itself stops functioning correctly.")

    t_cli = tip("command-line interface", "The text interface on each network device — "
                "commands like 'show ip route', 'configure terminal', 'ip route add'. "
                "The full action space of a network operator.")

    t_binary = tip("binary fix detection", "Did the fault actually get repaired? Verified by a per-fault checker, "
                   "not by a health score threshold.")
    t_aux = tip("auxiliary progress", "Partial credit for diagnostic steps that move toward the solution — "
                "reading the right telemetry, identifying the affected device.")
    t_antihack = tip("anti-hack safeguards", "Penalizes reward gaming: restarting all daemons, "
                     "flushing routing tables, brute-force command loops.")
    t_format = tip("format compliance", "The agent must wrap commands in the correct XML tags. "
                   "Malformed output receives a penalty instead of being executed.")
    t_step_pen = tip("step penalty", "A small negative reward each step, encouraging the agent "
                     "to solve faults efficiently rather than exploring indefinitely.")

    t_spf = tip("SPF computation", "Dijkstra's algorithm on the link-state database, recomputed on topology changes.")
    t_bgp_fsm = tip("BGP FSM", "Idle, Connect, OpenSent, OpenConfirm, Established — full state machine with hold timers and keepalives.")
    t_rib = tip("RIB", "Routing Information Base — merged routing table from all protocol engines, used for forwarding decisions.")

    t_expert = tip("expert traces", "371 episodes where a scripted solver demonstrates the correct diagnostic and repair sequence.")
    t_rollouts = tip("rollouts", "Groups of trajectories sampled from the current policy, scored and ranked by cumulative reward.")

    t_alert = tip("alert", "A text message describing the symptom: 'Host h1 cannot reach host h4', "
                  "'OSPF adjacency down between r1 and r2', 'High packet loss on link r3-r6'.")
    t_telemetry = tip_rich("telemetry",
                           f"Diagnostic data the agent can request: {t_routing_state}, "
                           f"{t_intf_counters}, {t_adjacencies}, and {t_reachability}.")
    t_episode = tip("episode", "One fault-diagnosis-repair cycle. The agent gets up to 15 steps. "
                    "The episode ends when the agent declares the fault fixed, runs out of steps, "
                    "or issues a destructive command.")

    # ── L2: mid-level tips ──
    t_networks = tip_rich("hierarchy of networks",
                          f"Internet service providers, campus networks, content providers — each runs "
                          f"its own internal routing ({t_ospf} or {t_isis} within, {t_bgp} between) "
                          f"and interconnects via peering agreements.")
    t_devices = tip_rich("devices",
                         f"{t_host} generate and consume traffic. {t_router} forward "
                         f"{t_packet} between networks by consulting their {t_fwd_table}. "
                         f"{t_switch} forward frames within a single network segment. "
                         f"They are connected by {t_link}, each attached via {t_interface}.")
    t_fwd = tip_rich("forwarding decisions",
                     f"Each {t_router} along the path independently consults its {t_fwd_table} to determine "
                     f"where to send a {t_packet} next. No single device knows the full end-to-end path.")
    t_dist = tip_rich("distributed algorithms",
                      f"Protocols like {t_ospf} (within a network) and {t_bgp} (between networks) "
                      f"exchange information between neighboring {t_router} and {t_converge} on consistent paths.")
    t_layers = tip_rich("protocol layers",
                        f"The {t_ctrl_plane} computes paths. The {t_data_plane} forwards packets. "
                        f"The {t_link_layer} handles physical transmission. A fault at any layer — "
                        f"{t_routing_state}, {t_intf_counters}, {t_adjacencies} — can produce "
                        f"symptoms at a different one.")
    t_faults = tip_rich("fault categories",
                        f"Six categories: {t_phys}, {t_traffic}, {t_routing_fail}, "
                        f"{t_policy}, {t_logic}, and {t_system}. 69 fault types total across 10 subcategories.")

    t_reward = tip_rich("shaped reward signal",
                        f"Five components: {t_binary}, {t_aux}, {t_format}, {t_step_pen}, "
                        f"and {t_antihack}.")
    t_sim = tip_rich("simulator",
                     f"Pure-Python engine modeling {t_spf}, {t_bgp_fsm}, and a merged {t_rib}. "
                     f"Produces realistic {t_telemetry} for 69 fault types without physical infrastructure.")
    t_sft = tip_rich("imitation learning",
                     f"Supervised fine-tuning on {t_expert}, teaching the base model "
                     f"diagnostic patterns and output format.")
    t_grpo = tip_rich("reinforcement learning",
                      f"Group Relative Policy Optimization — generates {t_rollouts} against "
                      f"the live environment, ranks by reward, updates the policy on the top group.")

    return (
        '<div class="netops-page">'
        '<h1>NetOps</h1>'
        '<p class="subtitle">A reinforcement learning environment for network operations</p>'

        f'<p>The Internet is the largest engineered system ever created. It connects '
        f'hundreds of millions of {t_devices} across a {t_networks} — each independently '
        f'managed, each running its own internal routing, all exchanging traffic through '
        f'shared protocols. Data travels from source to destination not along a fixed path, '
        f'but through a series of {t_fwd} made independently by each device along the way, '
        f'consulting tables computed by {t_dist} running across the network.</p>'

        f'<p>These protocols compute forwarding tables automatically, {t_converge} on new '
        f'paths after failures, and balance load without operator intervention. But convergence '
        f'has limits. A misconfigured {t_cost} quietly reroutes traffic through a congested link. '
        f'A withdrawn {t_withdrawal} makes an entire network unreachable. A {t_mtu} between '
        f'two {t_interface} causes {t_packet} to be silently dropped. These faults produce no '
        f'error at the source — the symptoms appear elsewhere in the network, across different '
        f'{t_layers}, sometimes minutes after the misconfiguration was introduced. Locating '
        f'the root cause means correlating evidence across multiple devices.</p>'

        f'<p>This is the daily work of network operations: an engineer receives an {t_alert}, '
        f'connects to {t_router}, reads diagnostic output across {t_layers}, forms hypotheses, '
        f'and issues commands through the {t_cli} to repair the fault. The action space is '
        f'the full CLI of every device in the network. The consequences are immediate and '
        f'sometimes irreversible.</p>'

        f'<p>NetOps frames this as a reinforcement learning problem. Each {t_episode}, an agent '
        f'receives an {t_alert} describing a fault from one of six {t_faults}. It requests '
        f'{t_telemetry}, issues diagnostic and repair commands in natural language, and learns '
        f'from a {t_reward}. Episodes run inside a {t_sim} that models the relevant protocol '
        f'behaviors. Training proceeds in two phases: {t_sft} on expert demonstrations, '
        f'then {t_grpo} against the live environment.</p>'

        '<h2>Explore</h2>'
        '<ul>'
        '<li><b>Playground</b> — run episodes interactively against the live simulator</li>'
        '<li><b>Leaderboard</b> — zero-shot results across 13 models</li>'
        '<li><b>Logs</b> — reward design, training curves, and the hardest unsolved faults</li>'
        '<li><b>Fleet</b> — the scale problem this environment represents</li>'
        '</ul>'

        + _build_sim_section()
        + '</div>'
    )


# ── Topology SVG for Playground ──────────────────────────────────────

# Fault-to-component mapping
LINK_FAULTS = [
    "link_failure", "latency_spike", "packet_loss", "packet_corruption",
    "packet_duplication", "interface_flapping", "ospf_cost_change",
    "ospf_timer_mismatch", "bandwidth_throttle", "unidirectional_failure",
    "ospf_mtu_mismatch", "ospf_area_mismatch", "routing_loop", "jitter",
    "packet_reordering", "bandwidth_saturation", "network_partition",
]
ROUTER_FAULTS = [
    "ospf_daemon_kill", "cpu_exhaustion", "control_plane_isolation",
    "selective_drop_bgp", "stale_routes_after_crash",
]
BORDER_FAULTS = [
    "bgp_session_kill", "bgp_route_withdrawal", "bgp_blackhole",
    "bgp_hijack", "bgp_local_pref", "bgp_prepend", "bgp_community",
    "bgp_prefix_filter", "bgp_session_flood", "bgp_route_leak",
    "redistribution_loop", "silent_blackhole_aggregate",
]
EBGP_LINK_FAULTS = LINK_FAULTS

def _fault_label(f):
    return f.replace("_", " ")


def _build_playground():
    W, H = 960, 490
    # Controller at top center
    ctrl_x, ctrl_y = W // 2, 52

    # Three AS clusters — more vertical room for clarity
    as_centers = {64501: (170, 260), 64502: (480, 260), 64503: (790, 260)}

    routers = {}
    for asn, (cx, cy) in as_centers.items():
        idx = asn - 64501
        base = idx * 3 + 1
        routers[f"r{base}"] = (cx, cy - 60)          # border (top of AS)
        routers[f"r{base+1}"] = (cx - 65, cy + 50)   # internal left
        routers[f"r{base+2}"] = (cx + 65, cy + 50)   # internal right (host router)

    hosts = {}
    for asn in [64501, 64502, 64503]:
        idx = asn - 64501
        hr_x, hr_y = routers[f"r{idx * 3 + 3}"]
        hosts[f"h{idx * 2 + 1}"] = (hr_x - 25, hr_y + 55)
        hosts[f"h{idx * 2 + 2}"] = (hr_x + 25, hr_y + 55)

    intra_links = []
    for asn in [64501, 64502, 64503]:
        idx = asn - 64501
        base = idx * 3 + 1
        intra_links.append((f"r{base}", f"r{base+1}"))
        intra_links.append((f"r{base+1}", f"r{base+2}"))
        intra_links.append((f"r{base}", f"r{base+2}"))

    ebgp_links = [("r1", "r4"), ("r4", "r7"), ("r7", "r1")]

    host_links = []
    for asn in [64501, 64502, 64503]:
        idx = asn - 64501
        hr = f"r{idx * 3 + 3}"
        host_links.append((f"h{idx*2+1}", hr))
        host_links.append((f"h{idx*2+2}", hr))

    border_routers = {"r1", "r4", "r7"}

    def router_fault_list(rname):
        faults = list(ROUTER_FAULTS)
        if rname in border_routers:
            faults += BORDER_FAULTS
        return faults

    def link_fault_list(a, b):
        return EBGP_LINK_FAULTS if (a in border_routers and b in border_routers) else LINK_FAULTS

    R_BORDER = 22
    R_INTERNAL = 15
    R_HOST = 5

    svg = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" '
           f'style="width:100%;max-width:{W}px;margin:0 auto;display:block;'
           f'font-family:\'Times New Roman\',Times,Georgia,serif;">']

    svg.append('''<defs>
      <marker id="arr" markerWidth="6" markerHeight="4" refX="3" refY="2" orient="auto">
        <polygon points="0 0, 6 2, 0 4" fill="#7a8ea0"/>
      </marker>
    </defs>''')

    # ── Controller ──
    svg.append(
        f'<rect x="{ctrl_x - 55}" y="{ctrl_y - 18}" width="110" height="36" rx="4" '
        f'fill="#e4ecf1" stroke="#4a5f6e" stroke-width="1" />'
        f'<text x="{ctrl_x}" y="{ctrl_y + 5}" text-anchor="middle" '
        f'font-size="16" fill="#2d3748" letter-spacing="0.06em">Controller</text>'
    )
    for rname in ["r1", "r4", "r7"]:
        rx, ry = routers[rname]
        svg.append(
            f'<line x1="{ctrl_x}" y1="{ctrl_y + 18}" x2="{rx}" y2="{ry - R_BORDER}" '
            f'stroke="#4a5f6e" stroke-width="0.75" stroke-dasharray="4,5" opacity="0.6" />'
        )

    # ── AS regions ──
    as_labels = {64501: "AS 64501", 64502: "AS 64502", 64503: "AS 64503"}
    for asn, (cx, cy) in as_centers.items():
        rx, ry = cx - 115, cy - 105
        rw, rh = 230, 275
        svg.append(
            f'<rect x="{rx}" y="{ry}" width="{rw}" height="{rh}" rx="10" '
            f'fill="#c8dae5" fill-opacity="0.4" stroke="#a0b8c8" stroke-width="0.5" />'
            f'<text x="{cx}" y="{ry + 18}" text-anchor="middle" '
            f'font-size="15" fill="#5a7080" letter-spacing="0.1em" '
            f'font-style="italic">{as_labels[asn]}</text>'
        )

    # ── OSPF intra-AS links ──
    for a, b in intra_links:
        ax, ay = routers[a]
        bx, by = routers[b]
        faults = link_fault_list(a, b)
        fault_str = "|".join(faults)
        svg.append(
            f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" '
            f'stroke="#6b8399" stroke-width="1.5" class="topo-link" '
            f'data-link="{a}-{b}" data-faults="{fault_str}" />'
            f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" '
            f'stroke="transparent" stroke-width="16" class="topo-link-hit" '
            f'data-link="{a}-{b}" data-faults="{fault_str}" />'
        )

    # ── eBGP links ──
    for a, b in ebgp_links:
        ax, ay = routers[a]
        bx, by = routers[b]
        faults = link_fault_list(a, b)
        fault_str = "|".join(faults)
        if a == "r7" and b == "r1":
            mid_x = (ax + bx) / 2
            ctrl_arc_y = max(ay, by) + 140
            path = f"M {ax},{ay} Q {mid_x},{ctrl_arc_y} {bx},{by}"
            svg.append(
                f'<path d="{path}" fill="none" '
                f'stroke="#7a6b5c" stroke-width="1.2" stroke-dasharray="6,4" '
                f'class="topo-link topo-ebgp" data-link="{a}-{b}" data-faults="{fault_str}" />'
                f'<path d="{path}" fill="none" '
                f'stroke="transparent" stroke-width="16" class="topo-link-hit topo-ebgp" '
                f'data-link="{a}-{b}" data-faults="{fault_str}" />'
            )
        else:
            svg.append(
                f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" '
                f'stroke="#7a6b5c" stroke-width="1.2" stroke-dasharray="6,4" '
                f'class="topo-link topo-ebgp" data-link="{a}-{b}" data-faults="{fault_str}" />'
                f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" '
                f'stroke="transparent" stroke-width="16" class="topo-link-hit topo-ebgp" '
                f'data-link="{a}-{b}" data-faults="{fault_str}" />'
            )

    # ── Host links ──
    for h, r in host_links:
        hx, hy = hosts[h]
        rx, ry = routers[r]
        svg.append(
            f'<line x1="{hx}" y1="{hy}" x2="{rx}" y2="{ry}" '
            f'stroke="#8a9caa" stroke-width="0.8" />'
        )

    # ── Router nodes ──
    # All routers use the same icon: circle with 4-directional arrows
    # Border routers are larger and have a stronger stroke
    for rname, (rx, ry) in routers.items():
        faults = router_fault_list(rname)
        fault_str = "|".join(faults)
        is_border = rname in border_routers
        r = R_BORDER if is_border else R_INTERNAL
        fill = "#dce8f0" if is_border else "#e8eff5"
        stroke_c = "#2a3a4a" if is_border else "#4a6070"
        stroke_w = "1.8" if is_border else "1.2"
        icon_c = "#2a3a4a" if is_border else "#4a6070"

        svg.append(
            f'<circle cx="{rx}" cy="{ry}" r="{r}" fill="{fill}" '
            f'stroke="{stroke_c}" stroke-width="{stroke_w}" '
            f'class="topo-router" data-router="{rname}" data-faults="{fault_str}" />')

        # 4-directional arrow icon inside
        ar = int(r * 0.45)
        aw = "1.2" if is_border else "0.8"
        ah = 3 if is_border else 2
        svg.append(
            f'<g pointer-events="none" transform="translate({rx},{ry})">'
            f'<line x1="-{ar}" y1="0" x2="{ar}" y2="0" stroke="{icon_c}" stroke-width="{aw}"/>'
            f'<line x1="0" y1="-{ar}" x2="0" y2="{ar}" stroke="{icon_c}" stroke-width="{aw}"/>'
            f'<polygon points="{ar},0 {ar-ah},-{ah} {ar-ah},{ah}" fill="{icon_c}"/>'
            f'<polygon points="0,-{ar} -{ah},-{ar-ah} {ah},-{ar-ah}" fill="{icon_c}" transform="rotate(0)"/>'
            f'<polygon points="-{ar},0 -{ar-ah},{ah} -{ar-ah},-{ah}" fill="{icon_c}"/>'
            f'<polygon points="0,{ar} {ah},{ar-ah} -{ah},{ar-ah}" fill="{icon_c}"/>'
            f'</g>')

        # Label: elegant italic below
        label_y = ry + r + 15
        svg.append(
            f'<text x="{rx}" y="{label_y}" text-anchor="middle" '
            f'font-size="15" fill="#2d3748" font-style="italic">{rname}</text>')

    # ── Host nodes ──
    for hname, (hx, hy) in hosts.items():
        svg.append(
            f'<rect x="{hx - 9}" y="{hy - 6}" width="18" height="12" rx="2" '
            f'fill="#dae4ec" stroke="#6b8399" stroke-width="0.7" class="topo-host" data-host="{hname}" />'
            f'<line x1="{hx - 4}" y1="{hy + 6}" x2="{hx + 4}" y2="{hy + 6}" '
            f'stroke="#6b8399" stroke-width="0.6" pointer-events="none" />'
            f'<text x="{hx}" y="{hy + 22}" text-anchor="middle" '
            f'font-size="13" fill="#4a6070" font-style="italic">{hname}</text>'
        )

    svg.append('</svg>')
    svg_html = "\n".join(svg)

    def _lsvg(inner, w=30, h=20):
        return f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="vertical-align:middle;margin-right:4px">{inner}</svg>'

    border_icon = _lsvg(f'<circle cx="15" cy="10" r="8" fill="#dce8f0" stroke="#2a3a4a" stroke-width="1.4"/>'
                        f'<line x1="10" y1="10" x2="20" y2="10" stroke="#2a3a4a" stroke-width="0.9"/>'
                        f'<line x1="15" y1="5" x2="15" y2="15" stroke="#2a3a4a" stroke-width="0.9"/>')
    internal_icon = _lsvg(f'<circle cx="15" cy="10" r="6.5" fill="#e8eff5" stroke="#4a6070" stroke-width="1"/>'
                          f'<line x1="11" y1="10" x2="19" y2="10" stroke="#4a6070" stroke-width="0.6"/>'
                          f'<line x1="15" y1="6" x2="15" y2="14" stroke="#4a6070" stroke-width="0.6"/>')
    ebgp_icon = _lsvg(f'<line x1="2" y1="10" x2="28" y2="10" stroke="#7a6b5c" stroke-width="1.4" stroke-dasharray="6,4"/>')
    ospf_icon = _lsvg(f'<line x1="2" y1="10" x2="28" y2="10" stroke="#6b8399" stroke-width="1.8"/>')
    host_icon = _lsvg(f'<rect x="8" y="4" width="14" height="10" rx="2" fill="#dae4ec" stroke="#6b8399" stroke-width="0.7"/>'
                      f'<line x1="12" y1="14" x2="18" y2="14" stroke="#6b8399" stroke-width="0.6"/>')
    ctrl_icon = _lsvg(f'<rect x="3" y="3" width="24" height="14" rx="3" fill="#e4ecf1" stroke="#4a5f6e" stroke-width="0.8"/>', w=30, h=20)

    legend_items = [
        (border_icon, "border router",
         "A router at the edge of an autonomous system that peers with routers in other ASes via BGP. Handles inter-domain traffic and policy enforcement."),
        (internal_icon, "internal router",
         "A router inside an autonomous system that only participates in intra-domain routing (OSPF). Forwards traffic within the AS but has no external peering sessions."),
        (ebgp_icon, "eBGP",
         "External BGP — sessions between routers in different autonomous systems. Carries inter-domain routing information and enforces routing policy at AS boundaries."),
        (ospf_icon, "OSPF",
         "Open Shortest Path First — a link-state routing protocol used within an autonomous system. Each router floods link-state advertisements and computes shortest paths via Dijkstra's algorithm."),
        (host_icon, "host",
         "An end device (server, workstation, or VM) that generates and consumes network traffic. Connected to a single router and has no routing protocol participation."),
        (ctrl_icon, "controller",
         "The SDN controller — a centralized entity that programs forwarding rules into routers. In this environment, it represents the agent observing network state and issuing remediation actions."),
    ]

    legend_html = '<div class="topo-legend">'
    for icon, label, desc in legend_items:
        esc_desc = desc.replace("&", "&amp;").replace('"', "&quot;").replace("'", "&#39;").replace("<", "&lt;").replace(">", "&gt;")
        legend_html += f'<span class="topo-legend-item ntip" data-tip="{esc_desc}">{icon}{label}</span>'
    legend_html += '</div>'

    panel_html = '<div id="fault-panel" class="fault-panel"></div>'
    selection_html = '<div id="fault-selection" class="fault-selection"></div>'

    t_as = tip("autonomous systems",
               "Independent networks, each operated by a single organization, "
               "that exchange routing information with each other to form the global Internet.")
    t_ebgp = tip("eBGP",
                 "External BGP. Sessions between routers in different autonomous systems "
                 "that carry inter-domain routing information and enforce routing policy at AS boundaries.")
    t_ospf = tip("OSPF",
                 "Open Shortest Path First. A link-state routing protocol used within an "
                 "autonomous system where each router floods topology information and computes "
                 "shortest paths via Dijkstra's algorithm.")
    t_agent = tip("agent",
                  "An AI model that observes network telemetry, diagnoses faults, and "
                  "selects remediation actions to restore the network to a healthy state.")

    intro_html = (
        '<div class="pg-intro">'
        f'<p>The network below models three {t_as} connected in a ring via '
        f'{t_ebgp}, with {t_ospf} routing traffic within each AS. '
        f'A centralized controller observes the full topology and issues '
        f'remediation actions, the role an {t_agent} must learn to fill.</p>'
        '<p class="pg-cta">Hover over any router or link to see the faults that can be injected there, '
        'then click one to begin an episode.</p>'
        '</div>'
    )

    alert_html = '<div id="ep-alert" class="ep-alert"></div>'
    timeline_html = '<div id="ep-timeline" class="ep-timeline"></div>'
    actions_html = '<div id="ep-actions" class="ep-actions"></div>'

    return (
        '<div class="playground-page">'
        f'{intro_html}'
        f'{svg_html}'
        f'{legend_html}'
        f'{panel_html}'
        f'{selection_html}'
        f'{alert_html}'
        f'{timeline_html}'
        f'{actions_html}'
        '</div>'
    )


PLAYGROUND_JS = """
(function() {
    let selectedFault = null;
    let selectedComponent = null;
    let panelCloseTimer = null;
    let descTimer = null;

    const FAULT_DESC = {
        link_failure: `A link between two <span class="ntip" data-tip="Devices that forward packets between networks by examining destination addresses and consulting a routing table.">routers</span> goes completely down. All traffic on this path is dropped until the link is restored or traffic reroutes.`,
        latency_spike: `Round-trip delay on a link jumps from normal (~1–2ms) to hundreds of milliseconds. Caused by congestion, buffer bloat, or faulty hardware. Triggers <span class="ntip" data-tip="Service Level Agreement — a contract specifying performance thresholds (latency, uptime, packet loss) that the network must meet.">SLA</span> breaches.`,
        packet_loss: `A percentage of packets traversing a link are silently dropped. Causes <span class="ntip" data-tip="When a TCP sender doesn't receive an acknowledgment in time, it resends the packet. High retransmission rates degrade throughput.">TCP retransmissions</span> and throughput degradation.`,
        packet_corruption: `Bit errors are introduced into packets in transit, causing checksum failures. The receiving end drops corrupted packets, leading to intermittent connectivity.`,
        packet_duplication: `Each packet crossing the link is copied, doubling observed traffic. Causes duplicate <span class="ntip" data-tip="Acknowledgment — a TCP segment confirming receipt of data. Duplicate ACKs signal possible packet loss or reordering.">ACKs</span> and confuses higher-layer protocols.`,
        packet_reordering: `Packets arrive at the destination in a different order than sent. <span class="ntip" data-tip="Transmission Control Protocol — a reliable, connection-oriented transport protocol that guarantees in-order delivery via sequence numbers, acknowledgments, and retransmissions.">TCP</span> interprets this as loss and triggers <span class="ntip" data-tip="A TCP recovery mechanism where the sender retransmits after receiving three duplicate ACKs, without waiting for a timeout.">fast retransmits</span>, degrading throughput.`,
        interface_flapping: `A network interface rapidly alternates between up and down states, causing routing protocol adjacencies to cycle and route table instability.`,
        ospf_cost_change: `The <span class="ntip" data-tip="Open Shortest Path First — a link-state routing protocol that computes shortest paths within an autonomous system using Dijkstra's algorithm.">OSPF</span> metric on a link is altered, causing traffic to shift to a different path. Can lead to unexpected congestion on the new path.`,
        ospf_timer_mismatch: `<span class="ntip" data-tip="Open Shortest Path First — a link-state routing protocol that computes shortest paths within an autonomous system using Dijkstra's algorithm.">OSPF</span> hello/dead timers on two sides of a link don't match, preventing stable adjacency formation. The neighbors repeatedly discover and lose each other.`,
        ospf_mtu_mismatch: `Mismatched <span class="ntip" data-tip="Maximum Transmission Unit — the largest packet size (in bytes) that a network interface can transmit without fragmentation.">MTU</span> values prevent <span class="ntip" data-tip="Open Shortest Path First — a link-state routing protocol that computes shortest paths within an autonomous system using Dijkstra's algorithm.">OSPF</span> database exchange from completing. Adjacency gets stuck in ExStart/Exchange state.`,
        ospf_area_mismatch: `Two <span class="ntip" data-tip="Open Shortest Path First — a link-state routing protocol that computes shortest paths within an autonomous system using Dijkstra's algorithm.">OSPF</span> neighbors are configured in different <span class="ntip" data-tip="OSPF divides a network into areas to limit the scope of link-state flooding. Area 0 is the backbone; all other areas must connect to it.">areas</span>, so they refuse to form an adjacency. Connected subnets become unreachable.`,
        ospf_daemon_kill: `The <span class="ntip" data-tip="Open Shortest Path First — a link-state routing protocol that computes shortest paths within an autonomous system using Dijkstra's algorithm.">OSPF</span> routing process on a router is terminated. All adjacencies drop and the router's subnets become unreachable until the daemon restarts.`,
        bgp_session_kill: `The <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> daemon on a border router is killed. Peering sessions go down and inter-AS prefixes are withdrawn.`,
        bgp_route_withdrawal: `A <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> speaker stops advertising certain prefixes, making those destinations unreachable from peers.`,
        bgp_blackhole: `A static route to <span class="ntip" data-tip="A virtual interface that silently discards all packets sent to it. Used intentionally for route summarization, or can appear as a misconfiguration.">Null0</span> is injected for a prefix, silently dropping all matching traffic while the route appears valid in the routing table.`,
        bgp_hijack: `A router advertises a more-specific prefix that it doesn't legitimately own, diverting traffic away from the real origin. A <span class="ntip" data-tip="Resource Public Key Infrastructure — a cryptographic framework that validates the origin AS of BGP route announcements.">RPKI</span> violation.`,
        bgp_local_pref: `<span class="ntip" data-tip="A BGP attribute used within an AS to prefer one exit point over another. Higher local preference wins.">Local preference</span> is modified on a border router, changing which exit point the AS uses for certain destinations.`,
        bgp_prepend: `Extra <span class="ntip" data-tip="AS path prepending adds duplicate copies of an AS number to the BGP path, making the route appear longer and less preferred to peers.">AS-path prepends</span> are added to outbound advertisements, making the AS less preferred for inbound traffic from peers.`,
        bgp_community: `<span class="ntip" data-tip="Tags attached to BGP routes that signal routing policy intent (e.g., no-export, no-advertise, or custom actions at upstream providers).">Community</span> attributes are added to <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> routes, potentially triggering unexpected filtering or traffic engineering actions at peers.`,
        bgp_prefix_filter: `A prefix filter is applied to a <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> session, silently blocking certain route advertisements. Dependent routes disappear from the <span class="ntip" data-tip="Forwarding Information Base — the table the router's data plane consults to make per-packet forwarding decisions.">FIB</span>.`,
        bgp_session_flood: `A large number of bogus prefixes are injected into a <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> session, growing the <span class="ntip" data-tip="Routing Information Base — the full set of routes learned from all protocols before best-path selection.">RIB</span> and consuming memory. <span class="ntip" data-tip="Forwarding Information Base — the table the router's data plane consults to make per-packet forwarding decisions.">FIB</span> convergence slows.`,
        bgp_route_leak: `Routes learned from one peer are re-advertised to another in violation of routing policy, causing traffic to transit an unintended path.`,
        selective_drop_bgp: `An <span class="ntip" data-tip="A firewall rule that examines packet headers and selectively drops traffic matching certain criteria (protocol, port, source/destination).">iptables rule</span> drops only <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> (<span class="ntip" data-tip="Transmission Control Protocol — a reliable, connection-oriented transport protocol that guarantees in-order delivery via sequence numbers, acknowledgments, and retransmissions.">TCP</span> port 179) traffic on a link while allowing all other protocols through.`,
        bandwidth_throttle: `Link throughput is artificially capped below its physical capacity using <span class="ntip" data-tip="Traffic Control — a Linux kernel subsystem for queuing, shaping, and policing network traffic on interfaces.">tc</span> rate limiting. Traffic that exceeds the cap is dropped.`,
        bandwidth_saturation: `A link is flooded with traffic to >95% utilization, causing queue drops and high latency for legitimate traffic sharing the link.`,
        unidirectional_failure: `A link works in one direction but not the other. Packets from A reach B, but B's replies to A are dropped. Causes asymmetric routing failures.`,
        routing_loop: `Conflicting static routes create a cycle where packets bounce between routers, decrementing <span class="ntip" data-tip="Time to Live — a counter in each packet that decrements at every hop. When it reaches zero, the packet is discarded to prevent infinite loops.">TTL</span> until they are discarded.`,
        cpu_exhaustion: `A process consumes all CPU on a router, making the <span class="ntip" data-tip="The layer that runs routing protocols (OSPF, BGP), builds routing tables, and makes forwarding decisions. Operates in software on the router CPU.">control plane</span> unresponsive. <span class="ntip" data-tip="Simple Network Management Protocol — used to monitor and manage network devices by polling counters and receiving traps.">SNMP</span> responses slow and routing protocol keepalives may time out.`,
        control_plane_isolation: `An <span class="ntip" data-tip="A firewall rule that examines packet headers and selectively drops traffic matching certain criteria (protocol, port, source/destination).">iptables rule</span> blocks all <span class="ntip" data-tip="The layer that runs routing protocols (OSPF, BGP), builds routing tables, and makes forwarding decisions. Operates in software on the router CPU.">control-plane</span> traffic (routing protocols, management) on a router while the <span class="ntip" data-tip="The forwarding engine that moves packets based on the existing FIB. It continues working with stale routes even when the control plane is down.">data plane</span> continues forwarding with stale routes.`,
        redistribution_loop: `Routes redistributed between <span class="ntip" data-tip="Open Shortest Path First — a link-state routing protocol that computes shortest paths within an autonomous system using Dijkstra's algorithm.">OSPF</span> and <span class="ntip" data-tip="Border Gateway Protocol — the protocol that exchanges routing information between autonomous systems, enabling Internet-wide reachability.">BGP</span> create a feedback loop, causing the route table to oscillate and grow uncontrollably.`,
        jitter: `Packet delay varies unpredictably on a link. Mean latency is stable but variance is high, degrading real-time applications like <span class="ntip" data-tip="Voice over IP — real-time voice communication over packet networks. Highly sensitive to jitter and packet loss.">VoIP</span>.`,
        network_partition: `Multiple links fail simultaneously, completely severing connectivity between network segments. No path exists between the partitioned halves.`,
        silent_blackhole_aggregate: `An aggregate route exists in the routing table, but the more-specific component routes are missing. Traffic matching only the aggregate is silently dropped.`,
        stale_routes_after_crash: `A router restarts after a crash but its neighbors still hold old adjacency state. The result is stale routes that don't reflect current topology.`,
        multi_fault_easy: `Two independent faults occur simultaneously. Each is individually straightforward, but their concurrent symptoms can confuse triage.`,
        multi_fault_hard: `Two complex faults interact, producing symptoms that don't cleanly map to either fault alone. Requires systematic isolation.`,
        cascading_failure: `An initial fault triggers secondary failures — for example, a link failure causes traffic to reroute, overloading another link, which then also fails.`,
        red_herring_cpu: `High CPU on a router coincides with a connectivity fault elsewhere. The CPU issue is a distraction — the real problem is on a different component.`,
        red_herring_flap: `An interface is flapping on one link while the actual throughput degradation is caused by a fault on a different link. Two independent issues.`,
        triple_fault: `Three concurrent faults across different layers or components. All three must be identified and resolved to restore full service.`,
        cross_layer_fault: `Faults span both the <span class="ntip" data-tip="The layer that runs routing protocols (OSPF, BGP), builds routing tables, and makes forwarding decisions. Operates in software on the router CPU.">control plane</span> and <span class="ntip" data-tip="The layer that actually forwards packets hop-by-hop based on the FIB. Operates at line rate, often in hardware (ASICs).">data plane</span> simultaneously, producing symptoms that can't be explained by either layer alone.`,
        cascading_reveal: `Fixing the first visible fault reveals a second, hidden fault underneath. The full scope of the incident only becomes clear after the initial remediation.`
    };

    function cancelPanelClose() { clearTimeout(panelCloseTimer); }

    function hideDesc() {
        clearTimeout(descTimer);
        const d = document.getElementById('fault-desc');
        if (d) d.style.display = 'none';
    }

    function schedulePanelClose() {
        cancelPanelClose();
        panelCloseTimer = setTimeout(() => {
            const panel = document.getElementById('fault-panel');
            const desc = document.getElementById('fault-desc');
            if (panel && !panel.matches(':hover') && !(desc && desc.matches(':hover'))) {
                panel.style.display = 'none';
                hideDesc();
            }
        }, 250);
    }

    function showDesc(item) {
        clearTimeout(descTimer);
        const fault = item.dataset.fault;
        const text = FAULT_DESC[fault];
        if (!text) { hideDesc(); return; }

        let desc = document.getElementById('fault-desc');
        if (!desc) {
            desc = document.createElement('div');
            desc.id = 'fault-desc';
            desc.className = 'fault-desc';
            document.body.appendChild(desc);
            desc.addEventListener('mouseenter', () => { clearTimeout(descTimer); cancelPanelClose(); });
            desc.addEventListener('mouseleave', () => { schedulePanelClose(); });
        }

        desc.innerHTML = text;
        desc.style.display = 'block';

        // bind nested tooltips inside the description
        if (typeof ntipBind === 'function') ntipBind(desc);

        const panel = document.getElementById('fault-panel');
        if (!panel) return;
        const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
        const pr = panel.getBoundingClientRect();
        const ir = item.getBoundingClientRect();

        let left = pr.right / z + 6;
        let top = ir.top / z;

        if (left + 260 > window.innerWidth / z) {
            left = pr.left / z - 266;
        }
        desc.style.left = left + 'px';
        desc.style.top = top + 'px';
        requestAnimationFrame(() => {
            const dr = desc.getBoundingClientRect();
            if (dr.bottom / z > window.innerHeight / z - 10) {
                desc.style.top = (window.innerHeight / z - dr.height / z - 10) + 'px';
            }
        });
    }

    function showPanel(el, x, y) {
        cancelPanelClose();
        hideDesc();
        const panel = document.getElementById('fault-panel');
        if (!panel) return;
        const faults = (el.dataset.faults || '').split('|').filter(Boolean);
        const component = el.dataset.router || el.dataset.link || el.dataset.host || '';
        if (faults.length === 0) { panel.style.display = 'none'; return; }

        const label = el.dataset.router ? 'Router ' + component :
                      el.dataset.link ? 'Link ' + component : 'Host ' + component;
        const items = faults.map(f => {
            const name = f.replace(/_/g, ' ');
            return '<div class="fault-item" data-fault="' + f + '" data-component="' + component + '">' + name + '</div>';
        }).join('');

        panel.innerHTML = '<div class="fault-panel-title">' + label + '</div>' + items;
        panel.style.display = 'block';

        const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
        const svgRect = el.closest('svg').getBoundingClientRect();
        let left = (svgRect.left + x + 10) / z;
        let top = (svgRect.top + y + 10) / z;
        const winW = window.innerWidth / z, winH = window.innerHeight / z;
        if (left + 260 > winW) left = left - 280;
        const panelH = panel.offsetHeight;
        if (top + panelH > winH) top = top - panelH - 20;
        panel.style.left = left + 'px';
        panel.style.top = top + 'px';

        panel.querySelectorAll('.fault-item').forEach(item => {
            item.addEventListener('mouseenter', () => showDesc(item));
            item.addEventListener('mouseleave', () => {
                descTimer = setTimeout(hideDesc, 200);
            });
            item.addEventListener('click', () => {
                selectedFault = item.dataset.fault;
                selectedComponent = item.dataset.component;
                const sel = document.getElementById('fault-selection');
                if (sel) {
                    sel.innerHTML = '<span class="sel-label">Selected:</span> ' +
                        '<span class="sel-fault">' + selectedFault.replace(/_/g, ' ') + '</span>' +
                        ' <span class="sel-on">on</span> ' +
                        '<span class="sel-component">' + selectedComponent + '</span>';
                    sel.style.display = 'block';
                }
                panel.style.display = 'none';
                hideDesc();
                document.querySelectorAll('.topo-selected').forEach(e => e.classList.remove('topo-selected'));
                el.classList.add('topo-selected');
                if (el.classList.contains('topo-link-hit') && el.previousElementSibling) {
                    el.previousElementSibling.classList.add('topo-selected');
                }
                if (typeof showEpAlert === 'function') showEpAlert(selectedFault, selectedComponent);
            });
        });
    }

    function bindTopo(root) {
        // Panel hover keeps it open
        const panel = document.getElementById('fault-panel');
        if (panel && !panel.dataset.tbound) {
            panel.dataset.tbound = '1';
            panel.addEventListener('mouseenter', cancelPanelClose);
            panel.addEventListener('mouseleave', schedulePanelClose);
        }

        root.querySelectorAll('.topo-router:not([data-tbound])').forEach(el => {
            el.setAttribute('data-tbound', '1');
            el.addEventListener('mouseenter', (e) => {
                const svg = el.closest('svg').getBoundingClientRect();
                showPanel(el, e.clientX - svg.left, e.clientY - svg.top);
            });
            el.addEventListener('mouseleave', schedulePanelClose);
        });
        root.querySelectorAll('.topo-link-hit:not([data-tbound])').forEach(el => {
            el.setAttribute('data-tbound', '1');
            el.addEventListener('mouseenter', (e) => {
                const svg = el.closest('svg').getBoundingClientRect();
                showPanel(el, e.clientX - svg.left, e.clientY - svg.top);
                const vis = el.previousElementSibling;
                if (vis) {
                    vis.setAttribute('stroke-width', '4');
                    vis.style.filter = 'drop-shadow(0 0 4px rgba(42,58,74,0.35))';
                }
            });
            el.addEventListener('mouseleave', (e) => {
                const vis = el.previousElementSibling;
                if (vis && !vis.classList.contains('topo-selected')) {
                    const w = vis.classList.contains('topo-ebgp') ? '1.2' : '1.5';
                    vis.setAttribute('stroke-width', w);
                    vis.style.filter = '';
                }
                schedulePanelClose();
            });
        });
    }

    const obs = new MutationObserver(() => bindTopo(document.body));
    obs.observe(document.body, {childList: true, subtree: true});
    bindTopo(document.body);
})();
"""

# Build alert lookup from server templates
import json as _json, random as _random, sys as _sys
_sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from server.scenarios import ALERT_TEMPLATES, DEFAULT_ALERT

def _build_alert_js():
    """Generate JS object mapping fault_type -> alert template with placeholders filled."""
    alerts = {}
    for ft, tpl in ALERT_TEMPLATES.items():
        _random.seed(42)
        fillers = {
            "{{id}}": str(_random.randint(10000, 99999)),
            "{{ts}}": f"0{_random.randint(0,9)}:{_random.randint(10,59)}:{_random.randint(10,59)} UTC",
            "{{dur}}": str(_random.randint(2, 45)),
            "{{lat}}": str(_random.choice([150, 200, 350, 500, 800])),
            "{{retrans}}": str(_random.choice([3, 5, 8, 12])),
            "{{errs}}": str(_random.choice([47, 120, 380, 1200])),
            "{{count}}": str(_random.choice([50, 120, 500, 2000])),
            "{{window}}": str(_random.choice([5, 10, 15])),
            "{{days}}": str(_random.randint(14, 90)),
            "{{jitter}}": str(_random.choice([15, 30, 50, 80])),
        }
        filled = tpl
        for ph, val in fillers.items():
            filled = filled.replace(ph, val)
        alerts[ft] = filled
    alerts["_default"] = DEFAULT_ALERT
    return _json.dumps(alerts)

import base64 as _b64
_ALERT_B64 = _b64.b64encode(_build_alert_js().encode()).decode()

EPISODE_JS = """
(function() {
    const ALERT_TEMPLATES = JSON.parse(atob('""" + _ALERT_B64 + """'));

    const ROUTERS = ['r1','r2','r3','r4','r5','r6','r7','r8','r9'];
    const HOSTS = ['h1','h2','h3','h4','h5','h6'];
    const BORDER = ['r1','r4','r7'];
    const DAEMONS = ['ospfd','bgpd','zebra'];

    const ACTIONS = {
        investigate: [
            {cmd: 'query_routing', label: 'query routing', tip: 'Show the routing table (OSPF, BGP, static routes) on a specific router.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'query_traffic', label: 'query traffic', tip: 'Show interface counters, throughput, and error rates across all routers.', params: []},
            {cmd: 'query_device', label: 'query device', tip: 'Show CPU, memory, uptime, and process state on a specific router.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'query_events', label: 'query events', tip: 'Show recent log events: adjacency changes, link flaps, protocol errors.', params: []},
            {cmd: 'query_topology', label: 'query topology', tip: 'Show the current link states and OSPF/BGP adjacency map.', params: []},
            {cmd: 'traceroute', label: 'traceroute', tip: 'Trace the packet path between two hosts, showing each hop and latency.', params: [{name:'src',type:'select',opts:'hosts'},{name:'dst',type:'select',opts:'hosts'}]},
            {cmd: 'ping', label: 'ping', tip: 'Test reachability between two hosts and measure round-trip time.', params: [{name:'src',type:'select',opts:'hosts'},{name:'dst',type:'select',opts:'hosts'}]},
        ],
        diagnose: [
            {cmd: 'diagnose', label: 'diagnose', tip: 'Declare what you believe the fault is, where it is, and why. Earns reward if correct.', params: [
                {name:'fault_type',type:'select',opts:'faults'},
                {name:'component',type:'text',placeholder:'e.g. r1-r4 or r3'},
                {name:'explanation',type:'text',placeholder:'brief explanation'},
            ]},
        ],
        remediate: [
            {cmd: 'restore_link', label: 'restore link', tip: 'Bring both interfaces of a downed link back up.', params: [{name:'router1',type:'select',opts:'routers'},{name:'router2',type:'select',opts:'routers'}]},
            {cmd: 'restart_daemon', label: 'restart daemon', tip: 'Restart a routing daemon (ospfd, bgpd, zebra) on a router.', params: [{name:'router',type:'select',opts:'routers'},{name:'daemon',type:'select',opts:'daemons'}]},
            {cmd: 'adjust_cost', label: 'adjust cost', tip: 'Change the OSPF cost on a specific interface to alter path preference.', params: [{name:'router',type:'select',opts:'routers'},{name:'interface',type:'text',placeholder:'e.g. r1-eth0'},{name:'cost',type:'text',placeholder:'10'}]},
            {cmd: 'remove_tc', label: 'remove tc', tip: 'Remove traffic control (tc) rules from an interface, clearing any shaping or impairment.', params: [{name:'router',type:'select',opts:'routers'},{name:'interface',type:'text',placeholder:'e.g. r1-eth0'}]},
            {cmd: 'remove_iptables', label: 'remove iptables', tip: 'Flush all iptables rules on a router, removing any packet filters or drops.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'restore_mtu', label: 'restore mtu', tip: 'Reset the MTU on an interface back to the default 1500 bytes.', params: [{name:'router',type:'select',opts:'routers'},{name:'interface',type:'text',placeholder:'e.g. r1-eth0'}]},
            {cmd: 'restore_ospf_timers', label: 'restore ospf timers', tip: 'Reset OSPF hello/dead timers to defaults on an interface.', params: [{name:'router',type:'select',opts:'routers'},{name:'interface',type:'text',placeholder:'e.g. r1-eth0'}]},
            {cmd: 'restore_ospf_area', label: 'restore ospf area', tip: 'Fix OSPF area configuration on an interface back to the correct area.', params: [{name:'router',type:'select',opts:'routers'},{name:'interface',type:'text',placeholder:'e.g. r1-eth0'}]},
            {cmd: 'remove_route', label: 'remove route', tip: 'Remove injected static or blackhole routes from a router.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'remove_bgp_config', label: 'remove bgp config', tip: 'Remove injected BGP configuration (local-pref, prepend, community, filters).', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'kill_traffic', label: 'kill traffic', tip: 'Stop any traffic generation processes flooding a router.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'remove_cpu_hog', label: 'remove cpu hog', tip: 'Kill the process consuming excessive CPU on a router.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'stop_flapping', label: 'stop flapping', tip: 'Stop the process that is cycling an interface up and down.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'remove_bgp_flood', label: 'remove bgp flood', tip: 'Remove bogus BGP prefix advertisements flooding the RIB.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'restore_drain', label: 'restore drain', tip: 'Undo a traffic drain by restoring normal forwarding on a router.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'restore_all_intfs', label: 'restore all intfs', tip: 'Bring all interfaces on a router back up.', params: [{name:'router',type:'select',opts:'routers'}]},
            {cmd: 'noop', label: 'noop', tip: 'Do nothing this step. Useful if you believe no action is needed.', params: []},
        ],
        confirm: [
            {cmd: 'confirm_fix', label: 'confirm fix', tip: 'End the episode and verify whether the network is healthy. Earns reward if all faults are resolved.', params: []},
        ],
    };

    const ALL_FAULTS = [
        'link_failure','latency_spike','packet_loss','packet_corruption','packet_duplication',
        'packet_reordering','interface_flapping','ospf_cost_change','ospf_timer_mismatch',
        'ospf_mtu_mismatch','ospf_area_mismatch','ospf_daemon_kill','bgp_session_kill',
        'bgp_route_withdrawal','bgp_blackhole','bgp_hijack','bgp_local_pref','bgp_prepend',
        'bgp_community','bgp_prefix_filter','bgp_session_flood','bgp_route_leak',
        'selective_drop_bgp','bandwidth_throttle','bandwidth_saturation','unidirectional_failure',
        'routing_loop','cpu_exhaustion','control_plane_isolation','redistribution_loop','jitter',
        'network_partition','silent_blackhole_aggregate','stale_routes_after_crash',
    ];

    let currentFault = null;
    let currentComponent = null;
    let stepCount = 0;

    function regionFromComponent(comp) {
        const AS_MAP = {r1:64501,r2:64501,r3:64501,r4:64502,r5:64502,r6:64502,r7:64503,r8:64503,r9:64503};
        const parts = comp.replace('-',' ').split(/\\s+/).filter(p => p.match(/^r\\d/));
        const asns = [...new Set(parts.map(r => AS_MAP[r]).filter(Boolean))];
        if (asns.length === 0) return 'the network';
        if (asns.length === 1) return 'the AS ' + asns[0] + ' region';
        return 'the AS boundary (' + asns.sort().join('/') + ')';
    }

    function getAlert(fault, component) {
        let tpl = ALERT_TEMPLATES[fault] || ALERT_TEMPLATES['_default'];
        const region = regionFromComponent(component);
        return tpl.replace(/\\{region\\}/g, region);
    }

    function makeSelect(name, optsKey) {
        const map = {routers: ROUTERS, hosts: HOSTS, daemons: DAEMONS, faults: ALL_FAULTS};
        const opts = map[optsKey] || [];
        let html = '<select class="ep-select" data-param="' + name + '">';
        html += '<option value="">' + name + '</option>';
        opts.forEach(o => { html += '<option value="' + o + '">' + o.replace(/_/g,' ') + '</option>'; });
        html += '</select>';
        return html;
    }

    function makeInput(name, placeholder) {
        return '<input type="text" class="ep-input" data-param="' + name + '" placeholder="' + placeholder + '">';
    }

    window.showEpAlert = function(fault, component) {
        currentFault = fault;
        currentComponent = component;
        stepCount = 0;

        const alertEl = document.getElementById('ep-alert');
        const actionsEl = document.getElementById('ep-actions');
        const timelineEl = document.getElementById('ep-timeline');
        if (!alertEl) return;

        actionsEl.innerHTML = '';
        actionsEl.style.display = 'none';
        timelineEl.innerHTML = '';
        timelineEl.style.display = 'none';

        const alertText = getAlert(fault, component);
        alertEl.innerHTML =
            '<div class="ep-alert-header">Incoming Alert</div>' +
            '<pre class="ep-alert-text">' + alertText + '</pre>' +
            '<div class="ep-alert-meta">' +
                '<span class="ep-alert-fault">' + fault.replace(/_/g,' ') + '</span> on <span class="ep-alert-comp">' + component + '</span>' +
            '</div>' +
            '<button class="ep-start-btn" onclick="startEpisode()">Start Episode</button>';
        alertEl.style.display = 'block';
        alertEl.classList.remove('ep-fade-in');
        void alertEl.offsetWidth;
        alertEl.classList.add('ep-fade-in');
        alertEl.scrollIntoView({behavior: 'smooth', block: 'center'});
    };

    let guidedSteps = [];
    let guidedIndex = 0;
    let guidedMode = false;

    window.startEpisode = async function() {
        const btn = document.querySelector('.ep-start-btn');
        if (btn) { btn.disabled = true; btn.textContent = 'connecting to simulator...'; }

        // Call simulator API
        let apiResult = null;
        if (window.netopsAPI) {
            apiResult = await window.netopsAPI.startEpisode(currentFault, currentComponent);
            if (apiResult.observation) {
                const timelineEl = document.getElementById('ep-timeline');
                timelineEl.style.display = 'block';
                timelineEl.innerHTML = '<div class="ep-tl-entry ep-fade-in">' +
                    '<div class="ep-tl-step">Environment initialized</div>' +
                    '<div class="ep-tl-obs">' + apiResult.observation.replace(/\\x3c/g,'&amp;lt;').replace(/\\n/g,'\\x3cbr>') + '</div>' +
                    '</div>';
            }
            guidedSteps = (apiResult.meta && apiResult.meta.guided_steps) || [];
            guidedIndex = 0;
        }
        if (btn) { btn.textContent = 'episode in progress'; }

        const actionsEl = document.getElementById('ep-actions');
        actionsEl.style.display = 'block';
        actionsEl.classList.remove('ep-fade-in');
        void actionsEl.offsetWidth;
        actionsEl.classList.add('ep-fade-in');

        // Guided mode checkbox
        let html = '<div class="ep-guided-toggle">' +
            '<label class="ep-guided-label">' +
            '<input type="checkbox" id="ep-guided-check" onchange="toggleGuidedMode(this.checked)"> ' +
            'Walk me through the correct sequence</label>' +
            '<span class="ep-guided-note">For human players only. Agent models do not receive this.</span>' +
            '</div>';

        const groups = [
            {key:'investigate', label:'Investigate'},
            {key:'diagnose', label:'Diagnose'},
            {key:'remediate', label:'Remediate'},
            {key:'confirm', label:'Confirm'},
        ];
        groups.forEach(g => {
            html += '<div class="ep-group" data-group="' + g.key + '"><div class="ep-group-label">' + g.label + '</div><div class="ep-group-btns">';
            ACTIONS[g.key].forEach(a => {
                const esc = a.tip.replace(/&/g,'&amp;').replace(/"/g,'&quot;');
                html += '<span class="ntip ep-action-btn" data-tip="' + esc + '" data-cmd="' + a.cmd + '">' + a.label + '</span>';
            });
            html += '</div><div class="ep-group-form"></div></div>';
        });
        actionsEl.innerHTML = html;

        const timelineEl = document.getElementById('ep-timeline');
        timelineEl.style.display = 'block';
        if (!timelineEl.innerHTML) timelineEl.innerHTML = '';

        if (typeof ntipBind === 'function') ntipBind(actionsEl);

        actionsEl.querySelectorAll('.ep-action-btn').forEach(btn => {
            btn.addEventListener('click', (e) => { e.stopPropagation(); handleActionClick(btn); });
        });

        actionsEl.scrollIntoView({behavior: 'smooth', block: 'start'});
    };

    window.toggleGuidedMode = function(checked) {
        guidedMode = checked;
        const actionsEl = document.getElementById('ep-actions');
        if (!actionsEl) return;

        // Clear any open param forms
        actionsEl.querySelectorAll('.ep-group-form').forEach(f => { f.innerHTML = ''; });

        if (checked && guidedSteps.length > 0) {
            // Hide all regular buttons, show guided sequence
            actionsEl.querySelectorAll('.ep-group').forEach(g => { g.style.display = 'none'; });
            // Remove old guided container
            let gc = actionsEl.querySelector('.ep-guided-seq');
            if (gc) gc.remove();
            gc = document.createElement('div');
            gc.className = 'ep-guided-seq ep-fade-in';
            showNextGuidedStep(gc);
            actionsEl.appendChild(gc);
        } else {
            // Show regular buttons, remove guided sequence
            actionsEl.querySelectorAll('.ep-group').forEach(g => { g.style.display = ''; });
            const gc = actionsEl.querySelector('.ep-guided-seq');
            if (gc) gc.remove();
        }
    };

    function showNextGuidedStep(container) {
        if (guidedIndex >= guidedSteps.length) {
            container.innerHTML = '<div class="ep-guided-done">Guided sequence complete.</div>';
            return;
        }
        const step = guidedSteps[guidedIndex];
        const argsStr = Object.entries(step.args || {}).map(([k,v]) => k + '=' + v).join(', ');
        const stepNum = guidedIndex + 1;
        const total = guidedSteps.length;

        container.innerHTML =
            '<div class="ep-guided-header">Step ' + stepNum + ' of ' + total + '</div>' +
            '<div class="ep-guided-action" onclick="executeGuidedStep()">' +
            '<span class="ep-guided-cmd">' + step.action.replace(/_/g,' ') + '</span>' +
            (argsStr ? '<span class="ep-guided-args">' + argsStr + '</span>' : '') +
            '</div>';
    }

    window.executeGuidedStep = async function() {
        if (guidedIndex >= guidedSteps.length) return;
        const step = guidedSteps[guidedIndex];
        guidedIndex++;
        await submitAction(step.action, step.args || {});

        const gc = document.querySelector('.ep-guided-seq');
        if (gc) showNextGuidedStep(gc);
    };

    function handleActionClick(btn) {
        if (guidedMode) return; // ignore free clicks in guided mode
        const cmd = btn.dataset.cmd;
        let actionDef = null;
        Object.values(ACTIONS).forEach(group => {
            group.forEach(a => { if (a.cmd === cmd) actionDef = a; });
        });
        if (!actionDef) return;

        // Clear all form containers
        document.querySelectorAll('.ep-group-form').forEach(f => { f.innerHTML = ''; });

        // Highlight active button
        document.querySelectorAll('.ep-action-btn').forEach(b => b.classList.remove('ep-action-active'));
        btn.classList.add('ep-action-active');

        if (actionDef.params.length === 0) {
            submitAction(cmd, {});
            return;
        }

        // Find this button's group form container
        const group = btn.closest('.ep-group');
        const formContainer = group ? group.querySelector('.ep-group-form') : null;
        if (!formContainer) return;

        let formHtml = '<div class="ep-param-form">';
        actionDef.params.forEach(p => {
            formHtml += '<div class="ep-param-field">';
            formHtml += '<label class="ep-param-label">' + p.name.replace(/_/g,' ') + '</label>';
            if (p.type === 'select') {
                formHtml += makeSelect(p.name, p.opts);
            } else {
                formHtml += makeInput(p.name, p.placeholder);
            }
            formHtml += '</div>';
        });

        if (cmd === 'diagnose') {
            formHtml += '<div class="ep-hints">' +
                '<details><summary>Show hints</summary>' +
                '<p>Fault: <strong>' + currentFault.replace(/_/g,' ') + '</strong></p>' +
                '<p>Component: <strong>' + currentComponent + '</strong></p>' +
                '</details></div>';
        }

        formHtml += '<span class="ep-submit-btn" onclick="submitParamForm(this)">submit</span>';
        formHtml += '</div>';

        formContainer.innerHTML = formHtml;
    }

    window.submitParamForm = async function(submitBtn) {
        const form = submitBtn.closest('.ep-param-form');
        const activeBtn = document.querySelector('.ep-action-active');
        const cmd = activeBtn ? activeBtn.dataset.cmd : '';
        const args = {};
        form.querySelectorAll('[data-param]').forEach(el => {
            const val = el.value.trim();
            if (val) args[el.dataset.param] = val;
        });
        const container = form.parentElement;
        if (container) container.innerHTML = '';
        submitAction(cmd, args);
    };

    async function submitAction(cmd, args) {
        stepCount++;
        const timelineEl = document.getElementById('ep-timeline');

        const argsStr = Object.keys(args).length > 0
            ? Object.entries(args).map(([k,v]) => k + '=' + v).join(', ')
            : '';

        // Add entry with loading state
        const entryId = 'ep-step-' + stepCount;
        let entryHtml = '<div class="ep-tl-entry ep-fade-in" id="' + entryId + '">' +
            '<div class="ep-tl-step">Step ' + stepCount + '</div>' +
            '<div class="ep-tl-action">' + cmd.replace(/_/g,' ') +
            (argsStr ? ' <span class="ep-tl-args">(' + argsStr + ')</span>' : '') +
            '</div>' +
            '<div class="ep-tl-obs" id="' + entryId + '-obs"><em>running...</em></div>' +
            '</div>';

        timelineEl.insertAdjacentHTML('beforeend', entryHtml);

        // Deactivate button
        document.querySelectorAll('.ep-action-btn').forEach(b => b.classList.remove('ep-action-active'));

        // Call simulator API
        let obsText = 'No simulator connected.';
        let meta = {};
        if (window.netopsAPI) {
            const result = await window.netopsAPI.stepEpisode(cmd, args);
            obsText = result.observation || 'No output.';
            meta = result.meta || {};
        }

        // Render observation
        const obsEl = document.getElementById(entryId + '-obs');
        if (obsEl) {
            obsEl.innerHTML = obsText.replace(/\\x3c/g,'&amp;lt;').replace(/\\n/g,'\\x3cbr>');
        }

        // Add reward as separate timeline entry
        if (meta.reward !== undefined) {
            const r = parseFloat(meta.reward);
            const color = r > 0 ? '#3d6b4f' : r < 0 ? '#8b3a3a' : '#718096';
            const sign = r > 0 ? '+' : '';
            timelineEl.insertAdjacentHTML('beforeend',
                '\\x3cdiv class="ep-tl-entry ep-tl-reward-entry ep-fade-in">' +
                '\\x3cdiv class="ep-tl-step" style="color:' + color + '">' +
                sign + r.toFixed(3) + ' reward\\x3c/div>' +
                '\\x3c/div>');
        }

        // Handle episode end
        if (meta.done || cmd === 'confirm_fix') {
            const actionsEl = document.getElementById('ep-actions');
            actionsEl.querySelectorAll('.ep-action-btn').forEach(b => { b.disabled = true; });

            const rewardText = meta.reward !== undefined
                ? 'Reward: ' + parseFloat(meta.reward).toFixed(3)
                : '';
            timelineEl.insertAdjacentHTML('beforeend',
                '<div class="ep-tl-entry ep-tl-end ep-fade-in">' +
                '<div class="ep-tl-step">Episode Complete</div>' +
                '<div class="ep-tl-obs">' + rewardText + '</div>' +
                '</div>'
            );
        }

        // Scroll to latest entry
        const entries = timelineEl.querySelectorAll('.ep-tl-entry');
        entries[entries.length - 1].scrollIntoView({behavior: 'smooth', block: 'center'});
    }
})();
"""

PLAYGROUND_CSS = """
.playground-page {
    max-width: 960px;
    margin: 0 auto;
    padding: 2rem 1rem 4rem 1rem;
}
.topo-router {
    cursor: pointer;
    transition: filter 0.15s, stroke-width 0.15s;
}
.topo-router:hover {
    filter: drop-shadow(0 0 6px rgba(42,58,74,0.5));
    stroke-width: 2.5;
}
.topo-link-hit { cursor: pointer; }
.topo-link {
    transition: stroke-width 0.15s, stroke 0.15s;
}
.topo-link-hit:hover + .topo-link,
.topo-link-hit:hover ~ .topo-link {
    stroke-width: 3;
}
.topo-router.topo-selected {
    stroke: #c53030;
    stroke-width: 3;
    filter: drop-shadow(0 0 8px rgba(197,48,48,0.4));
}
.topo-link.topo-selected {
    stroke: #c53030 !important;
    stroke-width: 3 !important;
    filter: drop-shadow(0 0 6px rgba(197,48,48,0.4));
}
.fault-panel {
    display: none;
    position: fixed;
    background: #fdfdfd;
    border: 0.75px solid #1a1a1a;
    padding: 0;
    min-width: 220px;
    max-width: 280px;
    max-height: 400px;
    overflow-y: auto;
    font-family: 'Times New Roman', Times, Georgia, serif;
    z-index: 9999;
}
.fault-panel-title {
    padding: 0.6rem 0.8rem;
    font-weight: 600;
    font-size: 0.85rem;
    color: #1a202c;
    border-bottom: 0.5px solid #e2e8f0;
}
.fault-item {
    padding: 0.45rem 0.8rem;
    font-size: 0.82rem;
    color: #4a5568;
    cursor: pointer;
    line-height: 1.5;
    position: relative;
    transition: background 0.1s, padding-left 0.15s;
}
.fault-item::before {
    content: '';
    display: inline-block;
    width: 0;
    height: 0;
    border-top: 4px solid transparent;
    border-bottom: 4px solid transparent;
    border-left: 5px solid transparent;
    margin-right: 0;
    vertical-align: middle;
    transition: border-left-color 0.15s, margin-right 0.15s;
}
.fault-item:hover {
    background: #e2ebf0;
    color: #1a202c;
    padding-left: 0.5rem;
}
.fault-item:hover::before {
    border-left-color: #2d3748;
    margin-right: 5px;
}
.fault-selection {
    display: none;
    text-align: center;
    margin-top: 1.5rem;
    padding: 0.8rem 1.2rem;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 1rem;
    color: #2d3748;
}
.pg-intro {
    max-width: 680px;
    margin: 0 auto 1.5rem auto;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 0.95rem;
    line-height: 1.7;
    color: #2d3748;
    text-align: center;
}
.pg-intro p { margin: 0 0 0.6rem 0; }
.pg-cta {
    font-style: italic;
    color: #5a6b7a;
}
.topo-legend {
    display: flex;
    justify-content: center;
    gap: 2rem;
    margin-top: 1rem;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 0.95rem;
    color: #4a6070;
}
.topo-legend-item {
    display: inline-flex;
    align-items: center;
    cursor: help;
    border-bottom: 1px dotted #7a8ea0;
    padding-bottom: 1px;
}
.topo-legend-item:hover {
    color: #2a3a4a;
}
.sel-label { color: #718096; font-style: italic; }
.sel-fault { font-weight: 600; color: #1a202c; }
.sel-on { color: #a0aec0; }
.sel-component { font-weight: 500; color: #4a5568; }
.fault-desc {
    display: none;
    position: fixed;
    background: #fafcfd;
    border: 0.75px solid #2a3a4a;
    padding: 0.7rem 0.9rem;
    width: 250px;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 0.82rem;
    line-height: 1.6;
    color: #2d3748;
    z-index: 10000;
}
.fault-desc .ntip {
    border-bottom: 1px dotted #4a6070;
    cursor: help;
    color: #2a3a4a;
}

/* Episode runner */
@keyframes epSlideIn {
    from { opacity: 0; transform: translateY(16px); }
    to { opacity: 1; transform: translateY(0); }
}
@keyframes epFadeIn {
    from { opacity: 0; }
    to { opacity: 1; }
}
.ep-fade-in { animation: epSlideIn 0.5s cubic-bezier(0.22,1,0.36,1) both; }

.ep-alert {
    display: none;
    max-width: 680px;
    margin: 2.5rem auto 0 auto;
    border: 0.75px solid #3d4f5f;
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.ep-alert-header {
    padding: 0.65rem 1.1rem;
    font-weight: 600;
    font-size: 0.92rem;
    color: #1a202c;
    border-bottom: 0.5px solid #dce4ea;
    letter-spacing: 0.05em;
}
.ep-alert-text {
    padding: 0.9rem 1.1rem;
    font-family: 'Courier New', Consolas, monospace;
    font-size: 0.82rem;
    line-height: 1.65;
    color: #2d3748;
    white-space: pre-wrap;
    margin: 0;
    background: #f5f8fa;
}
.ep-alert-meta {
    padding: 0.55rem 1.1rem;
    font-size: 0.85rem;
    color: #5a6b7a;
    border-top: 0.5px solid #dce4ea;
}
.ep-alert-fault { font-weight: 600; color: #2d3748; }
.ep-alert-comp { font-weight: 500; color: #4a5568; }
.ep-start-btn {
    display: block;
    margin: 1rem auto 1.1rem auto;
    padding: 0.35rem 1.8rem;
    background: transparent;
    border: 0.75px solid #8a9caa;
    border-radius: 16px;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 0.95rem;
    font-style: italic;
    color: #3d4f5f;
    cursor: pointer;
    letter-spacing: 0.03em;
    transition: all 0.2s cubic-bezier(0.22,1,0.36,1);
}
.ep-start-btn:hover {
    background: #2d3748;
    color: #f0f5f8;
    border-color: #2d3748;
    transform: translateY(-1px);
    box-shadow: 0 2px 8px rgba(45,55,72,0.15);
    font-style: normal;
}
.ep-start-btn:active { transform: translateY(0); }
.ep-start-btn:disabled { opacity: 0.25; cursor: default; transform: none; box-shadow: none; font-style: normal; }

.ep-actions {
    display: none;
    max-width: 680px;
    margin: 1.8rem auto 0 auto;
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.ep-group { margin-bottom: 1.2rem; }
.ep-group-label {
    font-size: 0.78rem;
    font-weight: 600;
    color: #718096;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    margin-bottom: 0.5rem;
}
.ep-group-btns { display: flex; flex-wrap: wrap; gap: 0.4rem; }
.ep-action-btn {
    padding: 0.35rem 0.95rem;
    background: transparent;
    border: 0.75px solid #8a9caa;
    border-radius: 16px;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 0.95rem;
    color: #3d4f5f;
    cursor: pointer;
    transition: all 0.2s cubic-bezier(0.22,1,0.36,1);
}
.ep-action-btn:hover {
    background: #2d3748;
    color: #f0f5f8;
    border-color: #2d3748;
    transform: translateY(-1px);
    box-shadow: 0 2px 8px rgba(45,55,72,0.15);
}
.ep-action-btn.ep-action-active {
    background: #2d3748;
    color: #f0f5f8;
    border-color: #2d3748;
}
.ep-action-btn[disabled] {
    opacity: 0.25;
    cursor: default;
    pointer-events: none;
    transform: none;
    box-shadow: none;
}

.ep-group-form { min-height: 0; }
.ep-param-form {
    margin: 0.6rem 0 0.2rem 0;
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem 1rem;
    align-items: flex-end;
    animation: epSlideIn 0.35s cubic-bezier(0.22,1,0.36,1) both;
}
.ep-param-field {
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
}
.ep-param-label {
    font-size: 0.72rem;
    color: #718096;
    font-style: italic;
    letter-spacing: 0.02em;
}
.ep-select, .ep-input {
    padding: 0.3rem 0.65rem !important;
    border: 0.75px solid #8a9caa !important;
    border-radius: 14px !important;
    font-family: 'Times New Roman', Times, Georgia, serif !important;
    font-size: 0.92rem !important;
    color: #3d4f5f !important;
    background: #f7fafc !important;
    outline: none !important;
    box-shadow: none !important;
    transition: all 0.2s cubic-bezier(0.22,1,0.36,1);
}
.ep-select option {
    background: #f7fafc !important;
    color: #2d3748 !important;
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.ep-select:focus, .ep-input:focus {
    border-color: #2d3748 !important;
    color: #1a202c !important;
    background: #fff !important;
}
.ep-select { min-width: 85px; cursor: pointer; }
.ep-input { min-width: 110px; }
.ep-submit-btn {
    padding: 0.35rem 1.4rem;
    background: transparent;
    border: 0.75px solid #8a9caa;
    border-radius: 16px;
    font-family: 'Times New Roman', Times, Georgia, serif;
    font-size: 0.95rem;
    color: #3d4f5f;
    cursor: pointer;
    transition: all 0.2s cubic-bezier(0.22,1,0.36,1);
}
.ep-submit-btn:hover {
    background: #2d3748;
    color: #f0f5f8;
    border-color: #2d3748;
    transform: translateY(-1px);
    box-shadow: 0 2px 8px rgba(45,55,72,0.15);
}

.ep-hints {
    width: 100%;
    font-size: 0.78rem;
    color: #5a6b7a;
}
.ep-hints summary {
    cursor: pointer;
    font-style: italic;
    color: #718096;
}
.ep-hints p { margin: 0.2rem 0; }
.ep-guided-toggle {
    margin-bottom: 1.2rem;
    text-align: center;
}
.ep-guided-label {
    font-size: 0.9rem;
    color: #3d4f5f;
    cursor: pointer;
    font-style: italic;
}
.ep-guided-label input[type="checkbox"] {
    margin-right: 0.4rem;
    accent-color: #3d4f5f;
}
.ep-guided-note {
    display: block;
    font-size: 0.72rem;
    color: #a0aec0;
    margin-top: 0.25rem;
    font-style: italic;
}
.ep-guided-seq {
    text-align: center;
    margin: 1rem 0;
}
.ep-guided-header {
    font-size: 0.78rem;
    color: #718096;
    font-style: italic;
    margin-bottom: 0.5rem;
    letter-spacing: 0.03em;
}
.ep-guided-action {
    display: inline-block;
    padding: 0.5rem 1.5rem;
    border: 1px solid #3d6b4f;
    border-radius: 20px;
    background: transparent;
    cursor: pointer;
    transition: all 0.2s cubic-bezier(0.22,1,0.36,1);
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.ep-guided-action:hover {
    background: #3d6b4f;
    color: #f0f8f2;
    transform: translateY(-1px);
    box-shadow: 0 2px 8px rgba(61,107,79,0.2);
}
.ep-guided-action:hover .ep-guided-cmd,
.ep-guided-action:hover .ep-guided-args {
    color: #f0f8f2;
}
.ep-guided-cmd {
    font-size: 0.95rem;
    font-weight: 500;
    color: #2d5a3d;
}
.ep-guided-args {
    display: block;
    font-size: 0.8rem;
    color: #5a8a6a;
    margin-top: 0.15rem;
    font-style: italic;
}
.ep-guided-done {
    font-size: 0.9rem;
    color: #3d6b4f;
    font-style: italic;
}
.ep-hint-disclaimer {
    margin-top: 0.8rem;
    font-size: 0.75rem;
    color: #a0aec0;
    font-style: italic;
    text-align: center;
}

.ep-timeline {
    display: none;
    max-width: 680px;
    margin: 1.5rem auto 0 auto;
    font-family: 'Times New Roman', Times, Georgia, serif;
    border-left: 2px solid #c4cfd6;
    padding-left: 1.2rem;
}
.ep-tl-entry {
    padding: 0.7rem 0;
    position: relative;
    animation: epSlideIn 0.45s cubic-bezier(0.22,1,0.36,1) both;
}
.ep-tl-entry::before {
    content: '';
    position: absolute;
    left: -1.45rem;
    top: 1rem;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #8a9caa;
    border: 2px solid #e8f4f8;
}
.ep-tl-entry:last-child::before {
    background: #2d3748;
}
.ep-tl-step {
    font-size: 0.78rem;
    color: #718096;
    font-style: italic;
    margin-bottom: 0.1rem;
}
.ep-tl-action {
    font-size: 0.92rem;
    color: #1a202c;
    font-weight: 500;
    margin: 0.15rem 0;
}
.ep-tl-args {
    font-weight: 400;
    color: #5a6b7a;
    font-size: 0.84rem;
}
.ep-tl-obs {
    font-family: 'Courier New', Consolas, monospace;
    font-size: 0.78rem;
    color: #5a6b7a;
    line-height: 1.5;
    margin-top: 0.3rem;
    padding: 0.4rem 0.6rem;
    background: #f5f8fa;
    border-radius: 4px;
    font-style: italic;
}
.ep-tl-end::before {
    background: #2d3748;
    width: 10px;
    height: 10px;
    left: -1.55rem;
}
.ep-tl-reward-entry {
    padding: 0.3rem 0;
}
.ep-tl-reward-entry::before {
    width: 6px !important;
    height: 6px !important;
    left: -1.35rem !important;
    top: 0.55rem !important;
    border-radius: 50%;
}
.ep-tl-reward-entry .ep-tl-step {
    font-family: 'Courier New', Consolas, monospace;
    font-size: 0.82rem;
    font-weight: 600;
    font-style: normal;
}
.ep-tl-end .ep-tl-step {
    font-weight: 600;
    color: #2d3748;
    font-style: normal;
    font-size: 0.88rem;
}
"""


# ── Leaderboard ────────────────────────────────────────────────────

def _build_leaderboard():
    import json as _json, glob as _glob

    results = []
    for f in sorted(_glob.glob(os.path.join(os.path.dirname(__file__), '..', 'results', '*_results.json'))):
        d = _json.load(open(f))
        episodes = d.get('episodes', [])
        if not episodes:
            continue
        model = d['model']
        n = len(episodes)
        solved = sum(1 for e in episodes if e.get('success'))
        solve_rate = solved / n if n else 0
        avg_reward = sum(e.get('total_reward', 0) for e in episodes) / n if n else 0

        by_diff = {}
        for e in episodes:
            diff = e.get('difficulty', 'unknown')
            by_diff.setdefault(diff, {'n': 0, 'solved': 0})
            by_diff[diff]['n'] += 1
            if e.get('success'):
                by_diff[diff]['solved'] += 1

        results.append({
            'model': model, 'n': n, 'solved': solved,
            'solve_rate': solve_rate, 'avg_reward': avg_reward,
            'by_diff': by_diff,
        })

    results.sort(key=lambda r: r['solve_rate'], reverse=True)

    diff_order = ['easy', 'medium', 'hard', 'expert']

    rows = []
    for i, r in enumerate(results):
        rank = i + 1
        model_display = r['model'].replace('hf.co/', '')
        sr_pct = f"{r['solve_rate']:.1%}"
        reward = f"{r['avg_reward']:+.3f}"
        diff_cells = []
        for d in diff_order:
            info = r['by_diff'].get(d, {'solved': 0, 'n': 0})
            s, t = info['solved'], info['n']
            diff_cells.append(f'<td>{s}/{t}</td>')
        rows.append(
            f'<tr>'
            f'<td class="lb-rank">{rank}</td>'
            f'<td class="lb-model">{model_display}</td>'
            f'<td class="lb-solve">{sr_pct}</td>'
            f'<td class="lb-reward">{reward}</td>'
            f'{"".join(diff_cells)}'
            f'</tr>'
        )

    return f'''
    <div class="lb-page">
        <h2 class="lb-title">Zero-Shot Leaderboard</h2>
        <p class="lb-subtitle">All models evaluated on 54 episodes (6 easy, 12 medium, 24 hard, 12 expert) with no fine-tuning or few-shot examples.</p>
        <table class="lb-table">
            <thead>
                <tr>
                    <th>#</th>
                    <th>Model</th>
                    <th>Solve Rate</th>
                    <th>Avg Reward</th>
                    <th>Easy</th>
                    <th>Medium</th>
                    <th>Hard</th>
                    <th>Expert</th>
                </tr>
            </thead>
            <tbody>
                {"".join(rows)}
            </tbody>
        </table>
    </div>
    '''


LEADERBOARD_CSS = """
.lb-page {
    max-width: 880px;
    margin: 0 auto;
    padding: 1rem 1rem 4rem 1rem;
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.lb-title {
    text-align: center;
    font-size: 1.4rem;
    font-weight: 600;
    color: #1a202c;
    margin-bottom: 0.3rem;
}
.lb-subtitle {
    text-align: center;
    font-size: 0.9rem;
    color: #5a6b7a;
    margin-bottom: 1.8rem;
    font-style: italic;
}
.lb-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.88rem;
}
.lb-table thead th {
    text-align: left;
    padding: 0.6rem 0.5rem;
    border-bottom: 1.5px solid #2d3748;
    font-weight: 600;
    color: #2d3748;
    font-size: 0.82rem;
    letter-spacing: 0.03em;
}
.lb-table tbody td {
    padding: 0.55rem 0.5rem;
    border-bottom: 0.5px solid #e2e8f0;
    color: #2d3748;
}
.lb-table tbody tr:hover {
    background: #e8f0f5;
}
.lb-rank {
    color: #718096;
    font-style: italic;
    width: 2rem;
    text-align: center;
}
.lb-model {
    font-weight: 500;
}
.lb-solve {
    font-weight: 600;
}
.lb-reward {
    font-family: 'Courier New', monospace;
    font-size: 0.84rem;
}
.lb-pct {
    color: #718096;
    font-size: 0.78rem;
}
.lb-table tbody tr:first-child td {
    background: #f0f7fa;
}
.lb-table tbody tr:nth-child(2) td {
    background: #f5f9fb;
}
.lb-table tbody tr:nth-child(3) td {
    background: #f8fbfc;
}
"""


# ── Logs (stub) ────────────────────────────────────────────────────

def _load_sft_log(path):
    train, evl = [], []
    try:
        with open(os.path.join(os.path.dirname(__file__), '..', path)) as f:
            for line in f:
                d = _json.loads(line)
                if 'loss' in d and 'eval_loss' not in d and 'final' not in d:
                    train.append((d['step'], d['loss']))
                if 'eval_loss' in d and 'final' not in d:
                    evl.append((d['step'], d['eval_loss']))
    except FileNotFoundError:
        pass
    return train, evl

def _build_loss_curve():
    """SVG line chart of SFT training loss for 1.7B (primary) and 4B (secondary)."""
    t1, e1 = _load_sft_log('training/runs/sft_toolcall/20260426_033715/train_log.jsonl')
    t2, e2 = _load_sft_log('training/runs/sft/20260425_130020/train_log.jsonl')
    train_data = t1 or t2
    eval_data = e1 or e2

    if not train_data:
        return '<p style="color:#718096;font-style:italic;">No training data found.</p>'

    W, H = 700, 420
    pad_l, pad_r, pad_t, pad_b = 80, 30, 50, 65
    pw, ph = W - pad_l - pad_r, H - pad_t - pad_b

    max_step = max(s for s, _ in train_data)
    max_loss = max(l for _, l in train_data[:10])

    def sx(step): return pad_l + (step / max_step) * pw
    def sy(loss): return pad_t + (1 - min(loss, max_loss) / max_loss) * ph

    svg = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" '
           f'style="width:100%;max-width:{W}px;margin:0 auto;display:block;'
           f'font-family:\'Times New Roman\',Times,Georgia,serif;">']

    # Background
    svg.append(f'<rect x="{pad_l}" y="{pad_t}" width="{pw}" height="{ph}" '
               f'fill="#f0f5f8" rx="4"/>')

    # Grid lines + Y labels
    for i in range(6):
        y = pad_t + i * ph / 5
        val = max_loss * (1 - i / 5)
        svg.append(f'<line x1="{pad_l}" y1="{y}" x2="{W - pad_r}" y2="{y}" '
                   f'stroke="#d0dce4" stroke-width="0.5"/>')
        svg.append(f'<text x="{pad_l - 8}" y="{y + 6}" text-anchor="end" '
                   f'font-size="16" fill="#2d3748" font-weight="500">{val:.2f}</text>')

    # X axis labels
    for i in range(5):
        step = int(max_step * i / 4)
        x = sx(step)
        svg.append(f'<line x1="{x}" y1="{pad_t + ph}" x2="{x}" y2="{pad_t + ph + 5}" '
                   f'stroke="#8a9caa" stroke-width="0.5"/>')
        svg.append(f'<text x="{x}" y="{H - 22}" text-anchor="middle" '
                   f'font-size="16" fill="#2d3748" font-weight="500">{step}</text>')

    # 4B model (secondary, lighter)
    if t2:
        pts2 = ' '.join(f'{sx(s):.1f},{sy(l):.1f}' for s, l in t2)
        svg.append(f'<polyline points="{pts2}" fill="none" stroke="#a0b0ba" '
                   f'stroke-width="1.2" stroke-linejoin="round" stroke-dasharray="4,3"/>')
    if e2:
        pts_e2 = ' '.join(f'{sx(s):.1f},{sy(l):.1f}' for s, l in e2)
        svg.append(f'<polyline points="{pts_e2}" fill="none" stroke="#c08060" '
                   f'stroke-width="1.2" stroke-linejoin="round" stroke-dasharray="4,3"/>')
        for s, l in e2:
            svg.append(f'<circle cx="{sx(s):.1f}" cy="{sy(l):.1f}" r="2.5" '
                       f'fill="#c08060" opacity="0.6"/>')

    # 1.7B model (primary) - area fill
    if t1:
        area_pts = f'{sx(t1[0][0]):.1f},{pad_t + ph} '
        area_pts += ' '.join(f'{sx(s):.1f},{sy(l):.1f}' for s, l in t1)
        area_pts += f' {sx(t1[-1][0]):.1f},{pad_t + ph}'
        svg.append(f'<polygon points="{area_pts}" fill="#2d4a5e" fill-opacity="0.06"/>')

    # 1.7B train loss line
    points = ' '.join(f'{sx(s):.1f},{sy(l):.1f}' for s, l in train_data)
    svg.append(f'<polyline points="{points}" fill="none" stroke="#2d4a5e" '
               f'stroke-width="2" stroke-linejoin="round"/>')

    # 1.7B eval loss line + dots
    if eval_data:
        points_e = ' '.join(f'{sx(s):.1f},{sy(l):.1f}' for s, l in eval_data)
        svg.append(f'<polyline points="{points_e}" fill="none" stroke="#8b3a3a" '
                   f'stroke-width="2.2" stroke-linejoin="round"/>')
        for s, l in eval_data:
            svg.append(f'<circle cx="{sx(s):.1f}" cy="{sy(l):.1f}" r="4.5" '
                       f'fill="#8b3a3a" stroke="#f0f5f8" stroke-width="1.5"/>')

    # Axis labels
    svg.append(f'<text x="{W/2}" y="{H - 3}" text-anchor="middle" '
               f'font-size="17" fill="#1a202c" font-style="italic">training step</text>')
    svg.append(f'<text x="16" y="{(pad_t + pad_t + ph) / 2}" text-anchor="middle" '
               f'font-size="17" fill="#1a202c" font-style="italic" '
               f'transform="rotate(-90, 16, {(pad_t + pad_t + ph) / 2})">loss</text>')

    # Legend
    lx = pad_l + 10
    svg.append(f'<rect x="{lx - 10}" y="3" width="400" height="34" rx="5" '
               f'fill="#e8f0f5" fill-opacity="0.9"/>')
    # 1.7B
    svg.append(f'<line x1="{lx}" y1="20" x2="{lx + 24}" y2="20" stroke="#2d4a5e" stroke-width="3"/>')
    svg.append(f'<text x="{lx + 30}" y="26" font-size="15" fill="#2d4a5e" font-weight="600">1.7B train</text>')
    # 1.7B eval
    svg.append(f'<circle cx="{lx + 130}" cy="20" r="5" fill="#8b3a3a"/>')
    svg.append(f'<text x="{lx + 140}" y="26" font-size="15" fill="#8b3a3a" font-weight="600">1.7B eval</text>')
    # 4B
    svg.append(f'<line x1="{lx + 240}" y1="20" x2="{lx + 264}" y2="20" stroke="#a0b0ba" stroke-width="1.5" stroke-dasharray="5,3"/>')
    svg.append(f'<text x="{lx + 270}" y="26" font-size="15" fill="#8a9aaa">4B train</text>')
    svg.append(f'<circle cx="{lx + 340}" cy="20" r="3.5" fill="#c08060" opacity="0.7"/>')
    svg.append(f'<text x="{lx + 348}" y="26" font-size="15" fill="#b08060">4B eval</text>')

    svg.append('</svg>')
    return '\n'.join(svg)


def _build_logs():
    t_sft = tip("SFT",
                "Supervised Fine-Tuning. The model learns to imitate expert demonstrations "
                "by minimizing cross-entropy loss on the correct action sequence.")
    t_grpo = tip("GRPO",
                 "Group Relative Policy Optimization. The model generates multiple rollouts "
                 "per prompt, ranks them by reward, and updates the policy toward the top group.")
    t_lora = tip("LoRA",
                 "Low-Rank Adaptation. Adds small trainable matrices to attention layers, "
                 "enabling fine-tuning with a fraction of the full parameter count.")
    t_distill = tip("distillation",
                    "Generating training data by running a stronger model (Claude Sonnet) "
                    "against the live environment and recording its action sequences as expert demonstrations.")
    t_qwen = tip("Qwen3-4B",
                 "A 4-billion parameter language model from Alibaba's Qwen family. "
                 "Small enough for single-GPU LoRA fine-tuning, large enough for multi-step reasoning.")
    t_reward = tip("shaped reward",
                   "A continuous signal decomposed into diagnosis accuracy, remediation correctness, "
                   "step efficiency, and action safety. Range [-3.5, +3.0].")

    return (
        '<div class="netops-page">'
        '<h1>Logs</h1>'
        '<p class="subtitle">Training pipeline and preliminary results</p>'

        '<h2>Reward Design</h2>'
        f'<p>The environment returns a {t_reward} after each episode. '
        f'Seven components contribute independently:</p>'

        '<div class="logs-reward-grid">'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Diagnosis accuracy</div>'
        '<div class="logs-rw-range">[0, +1.0]</div>'
        '<div class="logs-rw-desc">Fault type match (+0.55), component match (+0.30), explanation keywords (+0.15).</div>'
        '</div>'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Remediation outcome</div>'
        '<div class="logs-rw-range">[0, +1.0]</div>'
        '<div class="logs-rw-desc">Binary: did the network return to healthy state after remediation?</div>'
        '</div>'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Potential shaping</div>'
        '<div class="logs-rw-range">[-0.5, +0.5]</div>'
        '<div class="logs-rw-desc">Continuous health improvement signal per step, encouraging incremental progress.</div>'
        '</div>'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Efficiency</div>'
        '<div class="logs-rw-range">[-0.3, +0.3]</div>'
        '<div class="logs-rw-desc">Penalizes steps beyond 2x the expert minimum, rewards completing under.</div>'
        '</div>'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Exploration bonus</div>'
        '<div class="logs-rw-range">[0, +0.15]</div>'
        '<div class="logs-rw-desc">Rewards using diverse query types before attempting remediation.</div>'
        '</div>'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Auxiliary signals</div>'
        '<div class="logs-rw-range">[0, +0.05]</div>'
        '<div class="logs-rw-desc">Small bonuses for format compliance and correct action sequencing.</div>'
        '</div>'
        '<div class="logs-rw-item">'
        '<div class="logs-rw-name">Destructive penalty</div>'
        '<div class="logs-rw-range">[-0.25, 0]</div>'
        '<div class="logs-rw-desc">Penalizes dangerous actions when they are not the correct fix for the fault.</div>'
        '</div>'
        '</div>'

        '<h2>Data: Expert Distillation</h2>'
        f'<p>Training data was generated via {t_distill}. Claude Sonnet 4 was given the system prompt, '
        f'an alert, and access to the full action space, then played through episodes against '
        f'the live simulator. Successful episodes (fault verified fixed) were recorded as '
        f'multi-turn conversations in ChatML format.</p>'

        '<div class="logs-data-stats">'
        '<div class="logs-stat"><div class="logs-stat-num">371</div><div class="logs-stat-label">episodes</div></div>'
        '<div class="logs-stat"><div class="logs-stat-num">318 / 53</div><div class="logs-stat-label">train / val</div></div>'
        '<div class="logs-stat"><div class="logs-stat-num">37</div><div class="logs-stat-label">fault types</div></div>'
        '<div class="logs-stat"><div class="logs-stat-num">5–12</div><div class="logs-stat-label">turns per episode</div></div>'
        '</div>'

        '<p style="text-align:center;margin-top:0.8rem;">'
        '<span style="color:#3d6b4f;font-weight:500;">Easy 33</span> · '
        '<span style="color:#5a6b7a;font-weight:500;">Medium 69</span> · '
        '<span style="color:#6b5a4a;font-weight:500;">Hard 149</span> · '
        '<span style="color:#8b3a3a;font-weight:500;">Expert 67</span></p>'

        f'<h2>{t_sft} Training</h2>'
        f'<p>The primary model is <b>Qwen3-1.7B</b>, fine-tuned with {t_lora} (rank 32, alpha 64) '
        f'on a single NVIDIA A40. Training runs for 3 epochs with an effective '
        f'batch size of 8, learning rate 2e-4. A secondary run on {t_qwen} '
        f'is shown for comparison (dashed). Both use 4-bit quantization via Unsloth.</p>'
        f'{_build_loss_curve()}'
        '<p class="fleet-caption">1.7B train loss drops from 0.84 to 0.01 over 120 steps. '
        'Eval loss converges to 0.015. The 4B model (dashed) follows a similar trajectory '
        'from a higher starting loss of 1.22.</p>'

        '<h2>Reinforcement Learning</h2>'
        f'<p>{t_grpo} training is in progress. The model generates rollouts against '
        f'the live simulator, receives the full {t_reward}, and updates via group-relative '
        f'policy optimization. Results will appear here as training completes.</p>'

        '<h2>The Ceiling</h2>'
        '<p>Fifteen of the 37 fault types have a zero-percent solve rate across all 13 models '
        'tested zero-shot. The fault catalog draws from three studies of real infrastructure failures: '
        '<a href="https://dl.acm.org/doi/10.1145/2018436.2018477" '
        'style="color:#3d4f5f;border-bottom:1px dotted #7a8ea0;">'
        'Gill et al. (SIGCOMM 2011)</a> on Microsoft data center failures, '
        '<a href="https://dl.acm.org/doi/10.1145/3278532.3278566" '
        'style="color:#3d4f5f;border-bottom:1px dotted #7a8ea0;">'
        'Meza et al. (IMC 2018)</a> on seven years of Facebook network reliability, and '
        '<a href="https://dl.acm.org/doi/10.1145/2668152.2668966" '
        'style="color:#3d4f5f;border-bottom:1px dotted #7a8ea0;">'
        'Goldberg (CACM 2014)</a> on BGP security. '
        'The BGP hijack fault replicates the Pakistan/YouTube subprefix hijack (2008). '
        'The route withdrawal mirrors the Facebook October 2021 outage. '
        'The silent blackhole models RTBH misconfiguration per '
        '<a href="https://datatracker.ietf.org/doc/html/rfc7999" '
        'style="color:#3d4f5f;border-bottom:1px dotted #7a8ea0;">RFC 7999</a>. '
        'The easiest faults are solved by 12 of 13 models; the gap to 0% '
        'defines the training signal.</p>'

        '</div>'
    )


# ── Fleet (vision page) ───────────────────────────────────────────

def _build_fleet_topo(n_cols=5, n_rows=2, label="enterprise"):
    """Generate a topology SVG with varied subnet sizes per AS."""
    import math
    _random.seed(7)
    W = 960
    cell_w = min(170, (W - 60) // n_cols)
    cell_h = min(220, 180 if n_rows > 3 else 220)
    H = n_rows * cell_h + 60
    x_offset = (W - n_cols * cell_w) / 2
    y_offset = 30

    # Varied internal router counts per AS
    size_options = [2, 3, 4, 5, 6]
    total_as = n_cols * n_rows

    svg = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" '
           f'style="width:100%;max-width:{W}px;margin:0 auto;display:block;'
           f'font-family:\'Times New Roman\',Times,Georgia,serif;">']

    as_data = []
    total_routers = 0
    for idx in range(total_as):
        row, col = idx // n_cols, idx % n_cols
        asn = 64501 + idx
        cx = x_offset + col * cell_w + cell_w / 2
        cy = y_offset + row * cell_h + cell_h / 2
        n_internal = _random.choice(size_options)
        total_routers += 1 + n_internal

        border = (cx, cy)
        internals = []
        radius = min(cell_w, cell_h) * 0.28
        for j in range(n_internal):
            base_angle = (2 * math.pi * j / n_internal) - math.pi / 2
            jitter_a = (_random.random() - 0.5) * 0.4
            jitter_r = 0.85 + _random.random() * 0.3
            angle = base_angle + jitter_a
            r = radius * jitter_r
            ix = cx + math.cos(angle) * r
            iy = cy + math.sin(angle) * r
            internals.append((ix, iy))
        as_data.append({'asn': asn, 'cx': cx, 'cy': cy,
                        'border': border, 'internals': internals,
                        'n_internal': n_internal})

    r_border = max(7, 12 - n_rows)
    r_internal = max(4, 8 - n_rows)
    stroke_w = max(0.6, 1.1 - n_rows * 0.07)
    font_sz = max(9, 12 - n_rows * 0.4)

    # AS backgrounds
    for a in as_data:
        pad = cell_w * 0.44
        vpad = cell_h * 0.40
        rx, ry = a['cx'] - pad, a['cy'] - vpad
        rw, rh = pad * 2, vpad * 2
        svg.append(
            f'<rect x="{rx:.0f}" y="{ry:.0f}" width="{rw:.0f}" height="{rh:.0f}" rx="6" '
            f'fill="#b8ccda" fill-opacity="0.35" stroke="#5a8098" stroke-width="0.8" />'
            f'<text x="{a["cx"]:.0f}" y="{ry + 14:.0f}" text-anchor="middle" '
            f'font-size="{font_sz}" fill="#2d4a5e" font-style="italic" font-weight="500" letter-spacing="0.06em">'
            f'AS {a["asn"]}</text>')

    # Intra-AS links
    for a in as_data:
        bx, by = a['border']
        for ix, iy in a['internals'][:2]:
            svg.append(f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{ix:.1f}" y2="{iy:.1f}" '
                       f'stroke="#5a7888" stroke-width="{stroke_w}" />')
        for i in range(len(a['internals']) - 1):
            x1, y1 = a['internals'][i]
            x2, y2 = a['internals'][i + 1]
            svg.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                       f'stroke="#5a7888" stroke-width="{stroke_w}" />')
        if len(a['internals']) >= 3:
            svg.append(f'<line x1="{a["internals"][0][0]:.1f}" y1="{a["internals"][0][1]:.1f}" '
                       f'x2="{a["internals"][-1][0]:.1f}" y2="{a["internals"][-1][1]:.1f}" '
                       f'stroke="#5a7888" stroke-width="{stroke_w * 0.7:.2f}" />')

    # eBGP links
    for i, a in enumerate(as_data):
        col_i, row_i = i % n_cols, i // n_cols
        if col_i < n_cols - 1:
            b = as_data[i + 1]
            svg.append(f'<line x1="{a["border"][0]:.1f}" y1="{a["border"][1]:.1f}" '
                       f'x2="{b["border"][0]:.1f}" y2="{b["border"][1]:.1f}" '
                       f'stroke="#6b5a4a" stroke-width="{stroke_w * 1.1:.2f}" stroke-dasharray="5,3" />')
        if row_i < n_rows - 1:
            b = as_data[i + n_cols]
            svg.append(f'<line x1="{a["border"][0]:.1f}" y1="{a["border"][1]:.1f}" '
                       f'x2="{b["border"][0]:.1f}" y2="{b["border"][1]:.1f}" '
                       f'stroke="#6b5a4a" stroke-width="{stroke_w * 1.1:.2f}" stroke-dasharray="5,3" />')

    # Router nodes
    for a in as_data:
        bx, by = a['border']
        svg.append(f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{r_border}" fill="#c8d8e4" '
                   f'stroke="#2a3a4a" stroke-width="{max(0.7, stroke_w * 1.5):.2f}" />')
        for ix, iy in a['internals']:
            svg.append(f'<circle cx="{ix:.1f}" cy="{iy:.1f}" r="{r_internal}" fill="#d8e4ec" '
                       f'stroke="#3d5568" stroke-width="{max(0.4, stroke_w * 0.9):.2f}" />')

    svg.append('</svg>')
    return '\n'.join(svg), total_routers, total_as


def _build_query_scale_chart():
    """Horizontal bar chart showing observation size at different scales."""
    W, H = 700, 220
    queries = [
        ('query routing', 300, 2400),
        ('query traffic', 400, 5200),
        ('query device', 200, 1600),
        ('query events', 150, 1800),
        ('query topology', 350, 4500),
    ]
    max_val = max(v for _, _, v in queries)
    bar_max_w = 380
    bar_h = 14
    gap = 30
    x_label = 130
    x_bar = 150
    y_start = 30

    svg = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" '
           f'style="width:100%;max-width:{W}px;margin:0 auto;display:block;'
           f'font-family:\'Times New Roman\',Times,Georgia,serif;">']

    # Header labels
    svg.append(f'<text x="{x_bar}" y="16" font-size="14" fill="#2d3748" font-style="italic">'
               f'3 ASes, 9 routers</text>')
    svg.append(f'<text x="{x_bar + 120}" y="16" font-size="14" fill="#2d3748" font-style="italic">'
               f'10 ASes, 40+ routers</text>')

    for i, (name, small, large) in enumerate(queries):
        y = y_start + i * gap
        # Label
        svg.append(f'<text x="{x_label}" y="{y + bar_h - 1}" text-anchor="end" '
                   f'font-size="15" fill="#1a202c" font-weight="600">{name}</text>')
        # Small bar
        w_s = small / max_val * bar_max_w
        svg.append(f'<rect x="{x_bar}" y="{y}" width="{w_s:.0f}" height="{bar_h}" '
                   f'rx="3" fill="#a0b8c8" />')
        svg.append(f'<text x="{x_bar + w_s + 6}" y="{y + bar_h - 2}" '
                   f'font-size="13" fill="#3d5568" font-weight="500">{small} tok</text>')
        # Large bar
        w_l = large / max_val * bar_max_w
        svg.append(f'<rect x="{x_bar}" y="{y + bar_h + 2}" width="{w_l:.0f}" height="{bar_h}" '
                   f'rx="3" fill="#2d4a5e" />')
        svg.append(f'<text x="{x_bar + w_l + 6}" y="{y + bar_h * 2 - 1}" '
                   f'font-size="13" fill="#1a2a3a" font-weight="600">{large} tok</text>')

    svg.append('</svg>')
    return '\n'.join(svg)


def _build_monitor_architect():
    """Conceptual diagram of hierarchical monitor-architect pattern."""
    W, H = 700, 260
    svg = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" '
           f'style="width:100%;max-width:{W}px;margin:0 auto;display:block;'
           f'font-family:\'Times New Roman\',Times,Georgia,serif;">']

    svg.append('<defs>'
               '<marker id="arw" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
               '<polygon points="0 0, 8 3, 0 6" fill="#5a7080"/>'
               '</marker></defs>')

    # Architect box
    ax, ay = W / 2, 45
    svg.append(f'<rect x="{ax - 70}" y="{ay - 20}" width="140" height="40" rx="5" '
               f'fill="#c8d8e4" stroke="#2a3a4a" stroke-width="1.5" />'
               f'<text x="{ax}" y="{ay + 6}" text-anchor="middle" '
               f'font-size="16" fill="#1a202c" font-weight="600">Architect</text>')

    # Monitor boxes
    monitors = []
    n_mon = 4
    spacing = W / (n_mon + 1)
    my = 210
    for i in range(n_mon):
        mx = spacing * (i + 1)
        monitors.append((mx, my))
        svg.append(f'<rect x="{mx - 58}" y="{my - 17}" width="116" height="34" rx="4" '
                   f'fill="#d8e4ec" stroke="#3d5568" stroke-width="1.2" />'
                   f'<text x="{mx}" y="{my + 5}" text-anchor="middle" '
                   f'font-size="13" fill="#1a202c" font-weight="500">Monitor (AS {i + 1})</text>')

    # Arrows: up on left side, down on right side of each pair
    for mx, _ in monitors:
        svg.append(f'<line x1="{mx - 12}" y1="{my - 17}" x2="{ax - 12}" y2="{ay + 20}" '
                   f'stroke="#3d5568" stroke-width="0.9" marker-end="url(#arw)" />')
        svg.append(f'<line x1="{ax + 12}" y1="{ay + 20}" x2="{mx + 12}" y2="{my - 17}" '
                   f'stroke="#6b5a4a" stroke-width="0.9" stroke-dasharray="5,3" marker-end="url(#arw)" />')

    # Labels on the lines, offset left and right
    svg.append(f'<text x="{monitors[0][0] - 30}" y="{ay + 70}" font-size="13" fill="#2d4a5e" '
               f'font-style="italic" font-weight="500">summary</text>')
    svg.append(f'<text x="{monitors[-1][0] + 10}" y="{ay + 70}" font-size="13" fill="#6b5a4a" '
               f'font-style="italic" font-weight="500">directive</text>')

    svg.append('</svg>')
    return '\n'.join(svg)


def _build_fleet():
    t_as = tip("autonomous systems",
               "Independent networks, each operated by a single organization, "
               "that exchange routing information to form the global Internet.")
    t_obs = tip("observation space",
                "The set of all information available to the agent at each step. "
                "Grows with the number of routers, links, and protocol state variables.")
    t_action = tip("action space",
                   "The set of all possible remediation commands the agent can issue. "
                   "Grows combinatorially with the number of devices and configuration parameters.")
    t_partial = tip("partial observability",
                    "The agent cannot see the full network state at once. "
                    "Telemetry arrives with delay, convergence takes time, and views across collectors may be inconsistent.")
    t_rag = tip("retrieval-augmented",
                "An approach where the model retrieves relevant slices of data from an index "
                "rather than consuming the full state, reducing input size while preserving relevant context.")
    t_marl = tip("multi-agent",
                 "A system of cooperating agents, each responsible for a subset of the problem, "
                 "coordinating through message passing or shared state.")

    preface = (
        '<h2>Beyond the Playground</h2>'
        '<p>The three-AS topology in the playground is a pedagogical simplification. '
        f'Production networks consist of hundreds or thousands of {t_as}, '
        'each containing tens to hundreds of routers, with complex peering relationships '
        'that evolve continuously. The challenge of autonomous network operations at that scale '
        'is qualitatively different from what a single agent can observe, reason about, '
        'and act on within a fixed context window.</p>'
        '<p>What follows is not a solution but a framing of the problem. '
        'We present it here to acknowledge the distance between a training environment '
        'and the operational reality it aims to approximate.</p>'
    )

    topo1_svg, topo1_routers, topo1_as = _build_fleet_topo(n_cols=5, n_rows=2)
    topo2_svg, topo2_routers, topo2_as = _build_fleet_topo(n_cols=8, n_rows=5)

    topo_section = (
        '<h2>Scale</h2>'
        '<p>Consider a modest enterprise network with ten autonomous systems, '
        'each with a different number of internal routers reflecting the natural variation '
        'in real deployments. Some domains are small branch offices; others are dense data centers. '
        'Even at this scale, the number of links, adjacencies, and potential failure modes '
        'grows faster than linearly.</p>'
        f'{topo1_svg}'
        f'<p class="fleet-caption">{topo1_as} autonomous systems, ~{topo1_routers} routers. '
        f'A small multi-site enterprise.</p>'
        '<p style="text-align:center;font-size:1.2rem;color:#2d3748;margin:3rem 0 1.2rem 0;'
        'letter-spacing:0.02em;">'
        'Now consider a regional carrier.</p>'
        f'{topo2_svg}'
        f'<p class="fleet-caption">{topo2_as} autonomous systems, ~{topo2_routers} routers. '
        f'Still a fraction of the global Internet\'s 70,000+ ASes and millions of routers.</p>'
    )

    obs_section = (
        '<h2>Observation Explosion</h2>'
        f'<p>Every query the agent issues returns telemetry proportional to the network size. '
        f'At the playground scale of nine routers, each {t_obs} snapshot fits comfortably '
        f'in a model context window. At forty routers, the same queries produce five to fifteen '
        f'times more data. At fleet scale, the raw telemetry for a single observation step '
        f'can exceed the context limits of any current language model.</p>'
        f'{_build_query_scale_chart()}'
        '<p class="fleet-caption">Approximate token counts for common telemetry queries '
        'at two network scales. Cross-router correlation (not shown) grows quadratically.</p>'
    )

    arch_section = (
        '<h2>Hierarchical Coordination</h2>'
        f'<p>One approach to the scale problem is hierarchical decomposition. '
        f'Rather than a single agent observing the full network, a set of {t_marl} monitors '
        f'each observe a single domain and produce compressed summaries. An architect model '
        f'receives these summaries, correlates cross-domain symptoms, and issues directives '
        f'back to the domain-level agents. This is analogous to how human NOC teams are organized, '
        f'with per-region operators escalating to a central incident commander.</p>'
        f'{_build_monitor_architect()}'
        f'<p class="fleet-caption">Proposed monitor-architect pattern. '
        f'Solid arrows carry summarized telemetry upward; dashed arrows carry remediation directives downward.</p>'
    )

    problems_section = (
        '<h2>Open Problems</h2>'
        '<p>No published system performs autonomous fault remediation on networks larger than '
        'small laboratory topologies. The existing literature consists of benchmarks and '
        'operator-assist tools. The distance from there to closed-loop autonomous operation '
        'is structural, not incremental.</p>'
        '<p>Four constraints define the problem:</p>'
        '<ul>'
        f'<li>{t_obs} scales as O(N) per device and O(N&sup2;) for cross-device correlation. '
        f'A forty-router network produces telemetry that fills a 128K context window in a single step. '
        f'A carrier-scale network exceeds it by orders of magnitude.</li>'
        f'<li>{t_action} grows combinatorially with the number of devices, interfaces, and '
        f'configuration parameters. The subset of actions that are safe to execute without '
        f'human review is not known in advance and depends on the current network state.</li>'
        f'<li>{t_partial}: telemetry arrives with propagation delay, routing protocols converge '
        f'over seconds to minutes, and different collectors may report inconsistent views '
        f'of the same event. The agent must act on incomplete and sometimes contradictory information.</li>'
        f'<li>{t_rag} methods can reduce input size by indexing telemetry and retrieving relevant '
        f'slices per query, but the relevance function depends on the diagnosis, '
        f'which is the thing being computed. This circularity has no clean solution.</li>'
        '</ul>'

        '<p>Existing work addresses pieces of the problem. NetConfEval (2024) evaluated '
        'language models on network configuration validation and found that multi-hop reasoning '
        'across device configurations degrades rapidly with topology size. Microsoft deployed '
        'an LLM-based copilot for Azure incident triage that retrieves runbooks and suggests '
        'CLI commands but requires human execution. NetLLM (2024) showed that fine-tuned models '
        'outperform prompted ones on traffic optimization tasks but did not address fault diagnosis. '
        f'{t_marl} fault diagnosis across routing domains has no published implementation.</p>'

        '<p>The question of whether swarm coordination can be induced through training is open. '
        'Moonshot AI\'s k1.5 report (2025) trained models via long-chain-of-thought RL with '
        'tool invocation as part of the action space, producing single-agent tool-use capabilities. '
        'OpenAI\'s Swarm framework (2024) coordinates multiple models through external handoff logic, '
        'with no coordination learned by the models themselves. '
        'In both cases, the models operate as individual agents. '
        'Cooperative multi-agent training, as demonstrated in game-playing systems '
        '(OpenAI Five, AlphaStar), has not been applied to language model agents. '
        'The training infrastructure exists; the formulation for network operations does not.</p>'
    )

    return (
        '<div class="fleet-page">'
        '<h1>Fleet</h1>'
        '<p class="subtitle">Toward fleet-scale autonomous network operations</p>'
        f'{preface}'
        f'{topo_section}'
        f'{obs_section}'
        f'{arch_section}'
        f'{problems_section}'
        '</div>'
    )


FLEET_CSS = """
.fleet-page {
    max-width: 720px;
    margin: 0 auto;
    padding: 0 2rem 6rem 2rem;
    font-family: 'Times New Roman', Times, Georgia, serif;
}
.fleet-page h1 {
    text-align: center;
    font-size: 1.6rem;
    font-weight: 600;
    color: #1a202c;
    margin-bottom: 0.2rem;
}
.fleet-page .subtitle {
    text-align: center;
    font-size: 0.92rem;
    color: #5a6b7a;
    font-style: italic;
    margin-bottom: 2.5rem;
}
.fleet-page h2 {
    font-size: 1.15rem;
    font-weight: 600;
    color: #1a202c;
    margin-top: 2.5rem;
    margin-bottom: 0.8rem;
}
.fleet-page p {
    font-size: 0.95rem;
    line-height: 1.75;
    color: #2d3748;
    margin-bottom: 0.8rem;
}
.fleet-page ul {
    margin: 0.6rem 0 1rem 1.2rem;
    font-size: 0.93rem;
    line-height: 1.7;
    color: #2d3748;
}
.fleet-page li { margin-bottom: 0.5rem; }
.fleet-caption {
    text-align: center;
    font-size: 0.85rem;
    color: #718096;
    font-style: italic;
    margin: 0.6rem 0 1.5rem 0;
}
"""


# ── App ─────────────────────────────────────────────────────────────

with gr.Blocks(title="NetOps") as demo:
    gr.HTML(TOOLTIP_STYLES)

    with gr.Tabs():
        with gr.Tab("Readme"):
            gr.HTML(_build_readme())
        with gr.Tab("Playground"):
            gr.HTML(f'<style>{PLAYGROUND_CSS}</style>')
            gr.HTML(_build_playground())
        with gr.Tab("Leaderboard"):
            gr.HTML(f'<style>{LEADERBOARD_CSS}</style>')
            gr.HTML(_build_leaderboard())
        with gr.Tab("Logs"):
            gr.HTML(_build_logs())
        with gr.Tab("Fleet"):
            gr.HTML(f'<style>{FLEET_CSS}</style>')
            gr.HTML(_build_fleet())

    gr.HTML(
        '<div style="text-align:center;padding:2rem 0 1rem 0;'
        'font-family:\'Times New Roman\',Times,Georgia,serif;'
        'font-size:0.78rem;color:#a0aec0;font-style:italic;">'
        'From the creator of <a href="https://huggingface.co/spaces/stvident/sqlab" '
        'target="_blank" style="color:#7a8ea0;text-decoration:none;border-bottom:1px dotted #a0aec0;">'
        'SQlab</a></div>'
    )

    # ── Simulator bridge (hidden components for API) ──
    with gr.Row(visible=False):
        api_fault = gr.Textbox()
        api_component = gr.Textbox()
        api_cmd = gr.Textbox()
        api_args = gr.Textbox()
        api_out = gr.Textbox()
        api_reward = gr.Textbox()
        api_start_btn = gr.Button("start_ep")
        api_step_btn = gr.Button("step_ep")

    # Single environment instance (playground is single-user for now)
    _env_instance = [None]

    def _api_start(fault_type, component):
        os.environ["NETOPS_SIM"] = "1"
        from server.environment import NetOpsEnvironment
        from server.ground_truth import resolve_steps, resolve_compound_steps, SOLUTIONS
        _env_instance[0] = NetOpsEnvironment()
        obs = _env_instance[0].reset(fault_type=fault_type, difficulty="easy")
        # Resolve ground truth steps
        gt = _env_instance[0]._scenario.ground_truth
        sol = SOLUTIONS.get(gt.fault_type, {})
        if sol.get("compound"):
            guided = resolve_compound_steps(gt.fault_type,
                        _env_instance[0]._injector._ground_truths
                        if hasattr(_env_instance[0]._injector, '_ground_truths') else [gt])
        else:
            guided = resolve_steps(gt.fault_type, gt.details)
        # Add confirm_fix at the end
        guided.append({"action": "confirm_fix", "args": {}})
        return obs.alert, obs.observation, _json.dumps({
            "steps_taken": obs.steps_taken,
            "max_steps": obs.max_steps,
            "done": obs.done,
            "reward": obs.reward,
            "guided_steps": guided,
        })

    def _api_step(cmd, args_json):
        if _env_instance[0] is None:
            return "Error: no active episode. Click Start Episode first.", "{}"
        from models import NetOpsAction
        args = _json.loads(args_json) if args_json else {}
        action = NetOpsAction(command=cmd, args=args)
        obs = _env_instance[0].step(action)
        return obs.observation, _json.dumps({
            "steps_taken": obs.steps_taken,
            "max_steps": obs.max_steps,
            "done": obs.done,
            "reward": obs.reward,
            "alert": obs.alert,
        })

    api_start_btn.click(
        fn=_api_start,
        inputs=[api_fault, api_component],
        outputs=[api_out, api_args, api_reward],
        api_name="start_episode",
    )
    api_step_btn.click(
        fn=_api_step,
        inputs=[api_cmd, api_args],
        outputs=[api_out, api_reward],
        api_name="step_episode",
    )


# ── JS bridge to call the Gradio API from our custom HTML ──

BRIDGE_JS = """
(function() {
    async function gradioCall(endpoint, args) {
        const origin = window.location.origin;
        const callResp = await fetch(origin + '/gradio_api/call/' + endpoint, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({data: args})
        });
        if (!callResp.ok) {
            const errText = await callResp.text();
            throw new Error('API POST failed (' + callResp.status + '): ' + errText.substring(0, 150));
        }
        const {event_id} = await callResp.json();

        // Poll for result with retries
        for (let attempt = 0; attempt < 3; attempt++) {
            const resultResp = await fetch(origin + '/gradio_api/call/' + endpoint + '/' + event_id);
            if (!resultResp.ok) {
                if (attempt < 2) { await new Promise(r => setTimeout(r, 500)); continue; }
                throw new Error('API GET failed (' + resultResp.status + ')');
            }
            const text = await resultResp.text();
            const dataLine = text.split('\\n').find(l => l.startsWith('data: '));
            if (dataLine) return JSON.parse(dataLine.slice(6));
            // Check for error event
            const errLine = text.split('\\n').find(l => l.startsWith('event: error'));
            if (errLine) {
                const errData = text.split('\\n').find(l => l.startsWith('data: ') && text.indexOf(l) > text.indexOf(errLine));
                throw new Error('Server error: ' + (errData ? errData.slice(6) : 'unknown'));
            }
            if (attempt < 2) { await new Promise(r => setTimeout(r, 500)); continue; }
            throw new Error('No data after retries');
        }
    }

    window.netopsAPI = {
        async startEpisode(fault, component) {
            try {
                const data = await gradioCall('start_episode', [fault, component]);
                return {
                    alert: data[0] || '',
                    observation: data[1] || '',
                    meta: JSON.parse(data[2] || '{}')
                };
            } catch(e) {
                return {alert: '', observation: 'Error connecting to simulator: ' + e.message, meta: {}};
            }
        },
        async stepEpisode(cmd, args) {
            try {
                const data = await gradioCall('step_episode', [cmd, JSON.stringify(args)]);
                return {
                    observation: data[0] || '',
                    meta: JSON.parse(data[1] || '{}')
                };
            } catch(e) {
                return {observation: 'Error: ' + e.message, meta: {}};
            }
        }
    };
})();
"""


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 7860))
    demo.launch(server_name="0.0.0.0", server_port=port,
                share=os.environ.get("SPACE_ID") is None,
                css=CUSTOM_CSS, js=TOOLTIP_JS + PLAYGROUND_JS + EPISODE_JS + BRIDGE_JS)
