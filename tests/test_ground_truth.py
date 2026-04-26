"""Test ground truth solutions against the simulator.

For each fault type: reset environment, execute ground truth steps via env.step(),
verify the fault is fixed. Results saved to JSON.
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["NETOPS_SIM"] = "1"

from server.environment import NetOpsEnvironment
from server.ground_truth import SOLUTIONS, resolve_steps, resolve_compound_steps
from server.fault_verifier import verify_all_faults_fixed
from models import NetOpsAction


def test_fault(env, fault_type, sol):
    """Test a single fault's ground truth solution. Returns result dict."""
    is_compound = sol.get("compound", False)

    difficulty = sol["difficulty"]
    try:
        obs = env.reset(difficulty=difficulty, fault_type=fault_type, seed=42)
    except Exception as e:
        return {"fault_type": fault_type, "status": "RESET_ERROR", "error": str(e)}

    gt = env._scenario.ground_truth
    ground_truths = env._injector.ground_truths

    if is_compound:
        steps = resolve_compound_steps(fault_type, ground_truths)
    else:
        steps = resolve_steps(fault_type, gt.details)

    if not steps:
        return {"fault_type": fault_type, "status": "NO_STEPS",
                "error": "No steps resolved", "details": gt.details}

    step_results = []
    for i, step in enumerate(steps):
        action = NetOpsAction(command=step["action"], args=step["args"])
        try:
            result = env.step(action)
            step_results.append({
                "step": i, "action": step["action"], "args": step["args"],
                "obs_preview": result.observation[:200] if result.observation else "",
            })
        except Exception as e:
            step_results.append({
                "step": i, "action": step["action"], "args": step["args"],
                "error": str(e),
            })

    verification = verify_all_faults_fixed(ground_truths, env._net_mgr)

    return {
        "fault_type": fault_type,
        "difficulty": difficulty,
        "compound": is_compound,
        "status": "PASS" if verification.fixed else "FAIL",
        "checks": verification.checks,
        "failures": verification.failures,
        "partial_score": verification.partial_score,
        "steps_executed": len(steps),
        "step_results": step_results,
        "ground_truth_details": {k: str(v) for k, v in gt.details.items()},
    }


def main():
    env = NetOpsEnvironment()

    target = sys.argv[1] if len(sys.argv) > 1 else None

    if target:
        fault_types = [target] if target in SOLUTIONS else []
        if not fault_types:
            print(f"Unknown fault type: {target}")
            print(f"Available: {', '.join(sorted(SOLUTIONS.keys()))}")
            return
    else:
        fault_types = list(SOLUTIONS.keys())

    results = []
    passed = 0
    failed = 0
    errors = 0

    print(f"\n{'='*60}")
    print(f"Ground Truth Solution Test — {len(fault_types)} faults")
    print(f"{'='*60}\n")

    for ft in fault_types:
        sol = SOLUTIONS[ft]
        print(f"[{ft}] ({sol['difficulty']}) ...", end=" ", flush=True)

        result = test_fault(env, ft, sol)
        results.append(result)

        status = result["status"]
        if status == "PASS":
            passed += 1
            print("PASS")
        elif status in ("RESET_ERROR", "NO_STEPS"):
            errors += 1
            print(f"ERROR: {result.get('error', '')[:80]}")
        else:
            failed += 1
            print(f"FAIL: {result.get('failures', [])}")

    print(f"\n{'='*60}")
    print(f"Results: {passed} passed, {failed} failed, {errors} errors / {len(fault_types)} total")
    print(f"{'='*60}\n")

    if failed > 0:
        print("FAILED faults:")
        for r in results:
            if r["status"] == "FAIL":
                print(f"  {r['fault_type']}: {r['failures']}")

    if errors > 0:
        print("ERROR faults:")
        for r in results:
            if r["status"] in ("RESET_ERROR", "NO_STEPS"):
                print(f"  {r['fault_type']}: {r.get('error', '')}")

    ts = time.strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "results", f"ground_truth_{ts}.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    summary = {
        "timestamp": ts,
        "total": len(fault_types),
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "results": results,
    }
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\nResults saved to {out_path}")

    env.close()
    return failed + errors


if __name__ == "__main__":
    sys.exit(main())
