USE VitalWatchDB;
GO
INSERT dbo.Ward(WardName) VALUES('Cardiac Ward'),('Respiratory Ward'),('Recovery Ward'),('General Ward'),('ICU'),('Ward 6'),('Ward 7'),('Ward 8'),('Ward 9'),('Ward 10');
INSERT dbo.Patient(FirstName,LastName,WardID,Status) VALUES
('Asha','Kumar',1,'Monitored'),('Ravi','Sharma',2,'Monitored'),('Meera','Nair',3,'Monitored'),('Arun','Das',4,'Monitored'),('Nila','Rao',5,'Critical'),('Kiran','Roy',6,'Monitored'),('Diya','Sen',7,'Monitored'),('Ishan','Paul',8,'Monitored'),('Tara','Iyer',9,'Monitored'),('Dev','Menon',10,'Monitored');
INSERT dbo.Device(PatientID,DeviceType,Status,LastSeen) VALUES
(1,'HeartRateMonitor','Active',SYSUTCDATETIME()),(1,'PulseOximeter','Active',SYSUTCDATETIME()),(2,'HeartRateMonitor','Active',SYSUTCDATETIME()),(2,'PulseOximeter','Active',SYSUTCDATETIME()),(3,'HeartRateMonitor','Active',SYSUTCDATETIME()),(4,'PulseOximeter','Active',SYSUTCDATETIME()),(5,'HeartRateMonitor','Active',SYSUTCDATETIME()),(6,'PulseOximeter','Active',SYSUTCDATETIME()),(7,'HeartRateMonitor','Active',SYSUTCDATETIME()),(8,'PulseOximeter','Active',SYSUTCDATETIME());
INSERT dbo.CareTeamAssignment(PatientID,NurseID) VALUES(1,101),(2,102),(3,103),(4,104),(5,105),(6,106),(7,107),(8,108),(9,109),(10,110);
INSERT dbo.Alert(PatientID,Severity,Status) VALUES(1,'Medium','Open'),(2,'Critical','Open'),(3,'Low','Acknowledged'),(4,'Medium','Resolved'),(5,'Critical','Open'),(6,'Low','Open'),(7,'Medium','Open'),(8,'Low','Resolved'),(9,'Medium','Open'),(10,'Low','Open');
-- 200 readings in the highest-volume table (20 per device).
;WITH n AS (SELECT 1 AS n UNION ALL SELECT n+1 FROM n WHERE n<20), d AS (SELECT DeviceID,ROW_NUMBER() OVER(ORDER BY DeviceID) AS rn FROM dbo.Device)
INSERT dbo.VitalReading(DeviceID,VitalType,ReadingValue,RecordedAt)
SELECT d.DeviceID,CASE WHEN d.rn%2=1 THEN 'HeartRate' ELSE 'SpO2' END,CASE WHEN d.rn%2=1 THEN 75+(n.n%8)*3 ELSE 97-(n.n%4) END,DATEADD(SECOND,-n.n*30,SYSUTCDATETIME()) FROM d CROSS JOIN n OPTION(MAXRECURSION 20);
SELECT 'Ward' AS TableName,COUNT(*) AS RowCount FROM dbo.Ward UNION ALL SELECT 'Patient',COUNT(*) FROM dbo.Patient UNION ALL SELECT 'Device',COUNT(*) FROM dbo.Device UNION ALL SELECT 'VitalReading',COUNT(*) FROM dbo.VitalReading UNION ALL SELECT 'Alert',COUNT(*) FROM dbo.Alert UNION ALL SELECT 'CareTeamAssignment',COUNT(*) FROM dbo.CareTeamAssignment;
GO
