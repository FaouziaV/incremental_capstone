class VitalWatchError(Exception):
    """Base exception for VitalWatch application errors."""

class PatientNotFoundError(VitalWatchError):
    """Raised when a patient ID does not exist."""

class DeviceOfflineError(VitalWatchError):
    """Raised when a device is inactive or disconnected."""

class DatabaseOperationError(VitalWatchError):
    """Raised when a database operation fails."""
