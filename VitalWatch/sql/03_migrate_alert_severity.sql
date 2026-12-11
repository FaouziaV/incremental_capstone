USE VitalWatchDB;
GO
-- SAFE, DATA-PRESERVING migration. Does not drop tables or delete alert rows.
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.CK_Alert_Severity', 'C') IS NOT NULL
    ALTER TABLE dbo.Alert DROP CONSTRAINT CK_Alert_Severity;
UPDATE dbo.Alert SET Severity = CASE Severity
    WHEN 'Info' THEN 'Low' WHEN 'Warning' THEN 'Medium'
    ELSE Severity END
WHERE Severity IN ('Info', 'Warning');
ALTER TABLE dbo.Alert ADD CONSTRAINT CK_Alert_Severity
    CHECK (Severity IN ('Low', 'Medium', 'High', 'Critical'));
COMMIT TRANSACTION;
GO
PRINT 'Alert severity values aligned: Low, Medium, High, Critical.';
GO
