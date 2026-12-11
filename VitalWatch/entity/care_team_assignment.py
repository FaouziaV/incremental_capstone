from datetime import datetime, timezone

class CareTeamAssignment:

    def __init__(self, assignment_id, patient_id, nurse_id, assigned_from=None):
        self.assignment_id = assignment_id
        self.patient_id = int(patient_id)
        self.nurse_id = int(nurse_id)
        self.assigned_from = assigned_from or datetime.now(timezone.utc)
