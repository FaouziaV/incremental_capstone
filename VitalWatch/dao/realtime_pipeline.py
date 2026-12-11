"""Concurrent VitalWatch ingestion pipeline and simulation utilities."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from queue import Queue, Full, Empty
from threading import Event, Lock, Thread
import random
import time

from dao.analytics import get_disconnected_devices, get_highest_risk_wards
from entity.vital_reading import VitalReading


class RealTimePipeline:
    """Bounded ingestion queue with workers, producers and scheduled sweeps.

    The service may be the in-memory VitalWatchService or the SQL-backed
    VitalWatchSQLService. SQL services can implement record_vital_readings_batch
    to persist a flushed batch in one database transaction.
    """

    def __init__(
        self,
        service,
        workers=4,
        queue_size=1000,
        stale_after=timedelta(minutes=5),
        flush_size=50,
        flush_interval=1.0,
        sweep_interval=30.0,
        on_disconnect=None,
        on_notification=None,
    ):
        self.service = service
        self.queue = Queue(maxsize=queue_size)
        self.workers = max(1, int(workers))
        self.stale_after = stale_after
        self.flush_size = max(1, int(flush_size))
        self.flush_interval = max(0.05, float(flush_interval))
        self.sweep_interval = max(0.1, float(sweep_interval))
        self.on_disconnect = on_disconnect
        self.on_notification = on_notification
        self.stop_event = Event()
        self.threads = []
        self.producer_threads = []
        self.sweeper_thread = None
        self.executor = ThreadPoolExecutor(max_workers=max(2, self.workers))
        self._metrics_lock = Lock()
        self._latencies = deque(maxlen=10000)
        self._processed_times = deque(maxlen=10000)
        self._processed = 0
        self._dropped = 0
        self._notification_futures = []

    @property
    def latencies(self):
        with self._metrics_lock:
            return list(self._latencies)

    @property
    def dropped_readings(self):
        with self._metrics_lock:
            return self._dropped

    @property
    def readings_per_second(self):
        cutoff = time.monotonic() - 1.0
        with self._metrics_lock:
            while self._processed_times and self._processed_times[0] < cutoff:
                self._processed_times.popleft()
            return len(self._processed_times)

    @property
    def total_processed(self):
        with self._metrics_lock:
            return self._processed

    def metrics_snapshot(self):
        return {
            "total_processed": self.total_processed,
            "readings_per_second": self.readings_per_second,
            "dropped_readings": self.dropped_readings,
            "latencies": self.latencies,
        }

    def start(self, producer_configs=None, schedule_sweep=True):
        if self.threads:
            return
        self.stop_event.clear()
        for index in range(self.workers):
            worker = Thread(target=self._worker, name=f"vitalwatch-worker-{index + 1}", daemon=True)
            worker.start()
            self.threads.append(worker)
        if schedule_sweep:
            self.sweeper_thread = Thread(
                target=self._scheduled_sweep,
                name="vitalwatch-disconnect-sweep",
                daemon=True,
            )
            self.sweeper_thread.start()
        for config in producer_configs or []:
            self.start_producer(**config)

    def publish(self, reading, timeout=1.0):
        try:
            self.queue.put(reading, timeout=timeout)
            return True
        except Full:
            with self._metrics_lock:
                self._dropped += 1
            return False

    def start_producer(
        self,
        device_id,
        vital_type,
        interval=(2.0, 3.0),
        value_factory=None,
        seed=None,
    ):
        """Start one simulated device producer (one thread per device)."""
        rng = random.Random(seed)

        def produce():
            while not self.stop_event.is_set():
                value = value_factory(rng) if value_factory else self._default_value(vital_type, rng)
                reading = VitalReading(
                    None,
                    device_id,
                    vital_type,
                    value,
                    datetime.now(timezone.utc),
                )
                self.publish(reading, timeout=0.25)
                delay = rng.uniform(*interval) if isinstance(interval, tuple) else float(interval)
                self.stop_event.wait(delay)

        thread = Thread(target=produce, name=f"vitalwatch-producer-{device_id}", daemon=True)
        self.producer_threads.append(thread)
        thread.start()
        return thread

    @staticmethod
    def _default_value(vital_type, rng):
        """Mostly stable simulated readings with occasional deterioration."""
        if vital_type.lower() == "heartrate":
            # Normal baseline; rare abnormal spikes exercise the alert path
            # without making every simulated reading clinically concerning.
            return rng.randint(112, 138) if rng.random() < 0.04 else rng.randint(68, 92)
        return rng.randint(87, 92) if rng.random() < 0.04 else rng.randint(96, 99)

    def _worker(self):
        buffer = []
        last_flush = time.monotonic()
        while not self.stop_event.is_set() or not self.queue.empty():
            try:
                reading = self.queue.get(timeout=0.1)
                buffer.append(reading)
            except Empty:
                pass

            should_flush = (
                len(buffer) >= self.flush_size
                or (buffer and time.monotonic() - last_flush >= self.flush_interval)
                or (buffer and self.stop_event.is_set() and self.queue.empty())
            )
            if should_flush:
                self._process_batch(buffer)
                for _ in buffer:
                    self.queue.task_done()
                buffer = []
                last_flush = time.monotonic()

        if buffer:
            self._process_batch(buffer)
            for _ in buffer:
                self.queue.task_done()

    def _process_batch(self, readings):
        started = time.perf_counter()
        batch_method = getattr(self.service, "record_vital_readings_batch", None)
        try:
            if callable(batch_method):
                alerts = batch_method(readings)
            else:
                alerts = [self.service.record_vital_reading(reading) for reading in readings]
            alerts = [alert for alert in alerts if alert is not None]
            for alert in alerts:
                self._fan_out(alert)
        except Exception:
            # Keep the worker alive. A production deployment should route this
            # exception to structured logging / a dead-letter queue.
            alerts = []
        finally:
            now_mono = time.monotonic()
            with self._metrics_lock:
                self._processed += len(readings)
                self._processed_times.extend([now_mono] * len(readings))
                for reading in readings:
                    if reading.recorded_at:
                        elapsed = max(0.0, (datetime.now(timezone.utc) - self._as_utc(reading.recorded_at)).total_seconds())
                        self._latencies.append(elapsed)
        return alerts

    @staticmethod
    def _as_utc(value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    def _fan_out(self, alert):
        # Clinical fan-out is reserved for Critical alerts.
        if str(getattr(alert, "severity", "")).lower() != "critical":
            return
        for role in ("Assigned nurse", "On-call physician"):
            future = self.executor.submit(self._notify, role, alert)
            self._notification_futures.append(future)

    def _notify(self, role, alert):
        message = f"Notification queued for {role}: alert {alert.alert_id}"
        if self.on_notification:
            self.on_notification(role, alert)
        return message

    def disconnect_sweep(self, now=None):
        devices = getattr(self.service, "devices", None)
        if devices is not None:
            disconnected = get_disconnected_devices(
                list(devices.values()), self.stale_after, now
            )
            for device in disconnected:
                if device.status.lower() == "active":
                    device.status = "Disconnected"
                    if self.on_disconnect:
                        self.on_disconnect(device)
            return disconnected

        sweep_method = getattr(self.service, "mark_disconnected_devices", None)
        if callable(sweep_method):
            disconnected = sweep_method(self.stale_after)
            if self.on_disconnect:
                for device in disconnected:
                    self.on_disconnect(device)
            return disconnected
        return []

    def _scheduled_sweep(self):
        while not self.stop_event.wait(self.sweep_interval):
            try:
                self.disconnect_sweep()
            except Exception:
                continue

    def ward_risk_snapshot(self, top_n=5):
        """Calculate each ward's risk concurrently for both SQL and memory services."""
        inputs_method = getattr(self.service, "get_ward_risk_inputs", None)
        if callable(inputs_method):
            patient_rows, alert_rows = inputs_method()
            patients_by_ward = {}
            ward_names = {}
            patient_to_ward = {}
            for patient_id, ward_id, ward_name in patient_rows:
                patients_by_ward.setdefault(int(ward_id), set()).add(int(patient_id))
                ward_names[int(ward_id)] = str(ward_name)
                patient_to_ward[int(patient_id)] = int(ward_id)

            weights = {"Low": 1, "Medium": 2, "High": 3, "Critical": 4}
            # Count each patient once and use their highest active severity.
            # This also keeps old duplicate rows from inflating ward risk.
            severity_by_patient = {}
            for patient_id, severity in alert_rows:
                patient_id = int(patient_id)
                weight = weights.get(str(severity).title(), 0)
                severity_by_patient[patient_id] = max(
                    severity_by_patient.get(patient_id, 0), weight
                )

            alerts_by_ward = {}
            for patient_id, weight in severity_by_patient.items():
                ward_id = patient_to_ward.get(patient_id)
                if ward_id is not None:
                    alerts_by_ward.setdefault(ward_id, []).append(weight)

            def calculate(ward_id):
                scores = alerts_by_ward.get(ward_id, [])
                return {
                    "ward_id": ward_id,
                    "ward_name": ward_names[ward_id],
                    "patient_count": len(patients_by_ward[ward_id]),
                    "open_alert_count": len(scores),
                    "risk_score": sum(scores),
                }

            futures = [
                self.executor.submit(calculate, ward_id)
                for ward_id in patients_by_ward
            ]
            rows = [future.result() for future in futures]
            rows.sort(key=lambda row: (-row["risk_score"], -row["open_alert_count"], row["ward_name"]))
            return rows[:max(1, int(top_n))]

        if hasattr(self.service, "patients") and hasattr(self.service, "alerts"):
            patients = list(self.service.patients.values())
            alerts = list(self.service.alerts.values())
            wards = {p.ward_id for p in patients}
            futures = [
                self.executor.submit(
                    get_highest_risk_wards,
                    [p for p in patients if p.ward_id == ward_id],
                    alerts,
                    top_n,
                )
                for ward_id in wards
            ]
            rows = [row for future in futures for row in future.result()]
            rows.sort(key=lambda row: (-row.risk_score, row.ward_id))
            return rows[:top_n]
        return []

    def wait_for_notifications(self):
        for future in list(self._notification_futures):
            future.result()

    def stop(self):
        self.stop_event.set()
        for thread in self.producer_threads:
            thread.join(timeout=3)
        self.queue.join()
        for thread in self.threads:
            thread.join(timeout=3)
        if self.sweeper_thread:
            self.sweeper_thread.join(timeout=3)
        self.wait_for_notifications()
        self.executor.shutdown(wait=True)
