"""SQL Server implementation of the VitalWatch service contract.

This class keeps SQL statements out of the console module. Every value is
passed as a parameter, and multi-step changes use DatabaseContext.transaction.
"""
from datetime import datetime, timezone

from dao.database_context import DatabaseContext
from dao.service_interfaces import IVitalWatchService
from entity.alert import Alert
from entity.device import HeartRateMonitor, PulseOximeter
from exception.vitalwatch_exceptions import (
    DeviceOfflineError,
    PatientNotFoundError,
)


class VitalWatchSQLService(IVitalWatchService):
    def __init__(self, context=None):
        self.db = context or DatabaseContext()

    def enroll_patient(self, patient):
        query = """
            INSERT INTO dbo.Patient (FirstName, LastName, WardID, Status)
            OUTPUT INSERTED.PatientID
            VALUES (?, ?, ?, ?)
        """
        patient_id = self.db.insert_id(
            query,
            (
                patient.first_name,
                patient.last_name,
                patient.ward_id,
                patient.status,
            ),
        )
        patient.patient_id = patient_id
        return patient

    def assign_device(self, device):
        patient = self.db.fetch_one(
            "SELECT PatientID FROM dbo.Patient WHERE PatientID = ?",
            (device.patient_id,),
        )
        if patient is None:
            raise PatientNotFoundError(
                f"Patient {device.patient_id} was not found"
            )

        query = """
            INSERT INTO dbo.Device (PatientID, DeviceType, Status, LastSeen)
            OUTPUT INSERTED.DeviceID
            VALUES (?, ?, ?, ?)
        """
        device_id = self.db.insert_id(
            query,
            (
                device.patient_id,
                type(device).__name__,
                device.status,
                device.last_seen.replace(tzinfo=None),
            ),
        )
        device.device_id = device_id
        return device

    def get_patient_profile(self, patient_id):
        return self.db.fetch_one(
            """
            SELECT
                p.PatientID,
                p.FirstName,
                p.LastName,
                p.WardID,
                w.WardName,
                p.Status
            FROM dbo.Patient p
            LEFT JOIN dbo.Ward w ON p.WardID = w.WardID
            WHERE p.PatientID = ?
            """,
            (int(patient_id),),
        )

    def get_patient_devices(self, patient_id):
        return self.db.fetch_all(
            """
            SELECT DeviceID, DeviceType, Status
            FROM dbo.Device
            WHERE PatientID = ?
            ORDER BY DeviceID
            """,
            (int(patient_id),),
        )

    def record_vital_reading(self, reading):
        device = self.db.fetch_one(
            """
            SELECT d.PatientID, d.Status, p.PatientID, d.DeviceType
            FROM dbo.Device AS d
            LEFT JOIN dbo.Patient AS p ON p.PatientID = d.PatientID
            WHERE d.DeviceID = ?
            """,
            (reading.device_id,),
        )

        if device is None:
            raise DeviceOfflineError(
                f"Device {reading.device_id} is not assigned or is offline"
            )
        if device[2] is None:
            raise PatientNotFoundError(
                "Patient linked to device was not found"
            )
        if str(device[1]).lower() != "active":
            raise DeviceOfflineError(
                f"Device {reading.device_id} is offline"
            )

        vital_type = reading.vital_type.strip().lower()
        if vital_type not in ("heartrate", "spo2"):
            raise ValueError("Vital type must be HeartRate or SpO2.")

        expected_device = (
            "heartratemonitor" if vital_type == "heartrate"
            else "pulseoximeter"
        )

        if str(device[3]).replace("_", "").replace("-", "").lower() != expected_device:
            raise ValueError(
                f"{reading.vital_type} readings must come from a "
                f"{'HeartRateMonitor' if vital_type == 'heartrate' else 'PulseOximeter'} device."
            )

        reading.vital_type = (
            "HeartRate" if vital_type == "heartrate" else "SpO2"
        )

        if vital_type == "heartrate" and not 30 <= reading.reading_value <= 220:
            raise ValueError("Heart rate must be between 30 and 220.")

        if vital_type == "spo2" and not 50 <= reading.reading_value <= 100:
            raise ValueError("SpO2 must be between 50 and 100.")

        patient_id = int(device[0])
        recorded_at = reading.recorded_at
        if recorded_at.tzinfo is not None:
            recorded_at = recorded_at.astimezone(timezone.utc).replace(
                tzinfo=None
            )

        with self.db.transaction() as cursor:
            cursor.execute(
                """
                INSERT INTO dbo.VitalReading
                    (DeviceID, VitalType, ReadingValue, RecordedAt)
                VALUES (?, ?, ?, ?)
                """,
                (
                    reading.device_id,
                    reading.vital_type,
                    reading.reading_value,
                    recorded_at,
                ),
            )
            cursor.execute(
                "UPDATE dbo.Device SET LastSeen = ? WHERE DeviceID = ?",
                (recorded_at, reading.device_id),
            )

        score = self.compute_early_warning_score(patient_id)

        if score >= 5:
            return self.raise_clinical_alert(
                patient_id, "Critical"
            )
        elif score >= 4:
            return self.raise_clinical_alert(
                patient_id, "High"
            )
        elif score >= 3:
            return self.raise_clinical_alert(
                patient_id, "Medium"
            )
        elif score > 0:
            return self.raise_clinical_alert(
                patient_id, "Low"
            )

        return None
    def compute_early_warning_score(self, patient_id):
        patient = self.db.fetch_one(
            "SELECT PatientID FROM dbo.Patient WHERE PatientID = ?",
            (patient_id,),
        )
        if patient is None:
            raise PatientNotFoundError(
                f"Patient {patient_id} was not found"
            )

        rows = self.db.fetch_all(
            """
            WITH LatestReadings AS (
                SELECT
                    vr.VitalType, 
                    vr.ReadingValue,
                    d.DeviceType,
                    ROW_NUMBER() OVER (
                        PARTITION BY vr.VitalType
                        ORDER BY vr.RecordedAt DESC, vr.ReadingID DESC
                    ) AS row_number
                FROM dbo.VitalReading AS vr
                INNER JOIN dbo.Device AS d
                    ON d.DeviceID = vr.DeviceID
                WHERE d.PatientID = ?
            )
            SELECT VitalType, ReadingValue, DeviceType
            FROM LatestReadings
            WHERE row_number = 1
            """,
            (patient_id,),
        )

        # One latest component per vital type; multiple same-type devices do not
        # multiply the score. Include up to three recent readings per type and
        # add a trend point for monotonic deterioration.
        history = self.db.fetch_all(
            """
            WITH Recent AS (
                SELECT vr.VitalType, vr.ReadingValue,
                       ROW_NUMBER() OVER (PARTITION BY vr.VitalType
                         ORDER BY vr.RecordedAt DESC, vr.ReadingID DESC) AS rn
                FROM dbo.VitalReading vr
                INNER JOIN dbo.Device d ON d.DeviceID = vr.DeviceID
                WHERE d.PatientID = ? AND vr.RecordedAt >= DATEADD(MINUTE, -15, SYSUTCDATETIME())
            )
            SELECT VitalType, ReadingValue, rn FROM Recent WHERE rn <= 3
            ORDER BY VitalType, rn DESC
            """, (patient_id,)
        )
        grouped = {}
        for vital_type, value, rn in history:
            grouped.setdefault(str(vital_type).lower(), []).append(float(value))
        score = 0.0
        hr_values = grouped.get("heartrate", [])
        spo2_values = grouped.get("spo2", [])
        if hr_values:
            score += self._heart_rate_component(hr_values[-1])
            if len(hr_values) >= 3 and hr_values[-1] < hr_values[-2] < hr_values[-3]:
                pass
            elif len(hr_values) >= 3 and hr_values[-1] > hr_values[-2] > hr_values[-3]:
                score += 1.0
        if spo2_values:
            score += self._spo2_component(spo2_values[-1])
            if len(spo2_values) >= 3 and spo2_values[-1] < spo2_values[-2] < spo2_values[-3]:
                score += 1.0
        return score

    def get_patient_vitals_history(self, patient_id, limit=30):
        limit = min(200, max(1, int(limit)))
        return self.db.fetch_all(
            f"""
            SELECT TOP {limit} vr.ReadingID, vr.DeviceID, vr.VitalType,
                   vr.ReadingValue, vr.RecordedAt
            FROM dbo.VitalReading vr
            INNER JOIN dbo.Device d ON d.DeviceID = vr.DeviceID
            WHERE d.PatientID = ? AND vr.VitalType IN ('HeartRate', 'SpO2')
            ORDER BY vr.RecordedAt DESC, vr.ReadingID DESC
            """,
            (patient_id,),
        )

    def get_patient_vitals_before_alert(self, patient_id, alert_id, hours=1):
        """Return the patient's readings in the requested window before an alert."""
        alert = self.db.fetch_one(
            "SELECT PatientID, TriggeredAt FROM dbo.Alert WHERE AlertID = ?",
            (alert_id,),
        )
        if alert is None or int(alert[0]) != int(patient_id):
            return []
        return self.db.fetch_all(
            """
            SELECT vr.ReadingID, vr.DeviceID, vr.VitalType, vr.ReadingValue, vr.RecordedAt
            FROM dbo.VitalReading vr
            INNER JOIN dbo.Device d ON d.DeviceID = vr.DeviceID
            WHERE d.PatientID = ?
              AND vr.VitalType IN ('HeartRate', 'SpO2')
              AND vr.RecordedAt >= DATEADD(HOUR, ?, ?)
              AND vr.RecordedAt <= ?
            ORDER BY vr.RecordedAt ASC, vr.ReadingID ASC
            """,
            (patient_id, -abs(int(hours)), alert[1], alert[1]),
        )

    @staticmethod
    def _heart_rate_component(value):
        if value is None:
            return 0.0
        if value >= 130 or value <= 40:
            return 3.0
        if value >= 110 or value <= 50:
            return 2.0
        if value >= 100:
            return 1.0
        return 0.0

    @staticmethod
    def _spo2_component(value):
        if value is None:
            return 0.0
        if value < 90:
            return 3.0
        if value < 93:
            return 2.0
        if value < 95:
            return 1.0
        return 0.0

    def raise_clinical_alert(self, patient_id, severity, triggered_at=None):
        """Create one active alert per patient, escalating it when necessary.

        Open or acknowledged alerts suppress duplicate alerts of the same or
        lower severity. A higher severity updates and reopens the existing alert
        so a genuine escalation is visible and requires a fresh acknowledgement.
        """
        patient = self.db.fetch_one(
            "SELECT PatientID FROM dbo.Patient WHERE PatientID = ?",
            (patient_id,),
        )
        if patient is None:
            raise PatientNotFoundError(
                f"Patient {patient_id} was not found"
            )

        if triggered_at is not None and triggered_at.tzinfo is not None:
            triggered_at = triggered_at.astimezone(timezone.utc).replace(
                tzinfo=None
            )

        severity = str(severity).title()
        severity_rank = {"Low": 1, "Medium": 2, "High": 3, "Critical": 4}
        if severity not in severity_rank:
            raise ValueError(f"Unsupported alert severity: {severity}")

        # Keep the lookup and insert/update in one transaction. UPDLOCK/HOLDLOCK
        # prevents concurrent workers sharing this database from creating
        # duplicate active alerts for the same patient.
        with self.db.transaction() as cursor:
            cursor.execute(
                """
                SELECT TOP 1 AlertID, Severity, TriggeredAt, Status
                FROM dbo.Alert WITH (UPDLOCK, HOLDLOCK)
                WHERE PatientID = ? AND Status IN ('Open', 'Acknowledged')
                ORDER BY CASE Severity
                    WHEN 'Critical' THEN 4 WHEN 'High' THEN 3
                    WHEN 'Medium' THEN 2 WHEN 'Low' THEN 1 ELSE 0 END DESC,
                    TriggeredAt DESC, AlertID DESC
                """,
                (patient_id,),
            )
            existing = cursor.fetchone()

            if existing is not None:
                existing_id = int(existing[0])
                existing_severity = str(existing[1]).title()
                existing_time = existing[2]
                if severity_rank.get(existing_severity, 0) >= severity_rank[severity]:
                    return None

                cursor.execute(
                    """
                    UPDATE dbo.Alert
                    SET Severity = ?, Status = 'Open', AcknowledgedBy = NULL,
                        TriggeredAt = COALESCE(?, SYSUTCDATETIME())
                    WHERE AlertID = ?
                    """,
                    (severity, triggered_at, existing_id),
                )
                return Alert(
                    existing_id, patient_id, severity,
                    triggered_at or datetime.now(timezone.utc), status="Open"
                )

            cursor.execute(
                """
                INSERT INTO dbo.Alert (PatientID, Severity, TriggeredAt, Status)
                OUTPUT INSERTED.AlertID
                VALUES (?, ?, COALESCE(?, SYSUTCDATETIME()), 'Open')
                """,
                (patient_id, severity, triggered_at),
            )
            alert_id = int(cursor.fetchone()[0])

        return Alert(
            alert_id,
            patient_id,
            severity,
            triggered_at or datetime.now(timezone.utc),
            status="Open",
        )

    def assign_care_team_nurse(self, patient_id, nurse_id):
        """Add a current nurse assignment while preserving assignment history."""
        patient = self.db.fetch_one(
            "SELECT PatientID FROM dbo.Patient WHERE PatientID = ?",
            (int(patient_id),),
        )
        if patient is None:
            raise PatientNotFoundError(f"Patient {patient_id} was not found")
        assignment_id = self.db.insert_id(
            """
            INSERT INTO dbo.CareTeamAssignment (PatientID, NurseID, AssignedFrom)
            OUTPUT INSERTED.AssignmentID
            VALUES (?, ?, CAST(SYSUTCDATETIME() AS DATE))
            """,
            (int(patient_id), int(nurse_id)),
        )
        return assignment_id

    def get_patient_care_team(self, patient_id):
        return self.db.fetch_all(
            """
            SELECT AssignmentID, NurseID, AssignedFrom
            FROM dbo.CareTeamAssignment
            WHERE PatientID = ?
            ORDER BY AssignedFrom DESC, AssignmentID DESC
            """,
            (int(patient_id),),
        )

    def acknowledge_alert(self, alert_id, nurse_id):
        changed = self.db.execute(
            """
            UPDATE dbo.Alert
            SET Status = 'Acknowledged', AcknowledgedBy = ?
            WHERE AlertID = ? AND Status = 'Open'
            """,
            (int(nurse_id), alert_id),
        )
        if changed == 0:
            row = self.db.fetch_one(
                "SELECT Status FROM dbo.Alert WHERE AlertID = ?",
                (alert_id,),
            )
            if row is None:
                raise ValueError(f"Alert {alert_id} was not found")
            if row[0] != "Acknowledged":
                raise ValueError(
                    f"Alert {alert_id} cannot be acknowledged from {row[0]}"
                )
        return self.db.fetch_one(
            """
            SELECT AlertID, PatientID, Severity, TriggeredAt,
                   Status, AcknowledgedBy
            FROM dbo.Alert
            WHERE AlertID = ?
            """,
            (alert_id,),
        )

    def resolve_alert(self, alert_id):
        changed = self.db.execute(
            """
            UPDATE dbo.Alert
            SET Status = 'Resolved'
            WHERE AlertID = ? AND Status IN ('Open', 'Acknowledged')
            """,
            (alert_id,),
        )
        if changed == 0:
            row = self.db.fetch_one(
                "SELECT Status FROM dbo.Alert WHERE AlertID = ?",
                (alert_id,),
            )
            if row is None:
                raise ValueError(f"Alert {alert_id} was not found")
            if row[0] != "Resolved":
                raise ValueError(
                    f"Alert {alert_id} cannot be resolved from {row[0]}"
                )
        return alert_id

    def discharge_patient(self, patient_id):
        with self.db.transaction() as cursor:
            cursor.execute(
                """
                UPDATE dbo.Patient
                SET Status = 'Discharged'
                WHERE PatientID = ?
                """,
                (patient_id,),
            )
            if cursor.rowcount == 0:
                raise PatientNotFoundError(
                    f"Patient {patient_id} was not found"
                )
            cursor.execute(
                """
                UPDATE dbo.Device
                SET Status = 'Inactive'
                WHERE PatientID = ?
                """,
                (patient_id,),
            )
        return patient_id

    def record_vital_readings_batch(self, readings):
        """Persist a queue flush with one executemany call and one transaction."""
        readings = list(readings)
        if not readings:
            return []

        device_ids = sorted({int(reading.device_id) for reading in readings})
        placeholders = ",".join("?" for _ in device_ids)
        rows = self.db.fetch_all(
            f"""
            SELECT d.DeviceID, d.PatientID, d.Status
            FROM dbo.Device AS d
            INNER JOIN dbo.Patient AS p ON p.PatientID = d.PatientID
            WHERE d.DeviceID IN ({placeholders})
              AND p.Status = 'Monitored'
            """,
            tuple(device_ids),
        )
        device_map = {int(row[0]): (int(row[1]), str(row[2])) for row in rows}
        for reading in readings:
            item = device_map.get(int(reading.device_id))
            if item is None:
                raise DeviceOfflineError(
                    f"Device {reading.device_id} is not assigned to a monitored patient"
                )
            if item[1].lower() != "active":
                raise DeviceOfflineError(f"Device {reading.device_id} is offline")

        insert_rows = []
        latest_seen = {}
        patient_ids = set()
        for reading in readings:
            recorded_at = reading.recorded_at
            if recorded_at.tzinfo is not None:
                recorded_at = recorded_at.astimezone(timezone.utc).replace(tzinfo=None)
            insert_rows.append((
                reading.device_id,
                reading.vital_type,
                reading.reading_value,
                recorded_at,
            ))
            latest_seen[reading.device_id] = recorded_at
            patient_ids.add(device_map[reading.device_id][0])

        with self.db.transaction() as cursor:
            cursor.executemany(
                """
                INSERT INTO dbo.VitalReading
                    (DeviceID, VitalType, ReadingValue, RecordedAt)
                VALUES (?, ?, ?, ?)
                """,
                insert_rows,
            )
            cursor.executemany(
                "UPDATE dbo.Device SET LastSeen = ? WHERE DeviceID = ?",
                [(seen, device_id) for device_id, seen in latest_seen.items()],
            )

        alerts = []

        for patient_id in patient_ids:
            score = self.compute_early_warning_score(patient_id)

            if score >= 5:
                alerts.append(
                    self.raise_clinical_alert(patient_id, "Critical")
                )
            elif score >= 4:
                alerts.append(
                    self.raise_clinical_alert(patient_id, "High")
                )
            elif score >= 3:
                alerts.append(
                    self.raise_clinical_alert(patient_id, "Medium")
                )
            elif score > 0:
                alerts.append(
                    self.raise_clinical_alert(patient_id, "Low")
                )

        return alerts

    def mark_disconnected_devices(self, stale_after):
        minutes = max(1, int(stale_after.total_seconds() // 60))
        rows = self.db.fetch_all(
            f"""
            UPDATE dbo.Device
            SET Status = 'Disconnected'
            OUTPUT INSERTED.DeviceID, INSERTED.PatientID,
                   INSERTED.DeviceType, INSERTED.Status, INSERTED.LastSeen
            WHERE Status = 'Active'
              AND (LastSeen IS NULL
                   OR LastSeen < DATEADD(MINUTE, -{minutes}, SYSUTCDATETIME()))
            """
        )
        return rows

    def get_patients(self):
        return self.db.fetch_all(
            """
            SELECT PatientID, FirstName, LastName, WardID, Status
            FROM dbo.Patient
            ORDER BY PatientID
            """
        )

    def get_devices(self):
        rows = self.db.fetch_all(
            """
            SELECT DeviceID, PatientID, DeviceType, Status, LastSeen
            FROM dbo.Device
            ORDER BY DeviceID
            """
        )
        devices = []
        for device_id, patient_id, device_type, status, last_seen in rows:
            if device_type == "HeartRateMonitor":
                device = HeartRateMonitor(device_id, patient_id, status)
            else:
                device = PulseOximeter(device_id, patient_id, status)
            device.last_seen = last_seen
            devices.append(device)
        return devices

    def get_dashboard_data(self):
        patients = self.db.fetch_all(
            """
            SELECT p.PatientID, p.FirstName, p.LastName, p.Status,
                   w.WardName
            FROM dbo.Patient AS p
            INNER JOIN dbo.Ward AS w ON w.WardID = p.WardID
            ORDER BY p.PatientID
            """
        )
        counts = self.db.fetch_all(
            """
            SELECT Severity, COUNT(*)
            FROM dbo.Alert
            WHERE Status = 'Open'
            GROUP BY Severity
            """
        )
        recent_alerts = self.db.fetch_all(
            """
            WITH ActiveAlerts AS (
                SELECT a.AlertID, a.PatientID, a.Severity, a.TriggeredAt,
                       a.Status,
                       ROW_NUMBER() OVER (
                           PARTITION BY a.PatientID
                           ORDER BY CASE a.Severity
                               WHEN 'Critical' THEN 4 WHEN 'High' THEN 3
                               WHEN 'Medium' THEN 2 WHEN 'Low' THEN 1 ELSE 0 END DESC,
                               a.TriggeredAt DESC, a.AlertID DESC
                       ) AS patient_alert_rank
                FROM dbo.Alert AS a
                WHERE a.Status IN ('Open', 'Acknowledged')
            ), VisibleAlerts AS (
                SELECT AlertID, PatientID, Severity, TriggeredAt, Status
                FROM ActiveAlerts
                WHERE patient_alert_rank = 1
                UNION ALL
                SELECT AlertID, PatientID, Severity, TriggeredAt, Status
                FROM dbo.Alert
                WHERE Status NOT IN ('Open', 'Acknowledged')
            )
            SELECT TOP 5 a.AlertID,
                   CONCAT(p.FirstName, ' ', p.LastName) AS PatientName,
                   a.Severity, a.TriggeredAt, a.Status,
                   CASE WHEN a.Status IN ('Acknowledged', 'Resolved')
                        THEN 0
                        ELSE DATEDIFF(SECOND, a.TriggeredAt, SYSUTCDATETIME())
                   END AS UnacknowledgedSeconds
            FROM VisibleAlerts AS a
            INNER JOIN dbo.Patient AS p ON p.PatientID = a.PatientID
            ORDER BY a.TriggeredAt DESC, a.AlertID DESC
            """
        )
        disconnected = self.db.fetch_all(
            """
            SELECT DeviceID, PatientID, Status, LastSeen
            FROM dbo.Device
            WHERE Status <> 'Inactive'
              AND (Status = 'Disconnected'
                   OR LastSeen IS NULL
                   OR LastSeen < DATEADD(MINUTE, -5, SYSUTCDATETIME()))
            ORDER BY DeviceID
            """
        )
        device_status_counts = self.db.fetch_all(
            """
            SELECT Status, COUNT(*)
            FROM dbo.Device
            GROUP BY Status
            """
        )
        return {
            "patients": patients,
            "open_alert_counts": counts,
            "recent_alerts": recent_alerts,
            "disconnected_devices": disconnected,
            "device_status_counts": device_status_counts,
        }

    def get_ward_risk_inputs(self):
        """Fetch raw ward/patient/alert facts; aggregation is performed concurrently."""
        patients = self.db.fetch_all(
            """
            SELECT p.PatientID, p.WardID, w.WardName
            FROM dbo.Patient AS p
            INNER JOIN dbo.Ward AS w ON w.WardID = p.WardID
            WHERE p.Status = 'Monitored'
            ORDER BY p.WardID, p.PatientID
            """
        )
        alerts = self.db.fetch_all(
            """
            SELECT PatientID, Severity
            FROM dbo.Alert
            WHERE Status = 'Open'
            """
        )
        return patients, alerts


    def get_open_critical_alerts(self):
        """Return unresolved critical alerts so startup can route any not yet notified."""
        rows = self.db.fetch_all(
            """
            SELECT AlertID, PatientID, Severity, TriggeredAt, Status, AcknowledgedBy
            FROM dbo.Alert
            WHERE Severity = 'Critical' AND Status IN ('Open', 'Acknowledged')
            ORDER BY TriggeredAt DESC, AlertID DESC
            """
        )
        return [
            Alert(
                row[0], row[1], row[2], row[3], row[4], row[5]
            )
            for row in rows
        ]

    def get_alert_notification_context(self, alert):
        """Resolve the latest assigned nurse for an alert's patient."""
        row = self.db.fetch_one(
            """
            SELECT p.PatientID, p.FirstName, p.LastName, w.WardName,
                   c.NurseID
            FROM dbo.Patient p
            LEFT JOIN dbo.Ward w ON w.WardID = p.WardID
            OUTER APPLY (
                SELECT TOP 1 NurseID
                FROM dbo.CareTeamAssignment
                WHERE PatientID = p.PatientID
                ORDER BY AssignedFrom DESC, AssignmentID DESC
            ) c
            WHERE p.PatientID = ?
            """,
            (alert.patient_id,),
        )
        if row is None:
            return {"patient_id": alert.patient_id, "nurse_id": None,
                    "patient_name": "Unknown patient", "ward": "Unknown ward"}
        return {
            "patient_id": int(row[0]),
            "patient_name": f"{row[1]} {row[2]}",
            "ward": row[3] or "Unassigned ward",
            "nurse_id": int(row[4]) if row[4] is not None else None,
        }

    def get_device_notification_context(self, device):
        # SQL Server returns pyodbc.Row objects, which are indexable but are
        # not guaranteed to be tuples or expose snake_case attributes.
        try:
            device_id = int(device[0])
        except (TypeError, KeyError, IndexError):
            device_id = int(
                getattr(device, "device_id", getattr(device, "DeviceID", 0))
            )
        row = self.db.fetch_one(
            """
            SELECT d.DeviceID, d.PatientID, p.FirstName, p.LastName, w.WardName,
                   c.NurseID
            FROM dbo.Device d
            INNER JOIN dbo.Patient p ON p.PatientID = d.PatientID
            LEFT JOIN dbo.Ward w ON w.WardID = p.WardID
            OUTER APPLY (
                SELECT TOP 1 NurseID
                FROM dbo.CareTeamAssignment
                WHERE PatientID = p.PatientID
                ORDER BY AssignedFrom DESC, AssignmentID DESC
            ) c
            WHERE d.DeviceID = ?
            """,
            (device_id,),
        )
        if row is None:
            return {"device_id": device_id, "patient_id": None, "nurse_id": None}
        return {
            "device_id": int(row[0]),
            "patient_id": int(row[1]),
            "patient_name": f"{row[2]} {row[3]}",
            "ward": row[4] or "Unassigned ward",
            "nurse_id": int(row[5]) if row[5] is not None else None,
        }
