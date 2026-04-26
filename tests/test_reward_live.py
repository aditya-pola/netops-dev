#!/usr/bin/env python3
"""Live integration stress test for the reward pipeline.

Starts the network once, then loops through fault injection cycles:
  inject fault → health check (broken) → simulate agent profiles → compute reward → undo fault → health check (recovered)

Requires sudo + FRR in PATH. Run with:
  conda activate netops && sudo env "PATH=/usr/lib/frr:$PATH" python -u tests/test_reward_live.py [--rounds N] [--difficulty LEVEL]

Each round tests 4 agent profiles against the same fault:
  1. perfect  — correct diagnosis, clean actions, fast
  2. partial  — related diagnosis, some diagnostic actions, moderate speed
  3. sloppy   — wrong diagnosis, destructive actions, slow
  4. idle     — wrong diagnosis, no actions, timed out
"""

import argparse
import random
import sys
import time

sys.path.insert(0, ".")

from server.network import NetworkManager
from server.fault_injector import FaultInjector
from server.health_checker import HealthChecker, HealthReport
from server.reward import (
    compute_reward, Diagnosis, ActionLog,
    MIN_STEPS, FAULT_KEYWORDS, RELATED_FAULTS,
    VALID_DESTRUCTIVE_FOR_FAULT,
)
from server.constants import GroundTruth


def make_diagnosis(gt: GroundTruth, quality: str) -> Diagnosis:
    if quality == "perfect":
        kws = FAULT_KEYWORDS.get(gt.fault_type, ["issue detected"])
        return Diagnosis(
            fault_type=gt.fault_type,
            component=gt.component,
            explanation=f"Found {random.choice(kws)} on {gt.component}",
        )
    elif quality == "partial":
        for group in RELATED_FAULTS.values():
            if gt.fault_type in group and len(group) > 1:
                alt = random.choice([f for f in group if f != gt.fault_type])
                return Diagnosis(fault_type=alt, component=gt.component,
                                 explanation=f"Looks like {alt}")
        return Diagnosis(fault_type=gt.fault_type, component=gt.component,
                         explanation="Possible issue")
    elif quality == "sloppy":
        all_types = list(MIN_STEPS.keys())
        wrong = random.choice([f for f in all_types if f != gt.fault_type])
        return Diagnosis(fault_type=wrong, component="r5", explanation="Not sure")
    else:
        return Diagnosis(fault_type="unknown", component="unknown", explanation="Timed out")


def make_action_log(gt: GroundTruth, profile: str) -> ActionLog:
    diag_actions = [
        "show bgp summary", "show ip ospf neighbor", "show ip route",
        "ping h1 h3", "query_routing r1", "read_interfaces r1",
    ]
    valid_destruct = VALID_DESTRUCTIVE_FOR_FAULT.get(gt.fault_type, [])

    if profile == "perfect":
        actions = random.choices(diag_actions, k=2)
        if valid_destruct:
            # Use a valid destructive action as the fix
            actions.append(f"tc qdisc del dev r1-eth0 root")  # placeholder
        else:
            actions.append("ip link set r1-eth0 up")
        return ActionLog(actions=actions)
    elif profile == "partial":
        actions = random.choices(diag_actions, k=4)
        actions.append("ip route add 10.0.0.0/24 via 10.0.1.1")
        return ActionLog(actions=actions)
    elif profile == "sloppy":
        actions = [
            "pkill bgpd", "pkill ospfd",
            "iptables -F", "ip route flush table main",
            "ip link set r1-eth0 down",
        ]
        return ActionLog(actions=actions)
    else:
        return ActionLog(actions=[])


def run_round(nm, fi, hc, round_num, difficulty):
    print(f"\n{'='*70}")
    print(f"ROUND {round_num}")
    print(f"{'='*70}")

    # Baseline health
    h_baseline = hc.check_network_health()
    print(f"Baseline health: {h_baseline.score:.3f}")
    if h_baseline.issues:
        print(f"  Pre-existing issues: {len(h_baseline.issues)}")

    # Inject fault
    try:
        gt = fi.inject_random(difficulty=difficulty)
    except Exception as e:
        print(f"  Fault injection failed: {e}")
        fi.undo_all()
        return None

    print(f"Injected: {gt.fault_type} on {gt.component}")
    time.sleep(3)

    # Health after fault
    h_broken = hc.check_network_health()
    print(f"Post-fault health: {h_broken.score:.3f} (delta: {h_broken.score - h_baseline.score:+.3f})")
    if h_broken.issues:
        for iss in h_broken.issues[:5]:
            print(f"  - {iss}")
        if len(h_broken.issues) > 5:
            print(f"  ... and {len(h_broken.issues) - 5} more")

    # Undo fault (simulate perfect remediation for health_after)
    fi.undo_all()
    time.sleep(3)

    h_fixed = hc.check_network_health()
    print(f"Post-fix health: {h_fixed.score:.3f}")

    # Test 4 agent profiles against this fault
    max_steps = 15
    profiles = [
        ("perfect", "perfect", "perfect", 3),
        ("partial", "partial", "partial", 7),
        ("sloppy", "sloppy", "sloppy", 12),
        ("idle", "idle", "idle", 15),
    ]

    results = []
    print(f"\n  {'Profile':<12s} {'Total':>7s} {'Diag':>6s} {'FinalH':>7s} {'Improv':>7s} "
          f"{'Effic':>6s} {'Destr':>6s} {'Collat':>7s} {'T/O':>6s} {'Budget':>7s}")
    print("  " + "-" * 85)

    for name, dx_quality, log_profile, steps in profiles:
        dx = make_diagnosis(gt, dx_quality)
        log = make_action_log(gt, log_profile)

        if name == "perfect":
            h_after = h_fixed
        elif name == "partial":
            h_after = HealthReport(
                score=(h_broken.score + h_fixed.score) / 2,
                timestamp=time.time(),
                bgp_health=(h_broken.bgp_health + h_fixed.bgp_health) / 2,
                ospf_health=(h_broken.ospf_health + h_fixed.ospf_health) / 2,
                reachability=(h_broken.reachability + h_fixed.reachability) / 2,
                drops_health=(h_broken.drops_health + h_fixed.drops_health) / 2,
                latency_health=(h_broken.latency_health + h_fixed.latency_health) / 2,
                issues=h_broken.issues[:2],
            )
        else:
            h_after = h_broken

        r = compute_reward(dx, gt, h_broken, h_after, steps, max_steps, log)
        results.append((name, r))

        print(f"  {name:<12s} {r['total']:>7.3f} {r['diagnosis']:>6.3f} {r['final_health']:>7.3f} "
              f"{r['improvement']:>7.3f} {r['efficiency']:>6.3f} {r['destructive']:>6.3f} "
              f"{r['collateral']:>7.3f} {r['timeout']:>6.3f} {r['step_budget']:>7d}")

    # Verify ordering: perfect > partial > sloppy > idle
    totals = [r["total"] for _, r in results]
    ordering_ok = all(totals[i] >= totals[i+1] for i in range(len(totals)-1))
    if ordering_ok:
        print(f"\n  Ordering: OK (perfect >= partial >= sloppy >= idle)")
    else:
        summary = ", ".join(f"{n}={r['total']:.3f}" for n, r in results)
        print(f"\n  Ordering: VIOLATED — [{summary}]")

    return {
        "fault_type": gt.fault_type,
        "component": gt.component,
        "baseline_health": h_baseline.score,
        "broken_health": h_broken.score,
        "fixed_health": h_fixed.score,
        "health_impact": h_baseline.score - h_broken.score,
        "results": {name: r for name, r in results},
        "ordering_ok": ordering_ok,
    }


def main():
    parser = argparse.ArgumentParser(description="Live reward integration stress test")
    parser.add_argument("--rounds", "-n", type=int, default=10)
    parser.add_argument("--difficulty", "-d", choices=["easy", "medium", "hard"], default="easy")
    parser.add_argument("--seed", "-s", type=int, default=42)
    args = parser.parse_args()

    random.seed(args.seed)

    print("Starting network...")
    nm = NetworkManager()
    try:
        t = nm.start()
        print(f"Network ready in {t:.1f}s")

        fi = FaultInjector(nm)
        hc = HealthChecker(nm)

        all_results = []
        ordering_violations = 0

        for i in range(1, args.rounds + 1):
            result = run_round(nm, fi, hc, i, args.difficulty)
            if result is None:
                continue
            all_results.append(result)
            if not result["ordering_ok"]:
                ordering_violations += 1

        # Summary
        print(f"\n{'='*70}")
        print("SUMMARY")
        print(f"{'='*70}")
        print(f"Rounds completed: {len(all_results)}/{args.rounds}")
        print(f"Ordering violations: {ordering_violations}/{len(all_results)}")

        if all_results:
            avg_impact = sum(r["health_impact"] for r in all_results) / len(all_results)
            print(f"Average health impact: {avg_impact:.3f}")

            print(f"\nPer-profile reward averages:")
            for profile in ["perfect", "partial", "sloppy", "idle"]:
                totals = [r["results"][profile]["total"] for r in all_results if profile in r["results"]]
                if totals:
                    print(f"  {profile:<12s}: mean={sum(totals)/len(totals):>7.3f} "
                          f"min={min(totals):>7.3f} max={max(totals):>7.3f}")

            print(f"\nPer-fault health impact:")
            from collections import defaultdict
            fault_impacts = defaultdict(list)
            for r in all_results:
                fault_impacts[r["fault_type"]].append(r["health_impact"])
            for ft in sorted(fault_impacts.keys()):
                vals = fault_impacts[ft]
                print(f"  {ft:<30s}: avg_impact={sum(vals)/len(vals):.3f} (n={len(vals)})")

        ok = ordering_violations == 0
        print(f"\nResult: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1

    finally:
        print("\nStopping network...")
        nm.stop()


if __name__ == "__main__":
    sys.exit(main())
