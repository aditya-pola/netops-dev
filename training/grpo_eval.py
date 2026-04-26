"""Evaluate a GRPO-trained model on the fault benchmark.

Loads merged model or base+adapter, runs episodes using the same
tool-calling format the model was trained with.

Usage:
    conda activate /data/hf-cache/conda_envs/netops-rl
    CUDA_VISIBLE_DEVICES=0 NETOPS_SIM=1 python training/grpo_eval.py \
        --model /data/hf-cache/netops_runs/merged_sft_qwen3_0.6b \
        --adapter training/runs/grpo/20260426_055001/final
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("NETOPS_SIM", "1")

EASY_FAULTS = [
    "link_failure", "ospf_daemon_kill", "bgp_session_kill",
    "latency_spike", "packet_loss", "interface_flapping",
]

MEDIUM_FAULTS = [
    "packet_corruption", "ospf_mtu_mismatch", "ospf_timer_mismatch",
    "ospf_area_mismatch", "ospf_cost_change", "bgp_route_leak",
    "bandwidth_saturation", "packet_reordering", "bgp_community",
    "stale_routes_after_crash", "packet_duplication", "jitter",
]


def run_episode(model, tokenizer, fault_type, difficulty, max_steps=15, seed=42):
    """Run one eval episode using the environment + tool-calling generation."""
    import torch
    from server.environment import NetOpsEnvironment
    from models import NetOpsAction
    from training.rl_env import NetOpsToolEnv

    env_inner = NetOpsEnvironment()
    obs = env_inner.reset(seed=seed, difficulty=difficulty, fault_type=fault_type,
                          routers_per_as=3, num_ases=3)

    tools_schema = []
    temp_env = NetOpsToolEnv()
    for method_name in dir(temp_env):
        if method_name.startswith('_') or method_name in ('reset', 'fault_fixed', 'reward',
                                                           'cumulative_reward', 'done', 'steps'):
            continue
        method = getattr(temp_env, method_name)
        if callable(method) and hasattr(method, '__doc__') and method.__doc__:
            import inspect
            sig = inspect.signature(method)
            params = {}
            required = []
            for pname, param in sig.parameters.items():
                if pname == 'self':
                    continue
                ptype = "string"
                if param.annotation == int:
                    ptype = "integer"
                params[pname] = {"type": ptype, "description": str(param)}
                if param.default is inspect.Parameter.empty:
                    required.append(pname)
            tools_schema.append({
                "type": "function",
                "function": {
                    "name": method_name,
                    "description": method.__doc__.split('\n')[0],
                    "parameters": {"type": "object", "properties": params, "required": required},
                }
            })

    messages = [
        {"role": "system", "content": "You are a network operations agent. Investigate and fix network faults using the available tools."},
        {"role": "user", "content": f"ALERT: {obs.alert}\n\nOBSERVATION:\n{obs.observation}"},
    ]

    history = []
    for step in range(1, max_steps + 1):
        text = tokenizer.apply_chat_template(
            messages, tools=tools_schema, tokenize=False,
            add_generation_prompt=True, enable_thinking=False,
        )
        inputs = tokenizer(text, return_tensors="pt", truncation=True, max_length=8192).to(model.device)

        with torch.no_grad():
            outputs = model.generate(
                **inputs, max_new_tokens=512, temperature=0.1,
                do_sample=True, pad_token_id=tokenizer.pad_token_id,
            )

        new_tokens = outputs[0][inputs["input_ids"].shape[1]:]
        response = tokenizer.decode(new_tokens, skip_special_tokens=False).strip()

        # Parse tool call from response
        action_dict = parse_tool_call(response)
        if action_dict is None:
            action_dict = {"command": "noop", "args": {}}

        messages.append({"role": "assistant", "content": response})

        try:
            action = NetOpsAction(command=action_dict["command"], args=action_dict.get("args", {}))
            obs = env_inner.step(action)
        except Exception as e:
            history.append({"step": step, "action": action_dict, "error": str(e)})
            break

        history.append({
            "step": step,
            "action": action_dict,
            "reward": obs.reward,
            "done": obs.done,
        })

        if obs.done:
            break

        messages.append({"role": "user", "content": obs.observation})

    env_inner.close()
    success = obs.done and "Fault fixed: True" in obs.observation
    return {
        "fault_type": fault_type,
        "difficulty": difficulty,
        "success": success,
        "steps": len(history),
        "history": history,
    }


def parse_tool_call(response):
    """Extract tool call from model response."""
    import re
    # Try <tool_call> format
    match = re.search(r'<tool_call>\s*(\{.*?\})\s*</tool_call>', response, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            return {"command": data.get("name", "noop"), "args": data.get("arguments", {})}
        except json.JSONDecodeError:
            pass
    # Try raw JSON
    match = re.search(r'\{[^{}]*"name"\s*:\s*"([^"]+)"[^{}]*"arguments"\s*:\s*(\{[^{}]*\})', response)
    if match:
        try:
            args = json.loads(match.group(2))
            return {"command": match.group(1), "args": args}
        except json.JSONDecodeError:
            pass
    return None


def main():
    parser = argparse.ArgumentParser(description="Evaluate GRPO model")
    parser.add_argument("--model", required=True, help="Base/merged model path")
    parser.add_argument("--adapter", default=None, help="LoRA adapter path")
    parser.add_argument("--max-steps", type=int, default=15)
    parser.add_argument("--difficulty", default="easy", choices=["easy", "medium", "all"])
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    print(f"Loading model: {args.model}")
    model = AutoModelForCausalLM.from_pretrained(
        args.model, torch_dtype=torch.bfloat16, device_map="auto",
        attn_implementation="sdpa",
    )

    if args.adapter:
        from peft import PeftModel
        print(f"Loading adapter: {args.adapter}")
        model = PeftModel.from_pretrained(model, args.adapter)
        model = model.merge_and_unload()

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    model.eval()

    faults = EASY_FAULTS if args.difficulty == "easy" else MEDIUM_FAULTS
    if args.difficulty == "all":
        faults = EASY_FAULTS + MEDIUM_FAULTS

    print(f"\nEvaluating {len(faults)} faults ({args.difficulty}), max {args.max_steps} steps\n")

    results = []
    for i, ft in enumerate(faults):
        diff = "easy" if ft in EASY_FAULTS else "medium"
        result = run_episode(model, tokenizer, ft, diff,
                             max_steps=args.max_steps, seed=args.seed)
        results.append(result)
        status = "PASS" if result["success"] else "FAIL"
        print(f"  {i+1:2d}/{len(faults)} [{status}] {ft:30s} steps={result['steps']}")

    solved = sum(1 for r in results if r["success"])
    print(f"\nResult: {solved}/{len(results)} solved ({100*solved/len(results):.1f}%)")

    # Save results
    out_path = f"results/grpo_eval_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    os.makedirs("results", exist_ok=True)
    with open(out_path, "w") as f:
        json.dump({"solved": solved, "total": len(results),
                   "solve_rate": solved/len(results), "episodes": results}, f, indent=2)
    print(f"Saved to {out_path}")


if __name__ == "__main__":
    main()
