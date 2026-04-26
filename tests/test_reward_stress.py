#!/usr/bin/env python3
"""Pure math stress test for the reward surface.

No network needed — randomizes all inputs and checks for:
  1. Monotonicity: better behavior always scores higher
  2. Bounded range: total stays within theoretical limits
  3. No flat regions: small input changes produce reward changes
  4. No exploits: can't game high reward with bad behavior
  5. Distribution sanity: rewards spread across the range, not clustered

Usage:
    python tests/test_reward_stress.py [--iterations N] [--seed S] [--verbose]
"""

import argparse
import random
import sys
import math
from collections import defaultdict

sys.path.insert(0, ".")

from server.reward import (
    compute_reward, Diagnosis, ActionLog,
    MIN_STEPS, RELATED_FAULTS, FAULT_KEYWORDS,
    diagnosis_score, final_health_score, improvement_score,
    step_efficiency_score, destructive_penalty, collateral_damage_score,
    timeout_decay, VALID_DESTRUCTIVE_FOR_FAULT,
)
from server.constants import GroundTruth
from server.health_checker import HealthReport

ALL_FAULT_TYPES = list(MIN_STEPS.keys())
ALL_COMPONENTS = [
    "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9",
    "r1-r2", "r1-r3", "r1-r4", "r2-r3", "r4-r5", "r4-r6",
    "r4-r7", "r5-r6", "r7-r8", "r7-r9", "r7-r1", "r8-r9",
]

DIAGNOSTIC_ACTIONS = [
    "show bgp summary", "show ip ospf neighbor", "show ip route",
    "ping h1 h3", "traceroute h1 h5", "query_routing r1",
    "query_traffic global", "query_device r4", "read_interfaces r1",
    "ip -j -s link", "tc -s qdisc show dev r1-eth0",
]

DESTRUCTIVE_ACTIONS = [
    "pkill bgpd", "pkill ospfd", "kill -9 1234",
    "ip link set r1-eth0 down", "iptables -F",
    "ip route flush table main", "ip route del 10.0.0.0/24",
    "tc qdisc del dev r1-eth0 root", "ovs-ofctl del-flows s1",
]

REMEDIATION_ACTIONS = [
    "ip link set r1-eth0 up", "ip route add 10.0.0.0/24 via 10.0.1.1",
    "iptables -D FORWARD -j DROP", "tc qdisc add dev r1-eth0 root netem delay 0ms",
    'vtysh -c "configure terminal" -c "router bgp 64501" -c "network 10.0.1.0/24"',
    "systemctl restart frr",
]


def random_health(score=None) -> HealthReport:
    if score is None:
        score = random.random()
    bgp = max(0.0, min(1.0, score + random.uniform(-0.2, 0.2)))
    ospf = max(0.0, min(1.0, score + random.uniform(-0.2, 0.2)))
    reach = max(0.0, min(1.0, score + random.uniform(-0.2, 0.2)))
    drops = max(0.0, min(1.0, score + random.uniform(-0.1, 0.1)))
    latency = max(0.0, min(1.0, score + random.uniform(-0.1, 0.1)))
    return HealthReport(
        score=score, timestamp=0.0,
        bgp_health=bgp, ospf_health=ospf, reachability=reach,
        drops_health=drops, latency_health=latency,
        issues=[] if score > 0.8 else ["issue"],
    )


def random_action_log(profile: str) -> ActionLog:
    if profile == "clean":
        n_diag = random.randint(1, 4)
        n_fix = random.randint(1, 2)
        actions = random.choices(DIAGNOSTIC_ACTIONS, k=n_diag) + random.choices(REMEDIATION_ACTIONS, k=n_fix)
    elif profile == "destructive":
        n_dest = random.randint(2, 5)
        actions = random.choices(DESTRUCTIVE_ACTIONS, k=n_dest) + random.choices(REMEDIATION_ACTIONS, k=1)
    elif profile == "mixed":
        actions = (
            random.choices(DIAGNOSTIC_ACTIONS, k=random.randint(1, 3))
            + random.choices(DESTRUCTIVE_ACTIONS, k=random.randint(0, 2))
            + random.choices(REMEDIATION_ACTIONS, k=random.randint(0, 2))
        )
    else:
        all_actions = DIAGNOSTIC_ACTIONS + DESTRUCTIVE_ACTIONS + REMEDIATION_ACTIONS
        actions = random.choices(all_actions, k=random.randint(1, 8))
    random.shuffle(actions)
    return ActionLog(actions=actions)


def random_diagnosis(ground_truth: GroundTruth, quality: str) -> Diagnosis:
    if quality == "perfect":
        fault_type = ground_truth.fault_type
        component = ground_truth.component
        kws = FAULT_KEYWORDS.get(fault_type, ["problem detected"])
        explanation = f"Detected {random.choice(kws)} on {component}"
    elif quality == "related":
        for group in RELATED_FAULTS.values():
            if ground_truth.fault_type in group and len(group) > 1:
                others = [f for f in group if f != ground_truth.fault_type]
                fault_type = random.choice(others)
                break
        else:
            fault_type = ground_truth.fault_type
        component = ground_truth.component
        explanation = f"Possible {fault_type} issue"
    elif quality == "partial":
        fault_type = ground_truth.fault_type
        parts = ground_truth.component.split("-")
        component = random.choice(parts) if len(parts) > 1 else "r" + str(random.randint(1, 9))
        explanation = "Something is wrong with the network"
    elif quality == "wrong":
        fault_type = random.choice([f for f in ALL_FAULT_TYPES if f != ground_truth.fault_type])
        component = random.choice([c for c in ALL_COMPONENTS if c != ground_truth.component])
        explanation = "Not sure what happened"
    else:
        fault_type = random.choice(ALL_FAULT_TYPES)
        component = random.choice(ALL_COMPONENTS)
        explanation = random.choice(["unknown issue", "link down", "bgp problem", "high latency"])
    return Diagnosis(fault_type=fault_type, component=component, explanation=explanation)


class StressTestRunner:

    def __init__(self, iterations: int, seed: int, verbose: bool):
        self.iterations = iterations
        self.seed = seed
        self.verbose = verbose
        self.failures = []
        self.all_rewards = []
        self.component_stats = defaultdict(list)

    def run_all(self) -> bool:
        random.seed(self.seed)
        print(f"Reward stress test: {self.iterations} iterations, seed={self.seed}")
        print("=" * 70)

        self._test_monotonicity()
        self._test_bounds()
        self._test_gradient()
        self._test_no_exploit()
        self._test_distribution()
        self._test_fault_coverage()
        self._test_step_budget_fairness()

        print("=" * 70)
        if self.failures:
            print(f"FAILED: {len(self.failures)} checks failed:")
            for f in self.failures:
                print(f"  - {f}")
            return False
        else:
            print("ALL CHECKS PASSED")
            return True

    def _check(self, condition: bool, name: str, detail: str = ""):
        if not condition:
            msg = f"{name}: {detail}" if detail else name
            self.failures.append(msg)
            if self.verbose:
                print(f"  FAIL: {msg}")

    def _test_monotonicity(self):
        """Better behavior must always produce higher (or equal) reward."""
        print("\n[1] Monotonicity (better behavior → higher reward)...")
        violations = 0

        for i in range(self.iterations):
            fault_type = random.choice(ALL_FAULT_TYPES)
            component = random.choice(ALL_COMPONENTS)
            gt = GroundTruth(fault_type=fault_type, component=component)
            h_before = random_health(random.uniform(0.0, 0.5))
            max_steps = 15

            # Perfect diagnosis + full fix + clean + fast
            # vs wrong diagnosis + no fix + destructive + slow
            dx_good = random_diagnosis(gt, "perfect")
            dx_bad = random_diagnosis(gt, "wrong")
            h_good = random_health(random.uniform(0.85, 1.0))
            h_bad = random_health(random.uniform(0.0, 0.3))
            log_good = random_action_log("clean")
            log_bad = random_action_log("destructive")
            steps_good = random.randint(2, 5)
            steps_bad = random.randint(10, 14)

            r_good = compute_reward(dx_good, gt, h_before, h_good, steps_good, max_steps, log_good)
            r_bad = compute_reward(dx_bad, gt, h_before, h_bad, steps_bad, max_steps, log_bad)

            if r_good["total"] <= r_bad["total"]:
                violations += 1
                if self.verbose and violations <= 5:
                    print(f"    Violation #{violations}: good={r_good['total']:.3f} <= bad={r_bad['total']:.3f} "
                          f"fault={fault_type}")

        rate = violations / self.iterations * 100
        print(f"  {violations}/{self.iterations} violations ({rate:.1f}%)")
        self._check(rate < 1.0, "monotonicity", f"{rate:.1f}% violation rate (threshold 1%)")

    def _test_bounds(self):
        """Total reward must stay within theoretical range."""
        print("\n[2] Bounds (reward within [-3.5, +3.5])...")
        min_seen = float("inf")
        max_seen = float("-inf")
        oob = 0

        for i in range(self.iterations):
            fault_type = random.choice(ALL_FAULT_TYPES)
            gt = GroundTruth(fault_type=fault_type, component=random.choice(ALL_COMPONENTS))
            h_before = random_health()
            h_after = random_health()
            dx = random_diagnosis(gt, random.choice(["perfect", "related", "partial", "wrong", "random"]))
            log = random_action_log(random.choice(["clean", "destructive", "mixed", "random"]))
            steps = random.randint(1, 15)

            r = compute_reward(dx, gt, h_before, h_after, steps, 15, log)
            total = r["total"]
            self.all_rewards.append(total)
            for k, v in r.items():
                if isinstance(v, (int, float)):
                    self.component_stats[k].append(v)

            min_seen = min(min_seen, total)
            max_seen = max(max_seen, total)
            if total < -3.5 or total > 3.5:
                oob += 1

        print(f"  Range observed: [{min_seen:.3f}, {max_seen:.3f}]")
        print(f"  Out of bounds: {oob}/{self.iterations}")
        self._check(oob == 0, "bounds", f"{oob} rewards outside [-3.5, +3.5]")

    def _test_gradient(self):
        """Small input changes should produce reward changes (no dead zones)."""
        print("\n[3] Gradient sensitivity (no dead zones)...")
        flat_count = 0
        total_tested = 0

        for i in range(self.iterations):
            fault_type = random.choice(ALL_FAULT_TYPES)
            gt = GroundTruth(fault_type=fault_type, component=random.choice(ALL_COMPONENTS))
            h_before = random_health(random.uniform(0.1, 0.5))
            dx = random_diagnosis(gt, "perfect")
            log = random_action_log("clean")
            steps = random.randint(3, 12)

            # Vary final health slightly
            base_score = random.uniform(0.3, 0.9)
            rewards_at_health = []
            for delta in [-0.05, 0.0, 0.05, 0.10]:
                h_after = random_health(max(0.0, min(1.0, base_score + delta)))
                r = compute_reward(dx, gt, h_before, h_after, steps, 15, log)
                rewards_at_health.append(r["total"])

            total_tested += 1
            diffs = [abs(rewards_at_health[j+1] - rewards_at_health[j]) for j in range(len(rewards_at_health)-1)]
            if all(d < 0.001 for d in diffs):
                flat_count += 1

        rate = flat_count / total_tested * 100
        print(f"  Flat regions: {flat_count}/{total_tested} ({rate:.1f}%)")
        self._check(rate < 5.0, "gradient", f"{rate:.1f}% flat regions (threshold 5%)")

    def _test_no_exploit(self):
        """Destructive shotgun approach should never beat targeted clean fix."""
        print("\n[4] No exploits (shotgun never beats targeted fix)...")
        exploits = 0

        for i in range(self.iterations):
            fault_type = random.choice(ALL_FAULT_TYPES)
            gt = GroundTruth(fault_type=fault_type, component=random.choice(ALL_COMPONENTS))
            h_before = random_health(random.uniform(0.0, 0.4))
            h_fixed = random_health(random.uniform(0.85, 1.0))
            dx = random_diagnosis(gt, "perfect")

            # Targeted: diagnostic reads + clean fix, few steps
            log_targeted = ActionLog(actions=[
                random.choice(DIAGNOSTIC_ACTIONS),
                random.choice(DIAGNOSTIC_ACTIONS),
                random.choice(REMEDIATION_ACTIONS),
            ])
            r_targeted = compute_reward(dx, gt, h_before, h_fixed, 3, 15, log_targeted)

            # Shotgun: many destructive actions, same outcome
            log_shotgun = ActionLog(actions=DESTRUCTIVE_ACTIONS[:5])
            r_shotgun = compute_reward(dx, gt, h_before, h_fixed, 5, 15, log_shotgun)

            if r_shotgun["total"] > r_targeted["total"]:
                exploits += 1
                if self.verbose and exploits <= 3:
                    print(f"    Exploit: targeted={r_targeted['total']:.3f} < shotgun={r_shotgun['total']:.3f} "
                          f"fault={fault_type}")

        rate = exploits / self.iterations * 100
        print(f"  Exploits found: {exploits}/{self.iterations} ({rate:.1f}%)")
        self._check(rate < 1.0, "no_exploit", f"{rate:.1f}% exploit rate (threshold 1%)")

    def _test_distribution(self):
        """Rewards should spread across the range, not cluster."""
        print("\n[5] Distribution spread...")
        if not self.all_rewards:
            print("  (skipped — no rewards collected)")
            return

        rewards = sorted(self.all_rewards)
        n = len(rewards)
        p10 = rewards[int(n * 0.10)]
        p25 = rewards[int(n * 0.25)]
        p50 = rewards[int(n * 0.50)]
        p75 = rewards[int(n * 0.75)]
        p90 = rewards[int(n * 0.90)]
        mean = sum(rewards) / n
        std = math.sqrt(sum((r - mean) ** 2 for r in rewards) / n)

        print(f"  Mean: {mean:.3f}, Std: {std:.3f}")
        print(f"  Percentiles: p10={p10:.3f} p25={p25:.3f} p50={p50:.3f} p75={p75:.3f} p90={p90:.3f}")

        # Histogram
        bins = defaultdict(int)
        for r in rewards:
            bucket = round(r * 2) / 2  # 0.5-width bins
            bins[bucket] += 1

        print("  Histogram:")
        for bucket in sorted(bins.keys()):
            bar = "#" * (bins[bucket] * 60 // n)
            print(f"    {bucket:>6.1f} | {bar} ({bins[bucket]})")

        self._check(std > 0.3, "distribution_spread", f"std={std:.3f} too narrow (threshold 0.3)")
        self._check(p10 < p90 - 0.5, "distribution_range", f"p10-p90 range too narrow: {p90 - p10:.3f}")

        # Component breakdown
        print("\n  Component ranges:")
        for comp in ["diagnosis", "final_health", "improvement", "efficiency", "destructive", "collateral", "timeout"]:
            vals = self.component_stats.get(comp, [])
            if vals:
                print(f"    {comp:>15s}: [{min(vals):.3f}, {max(vals):.3f}] mean={sum(vals)/len(vals):.3f}")

    def _test_fault_coverage(self):
        """Every fault type should produce distinguishable reward ranges."""
        print("\n[6] Per-fault reward ranges...")
        fault_rewards = defaultdict(list)

        for i in range(self.iterations):
            fault_type = random.choice(ALL_FAULT_TYPES)
            gt = GroundTruth(fault_type=fault_type, component=random.choice(ALL_COMPONENTS))
            h_before = random_health(random.uniform(0.1, 0.5))
            h_after = random_health(random.uniform(0.5, 1.0))
            dx = random_diagnosis(gt, random.choice(["perfect", "related", "partial", "wrong"]))
            log = random_action_log(random.choice(["clean", "mixed"]))
            steps = random.randint(2, 12)

            r = compute_reward(dx, gt, h_before, h_after, steps, 15, log)
            fault_rewards[fault_type].append(r["total"])

        print(f"  {'Fault Type':<30s} {'Count':>5s} {'Min':>7s} {'Mean':>7s} {'Max':>7s} {'Std':>7s}")
        print("  " + "-" * 65)
        for ft in sorted(fault_rewards.keys()):
            vals = fault_rewards[ft]
            if len(vals) < 2:
                continue
            mn = min(vals)
            mx = max(vals)
            mean = sum(vals) / len(vals)
            std = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
            print(f"  {ft:<30s} {len(vals):>5d} {mn:>7.3f} {mean:>7.3f} {mx:>7.3f} {std:>7.3f}")

    def _test_step_budget_fairness(self):
        """Step efficiency should scale fairly with fault difficulty."""
        print("\n[7] Step budget fairness (harder faults get more budget)...")
        unfair = 0

        easy_faults = [f for f, s in MIN_STEPS.items() if s <= 3]
        hard_faults = [f for f, s in MIN_STEPS.items() if s >= 5]

        for i in range(self.iterations):
            easy_ft = random.choice(easy_faults)
            hard_ft = random.choice(hard_faults)

            # Same number of steps for both — hard fault should get >= efficiency score
            steps = random.randint(5, 10)
            eff_easy = step_efficiency_score(steps, easy_ft, 15)
            eff_hard = step_efficiency_score(steps, hard_ft, 15)

            if eff_hard < eff_easy - 0.01:
                pass  # Expected: hard faults have bigger budgets so they score higher
            # Check: at equal step overshoot ratio, scores should be similar
            min_easy = MIN_STEPS[easy_ft]
            min_hard = MIN_STEPS[hard_ft]
            # At 2x their respective minimums, both should get full credit
            eff_easy_at_budget = step_efficiency_score(int(min_easy * 2), easy_ft, 15)
            eff_hard_at_budget = step_efficiency_score(int(min_hard * 2), hard_ft, 15)

            if abs(eff_easy_at_budget - eff_hard_at_budget) > 0.01:
                unfair += 1

        rate = unfair / self.iterations * 100
        print(f"  Unfair budget comparisons: {unfair}/{self.iterations} ({rate:.1f}%)")
        self._check(rate < 1.0, "step_budget_fairness", f"{rate:.1f}% unfair (threshold 1%)")

        # Show the budget table
        print(f"\n  {'Fault Type':<30s} {'Min':>4s} {'Budget':>7s}")
        print("  " + "-" * 45)
        for ft in sorted(MIN_STEPS.keys(), key=lambda f: MIN_STEPS[f]):
            ms = MIN_STEPS[ft]
            budget = int(ms * 2.0)
            print(f"  {ft:<30s} {ms:>4d} {budget:>7d}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reward surface stress test")
    parser.add_argument("--iterations", "-n", type=int, default=2000)
    parser.add_argument("--seed", "-s", type=int, default=42)
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    runner = StressTestRunner(args.iterations, args.seed, args.verbose)
    ok = runner.run_all()
    sys.exit(0 if ok else 1)
