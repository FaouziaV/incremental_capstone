from datetime import datetime, timezone

class Alert:

    def __init__(self,
         alert_id,
         patient_id,
         severity,
         triggered_at=None,
         status='Open',
         acknowledged_by=None,
        ward_id=None):
        self.alert_id = alert_id
        self.patient_id = int(patient_id)
        self.severity = severity
        self.triggered_at = triggered_at or datetime.now(timezone.utc)
        self.status = status
        self.acknowledged_by = acknowledged_by
        self.ward_id = ward_id
