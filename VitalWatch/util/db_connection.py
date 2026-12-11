"""Connection factory. Each concurrent worker gets its own SQL connection."""
try:
    import pyodbc
except ImportError:
    pyodbc = None
from util.property_util import PropertyUtil
from exception.vitalwatch_exceptions import DatabaseOperationError

class DBConnection:
    connection = None

    @staticmethod

    def get_connection(config_path=None):
        if pyodbc is None:
            raise DatabaseOperationError('pyodbc is not installed. Run: pip install -r requirements.txt')
        try:
            if DBConnection.connection is None:
                DBConnection.connection = pyodbc.connect(PropertyUtil.get_property_string(config_path),
                    autocommit=False)
            return DBConnection.connection
        except Exception as exc:
            raise DatabaseOperationError(f'Failed to connect to SQL Server VitalWatchDB: {exc}') from exc

    @staticmethod

    def create_new_connection(config_path=None):
        if pyodbc is None:
            raise DatabaseOperationError('pyodbc is not installed. Run: pip install -r requirements.txt')
        try:
            return pyodbc.connect(PropertyUtil.get_property_string(config_path),
                autocommit=False)
        except Exception as exc:
            raise DatabaseOperationError(f'Failed to open worker SQL Server connection: {exc}') from exc

    @staticmethod

    def close_connection():
        if DBConnection.connection is not None:
            try:
                DBConnection.connection.close()
            finally:
                DBConnection.connection = None
