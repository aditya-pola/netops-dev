"""Collect distillation data by running Claude against NetOps sim.

Uses `claude -p` for each turn. Saves in SFT tool-calling format.

Usage:
    NETOPS_SIM=1 python distillation/collect.py
    NETOPS_SIM=1 python distillation/collect.py --faults link_failure,packet_loss --n-seeds 3
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("NETOPS_SIM", "1")

from server.environment import NetOpsEnvironment
from models import NetOpsAction

# Reuse tool definitions from SFT pipeline
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "training"))
from convert_sft_to_toolcall import TOOL_DEFINITIONS

TOOL_NAMES = [t["function"]["name"] for t in TOOL_DEFINITIONS]

SYSTEM_PROMPT = """You are an expert network operations engineer diagnosing and fixing faults in a multi-AS network running OSPF within each AS and eBGP between ASes.

Strategy:
1. Investigate: use 2-3 DIFFERENT query types to understand the fault
2. Diagnose: identify the fault type and affected component
3. Remediate: apply 1-2 targeted fix actions matching your diagnosis
4. Verify: query again to confirm the fix worked
5. End: call confirm_fix() once you believe the issue is resolved"""

AVAILABLE_TOOLS_TEXT = "\n".join(
    f"- {t['function']['name']}: {t['function']['description']} | params: {json.dumps(t['function']['parameters'].get('properties', {}))}"
    for t in TOOL_DEFINITIONS
)

ALL_FAULTS = [
    "link_failure", "latency_spike", "packet_loss", "packet_corruption",
    "packet_duplication", "packet_reordering", "interface_flapping",
    "ospf_cost_change", "ospf_timer_mismatch", "ospf_mtu_mismatch",
    "ospf_area_mismatch", "ospf_daemon_kill", "bgp_session_kill",
    "bgp_route_withdrawal", "bandwidth_throttle", "bandwidth_saturation",
    "unidirectional_failure", "jitter", "bgp_blackhole", "bgp_hijack",
    "bgp_local_pref", "bgp_prepend", "bgp_community", "bgp_route_leak",
    "bgp_prefix_filter", "bgp_session_flood", "selective_drop",
    "network_partition", "control_plane_isolation", "cpu_exhaustion",
    "redistribution_loop", "stale_routes_after_crash",
    "silent_blackhole_aggregate", "routing_loop",
]


def call_claude(prompt: str, model: str = "sonnet") -> str:
    """Call claude -p and return response text."""
    result = subprocess.run(
        ["claude", "-p", prompt, "--model", model, "--output-format", "text"],
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"claude -p failed: {result.stderr[:200]}")
    return result.stdout.strip()


def parse_tool_call(response: str) -> dict | None:
    """Extract tool name and arguments from Claude's response."""
    # Try to find JSON block
    for start_marker in ["```json\n", "```\n", ""]:
        idx = response.find(start_marker) if start_marker else 0
        if idx >= 0:
            text = response[idx + len(start_marker):]
            text = text.split("```")[0] if "```" in text else text
            # Find JSON object
            brace_start = text.find("{")
            if brace_start >= 0:
                depth = 0
                for i, c in enumerate(text[brace_start:], brace_start):
                    if c == "{": depth += 1
                    elif c == "}": depth -= 1
                    if depth == 0:
                        try:
                            data = json.loads(text[brace_start:i+1])
                            name = data.get("name", data.get("tool", data.get("command")))
                            args = data.get("arguments", data.get("args", data.get("parameters", {})))
                            if isinstance(args, str):
                                args = json.loads(args)
                            if name and name in TOOL_NAMES:
                                return {"name": name, "arguments": args}
                        except (json.JSONDecodeError, TypeError):
                            pass
                        break
    return None


def build_prompt(conversation_history: list[dict], tools_text: str) -> str:
    """Build the full prompt for claude -p from conversation history."""
    parts = [SYSTEM_PROMPT, "", "AVAILABLE TOOLS:", tools_text, ""]

    for msg in conversation_history:
        if msg["role"] == "user":
            parts.append(f"USER:\n{msg['content']}")
        elif msg["role"] == "assistant":
            parts.append(f"ASSISTANT:\n{msg['content']}")
        elif msg["role"] == "tool_result":
            parts.append(f"TOOL RESULT:\n{msg['content']}")
        parts.append("")

    parts.append("Respond with ONLY a JSON object: {\"name\": \"tool_name\", \"arguments\": {...}}")
    parts.append("No explanation, just the JSON.")
    return "\n".join(parts)


def run_episode(fault_type: str, scale: tuple, seed: int,
                max_steps: int = 20, model: str = "sonnet") -> dict:
    """Run one episode with Claude as the policy."""
    env = NetOpsEnvironment()

    try:
        obs = env.reset(seed=seed, difficulty="easy" if fault_type in ALL_FAULTS[:6] else "medium",
                        fault_type=fault_type, routers_per_as=scale[0], num_ases=scale[1])
    except Exception as e:
        env.close()
        return {"success": False, "error": f"Reset failed: {e}", "fault_type": fault_type}

    # Build messages in SFT format (for saving)
    sft_messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"ALERT: {obs.alert}\n\nOBSERVATION:\n{obs.observation}\n\nInvestigate, fix, and confirm."},
    ]

    # Conversation history for prompting Claude
    conv_history = [
        {"role": "user", "content": f"ALERT: {obs.alert}\n\nOBSERVATION:\n{obs.observation}\n\nInvestigate, fix, and confirm."},
    ]

    history = []
    success = False
    last_action = None
    repeat_count = 0

    for step in range(1, max_steps + 1):
        prompt = build_prompt(conv_history, AVAILABLE_TOOLS_TEXT)

        try:
            response = call_claude(prompt, model=model)
        except Exception as e:
            history.append({"step": step, "error": f"Claude call failed: {e}"})
            break

        tool_call = parse_tool_call(response)
        if tool_call is None:
            tool_call = {"name": "query_topology", "arguments": {}}

        # Detect loops
        action_key = json.dumps(tool_call, sort_keys=True)
        if action_key == last_action:
            repeat_count += 1
            if repeat_count >= 3:
                history.append({"step": step, "error": "Loop detected"})
                break
        else:
            repeat_count = 0
            last_action = action_key

        # Add assistant message in SFT format
        call_id = f"call_{step}"
        sft_messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {
                    "name": tool_call["name"],
                    "arguments": json.dumps(tool_call["arguments"]),
                },
            }],
        })

        conv_history.append({"role": "assistant", "content": json.dumps(tool_call)})

        # Execute in sim
        try:
            action = NetOpsAction(command=tool_call["name"], args=tool_call["arguments"])
            obs = env.step(action)
        except Exception as e:
            sft_messages.append({"role": "tool", "tool_call_id": call_id, "content": f"Error: {e}"})
            conv_history.append({"role": "tool_result", "content": f"Error: {e}"})
            history.append({"step": step, "action": tool_call, "error": str(e)})
            if obs.done:
                success = "Fault fixed: True" in obs.observation
                break
            continue

        tool_result = obs.observation
        sft_messages.append({"role": "tool", "tool_call_id": call_id, "content": tool_result})
        conv_history.append({"role": "tool_result", "content": tool_result[:2000]})

        history.append({
            "step": step,
            "action": tool_call,
            "reward": obs.reward,
            "done": obs.done,
        })

        if obs.done:
            success = "Fault fixed: True" in obs.observation
            break

    env.close()

    return {
        "success": success,
        "fault_type": fault_type,
        "scale": f"{scale[0]}x{scale[1]}",
        "seed": seed,
        "steps": len(history),
        "messages": sft_messages,
        "tools": TOOL_DEFINITIONS,
        "history": history,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--faults", default=None, help="Comma-separated fault types (default: all)")
    parser.add_argument("--scales", default="3,3|4,2|3,4", help="Topology scales")
    parser.add_argument("--n-seeds", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--out-dir", default="distillation/data")
    args = parser.parse_args()

    faults = args.faults.split(",") if args.faults else ALL_FAULTS
    scales = [tuple(map(int, s.split(","))) for s in args.scales.split("|")]

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = Path(args.out_dir) / f"run_{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    out_file = run_dir / "episodes.jsonl"
    log_file = run_dir / "log.jsonl"

    # Save config
    with open(run_dir / "config.json", "w") as f:
        json.dump(vars(args) | {"timestamp": timestamp, "faults": faults,
                                 "scales": [list(s) for s in scales]}, f, indent=2)

    total = len(faults) * len(scales) * args.n_seeds
    print(f"Collecting {total} episodes: {len(faults)} faults × {len(scales)} scales × {args.n_seeds} seeds")
    print(f"Output: {out_file}")

    successes = 0
    failures = 0
    t0 = time.time()

    with open(out_file, "w") as f_out, open(log_file, "w") as f_log:
        idx = 0
        for fault_type in faults:
            for scale in scales:
                for seed_offset in range(args.n_seeds):
                    seed = 42 + seed_offset * 100
                    idx += 1

                    print(f"[{idx}/{total}] {fault_type} {scale[0]}x{scale[1]} seed={seed}...", end=" ", flush=True)

                    result = run_episode(fault_type, scale, seed,
                                         max_steps=args.max_steps, model=args.model)

                    if result["success"]:
                        successes += 1
                        print(f"PASS ({result['steps']} steps)")
                        # Save in SFT format
                        f_out.write(json.dumps({
                            "messages": result["messages"],
                            "tools": result["tools"],
                        }) + "\n")
                        f_out.flush()
                    else:
                        failures += 1
                        err = result.get("error", "not fixed")
                        print(f"FAIL ({result.get('steps', 0)} steps) - {err}")

                    # Log everything
                    f_log.write(json.dumps({
                        "fault_type": fault_type,
                        "scale": result.get("scale"),
                        "seed": seed,
                        "success": result["success"],
                        "steps": result.get("steps", 0),
                        "error": result.get("error"),
                    }) + "\n")
                    f_log.flush()

    elapsed = time.time() - t0
    print(f"\nDone in {elapsed:.0f}s ({elapsed/60:.1f}min)")
    print(f"Success: {successes}/{total} ({100*successes/total:.1f}%)")
    print(f"Output: {out_file} ({successes} episodes)")


if __name__ == "__main__":
    main()
