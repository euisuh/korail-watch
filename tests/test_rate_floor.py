from __future__ import annotations

import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from korail_watch import cli, korail
from korail_watch.korail import KorailProvider


class RateFloorTests(unittest.TestCase):
    def test_cli_rejects_intervals_below_five_and_accepts_five(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "trip.toml"
            for bad in ("0", "1", "4.99", "-5"):
                config.write_text(f"[provider]\ninterval = {bad}\n")
                with self.assertRaisesRegex(ValueError, "at least 5"):
                    cli.provider_interval(config)
            config.write_text("[provider]\ninterval = 5\n")
            self.assertEqual(5.0, cli.provider_interval(config))

    def test_sub_floor_intervals_are_clamped_to_five(self):
        self.assertEqual(5.0, korail._PacedSession(0.1, 1.0).interval)
        self.assertEqual(5.0, KorailProvider(interval=0.1).interval)

    def test_paced_session_never_issues_requests_closer_than_five_seconds(self):
        clock = [100.0]
        issued = []
        response = types.SimpleNamespace(
            status_code=200, headers={}, raise_for_status=lambda: None
        )

        def sleep(delay):
            clock[0] += delay

        def request(_self, method, url, **kwargs):
            issued.append(clock[0])
            return response

        with patch("korail_watch.korail.time.monotonic", side_effect=lambda: clock[0]), patch(
            "korail_watch.korail.time.sleep", side_effect=sleep
        ), patch("korail_watch.korail.random.uniform", return_value=0.0), patch.object(
            requests.Session, "request", request
        ), patch.object(korail, "_NEXT_REQUEST", 0.0):
            session = korail._PacedSession(0.1, 1.0)  # asks for 0.1s, floor wins
            for n in range(4):
                session.get(f"https://example.invalid/{n}")

        self.assertEqual(4, len(issued))
        gaps = [b - a for a, b in zip(issued, issued[1:])]
        self.assertTrue(all(gap >= 5.0 for gap in gaps), gaps)


if __name__ == "__main__":
    unittest.main()
