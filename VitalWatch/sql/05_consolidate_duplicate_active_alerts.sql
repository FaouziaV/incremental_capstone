USE VitalWatchDB;
GO

/*
    One-time cleanup for duplicate active alerts created before alert
    deduplication was added to the application. This does NOT delete records.
    It keeps the highest-severity active alert per patient and marks the other
    active duplicates Resolved so they remain available in alert history.

    Review the result before COMMIT if you want to inspect affected records.
*/
BEGIN TRANSACTION;

;WITH RankedActiveAlerts AS (
    SELECT
        AlertID,
        PatientID,
        Severity,
        Status,
        ROW_NUMBER() OVER (
            PARTITION BY PatientID
            ORDER BY
                CASE Severity
                    WHEN 'Critical' THEN 4
                    WHEN 'High' THEN 3
                    WHEN 'Medium' THEN 2
                    WHEN 'Low' THEN 1
                    ELSE 0
                END DESC,
                TriggeredAt DESC,
                AlertID DESC
        ) AS PatientAlertRank
    FROM dbo.Alert
    WHERE Status IN ('Open', 'Acknowledged')
)
UPDATE a
SET Status = 'Resolved'
FROM dbo.Alert AS a
INNER JOIN RankedActiveAlerts AS r ON r.AlertID = a.AlertID
WHERE r.PatientAlertRank > 1;

SELECT @@ROWCOUNT AS DuplicateActiveAlertsMarkedResolved;

COMMIT TRANSACTION;
GO

-- Verify: this should return no patient with more than one active alert.
SELECT PatientID, COUNT(*) AS ActiveAlertCount
FROM dbo.Alert
WHERE Status IN ('Open', 'Acknowledged')
GROUP BY PatientID
HAVING COUNT(*) > 1;
GO
