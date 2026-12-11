import tempfile
import threading
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace

from main.main_module import MainModule


class FakeNotificationService:
    def get_alert_notification_context(self, alert):
        return {
            "nurse_id": 17,
            "patient_name": "Ravi Singh",
            "ward": "Recovery Ward",
        }


class NotificationDispatchTests(unittest.TestCase):
    def test_critical_alert_routes_once_to_both_recipients_and_persists(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = str(Path(directory) / "notification_state.txt")
            app = MainModule.__new__(MainModule)
            app.service = FakeNotificationService()
            app.notifications = deque(maxlen=12)
            app._notification_lock = threading.Lock()
            app._notification_state_path = state_path
            app._notified_keys = set()
            app.on_call_physician = "On-call physician"

            alert = SimpleNamespace(
                alert_id=142, patient_id=3, severity="Critical"
            )
            app._handle_alert_notification("Assigned nurse", alert)
            app._handle_alert_notification("On-call physician", alert)
            app._handle_alert_notification("Assigned nurse", alert)
            app._handle_alert_notification("On-call physician", alert)

            self.assertEqual(len(app.notifications), 2)
            self.assertTrue(any("Nurse #17" in item for item in app.notifications))
            self.assertTrue(any("On-call physician" in item for item in app.notifications))

            # A fresh application session reads the persisted dispatch keys.
            restarted = MainModule.__new__(MainModule)
            restarted.service = FakeNotificationService()
            restarted.notifications = deque(maxlen=12)
            restarted._notification_lock = threading.Lock()
            restarted._notification_state_path = state_path
            restarted._notified_keys = restarted._load_notification_state()
            restarted.on_call_physician = "On-call physician"
            restarted._handle_alert_notification("Assigned nurse", alert)
            restarted._handle_alert_notification("On-call physician", alert)
            self.assertEqual(len(restarted.notifications), 0)


if __name__ == "__main__":
    unittest.main()
