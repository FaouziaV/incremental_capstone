# VitalWatch ER diagram

```mermaid
erDiagram
    Ward ||--o{ Patient : contains
    Patient ||--o{ Device : owns
    Device ||--o{ VitalReading : produces
    Patient ||--o{ Alert : receives
    Patient ||--o{ CareTeamAssignment : assigned
    Ward { int WardID PK string WardName }
    Patient { int PatientID PK string FirstName string LastName int WardID FK string Status }
    Device { int DeviceID PK int PatientID FK string DeviceType string Status datetime LastSeen }
    VitalReading { bigint ReadingID PK int DeviceID FK string VitalType decimal ReadingValue datetime RecordedAt }
    Alert { int AlertID PK int PatientID FK string Severity datetime TriggeredAt string Status int AcknowledgedBy }
    CareTeamAssignment { int AssignmentID PK int PatientID FK int NurseID date AssignedFrom }
```
