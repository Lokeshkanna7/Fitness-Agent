from pathlib import Path
import sqlite3
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL

def initialize(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version == 0:
            db.executescript(Path(__file__).with_name('schema.sql').read_text())
            version = 1
        if version == 1:
            db.executescript(Path(__file__).with_name('migration_2.sql').read_text())
        elif version != 2:
            raise RuntimeError(f'Unsupported schema version {version}')
    return path

def engine_for(path):
    engine = create_engine(URL.create('sqlite', database=str(initialize(path))))
    @event.listens_for(engine, 'connect')
    def configure(conn, _):
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=5000')
    return engine

def backup(source, destination):
    source, destination = Path(source), Path(destination)
    if not source.is_file() or source.resolve() == destination.resolve() or destination.exists():
        raise ValueError('Use an existing source and a new destination')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)
        if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('Backup integrity check failed')

def begin_write(c):
    """Serialize read-modify-write operations on the single-owner database."""
    if c.dialect.name == 'sqlite':
        c.exec_driver_sql('BEGIN IMMEDIATE')
    elif c.dialect.name == 'postgresql':
        c.exec_driver_sql('SELECT pg_advisory_xact_lock(812930528)')
    else:
        raise RuntimeError('Unsupported database')

def begin_snapshot(c):
    if c.dialect.name == 'sqlite':
        c.exec_driver_sql('BEGIN')
    elif c.dialect.name == 'postgresql':
        c.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    else:
        raise RuntimeError('Unsupported database')

def postgres_engine(url, deployment=None):
    import os
    from sqlalchemy.engine import make_url
    parsed=make_url(url)
    if parsed.drivername in ('postgresql','postgres'):
        parsed=parsed.set(drivername='postgresql+psycopg')
    if parsed.drivername!='postgresql+psycopg' or not parsed.database:
        raise ValueError('Set FITNESS_DATABASE_URL to a PostgreSQL psycopg connection URL.')
    deployment=deployment or os.getenv('FITNESS_DEPLOYMENT','local')
    if deployment not in ('local','production'): raise ValueError('Invalid deployment mode.')
    if not parsed.host or not parsed.username or set(parsed.query)-{'sslmode','sslrootcert','channel_binding'}:
        raise ValueError('Use explicit host, user and supported TLS options.')
    if deployment=='local' and parsed.host not in ('localhost','127.0.0.1','::1'):
        raise ValueError('Remote PostgreSQL requires explicit production mode.')
    if deployment=='production' and '-pooler.' in parsed.host:
        raise ValueError('Production requires a direct PostgreSQL connection, not a transaction pooler.')
    if deployment=='production' and (parsed.query.get('sslmode')!='verify-full' or not parsed.password):
        raise ValueError('Production PostgreSQL requires a password and sslmode=verify-full.')
    return create_engine(parsed,pool_pre_ping=True,echo=False,hide_parameters=True,connect_args={'connect_timeout':15},pool_size=5,max_overflow=2)

def configured_engine(path):
    import os
    url=os.getenv('FITNESS_DATABASE_URL','').strip()
    if not url:
        if os.getenv('FITNESS_DEPLOYMENT')=='production': raise RuntimeError('Production requires PostgreSQL.')
        return engine_for(path)
    engine=postgres_engine(url)
    try:
        with engine.connect() as c:
            version=c.exec_driver_sql('SELECT version FROM fitness_schema').scalar_one()
        if version!=2: raise RuntimeError('Unsupported PostgreSQL schema version.')
    except Exception:
        engine.dispose()
        raise RuntimeError('PostgreSQL is unavailable or not initialized. Run the migration first.') from None
    return engine
