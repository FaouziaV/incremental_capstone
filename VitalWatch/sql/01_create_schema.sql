
IF DB_ID(N'VitalWatchDB') IS NULL
BEGIN
    CREATE DATABASE VitalWatchDB;
END;
GO

-- Select the database
USE VitalWatchDB;
GO


-- =====================================================
-- 1. WARD TABLE
-- =====================================================

CREATE TABLE dbo.Ward
(
    WardID INT IDENTITY(1,1) PRIMARY KEY,

    WardName VARCHAR(100) NOT NULL UNIQUE
);
GO


-- =====================================================
-- 2. PATIENT TABLE
-- =====================================================

CREATE TABLE dbo.Patient
(
    PatientID INT IDENTITY(1,1) PRIMARY KEY,

    FirstName VARCHAR(50) NOT NULL,

    LastName VARCHAR(50) NOT NULL,

    WardID INT NOT NULL,

    Status VARCHAR(20) NOT NULL
        CONSTRAINT DF_Patient_Status DEFAULT 'Monitored',

    CONSTRAINT FK_Patient_Ward
        FOREIGN KEY (WardID)
        REFERENCES dbo.Ward(WardID),

    CONSTRAINT CK_Patient_Status
        CHECK (Status IN ('Monitored', 'Discharged', 'Critical'))
);
GO


-- =====================================================
-- 3. DEVICE TABLE
-- =====================================================

CREATE TABLE dbo.Device
(
    DeviceID INT IDENTITY(1,1) PRIMARY KEY,

    PatientID INT NOT NULL,

    DeviceType VARCHAR(30) NOT NULL,

    Status VARCHAR(20) NOT NULL
        CONSTRAINT DF_Device_Status DEFAULT 'Active',

    LastSeen DATETIME2 NULL,

    CONSTRAINT FK_Device_Patient
        FOREIGN KEY (PatientID)
        REFERENCES dbo.Patient(PatientID),

    CONSTRAINT CK_Device_Status
        CHECK (Status IN ('Active', 'Inactive', 'Disconnected'))
);
GO


-- =====================================================
-- 4. VITAL READING TABLE
-- =====================================================

CREATE TABLE dbo.VitalReading
(
    ReadingID BIGINT IDENTITY(1,1) PRIMARY KEY,

    DeviceID INT NOT NULL,

    VitalType VARCHAR(20) NOT NULL,

    ReadingValue DECIMAL(6,2) NOT NULL,

    RecordedAt DATETIME2 NOT NULL,

    CONSTRAINT FK_VitalReading_Device
        FOREIGN KEY (DeviceID)
        REFERENCES dbo.Device(DeviceID),

    CONSTRAINT CK_VitalReading_Type
        CHECK (VitalType IN ('HeartRate', 'SpO2'))
);
GO


-- Index for faster device reading history
CREATE INDEX IX_VitalReading_Device_Time
ON dbo.VitalReading(DeviceID, RecordedAt DESC);
GO


-- =====================================================
-- 5. ALERT TABLE
-- =====================================================

CREATE TABLE dbo.Alert
(
    AlertID INT IDENTITY(1,1) PRIMARY KEY,

    PatientID INT NOT NULL,

    Severity VARCHAR(20) NOT NULL,

    TriggeredAt DATETIME2 NOT NULL
        CONSTRAINT DF_Alert_Triggered DEFAULT SYSUTCDATETIME(),

    Status VARCHAR(20) NOT NULL
        CONSTRAINT DF_Alert_Status DEFAULT 'Open',

    AcknowledgedBy INT NULL,

    CONSTRAINT FK_Alert_Patient
        FOREIGN KEY (PatientID)
        REFERENCES dbo.Patient(PatientID),

    CONSTRAINT CK_Alert_Severity
        CHECK (Severity IN ('Low', 'Medium', 'High', 'Critical')),

    CONSTRAINT CK_Alert_Status
        CHECK (Status IN ('Open', 'Acknowledged', 'Resolved'))
);
GO


-- =====================================================
-- 6. CARE TEAM ASSIGNMENT TABLE
-- =====================================================

CREATE TABLE dbo.CareTeamAssignment
(
    AssignmentID INT IDENTITY(1,1) PRIMARY KEY,

    PatientID INT NOT NULL,

    NurseID INT NOT NULL,

    AssignedFrom DATE NOT NULL
        CONSTRAINT DF_Assignment_Date DEFAULT SYSUTCDATETIME(),

    CONSTRAINT FK_Assignment_Patient
        FOREIGN KEY (PatientID)
        REFERENCES dbo.Patient(PatientID)
);
GO


-- =====================================================
-- DATABASE SCHEMA CREATED SUCCESSFULLY
-- =====================================================

PRINT 'VitalWatchDB schema created successfully.';
GO
