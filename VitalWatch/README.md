# VitalWatch – Python 3.13 + SQL Server

Console-based remote patient vital monitoring system built with Python, OOP,
SQL Server, `pyodbc`, a bounded queue and concurrent worker threads.

## Project structure

```text
VitalWatch/
  entity/       # Patient, Ward, Device hierarchy, VitalReading, Alert
  dao/          # Service contract, SQL services, analytics, pipeline
  exception/    # Custom exceptions
  util/         # PropertyUtil and DBConnection
  main/         # Live dashboard and menu-driven console
  tests/        # Unit tests
  sql/          # Schema, seed, migrations and ER diagram
  db.properties.example
  requirements.txt
```

## 1. Configure SQL Server

1. Install Python 3.13 and Microsoft ODBC Driver 18 for SQL Server.
2. Install dependencies: `py -m pip install -r requirements.txt`.
3. Copy `db.properties.example` to `db.properties` (if it does not already exist).
4. Set your local SQL Server instance and authentication details.

Example for SQL Server Express with Windows Authentication:

```ini
[database]
driver = ODBC Driver 18 for SQL Server
hostname = localhost\SQLEXPRESS
port =
database = VitalWatchDB
username =
password =
trusted_connection = yes
trust_server_certificate = yes
```

Keep real credentials private. Do not commit a password-containing `db.properties`.

## 2. Create and seed the database

On a fresh database, run these scripts in SQL Server Management Studio:

1. `sql/01_create_schema.sql` (fresh database only)
2. `sql/02_seed_and_verify.sql` (run once)

The seed script inserts at least 10 rows into each of the six tables and 200
vital readings. Run it once only.

**Warning:** `01_create_schema.sql` drops and recreates the VitalWatch tables.
Back up data before running it. Do not run it against a database containing
records you want to preserve.

For an existing database, use the applicable migration scripts only after
reviewing the README's migration guidance and existing data. Never rerun the
fresh-install schema script against an existing database.

## 3. Run the application

From the project root:

```bash
py -m main.main_module
```

The live dashboard and action menu are displayed together. The dashboard
refreshes every three seconds while waiting for a menu choice on Windows.
The application starts simulated producers for active devices automatically.
Choose option 10 to stop or restart the live simulation.

Menu:
1. Enroll patient
2. Assign heart-rate device
3. Assign pulse-oximeter
4. Record vital reading
5. Patient details and vitals history, including the hour before a selected alert
6. Acknowledge alert
7. Resolve alert
8. Discharge patient
9. Simulate abnormal readings
10. Start / stop live device simulation
0. Exit

Option 5 combines recent patient history with the previous standalone
pre-alert-history function; there is no separate option 11.

## 4. Real-time processing and notifications

Each active device gets a simulated producer that emits readings every
2–3 seconds. Readings enter a bounded queue, are processed by a worker pool,
and are flushed to SQL Server in batches. The scheduled disconnect sweep runs
every 30 seconds and marks devices with no reading for five minutes as
disconnected.

Ward risk is calculated from SQL-fetched patient/alert facts using concurrent
futures in the application pipeline; it is not calculated by a SQL GROUP BY
dashboard query.

Critical alerts are routed concurrently to:
- The patient's latest assigned nurse in `CareTeamAssignment`.
- The on-call physician recipient configured by the
  `VITALWATCH_ON_CALL_PHYSICIAN` environment variable (defaults to
  `On-call physician`).

Disconnect events are routed to the patient's latest assigned nurse.
Recipient routing events are displayed on the dashboard and written to
`vitalwatch_notifications.log`. This is an in-application notification/event
log, not external SMS/email delivery. To send external messages, configure an
SMS/email/paging provider adapter and credentials; none are included by
default.

## 5. Run automated tests

```bash
py -m unittest discover -s tests -v
```

The current unit suite contains 39 tests and uses the in-memory service for
database-independent checks. Passing these tests does not replace an
end-to-end load test against the configured SQL Server instance.

## 6. SQL integration verification

After running the application, verify the database:

```sql
SELECT COUNT(*) AS PatientCount FROM dbo.Patient;
SELECT COUNT(*) AS DeviceCount FROM dbo.Device;
SELECT COUNT(*) AS ReadingCount FROM dbo.VitalReading;
SELECT COUNT(*) AS AlertCount FROM dbo.Alert;
```


## Live dashboard updates

- The dashboard displays patient names for recent alerts and shows at most one
  active alert per patient in the recent-alert list.
- Active alert deduplication is enforced by the SQL service: repeated readings
  at the same or lower severity do not create another active alert. A genuine
  severity escalation updates and reopens the patient's active alert.
- Ward risk aggregation counts each patient once and uses that patient's
  highest active severity, so historical duplicate alert rows do not inflate
  the live ward score.
- To assign a nurse, choose **5. Patient details, vitals history and care-team
  assignment**, enter the patient ID, then choose **3. Assign or update the
  patient's nurse** and enter the nurse ID. A new CareTeamAssignment row is
  added so assignment history is preserved. Future critical-alert and device
  disconnect events are routed to the latest assignment.
- Simulated device readings now use mostly stable values with occasional
  abnormal values, rather than generating frequent random abnormal readings.
- If the database already contains duplicate active alerts from an earlier
  version, review and optionally run `sql/05_consolidate_duplicate_active_alerts.sql`
  once in SSMS. It keeps the highest-severity active alert per patient and marks
  older duplicates Resolved without deleting their history.

Notifications are routed to in-application recipient events and written to
`vitalwatch_notifications.log`. External SMS/email delivery requires a separate
provider integration and credentials; it is not represented as delivered by
this application.


## Critical alert notification routing

On startup, VitalWatch checks for unresolved Critical alerts and routes each
alert once to the latest assigned nurse and the configured on-call physician.
New Critical alerts from both manual readings and the live ingestion pipeline
use the same recipient handlers. Dispatch keys are stored in
`vitalwatch_notification_state.txt` so restarting the application does not
repeat the same alert-recipient notification. This is in-application routing
and event logging; external SMS/email delivery requires a separately configured
provider integration.

Set `VITALWATCH_ON_CALL_PHYSICIAN` to change the on-call physician label.
