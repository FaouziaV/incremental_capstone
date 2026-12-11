from datetime import datetime, timezone

class VitalReading:

    def __init__(self,
         reading_id,
         device_id,
         vital_type,
         reading_value,
        recorded_at=None):
        self.reading_id = reading_id
        self.device_id = int(device_id)
        self.vital_type = vital_type
        self.reading_value = float(reading_value)
        self.recorded_at = recorded_at or datetime.now(timezone.utc)
