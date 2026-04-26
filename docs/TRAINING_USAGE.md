# Training Usage

## Prerequisites

Two conda environments:
- **`netops`**: sim, tests, eval, data generation — no ML dependencies
- **`netops-train`**: SFT/RL training — torch, unsloth, TRL, peft, vLLM

Hardware: 8x NVIDIA A40 (46GB each), shared machine.

## SFT Data Generation

Generate expert rollouts through the Python sim. Run in `netops` env (no GPU needed).

```bash
# Test run (1 seed per fault, 54 episodes)
conda activate netops && NETOPS_SIM=1 python -u training/generate_sft_data.py --seeds 1 --output training/data/sft_test.jsonl

# Full dataset (7 seeds, ~371 episodes)
conda activate netops && NETOPS_SIM=1 python -u training/generate_sft_data.py --seeds 7 --output training/data/sft_train.jsonl
```

Split into train/val:
```bash
conda activate netops && python -c "
from training.data_utils import split_dataset
print(split_dataset('training/data/sft_train.jsonl', 'training/data/sft_train_split.jsonl', 'training/data/sft_val.jsonl'))
"
```

## SFT Training

LoRA fine-tune on expert trajectories. Uses Unsloth + TRL SFTTrainer, single GPU.

### Quick start

```bash
# Full run — Qwen3-4B, 3 epochs, LoRA rank=32
conda activate netops-train && CUDA_VISIBLE_DEVICES=0 python -u training/sft_train.py

# Smoke test — 0.6B model, 1 epoch
conda activate netops-train && CUDA_VISIBLE_DEVICES=0 python -u training/sft_train.py \
    --model unsloth/Qwen3-0.6B --epochs 1 --batch-size 2 --grad-accum 1
```

### Arguments

| Arg | Default | Description |
|-----|---------|-------------|
| `--model` | `unsloth/Qwen3-4B` | HF model name (Unsloth format) |
| `--train-data` | `training/data/sft_train_split.jsonl` | Training JSONL |
| `--val-data` | `training/data/sft_val.jsonl` | Validation JSONL |
| `--epochs` | 3 | Number of epochs |
| `--batch-size` | 2 | Per-device batch size |
| `--grad-accum` | 4 | Gradient accumulation steps (effective bs = batch-size × grad-accum) |
| `--lr` | 2e-4 | Learning rate |
| `--max-seq-length` | 4096 | Max sequence length |
| `--lora-rank` | 32 | LoRA rank |
| `--lora-alpha` | 64 | LoRA alpha |
| `--warmup-steps` | 10 | LR warmup steps |
| `--no-4bit` | (flag) | Disable 4-bit quantization |
| `--seed` | 42 | Random seed |

### Run directory structure

Each run creates a timestamped directory:

```
training/runs/sft/{YYYYMMDD_HHMMSS}/
  config.json          # all hyperparameters + git hash
  train_log.jsonl      # per-step: step, epoch, loss, lr, grad_norm, eval_loss
  summary.json         # final metrics: train_loss, eval_loss, elapsed_seconds
  checkpoints/         # intermediate checkpoints (save_total_limit=2)
  final/               # final LoRA adapter + tokenizer
    adapter_config.json
    adapter_model.safetensors
    tokenizer.json
    tokenizer_config.json
```

### GPU selection

Pick a free GPU before starting:
```bash
# Check GPU availability
nvidia-smi --query-gpu=index,memory.free,memory.total --format=csv

# Or use the built-in allocator
conda activate netops-train && python -c "from training.gpu_allocator import gpu_status; print(gpu_status())"

# Then set CUDA_VISIBLE_DEVICES to a free GPU
CUDA_VISIBLE_DEVICES=3 python -u training/sft_train.py
```

### Expected results

| Model | Epochs | Train loss | Eval loss | Time | VRAM |
|-------|--------|------------|-----------|------|------|
| Qwen3-0.6B | 1 | 0.17 | 0.22 | ~1 min | ~3 GB |
| Qwen3-4B | 3 | TBD | TBD | ~10-15 min | ~12 GB |

### Quick plot of training loss

```bash
conda activate netops-train && python -c "
import json, sys
run_dir = sys.argv[1]
with open(f'{run_dir}/train_log.jsonl') as f:
    entries = [json.loads(l) for l in f if 'loss' in json.loads(l)]
for e in entries:
    bar = '█' * int(e['loss'] * 20)
    print(f'step {e[\"step\"]:3d} | loss {e[\"loss\"]:.4f} | {bar}')
" training/runs/sft/<timestamp>
```

## SFT Evaluation

TODO — `training/sft_eval.py` will load a checkpoint and run the 54-fault eval benchmark, comparing to the 25.9% zero-shot baseline.

## RL Training (GRPO)

TODO — Phase 3, using veRL with RAGEN-style gym environment interface.

### Planned stack
- **Framework**: veRL + GRPO (not TRL — veRL natively supports multi-turn env rollouts)
- **Rollout engine**: vLLM colocated on same GPUs as training
- **Environment**: RAGEN `BaseLanguageBasedEnv` adapter wrapping `NetOpsEnvironment`
- **Rewards**: binary (fault fixed) + auxiliary (7-component reward) + format (valid JSON)
- **Curriculum**: easy faults first → medium → all 54
- **Config**: G=8, beta=0 (DAPO), LoRA continued from SFT checkpoint

### Planned usage (subject to change)

```bash
# Will look something like:
conda activate netops-train && python -u training/grpo_train.py \
    --sft-checkpoint training/runs/sft/<timestamp>/final \
    --num-gpus 4
```

## Reference repos

Cloned in `vendor/` for reference:
- `vendor/verl/` — volcengine/verl (RL training framework)
- `vendor/RAGEN/` — RAGEN-AI/RAGEN (agent RL with gym-style envs on top of veRL)
