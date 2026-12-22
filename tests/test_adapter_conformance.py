"""Offline reservation contract shared by railway adapter test cases."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from korail_watch.domain import KST
from korail_watch.engine import run, status


class SimulatedCrash(BaseException):
    pass


class AdapterConformance:
    def make_fixture(self):
        """Return a trip, fresh adapter factory, and committed-write counter.

        Adapters from the factory share one initially empty mock account with
        one bookable train. Count every backend reservation write.
        """
        raise NotImplementedError

    def test_reservation_crash_replay(self):
        for crash_after_write in (False, True):
            with self.subTest(crash_after_write=crash_after_write), TemporaryDirectory() as directory:
                trip, make_adapter, writes = self.make_fixture()
                adapter = make_adapter()
                reserve = adapter.reserve
                state = Path(directory)
                midnight = datetime.fromisoformat(trip.date).replace(tzinfo=KST)
                notifier = Mock()

                def crash(*args):
                    if crash_after_write:
                        reserve(*args)
                    raise SimulatedCrash

                with patch("korail_watch.engine._now", return_value=midnight), patch(
                    "korail_watch.domain.datetime", wraps=datetime
                ) as domain_clock:
                    domain_clock.now.return_value = midnight
                    with patch.object(adapter, "reserve", side_effect=crash), self.assertRaises(SimulatedCrash):
                        run(trip, adapter, notifier, state, armed=True, once=True)
                    snapshot = status(state)
                    self.assertIsNotNone(snapshot["intent"])
                    self.assertIsNone(snapshot["hold"])
                    notifier.send.assert_not_called()
                    self.assertEqual(int(crash_after_write), writes())

                    restarted = make_adapter()
                    self.assertIsNot(adapter, restarted)
                    with patch.object(restarted, "reserve", wraps=restarted.reserve) as replay:
                        result = run(trip, restarted, notifier, state, armed=True, once=True)
                    replay.assert_not_called()

                self.assertEqual(int(crash_after_write), writes())
                snapshot = status(state)
                if crash_after_write:
                    self.assertEqual("existing-hold", result)
                    self.assertIsNone(snapshot["intent"])
                    self.assertEqual(restarted.reservations()[0].reference, snapshot["hold"]["reference"])
                    notifier.send.assert_called_once()
                else:
                    self.assertEqual("ambiguous", result)
                    self.assertIsNotNone(snapshot["intent"])
                    self.assertIsNone(snapshot["hold"])
                    notifier.send.assert_not_called()
