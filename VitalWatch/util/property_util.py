"""Reads db.properties and creates a SQL Server ODBC connection string."""
import configparser
from pathlib import Path

class PropertyUtil:
    DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / 'db.properties'

    @staticmethod

    def get_property_string(config_path=None):
        path = Path(config_path) if config_path else PropertyUtil.DEFAULT_CONFIG_PATH
        if not path.exists():
            raise FileNotFoundError(f'Database properties file not found at: {path}')
        parser = configparser.ConfigParser()
        parser.read(path, encoding='utf-8')
        if 'database' not in parser:
            raise KeyError('Missing [database] section in db.properties')
        cfg = parser['database']
        driver = cfg.get('driver', 'ODBC Driver 18 for SQL Server').strip()
        host = cfg.get('hostname', 'localhost').strip()
        port = cfg.get('port', '').strip()
        server = f'{host},{port}' if port and '\\' not in host else host
        parts = [f'DRIVER={{{driver}}}',
             f'SERVER={server}',
             f"DATABASE={cfg.get('database',
            'VitalWatchDB').strip()}"]
        user = cfg.get('username', '').strip()
        trusted = cfg.get('trusted_connection', 'yes').lower()
        if trusted in {'yes', 'true', '1'} and (not user):
            parts.append('Trusted_Connection=yes')
        else:
            parts.extend([f'UID={user}', f"PWD={cfg.get('password', '')}"])
        if cfg.get('trust_server_certificate', 'yes').lower() in {'yes', 'true', '1'}:
            parts.append('TrustServerCertificate=yes')
        return ';'.join(parts) + ';'
