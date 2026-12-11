"""In-memory implementation used by the console demo and unit tests."""
from datetime import datetime, timezone, timedelta
from threading import RLock
from entity.alert import Alert
from entity.device import HeartRateMonitor, PulseOximeter
from exception.vitalwatch_exceptions import PatientNotFoundError, DeviceOfflineError
from dao.service_interfaces import IVitalWatchService

class VitalWatchService(IVitalWatchService):

    def __init__(self):
        self.patients = {}
        self.devices = {}
        self.readings = []
        self.alerts = {}
        self.assignments = []
        self._ids = 0
        self._lock = RLock()

    def enroll_patient(self, patient):
        self.patients[patient.patient_id] = patient
        return patient

    def assign_device(self, device):
        if device.patient_id not in self.patients:
            raise PatientNotFoundError(f'Patient {device.patient_id} was not found')
        self.devices[device.device_id] = device
        return device

    def record_vital_reading(self, reading):
        device = self.devices.get(reading.device_id)
        if device is None:
            raise DeviceOfflineError(f'Device {reading.device_id} is not assigned or is offline')
        if device.status.lower() != 'active':
            raise DeviceOfflineError(f'Device {reading.device_id} is offline')
        if device.patient_id not in self.patients:
            raise PatientNotFoundError(f'Patient {device.patient_id} was not found')
        device.last_seen = reading.recorded_at
        self.readings.append(reading)
        score = self.compute_early_warning_score(device.patient_id)
        if score >= 5:
            return self.raise_clinical_alert(device.patient_id,
                 'Critical')
        if score >= 3:
            return self.raise_clinical_alert(device.patient_id,
                 'Medium')
        return None

    def compute_early_warning_score(self, patient_id):
        if patient_id not in self.patients:
            raise PatientNotFoundError(f'Patient {patient_id} was not found')
        recent = {}
        for r in self.readings:
            d = self.devices.get(r.device_id)
            if d and d.patient_id == patient_id:
                recent.setdefault(r.vital_type.lower(), []).append(r)
        for vital_type in recent:
            recent[vital_type] = sorted(recent[vital_type], key=lambda x: x.recorded_at)[-3:]
        hr_rows = recent.get('heartrate', [])
        spo2_rows = recent.get('spo2', [])
        hr = hr_rows[-1].reading_value if hr_rows else None
        spo2 = spo2_rows[-1].reading_value if spo2_rows else None
        # Score each required vital type once. Multiple physical devices of the
        # same type must not multiply the patient's score.
        score = 0.0
        if any(isinstance(d, HeartRateMonitor) and d.patient_id == patient_id for d in self.devices.values()):
            score += HeartRateMonitor(0, patient_id).weighted_component(heart_rate=hr)
        if any(isinstance(d, PulseOximeter) and d.patient_id == patient_id for d in self.devices.values()):
            score += PulseOximeter(0, patient_id).weighted_component(spo2=spo2)
        # Add one trend point when three consecutive samples show deterioration.
        if len(hr_rows) == 3 and hr_rows[0].reading_value < hr_rows[1].reading_value < hr_rows[2].reading_value:
            score += 1.0
        if len(spo2_rows) == 3 and spo2_rows[0].reading_value > spo2_rows[1].reading_value > spo2_rows[2].reading_value:
            score += 1.0
        return score

    def raise_clinical_alert(self, patient_id, severity, triggered_at=None):
        if patient_id not in self.patients:
            raise PatientNotFoundError(f'Patient {patient_id} was not found')
        with self._lock:
            self._ids += 1
            alert = Alert(self._ids,
                 patient_id,
                 severity,
                 datetime.now(timezone.utc),
                ward_id=self.patients[patient_id].ward_id)
            self.alerts[alert.alert_id] = alert
            return alert

    def acknowledge_alert(self, alert_id, nurse_id):
        alert = self.alerts.get(int(alert_id))
        if not alert:
            raise ValueError(f'Alert {alert_id} was not found')
        if alert.status == 'Open':
            alert.status = 'Acknowledged'
            alert.acknowledged_by = nurse_id
        return alert

    def resolve_alert(self, alert_id):
        alert = self.alerts.get(int(alert_id))
        if not alert:
            raise ValueError(f'Alert {alert_id} was not found')
        alert.status = 'Resolved'
        return alert

    def discharge_patient(self, patient_id):
        patient = self.patients.get(int(patient_id))
        if not patient:
            raise PatientNotFoundError(f'Patient {patient_id} was not found')
        patient.status = 'Discharged'
        for d in self.devices.values():
            if d.patient_id == patient.patient_id:
                d.status = 'Inactive'
        return patient

    def record_vital_readings_batch(self, readings):
        alerts = []
        for reading in readings:
            alert = self.record_vital_reading(reading)
            if alert:
                alerts.append(alert)
        return alerts
