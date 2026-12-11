from abc import ABC, abstractmethod

class IVitalWatchService(ABC):

    @abstractmethod

    def enroll_patient(self, patient):
        ...

    @abstractmethod

    def assign_device(self, device):
        ...

    @abstractmethod

    def record_vital_reading(self, reading):
        ...

    @abstractmethod

    def compute_early_warning_score(self, patient_id):
        ...

    @abstractmethod

    def raise_clinical_alert(self, patient_id, severity, triggered_at=None):
        ...

    @abstractmethod

    def acknowledge_alert(self, alert_id, nurse_id):
        ...

    @abstractmethod

    def resolve_alert(self, alert_id):
        ...

    @abstractmethod

    def discharge_patient(self, patient_id):
        ...
