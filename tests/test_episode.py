"""Full episode integration test — reset, investigate, diagnose, remediate, done."""

import sys
import time
import unittest

sys.path.insert(0, ".")

from models import NetOpsAction
from server.environment import NetOpsEnvironment


class TestEpisode(unittest.TestCase):

    env = None

    @classmethod
    def setUpClass(cls):
        cls.env = NetOpsEnvironment()

    @classmethod
    def tearDownClass(cls):
        if cls.env:
            cls.env.close()

    def test_01_reset_returns_valid_observation(self):
        obs = self.env.reset(difficulty="easy", seed=42)
        self.assertFalse(obs.done)
        self.assertGreater(len(obs.alert), 0, "Alert should be non-empty")
        self.assertGreater(len(obs.observation), 0)
        self.assertGreater(len(obs.available_actions), 0)
        self.assertEqual(obs.steps_taken, 0)
        self.assertGreaterEqual(obs.max_steps, 6)
        print(f"\n  Alert: {obs.alert[:120]}")
        print(f"  Max steps: {obs.max_steps}")
        print(f"  Difficulty: {obs.difficulty}")

    def test_02_state_after_reset(self):
        state = self.env.state
        self.assertIsNotNone(state.episode_id)
        self.assertEqual(state.step_count, 0)
        self.assertIn(state.difficulty, ["easy", "medium", "hard"])
        self.assertGreater(len(state.fault_type), 0)
        self.assertGreater(len(state.component), 0)
        print(f"\n  Fault: {state.fault_type}")
        print(f"  Component: {state.component}")

    def test_03_investigation_query_routing(self):
        obs = self.env.step(NetOpsAction(command="query_routing", args={"router": "r1"}))
        self.assertFalse(obs.done)
        self.assertEqual(obs.steps_taken, 1)
        self.assertGreater(len(obs.observation), 50, "Routing view should have content")
        print(f"\n  Observation length: {len(obs.observation)} chars")
        print(f"  First 200: {obs.observation[:200]}")

    def test_04_investigation_query_topology(self):
        obs = self.env.step(NetOpsAction(command="query_topology"))
        self.assertFalse(obs.done)
        self.assertEqual(obs.steps_taken, 2)
        self.assertGreater(len(obs.observation), 50)
        print(f"\n  Topology view length: {len(obs.observation)} chars")

    def test_05_investigation_ping(self):
        obs = self.env.step(NetOpsAction(command="ping", args={"src": "h1", "dst": "h5"}))
        self.assertFalse(obs.done)
        self.assertEqual(obs.steps_taken, 3)
        print(f"\n  Ping result: {obs.observation[:200]}")

    def test_06_diagnosis(self):
        ft = self.env.state.fault_type
        comp = self.env.state.component
        obs = self.env.step(NetOpsAction(
            command="diagnose",
            args={
                "fault_type": ft,
                "component": comp,
                "explanation": f"Detected {ft} on {comp}",
            }
        ))
        self.assertFalse(obs.done)
        self.assertEqual(obs.steps_taken, 4)
        self.assertIn("Diagnosis recorded", obs.observation)
        self.assertTrue(self.env.state.diagnosis_submitted)
        print(f"\n  Diagnosed: {ft} on {comp}")

    def test_07_remediation(self):
        obs = self.env.step(NetOpsAction(command="noop"))
        self.assertFalse(obs.done)
        self.assertEqual(obs.steps_taken, 5)
        self.assertIn("health", obs.observation.lower())
        print(f"\n  Post-noop: {obs.observation[:200]}")

    def test_08_run_to_completion(self):
        """Run remaining steps until episode ends."""
        max_steps = self.env._scenario.max_steps
        while self.env._step_count < max_steps:
            obs = self.env.step(NetOpsAction(command="noop"))
            if obs.done:
                break
        self.assertTrue(obs.done)
        self.assertIsNotNone(obs.reward)
        self.assertEqual(len(obs.available_actions), 0)
        print(f"\n  Final reward: {obs.reward:.2f}")
        print(f"  Steps used: {obs.steps_taken}")
        print(f"  Health score: {self.env.state.health_score:.2f}")
        print(f"  Resolved: {self.env.state.is_resolved}")

    def test_09_second_episode_reset(self):
        """Reset should work for a second episode without restarting network."""
        obs = self.env.reset(difficulty="medium", seed=99)
        self.assertFalse(obs.done)
        self.assertEqual(obs.steps_taken, 0)
        self.assertGreater(len(obs.alert), 0)
        state = self.env.state
        self.assertGreater(len(state.fault_type), 0)
        print(f"\n  Second episode: {state.fault_type} on {state.component}")
        print(f"  Alert: {obs.alert[:120]}")

    def test_10_investigation_query_device(self):
        obs = self.env.step(NetOpsAction(command="query_device", args={"router": "r4"}))
        self.assertFalse(obs.done)
        self.assertGreater(len(obs.observation), 50)
        print(f"\n  Device view length: {len(obs.observation)} chars")

    def test_11_investigation_traceroute(self):
        obs = self.env.step(NetOpsAction(command="traceroute", args={"src": "h1", "dst": "h3"}))
        self.assertFalse(obs.done)
        print(f"\n  Traceroute: {obs.observation[:200]}")

    def test_12_investigation_query_traffic(self):
        obs = self.env.step(NetOpsAction(command="query_traffic"))
        self.assertFalse(obs.done)
        self.assertGreater(len(obs.observation), 50)
        print(f"\n  Traffic view length: {len(obs.observation)} chars")

    def test_13_investigation_query_events(self):
        obs = self.env.step(NetOpsAction(command="query_events"))
        self.assertFalse(obs.done)
        self.assertGreater(len(obs.observation), 10)
        print(f"\n  Events view length: {len(obs.observation)} chars")

    def test_14_unknown_command(self):
        obs = self.env.step(NetOpsAction(command="invalid_cmd"))
        self.assertFalse(obs.done)
        self.assertIn("Unknown command", obs.observation)


if __name__ == "__main__":
    unittest.main(verbosity=2)
