"""GRPO RL training for NetOps using TRL 1.2 GRPOTrainer.

Uses environment_factory with NetOpsToolEnv for multi-turn agent RL.
Model learns to investigate, diagnose, remediate, and confirm network faults.

Usage:
    conda activate /data/hf-cache/conda_envs/netops-rl
    CUDA_VISIBLE_DEVICES=1 NETOPS_SIM=1 python training/grpo_train.py
    CUDA_VISIBLE_DEVICES=1 NETOPS_SIM=1 python training/grpo_train.py --model path/to/sft/final
    CUDA_VISIBLE_DEVICES=1,2 NETOPS_SIM=1 python training/grpo_train.py --vllm-mode server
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


def get_git_hash():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
    except Exception:
        return "unknown"


def build_dataset(difficulty="easy", n_prompts=256, seed=42):
    """Build prompt dataset for GRPO rollouts."""
    import random
    from datasets import Dataset

    random.seed(seed)

    FAULT_TYPES_BY_DIFFICULTY = {
        "easy": [
            "link_failure", "ospf_daemon_kill", "bgp_session_kill",
            "latency_spike", "packet_loss", "interface_flapping",
        ],
        "medium": [
            "packet_corruption", "ospf_mtu_mismatch", "ospf_timer_mismatch",
            "ospf_area_mismatch", "ospf_cost_change", "bgp_route_leak",
            "bandwidth_saturation", "packet_reordering", "bgp_community",
            "stale_routes_after_crash", "packet_duplication", "jitter",
        ],
    }

    fault_types = FAULT_TYPES_BY_DIFFICULTY.get(difficulty, [])
    if difficulty == "all":
        fault_types = FAULT_TYPES_BY_DIFFICULTY["easy"] + FAULT_TYPES_BY_DIFFICULTY["medium"]

    prompts = []
    for i in range(n_prompts):
        ft = random.choice(fault_types)
        prompts.append({
            "prompt": [{"role": "user", "content": f"A network fault has been detected. Investigate and fix it."}],
            "fault_type": ft,
            "difficulty": "easy" if ft in FAULT_TYPES_BY_DIFFICULTY["easy"] else "medium",
            "seed": seed + i,
        })

    return Dataset.from_list(prompts)


def outcome_reward(environments, **kwargs) -> list[float]:
    """Binary reward: 1.0 if fault fixed, 0.0 otherwise.
    Primary training signal — verifiable, hack-resistant."""
    return [1.0 if env.fault_fixed else 0.0 for env in environments]


def workflow_reward(environments, **kwargs) -> list[float]:
    """Workflow progress reward: 0.0-1.0 based on how far through the
    investigate→diagnose→remediate pipeline the agent got.
    Uses the environment's phase tracker which is monotonic and sequence-aware."""
    return [env._env._phase for env in environments]


def main():
    parser = argparse.ArgumentParser(description="GRPO RL training for NetOps")
    parser.add_argument("--model", default="Qwen/Qwen3-4B")
    parser.add_argument("--sft-adapter", default=None, help="Path to SFT LoRA adapter to load")
    parser.add_argument("--difficulty", default="easy", choices=["easy", "medium", "all"])
    parser.add_argument("--n-prompts", type=int, default=256)
    parser.add_argument("--num-generations", type=int, default=16, help="G in GRPO (high for binary reward variance)")
    parser.add_argument("--max-completion-length", type=int, default=8192)
    parser.add_argument("--lr", type=float, default=5e-7)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--lora-rank", type=int, default=32)
    parser.add_argument("--lora-alpha", type=int, default=64)
    parser.add_argument("--beta", type=float, default=0.0, help="KL penalty (0 = DAPO)")
    parser.add_argument("--max-tool-iterations", type=int, default=15, help="Max tool-calling turns per episode")
    parser.add_argument("--outcome-weight", type=float, default=1.0)
    parser.add_argument("--workflow-weight", type=float, default=0.3)
    parser.add_argument("--no-vllm", action="store_true", help="Disable vLLM, use native generation")
    parser.add_argument("--vllm-mode", default="server", choices=["colocate", "server"])
    parser.add_argument("--vllm-tp", type=int, default=2, help="vLLM tensor parallel size")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--topology-scales", default="3,3|4,2|3,4")
    args = parser.parse_args()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = Path(f"training/runs/grpo/{timestamp}")
    run_dir.mkdir(parents=True, exist_ok=True)

    scales = [list(map(int, s.split(","))) for s in args.topology_scales.split("|")]

    config = {
        "model": args.model,
        "sft_adapter": args.sft_adapter,
        "difficulty": args.difficulty,
        "n_prompts": args.n_prompts,
        "num_generations": args.num_generations,
        "max_completion_length": args.max_completion_length,
        "lr": args.lr,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "grad_accum": args.grad_accum,
        "lora_rank": args.lora_rank,
        "lora_alpha": args.lora_alpha,
        "beta": args.beta,
        "no_vllm": args.no_vllm,
        "vllm_mode": args.vllm_mode,
        "max_tool_iterations": args.max_tool_iterations,
        "outcome_weight": args.outcome_weight,
        "workflow_weight": args.workflow_weight,
        "vllm_tp": args.vllm_tp,
        "topology_scales": scales,
        "seed": args.seed,
        "git_hash": get_git_hash(),
        "timestamp": timestamp,
        "run_dir": str(run_dir),
    }
    with open(run_dir / "config.json", "w") as f:
        json.dump(config, f, indent=2)

    print(f"Run dir: {run_dir}")
    print(f"Model: {args.model}")
    print(f"GRPO config: G={args.num_generations}, lr={args.lr}, beta={args.beta}")
    print(f"Difficulty: {args.difficulty}, prompts: {args.n_prompts}")

    # --- Configure environment ---
    from training.rl_env import NetOpsToolEnv, configure_env

    configure_env(difficulty=args.difficulty, topology_scales=scales)

    # --- Build dataset ---
    dataset = build_dataset(
        difficulty=args.difficulty,
        n_prompts=args.n_prompts,
        seed=args.seed,
    )
    print(f"Dataset: {len(dataset)} prompts")

    # --- Load model ---
    from peft import LoraConfig
    from trl import GRPOTrainer, GRPOConfig

    peft_config = LoraConfig(
        r=args.lora_rank,
        lora_alpha=args.lora_alpha,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_dropout=0,
        task_type="CAUSAL_LM",
    )

    training_args = GRPOConfig(
        output_dir=str(run_dir / "checkpoints"),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_steps=10,
        num_generations=args.num_generations,
        generation_batch_size=args.num_generations,
        max_completion_length=args.max_completion_length,
        max_tool_calling_iterations=args.max_tool_iterations,
        beta=args.beta,
        loss_type="dapo",
        scale_rewards="group",
        reward_weights=[args.outcome_weight, args.workflow_weight],
        mask_truncated_completions=True,
        use_vllm=not args.no_vllm,
        vllm_mode=args.vllm_mode if not args.no_vllm else "colocate",
        vllm_tensor_parallel_size=args.vllm_tp if not args.no_vllm else 1,
        vllm_max_model_length=args.max_completion_length * 2 if not args.no_vllm else None,
        vllm_gpu_memory_utilization=float(os.environ.get("VLLM_MEM_UTIL", "0.3")) if args.vllm_mode == "colocate" else 0.85,
        vllm_enable_sleep_mode=True if args.vllm_mode == "colocate" else False,
        bf16=True,
        logging_steps=1,
        save_strategy="steps",
        save_steps=50,
        save_total_limit=3,
        seed=args.seed,
        report_to="none",
        log_completions=True,
        chat_template_kwargs={"enable_thinking": False},
        gradient_checkpointing=True,
    )

    model_id = args.model
    if args.sft_adapter:
        from peft import PeftModel
        from transformers import AutoModelForCausalLM
        import torch
        print(f"Loading base model + SFT adapter from {args.sft_adapter}")
        base_model = AutoModelForCausalLM.from_pretrained(
            args.model, torch_dtype=torch.bfloat16, device_map="auto"
        )
        model = PeftModel.from_pretrained(base_model, args.sft_adapter)
        model = model.merge_and_unload()
        merged_path = run_dir / "merged_sft"
        model.save_pretrained(str(merged_path))
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(args.model)
        tok.save_pretrained(str(merged_path))
        model_id = str(merged_path)
        del model, base_model
        import torch
        torch.cuda.empty_cache()
        print(f"Merged SFT model saved to {merged_path}")

    # --- Logging callback ---
    from transformers import TrainerCallback

    class JSONLLogger:
        def __init__(self, path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self.f = open(path, "w")
        def log(self, data):
            self.f.write(json.dumps(data) + "\n")
            self.f.flush()
        def close(self):
            self.f.close()

    train_logger = JSONLLogger(str(run_dir / "train_log.jsonl"))

    REWARD_LOG_KEYS = [
        "loss", "learning_rate", "grad_norm",
        "reward/outcome_reward/mean", "reward/outcome_reward/std",
        "reward/workflow_reward/mean", "reward/workflow_reward/std",
        "reward", "reward_std",
        "frac_reward_zero_std",
        "completion_length/mean", "completion_length/std",
        "kl", "clip_ratio",
    ]

    class GRPOLoggingCallback(TrainerCallback):
        def on_log(self, cb_args, state, control, logs=None, **kwargs):
            if logs and state.global_step > 0:
                entry = {
                    "step": state.global_step,
                    "epoch": round(state.epoch, 3) if state.epoch else 0,
                    "timestamp": time.time(),
                }
                for k in REWARD_LOG_KEYS:
                    if k in logs:
                        entry[k] = logs[k]
                train_logger.log(entry)

    if args.vllm_mode == "server" and not args.no_vllm:
        import torch
        gpu_idx = int(os.environ.get("GRPO_TRAIN_DEVICE", "0"))
        torch.cuda.set_device(gpu_idx)

    trainer = GRPOTrainer(
        model=model_id,
        reward_funcs=[outcome_reward, workflow_reward],
        train_dataset=dataset,
        args=training_args,
        peft_config=peft_config,
        environment_factory=NetOpsToolEnv,
        callbacks=[GRPOLoggingCallback()],
    )

    # --- Train ---
    t0 = time.time()
    print(f"\nStarting GRPO training at {datetime.now().strftime('%H:%M:%S')}")
    result = trainer.train()
    elapsed = time.time() - t0

    print(f"\nGRPO training complete in {elapsed:.0f}s ({elapsed/60:.1f}min)")
    print(f"  Final loss: {result.training_loss:.4f}")

    # --- Save ---
    final_dir = run_dir / "final"
    trainer.save_model(str(final_dir))
    print(f"  Saved model to {final_dir}")

    summary = {
        "training_loss": result.training_loss,
        "elapsed_seconds": elapsed,
        "total_steps": result.global_step,
        "model": args.model,
        "sft_adapter": args.sft_adapter,
        "difficulty": args.difficulty,
        "num_generations": args.num_generations,
        "reward_weights": [args.outcome_weight, args.workflow_weight],
        "run_dir": str(run_dir),
    }
    with open(run_dir / "summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    train_logger.close()
    print(f"\nLogs: {run_dir / 'train_log.jsonl'}")
    print(f"Config: {run_dir / 'config.json'}")


if __name__ == "__main__":
    main()
