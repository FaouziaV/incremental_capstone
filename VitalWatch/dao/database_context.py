"""DatabaseContext provides parameterized SQL execution and transactions."""
from contextlib import contextmanager
from threading import RLock

from util.db_connection import DBConnection
from exception.vitalwatch_exceptions import DatabaseOperationError


class DatabaseContext:
    def __init__(self, connection=None):
        self.connection = connection or DBConnection.get_connection()
        # pyodbc cursors share this connection. Serialize operations so that
        # concurrent workers cannot interleave transactions on one connection.
        self._lock = RLock()

    @contextmanager
    def transaction(self):
        with self._lock:
            cursor = self.connection.cursor()
            try:
                yield cursor
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise
            finally:
                cursor.close()

    def fetch_one(self, query, params=()):
        with self._lock:
            cursor = self.connection.cursor()
            try:
                cursor.execute(query, params)
                return cursor.fetchone()
            except Exception as exc:
                raise DatabaseOperationError(f"SQL fetch error: {exc}") from exc
            finally:
                cursor.close()

    def fetch_all(self, query, params=()):
        with self._lock:
            cursor = self.connection.cursor()
            try:
                cursor.execute(query, params)
                return cursor.fetchall()
            except Exception as exc:
                raise DatabaseOperationError(f"SQL fetch error: {exc}") from exc
            finally:
                cursor.close()

    def execute(self, query, params=()):
        with self.transaction() as cursor:
            cursor.execute(query, params)
            return cursor.rowcount

    def insert_id(self, query, params=()):
        with self.transaction() as cursor:
            cursor.execute(query, params)
            row = cursor.fetchone()
            if row is None:
                raise DatabaseOperationError("Insert did not return an ID")
            return int(row[0])
