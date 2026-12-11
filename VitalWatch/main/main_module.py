"""Live monitoring console: dashboard and actions stay on one screen."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
import os
import time
import threading

from dao.sql_repository import VitalWatchSQLService
from dao.realtime_pipeline import RealTimePipeline
from entity.device import HeartRateMonitor, PulseOximeter
from entity.patient import Patient
from entity.vital_reading import VitalReading
from exception.vitalwatch_exceptions import VitalWatchError
from util.db_connection import DBConnection

try:
    import msvcrt
except ImportError:  # Non-Windows fallback
    msvcrt = None


logging.basicConfig(
    filename="vitalwatch_notifications.log",
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


class MainModule:
    REFRESH_SECONDS = 3

    def __init__(self):
        self.service = VitalWatchSQLService()
        self.pipeline = None
        self.notifications = deque(maxlen=12)
        self._notification_lock = threading.Lock()
        self._notification_state_path = "vitalwatch_notification_state.txt"
        self._notified_keys = self._load_notification_state()
        self.on_call_physician = os.getenv(
            "VITALWATCH_ON_CALL_PHYSICIAN", "On-call physician"
        )

    def _load_notification_state(self):
        try:
            with open(self._notification_state_path, "r", encoding="utf-8") as state_file:
                return {line.strip() for line in state_file if line.strip()}
        except FileNotFoundError:
            return set()

    def _mark_notification_sent(self, alert_id, role):
        key = f"{int(alert_id)}|{role}"
        with self._notification_lock:
            if key in self._notified_keys:
                return False
            self._notified_keys.add(key)
            with open(self._notification_state_path, "a", encoding="utf-8") as state_file:
                state_file.write(key + "\n")
            return True

    def _dispatch_existing_critical_alerts(self):
        """Route unresolved critical alerts left behind by an earlier app session."""
        for alert in self.service.get_open_critical_alerts():
            for role in ("Assigned nurse", "On-call physician"):
                self._handle_alert_notification(role, alert)

    def _clear_screen(self):
        os.system("cls" if os.name == "nt" else "clear")

    def _start_pipeline(self):
        devices = [
            device for device in self.service.get_devices()
            if str(device.status).lower() == "active"
        ]
        if not devices:
            print("No active devices are available for live simulation.")
            return False

        configs = []
        for device in devices:
            vital_type = (
                "HeartRate"
                if isinstance(device, HeartRateMonitor)
                else "SpO2"
            )
            configs.append({
                "device_id": device.device_id,
                "vital_type": vital_type,
                "interval": (2.0, 3.0),
            })

        self.pipeline = RealTimePipeline(
            self.service,
            workers=4,
            on_notification=self._handle_alert_notification,
            on_disconnect=self._handle_disconnect_notification,
        )
        self.pipeline.start(configs, schedule_sweep=True)
        return True

    def _stop_pipeline(self):
        if self.pipeline:
            pipeline, self.pipeline = self.pipeline, None
            pipeline.stop()

    def _handle_alert_notification(self, role, alert):
        """Resolve and record each alert-recipient notification exactly once."""
        context = self.service.get_alert_notification_context(alert)
        if not self._mark_notification_sent(alert.alert_id, role):
            return
        if role == "Assigned nurse":
            nurse_id = context.get("nurse_id")
            recipient = f"Nurse #{nurse_id}" if nurse_id is not None else (
                "No nurse assigned"
            )
        else:
            recipient = self.on_call_physician

        message = (
            f"CRITICAL ALERT #{alert.alert_id} -> {recipient} | "
            f"Patient: {context.get('patient_name', alert.patient_id)} | "
            f"Ward: {context.get('ward', 'Unknown ward')}"
        )
        self.notifications.appendleft(message)
        logging.warning(message)

    def _dispatch_manual_alert(self, alert):
        """Use the same concurrent recipient routing for menu-created alerts."""
        if alert and str(getattr(alert, "severity", "")).lower() == "critical":
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(self._handle_alert_notification, role, alert)
                    for role in ("Assigned nurse", "On-call physician")
                ]
                for future in futures:
                    future.result()

    def _handle_disconnect_notification(self, device):
        context = self.service.get_device_notification_context(device)
        nurse_id = context.get("nurse_id")
        recipient = f"Nurse #{nurse_id}" if nurse_id is not None else "No nurse assigned"
        message = (
            f"DEVICE DISCONNECTED #{context.get('device_id')} -> {recipient} | "
            f"Patient: {context.get('patient_name', context.get('patient_id'))} | "
            f"Ward: {context.get('ward', 'Unknown ward')}"
        )
        self.notifications.appendleft(message)
        logging.warning(message)

    def dashboard(self):
        data = self.service.get_dashboard_data()
        patients = data["patients"]
        status_counts = {str(status).lower(): count
                         for status, count in data.get("device_status_counts", [])}
        active_devices = status_counts.get("active", 0)
        disconnected_devices = len(data["disconnected_devices"])
        risk_rows = (
            self.pipeline.ward_risk_snapshot(top_n=5)
            if self.pipeline else self._concurrent_ward_snapshot()
        )

        print("=" * 72)
        print("                         VITALWATCH")
        print("                  LIVE PATIENT MONITORING")
        print("=" * 72)
        print(
            f"Patients: {len(patients):<5} "
            f"Active devices: {active_devices:<5} "
            f"Disconnected: {disconnected_devices}"
        )
        if self.pipeline:
            print(
                f"Readings processed: {self.pipeline.total_processed:<8} "
                f"Throughput: {self.pipeline.readings_per_second} readings/sec "
                f"Dropped: {self.pipeline.dropped_readings}"
            )
            simulation = "RUNNING"
        else:
            print("Readings processed: --        Throughput: -- readings/sec")
            simulation = "STOPPED"
        print(f"Live simulation: {simulation} | Refresh: every {self.REFRESH_SECONDS}s")

        print("\nWARD RISK SUMMARY")
        print("-" * 72)
        print(f"{'Ward':<26}{'Patients':>10}{'Open alerts':>14}{'Risk score':>14}")
        if risk_rows:
            for row in risk_rows:
                if isinstance(row, dict):
                    print(
                        f"{row['ward_name']:<26}{row['patient_count']:>10}"
                        f"{row['open_alert_count']:>14}{row['risk_score']:>14}"
                    )
                else:
                    print(
                        f"Ward #{row.ward_id:<21}{row.patient_count:>10}"
                        f"{row.open_alert_count:>14}{row.risk_score:>14}"
                    )
        else:
            print("No monitored patients.")

        print("\nRECENT ALERTS")
        print("-" * 72)
        if data["recent_alerts"]:
            print(f"{'ID':<7}{'Patient':<22}{'Severity':<13}{'Status':<16}Elapsed")
            for alert in data["recent_alerts"]:
                print(
                    f"{alert[0]:<7}{str(alert[1]):<22}{str(alert[2]):<13}"
                    f"{str(alert[4]):<16}{alert[5]} sec"
                )
        else:
            print("No alerts recorded.")

        print("\nRECENT NOTIFICATION EVENTS")
        print("-" * 72)
        if self.notifications:
            for message in list(self.notifications)[:4]:
                print(f"- {message}")
        else:
            print("No notification events in this session.")

        print("\nAVAILABLE ACTIONS")
        print("-" * 72)
        print("1. Enroll patient")
        print("2. Assign heart-rate device")
        print("3. Assign pulse-oximeter")
        print("4. Record vital reading")
        print("5. Patient details, vitals history and care-team assignment")
        print("6. Acknowledge alert")
        print("7. Resolve alert")
        print("8. Discharge patient")
        print("9. Simulate abnormal readings")
        print("10. Start / stop live device simulation")
        print("0. Exit")
        print("-" * 72)

    def _concurrent_ward_snapshot(self):
        # Reuse the same concurrent implementation even before producers start.
        temporary = RealTimePipeline(self.service, workers=2)
        try:
            return temporary.ward_risk_snapshot(top_n=5)
        finally:
            temporary.executor.shutdown(wait=True)

    def _read_choice(self):
        """Read a choice while refreshing the dashboard every few seconds."""
        if msvcrt is None:
            return input("Enter choice: ").strip()

        buffer = ""
        next_refresh = time.monotonic() + self.REFRESH_SECONDS
        print("Enter choice: ", end="", flush=True)
        while True:
            if msvcrt.kbhit():
                char = msvcrt.getwch()
                if char in ("\r", "\n"):
                    print()
                    return buffer.strip()
                if char == "\003":
                    raise KeyboardInterrupt
                if char == "\b":
                    if buffer:
                        buffer = buffer[:-1]
                        print("\b \b", end="", flush=True)
                elif char.isprintable():
                    buffer += char
                    print(char, end="", flush=True)

            if time.monotonic() >= next_refresh:
                self._clear_screen()
                self.dashboard()
                print(f"Enter choice: {buffer}", end="", flush=True)
                next_refresh = time.monotonic() + self.REFRESH_SECONDS
            time.sleep(0.04)

    def enroll_patient(self):
        patient = Patient(
            1,
            input("First name: ").strip(),
            input("Last name: ").strip(),
            int(input("Ward ID: ")),
        )
        saved = self.service.enroll_patient(patient)
        print(f"Patient enrolled successfully. New Patient ID: {saved.patient_id}")

    def assign_device(self, device_class):
        patient_id = int(input("Patient ID: "))
        device = device_class(1, patient_id)
        saved = self.service.assign_device(device)
        print(f"Device assigned successfully. New Device ID: {saved.device_id}")

    def record_reading(self):
        device_id = int(input("Device ID: "))
        while True:
            vital_type = input("Vital type (HeartRate/SpO2): ").strip()

            if vital_type.lower() in ("heartrate", "spo2"):
                vital_type = "HeartRate" if vital_type.lower() == "heartrate" else "SpO2"
                break

            print("Invalid vital type. Enter HeartRate or SpO2.")


        while True:
            try:
                value = float(input("Reading value: "))

                if vital_type == "HeartRate" and not 30 <= value <= 220:
                    print("Heart rate must be between 30 and 220.")
                    continue

                if vital_type == "SpO2" and not 50 <= value <= 100:
                    print("SpO2 must be between 50 and 100.")
                    continue

                break

            except ValueError:
                print("Please enter a valid numeric value.")
        reading = VitalReading(
            None, device_id, vital_type, value, datetime.now(timezone.utc)
        )
        alert = self.service.record_vital_reading(reading)
        print("Vital reading saved to SQL Server.")
        if alert:
            print(f"Clinical {alert.severity} alert raised. Alert ID: {alert.alert_id}")
            self._dispatch_manual_alert(alert)
        else:
            print("No new alert was required for this reading.")


    def patient_details_and_history(self):
        patient_id = int(input("Patient ID: "))

        while True:
            print("\nPATIENT DETAILS / HISTORY")
            print("1. View patient profile")
            print("2. View latest vitals history")
            print("3. Review the hour before an alert")
            print("4. Assign or update the patient's nurse")
            print("0. Back to dashboard")

            action = input("Choose an action: ").strip()

            if action == "1":
                patient = self.service.get_patient_profile(patient_id)

                if not patient:
                    print("Patient not found.")
                else:
                    print("\nPATIENT PROFILE")
                    print(f"Patient ID: {patient[0]}")
                    print(f"Name: {patient[1]} {patient[2]}")
                    print(f"Ward: {patient[4]} (ID: {patient[3]})")
                    print(f"Status: {patient[5]}")

                    print("\nASSIGNED DEVICES")
                    devices = self.service.get_patient_devices(patient_id)

                    for device_id, device_type, status in devices:
                        print(f"Device #{device_id} | {device_type} | {status}")

            elif action == "2":
                history = self.service.get_patient_vitals_history(patient_id)

                if not history:
                    print("No vitals history found.")
                else:
                    print("\nLATEST VITALS HISTORY")
                    for reading_id, device_id, vital_type, value, recorded_at in history:
                        print(
                            f"Reading #{reading_id} | Device #{device_id} | "
                            f"{vital_type}: {value} | {recorded_at}"
                        )

            elif action == "3":
                alert_id = int(input("Alert ID: "))
                history = self.service.get_patient_vitals_before_alert(
                    patient_id, alert_id, hours=1
                )

                if not history:
                    print(
                        "No readings found in the hour before that alert. "
                        "Check that the alert belongs to this patient."
                    )
                else:
                    print("\nVITALS IN THE HOUR BEFORE THE ALERT")
                    for reading_id, device_id, vital_type, value, recorded_at in history:
                        print(
                            f"Reading #{reading_id} | Device #{device_id} | "
                            f"{vital_type}: {value} | {recorded_at}"
                        )

            elif action == "4":
                current = self.service.get_patient_care_team(patient_id)

                if current:
                    print("\nCARE-TEAM ASSIGNMENT HISTORY")
                    for assignment_id, nurse_id, assigned_from in current:
                        print(
                            f"Assignment #{assignment_id} | Nurse #{nurse_id} | "
                            f"From: {assigned_from}"
                        )
                else:
                    print("No nurse is currently assigned to this patient.")

                nurse_id = int(input("Enter the new assigned Nurse ID: "))
                assignment_id = self.service.assign_care_team_nurse(
                    patient_id, nurse_id
                )

                print(
                    f"Nurse #{nurse_id} assigned to patient #{patient_id}. "
                    f"Assignment ID: {assignment_id}"
                )
                print(
                    "Future critical-alert and disconnect notifications will "
                    "be routed to this nurse."
                )

            elif action == "0":
                return

            else:
                print("Choose a valid patient action.")

    def simulate_abnormal_readings(self):
        devices = self.service.get_devices()
        hr_device = next(
            (d for d in devices if isinstance(d, HeartRateMonitor)
             and d.status == "Active"), None
        )
        spo2_device = next(
            (d for d in devices if isinstance(d, PulseOximeter)
             and d.status == "Active"), None
        )
        if hr_device is None or spo2_device is None:
            print("An active heart-rate monitor and pulse-oximeter are required.")
            return
        now = datetime.now(timezone.utc)
        alerts = []
        for reading in (
            VitalReading(None, hr_device.device_id, "HeartRate", 135, now),
            VitalReading(None, spo2_device.device_id, "SpO2", 88, now),
        ):
            alert = self.service.record_vital_reading(reading)
            if alert:
                alerts.append(alert)
        print("Abnormal readings saved to SQL Server.")
        for alert in alerts:
            print(f"{alert.severity} alert raised. Alert ID: {alert.alert_id}")
            self._dispatch_manual_alert(alert)

    def run(self):
        print("Connected to VitalWatchDB. SQL-backed mode is active.")
        if self._start_pipeline():
            print("Live device simulation started automatically.")
            time.sleep(1)

        # Also route unresolved Critical alerts created before this app session.
        self._dispatch_existing_critical_alerts()

        try:
            while True:
                self._clear_screen()
                self.dashboard()
                choice = self._read_choice()
                try:
                    if choice == "1":
                        self.enroll_patient()
                    elif choice == "2":
                        self.assign_device(HeartRateMonitor)
                    elif choice == "3":
                        self.assign_device(PulseOximeter)
                    elif choice == "4":
                        self.record_reading()
                    elif choice == "5":
                        self.patient_details_and_history()
                    elif choice == "6":
                        alert_id = int(input("Alert ID: "))
                        nurse_id = input("Nurse ID: ").strip()
                        self.service.acknowledge_alert(alert_id, nurse_id)
                        print("Alert acknowledged in SQL Server.")
                    elif choice == "7":
                        alert_id = int(input("Alert ID: "))
                        self.service.resolve_alert(alert_id)
                        print("Alert resolved in SQL Server.")
                    elif choice == "8":
                        patient_id = int(input("Patient ID: "))
                        self.service.discharge_patient(patient_id)
                        print("Patient discharged; assigned devices deactivated.")
                    elif choice == "9":
                        self.simulate_abnormal_readings()
                    elif choice == "10":
                        if self.pipeline:
                            self._stop_pipeline()
                            print("Live device simulation stopped.")
                        else:
                            if self._start_pipeline():
                                print("Live device simulation started.")
                    elif choice == "0":
                        break
                    else:
                        print("Choose a valid option.")
                except (ValueError, VitalWatchError) as exc:
                    print(f"[Input/Domain Error] {exc}")
                except Exception as exc:
                    print(f"[Database/Application Error] {exc}")

                if choice not in ("0",):
                    input("\nPress Enter to return to the live dashboard...")

        except KeyboardInterrupt:
            print("\nShutdown requested.")
        finally:
            self._stop_pipeline()
            DBConnection.close_connection()
            print("VitalWatch closed.")


if __name__ == "__main__":
    try:
        MainModule().run()
    except Exception as exc:
        print(f"Unable to start VitalWatch: {exc}")
        DBConnection.close_connection()
