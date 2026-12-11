from abc import ABC, abstractmethod
from datetime import datetime, timezone

class Device(ABC):

    def __init__(self, device_id, patient_id, status='Active', last_seen=None):
        self.device_id = int(device_id)
        self.patient_id = int(patient_id)
        self.status = status
        self.last_seen = last_seen or datetime.now(timezone.utc)

    @abstractmethod

    def weighted_component(self, heart_rate=None, spo2=None):
        """Return this device type's contribution to the warning score."""

class HeartRateMonitor(Device):

    def weighted_component(self, heart_rate=None, spo2=None):
        if heart_rate is None:
            return 0.0
        if heart_rate >= 130 or heart_rate <= 40:
            return 3.0
        if heart_rate >= 110 or heart_rate <= 50:
            return 2.0
        if heart_rate >= 100:
            return 1.0
        return 0.0

class PulseOximeter(Device):

    def weighted_component(self, heart_rate=None, spo2=None):
        if spo2 is None:
            return 0.0
        if spo2 < 90:
            return 3.0
        if spo2 < 93:
            return 2.0
        if spo2 < 95:
            return 1.0
        return 0.0
