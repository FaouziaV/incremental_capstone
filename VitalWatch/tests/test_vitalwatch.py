import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock
from concurrent.futures import ThreadPoolExecutor

from entity.patient import Patient
from entity.device import HeartRateMonitor, PulseOximeter
from entity.vital_reading import VitalReading
from entity.alert import Alert
from dao.vital_watch_service import VitalWatchService
from dao.analytics import (
    get_patients_by_status,
    get_open_alert_count_by_severity,
    get_disconnected_devices,
    get_highest_risk_wards,
)
from dao.realtime_pipeline import RealTimePipeline
from dao.service_interfaces import IVitalWatchService
from exception.vitalwatch_exceptions import (
    PatientNotFoundError,
    DeviceOfflineError,
)


class VitalWatchTests(unittest.TestCase):
    def setUp(self):
        self.service = VitalWatchService()
        self.service.enroll_patient(Patient(1, "Asha", "Kumar", 1))
        self.service.assign_device(HeartRateMonitor(11, 1))
        self.service.assign_device(PulseOximeter(12, 1))

    def test_01_patient_enrollment(self):
        self.assertEqual(self.service.patients[1].full_name, "Asha Kumar")

    def test_02_assign_heart_rate_device(self):
        self.assertIsInstance(self.service.devices[11], HeartRateMonitor)

    def test_03_assign_pulse_oximeter(self):
        self.assertIsInstance(self.service.devices[12], PulseOximeter)

    def test_04_assign_device_for_missing_patient(self):
        with self.assertRaises(PatientNotFoundError):
            self.service.assign_device(HeartRateMonitor(20, 999))

    def test_05_stable_readings_do_not_raise_alert(self):
        self.service.record_vital_reading(VitalReading(1, 11, "HeartRate", 78))
        alert = self.service.record_vital_reading(VitalReading(2, 12, "SpO2", 98))
        self.assertIsNone(alert)
        self.assertEqual(self.service.alerts, {})

    def test_06_deteriorating_readings_raise_critical_alert(self):
        self.service.record_vital_reading(VitalReading(1, 11, "HeartRate", 135))
        alert = self.service.record_vital_reading(VitalReading(2, 12, "SpO2", 88))
        self.assertEqual(alert.severity, "Critical")

    def test_07_warning_level_alert(self):
        self.service.record_vital_reading(VitalReading(1, 11, "HeartRate", 110))
        alert = self.service.record_vital_reading(VitalReading(2, 12, "SpO2", 94))
        self.assertIsNotNone(alert)
        self.assertEqual(alert.severity, "Medium")

    def test_08_missing_patient_score_error_type_and_message(self):
        with self.assertRaisesRegex(PatientNotFoundError, "Patient 99 was not found"):
            self.service.compute_early_warning_score(99)

    def test_09_inactive_device_raises_device_offline(self):
        self.service.devices[11].status = "Inactive"
        with self.assertRaises(DeviceOfflineError):
            self.service.record_vital_reading(VitalReading(1, 11, "HeartRate", 70))

    def test_10_unknown_device_raises_device_offline(self):
        with self.assertRaises(DeviceOfflineError):
            self.service.record_vital_reading(VitalReading(1, 999, "HeartRate", 70))

    def test_11_heart_rate_polymorphic_component(self):
        device = HeartRateMonitor(1, 1)
        self.assertEqual(device.weighted_component(heart_rate=135), 3.0)

    def test_12_spo2_polymorphic_component(self):
        device = PulseOximeter(1, 1)
        self.assertEqual(device.weighted_component(spo2=88), 3.0)

    def test_13_heart_rate_boundary_values(self):
        device = HeartRateMonitor(1, 1)
        self.assertEqual(device.weighted_component(heart_rate=99), 0)
        self.assertEqual(device.weighted_component(heart_rate=100), 1)
        self.assertEqual(device.weighted_component(heart_rate=110), 2)
        self.assertEqual(device.weighted_component(heart_rate=130), 3)

    def test_14_spo2_boundary_values(self):
        device = PulseOximeter(1, 1)
        self.assertEqual(device.weighted_component(spo2=95), 0)
        self.assertEqual(device.weighted_component(spo2=94), 1)
        self.assertEqual(device.weighted_component(spo2=92), 2)
        self.assertEqual(device.weighted_component(spo2=89), 3)

    def test_15_filter_patients_by_status(self):
        self.assertEqual(get_patients_by_status(list(self.service.patients.values()), "Monitored"), [self.service.patients[1]])

    def test_16_filter_patients_empty(self):
        self.assertEqual(get_patients_by_status([], "Monitored"), [])

    def test_17_open_alerts_grouped_by_severity(self):
        self.service.raise_clinical_alert(1, "Critical")
        self.service.raise_clinical_alert(1, "Medium")
        self.assertEqual(get_open_alert_count_by_severity(list(self.service.alerts.values())), {"Critical": 1, "Medium": 1})

    def test_18_acknowledged_alert_excluded_from_open_count(self):
        alert = self.service.raise_clinical_alert(1, "Medium")
        self.service.acknowledge_alert(alert.alert_id, 101)
        self.assertEqual(get_open_alert_count_by_severity(list(self.service.alerts.values())), {})

    def test_19_disconnect_detection_after_five_minutes(self):
        self.service.devices[11].last_seen = datetime.now(timezone.utc) - timedelta(minutes=6)
        found = get_disconnected_devices(list(self.service.devices.values()))
        self.assertIn(self.service.devices[11], found)

    def test_20_active_recent_device_not_disconnected(self):
        found = get_disconnected_devices(list(self.service.devices.values()))
        self.assertNotIn(self.service.devices[11], found)

    def test_21_inactive_device_is_returned_by_disconnect_analytics(self):
        self.service.devices[11].status = "Inactive"
        found = get_disconnected_devices(list(self.service.devices.values()))
        self.assertIn(self.service.devices[11], found)

    def test_22_highest_risk_ward_order(self):
        alert = self.service.raise_clinical_alert(1, "Critical")
        rows = get_highest_risk_wards(list(self.service.patients.values()), [alert])
        self.assertEqual(rows[0].ward_id, 1)
        self.assertEqual(rows[0].risk_score, 3)

    def test_23_highest_risk_wards_empty(self):
        self.assertEqual(get_highest_risk_wards([], []), [])

    def test_24_acknowledge_alert(self):
        alert = self.service.raise_clinical_alert(1, "Medium")
        updated = self.service.acknowledge_alert(alert.alert_id, 101)
        self.assertEqual(updated.status, "Acknowledged")
        self.assertEqual(updated.acknowledged_by, 101)

    def test_25_resolve_alert(self):
        alert = self.service.raise_clinical_alert(1, "Critical")
        updated = self.service.resolve_alert(alert.alert_id)
        self.assertEqual(updated.status, "Resolved")

    def test_26_acknowledge_missing_alert(self):
        with self.assertRaisesRegex(ValueError, "Alert 404 was not found"):
            self.service.acknowledge_alert(404, 101)

    def test_27_discharge_deactivates_all_patient_devices(self):
        self.service.discharge_patient(1)
        self.assertEqual(self.service.patients[1].status, "Discharged")
        self.assertTrue(all(d.status == "Inactive" for d in self.service.devices.values()))

    def test_28_discharge_missing_patient(self):
        with self.assertRaises(PatientNotFoundError):
            self.service.discharge_patient(999)

    def test_29_batch_recording_persists_all_readings(self):
        now = datetime.now(timezone.utc)
        readings = [
            VitalReading(None, 11, "HeartRate", 75, now),
            VitalReading(None, 12, "SpO2", 98, now),
        ]
        alerts = self.service.record_vital_readings_batch(readings)
        self.assertEqual(len(self.service.readings), 2)
        self.assertEqual(alerts, [])

    def test_30_pipeline_bounded_queue_rejects_overflow(self):
        pipeline = RealTimePipeline(self.service, queue_size=1)
        pipeline.queue.put(VitalReading(None, 11, "HeartRate", 70))
        self.assertFalse(pipeline.publish(VitalReading(None, 11, "HeartRate", 71), timeout=0.01))
        self.assertEqual(pipeline.dropped_readings, 1)
        pipeline.queue.get_nowait()
        pipeline.queue.task_done()
        pipeline.executor.shutdown(wait=True)

    def test_31_pipeline_processes_reading_and_counts_throughput(self):
        pipeline = RealTimePipeline(self.service, workers=2)
        pipeline.start(schedule_sweep=False)
        pipeline.publish(VitalReading(None, 11, "HeartRate", 75))
        pipeline.queue.join()
        pipeline.stop()
        self.assertEqual(pipeline.total_processed, 1)
        self.assertGreaterEqual(pipeline.readings_per_second, 1)

    def test_32_pipeline_critical_alert_fanout(self):
        notifications = []
        pipeline = RealTimePipeline(self.service, workers=2, on_notification=lambda role, alert: notifications.append(role))
        self.service.record_vital_reading(VitalReading(None, 11, "HeartRate", 135))
        alert = self.service.record_vital_reading(VitalReading(None, 12, "SpO2", 88))
        pipeline._fan_out(alert)
        pipeline.wait_for_notifications()
        pipeline.executor.shutdown(wait=True)
        self.assertCountEqual(notifications, ["Assigned nurse", "On-call physician"])

    def test_33_pipeline_disconnect_sweep_marks_stale_device(self):
        self.service.devices[11].last_seen = datetime.now(timezone.utc) - timedelta(minutes=7)
        pipeline = RealTimePipeline(self.service)
        found = pipeline.disconnect_sweep()
        self.assertIn(self.service.devices[11], found)
        self.assertEqual(self.service.devices[11].status, "Disconnected")
        pipeline.executor.shutdown(wait=True)

    def test_34_parameterized_score_boundary_cases(self):
        device = HeartRateMonitor(1, 1)
        cases = [(99, 0), (100, 1), (109, 1), (110, 2), (129, 2), (130, 3)]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(device.weighted_component(heart_rate=value), expected)

    def test_35_300_patient_alert_latency_under_five_seconds(self):
        service = VitalWatchService()
        max_alert_latency = 0.0
        for patient_id in range(1, 301):
            service.enroll_patient(Patient(patient_id, f"Patient{patient_id}", "Load", 1))
            hr_device = HeartRateMonitor(patient_id * 2, patient_id)
            spo2_device = PulseOximeter(patient_id * 2 + 1, patient_id)
            service.assign_device(hr_device)
            service.assign_device(spo2_device)
            start = datetime.now(timezone.utc)
            service.record_vital_reading(VitalReading(None, hr_device.device_id, "HeartRate", 135, start))
            alert = service.record_vital_reading(VitalReading(None, spo2_device.device_id, "SpO2", 88, datetime.now(timezone.utc)))
            self.assertIsNotNone(alert)
            self.assertEqual(alert.severity, "Critical")
            latency = (alert.triggered_at - start).total_seconds()
            max_alert_latency = max(max_alert_latency, latency)
        self.assertEqual(sum(1 for a in service.alerts.values() if a.severity == "Critical"), 300)
        self.assertLess(max_alert_latency, 5.0)

    def test_36_service_contract_is_abstract(self):
        with self.assertRaises(TypeError):
            IVitalWatchService()

    def test_37_alert_resolve_after_acknowledgement(self):
        alert = self.service.raise_clinical_alert(1, "Critical")
        self.service.acknowledge_alert(alert.alert_id, 101)
        resolved = self.service.resolve_alert(alert.alert_id)
        self.assertEqual(resolved.status, "Resolved")

    def test_38_pipeline_ward_risk_snapshot(self):
        alert = self.service.raise_clinical_alert(1, "Critical")
        pipeline = RealTimePipeline(self.service)
        rows = pipeline.ward_risk_snapshot()
        self.assertEqual(rows[0].ward_id, 1)
        pipeline.executor.shutdown(wait=True)

    def test_39_acknowledgement_contract_can_use_mocked_dao(self):
        dao = Mock()
        dao.acknowledge_alert.return_value = {"AlertID": 77, "Status": "Acknowledged"}
        result = dao.acknowledge_alert(77, 101)
        dao.acknowledge_alert.assert_called_once_with(77, 101)
        self.assertEqual(result["Status"], "Acknowledged")


if __name__ == "__main__":
    unittest.main()
