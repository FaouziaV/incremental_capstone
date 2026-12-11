import unittest
from contextlib import contextmanager
from datetime import datetime, timezone

from dao.sql_repository import VitalWatchSQLService
from dao.realtime_pipeline import RealTimePipeline


class FakeCursor:
    def __init__(self, context):
        self.context = context
        self.result = None

    def execute(self, query, params=()):
        normalized = " ".join(query.split()).upper()
        if "SELECT TOP 1 ALERTID, SEVERITY" in normalized:
            self.result = self.context.active_alert
        elif normalized.startswith("UPDATE DBO.ALERT"):
            severity, _triggered_at, alert_id = params
            current = self.context.active_alert
            self.context.active_alert = (
                alert_id, severity, current[2], "Open"
            )
            self.result = None
        elif normalized.startswith("INSERT INTO DBO.ALERT"):
            alert_id = self.context.next_id
            self.context.next_id += 1
            _patient_id, severity, triggered_at = params
            self.context.active_alert = (
                alert_id, severity,
                triggered_at or datetime.now(timezone.utc), "Open"
            )
            self.result = (alert_id,)
        else:
            self.result = None

    def fetchone(self):
        return self.result


class FakeAlertContext:
    def __init__(self, active_alert=None):
        self.active_alert = active_alert
        self.next_id = 100

    def fetch_one(self, query, params=()):
        if "FROM dbo.Patient" in query:
            return (params[0],)
        return None

    @contextmanager
    def transaction(self):
        yield FakeCursor(self)


class SQLAlertDeduplicationTests(unittest.TestCase):
    def test_first_alert_is_inserted(self):
        context = FakeAlertContext()
        service = VitalWatchSQLService(context=context)
        alert = service.raise_clinical_alert(3, "Medium")
        self.assertEqual(alert.alert_id, 100)
        self.assertEqual(alert.severity, "Medium")

    def test_duplicate_same_or_lower_severity_is_suppressed(self):
        context = FakeAlertContext((55, "Critical", datetime.now(timezone.utc), "Open"))
        service = VitalWatchSQLService(context=context)
        self.assertIsNone(service.raise_clinical_alert(3, "Medium"))
        self.assertEqual(context.active_alert[0], 55)

    def test_higher_severity_escalates_existing_alert(self):
        context = FakeAlertContext((55, "Medium", datetime.now(timezone.utc), "Open"))
        service = VitalWatchSQLService(context=context)
        alert = service.raise_clinical_alert(3, "Critical")
        self.assertEqual(alert.alert_id, 55)
        self.assertEqual(alert.severity, "Critical")
        self.assertEqual(context.active_alert[1], "Critical")


class ConcurrentWardRiskTests(unittest.TestCase):
    def test_ward_risk_counts_patient_once_at_highest_severity(self):
        class FakeService:
            def get_ward_risk_inputs(self):
                return ([(3, 2, "Recovery Ward")],
                        [(3, "Low"), (3, "Medium"), (3, "Critical")])

        pipeline = RealTimePipeline(FakeService(), workers=2)
        try:
            rows = pipeline.ward_risk_snapshot()
        finally:
            pipeline.executor.shutdown(wait=True)
        self.assertEqual(rows[0]["open_alert_count"], 1)
        self.assertEqual(rows[0]["risk_score"], 4)


if __name__ == "__main__":
    unittest.main()
