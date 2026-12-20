"""Verified, one-way laptop PostgreSQL -> new Neon fitness_live database."""
import argparse
import getpass
import json
import os
import re
import secrets
from pathlib import Path

from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.engine import make_url
from api.owner import auth_tables, password_hash
from database.connection import begin_snapshot, begin_write, postgres_engine
from database.migrate_postgres import TABLES, schema
from database.pg_backup import fingerprint, hashfile, identity

COPY_TABLES = (*TABLES, 'model_usage')
EXPECTED = set(COPY_TABLES) | {'fitness_schema', 'auth_owner', 'auth_sessions'}


def make_engines(source_url, target_url):
    source = make_url(source_url)
    target = make_url(target_url)
    if source.host not in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('Source must be laptop PostgreSQL.')
    if source.database == 'fitness_live':
        raise ValueError('Source must not be named fitness_live.')
    if (target.database != 'fitness_live' or not target.host
            or not target.host.endswith('.neon.tech') or '-pooler.' in target.host):
        raise ValueError('Target must be a new direct Neon database named fitness_live.')
    if target.query.get('sslmode') != 'verify-full' or target.query.get('channel_binding') != 'require':
        raise ValueError('Target requires sslmode=verify-full and channel_binding=require.')
    src = postgres_engine(source, deployment='local')
    try:
        return src, postgres_engine(target, deployment='production')
    except Exception:
        src.dispose()
        raise


def load_manifest(folder):
    folder = Path(folder)
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if (manifest.get('format') != 'fitness-pg-backup-v1'
            or hashfile(folder / 'fitness.dump') != manifest.get('sha256')
            or set(manifest.get('tables', {})) != EXPECTED):
        raise ValueError('Backup is invalid or is not Phase 9C+. Create a fresh verified backup.')
    return manifest


def require_empty(c):
    i = inspect(c)
    if (i.get_table_names(schema='public') or i.get_view_names(schema='public')
            or i.get_materialized_view_names(schema='public') or i.get_sequence_names(schema='public')
            or i.get_foreign_table_names(schema='public')):
        raise ValueError('Target public schema is not empty. No migration performed.')
    if set(i.get_schema_names()) - {'public', 'information_schema', 'pg_catalog'}:
        raise ValueError('Target has extra schemas. Use a dedicated empty database.')
    if c.exec_driver_sql('SELECT current_schema()').scalar_one() != 'public':
        raise ValueError('Target default schema must be public.')


def validate_source(c, manifest):
    if identity(c) != manifest['source'] or fingerprint(c) != manifest['tables']:
        raise ValueError('Local source differs from the verified backup. Stop local apps and take a new backup.')
    if c.exec_driver_sql('SELECT version FROM public.fitness_schema').scalar_one() != 2:
        raise ValueError('Expected schema version 2.')
    users = c.exec_driver_sql('SELECT id FROM public.users').scalars().all()
    owners = c.exec_driver_sql('SELECT user_id FROM public.auth_owner').scalars().all()
    if len(users) != 1 or users != owners:
        raise ValueError('Expected exactly one matching local user and owner.')
    return users[0]


def check_versions(src, dst):
    a = int(src.exec_driver_sql('SHOW server_version_num').scalar_one()) // 10000
    b = int(dst.exec_driver_sql('SHOW server_version_num').scalar_one()) // 10000
    if a < 10 or b < a:
        raise ValueError('Target PostgreSQL major version must be at least the source version.')
    return a, b


def copy_table(src, dst, name, source_meta, target_meta):
    source = Table(name, source_meta, schema='public', autoload_with=src)
    target = Table(name, target_meta, schema='public', autoload_with=dst)
    columns = [col.name for col in source.c]
    if set(columns) != set(target.c.keys()):
        raise ValueError('Source and destination columns differ; migration stopped.')
    quote = dst.dialect.identifier_preparer.quote
    fields = ','.join(quote(col) for col in columns)
    params = ','.join(['%s'] * len(columns))
    has_identity = 'rowid' in source.c
    override = ' OVERRIDING SYSTEM VALUE' if has_identity else ''
    sql = f'INSERT INTO public.{quote(name)} ({fields}){override} VALUES ({params})'
    result = src.execution_options(stream_results=True).execute(select(source).order_by(*source.primary_key.columns))
    try:
        for batch in result.partitions(250):
            dst.exec_driver_sql(sql, [tuple(row) for row in batch])
    finally:
        result.close()
        src.execution_options(stream_results=False)
    if has_identity:
        maximum = dst.exec_driver_sql(f'SELECT max(rowid) FROM public.{quote(name)}').scalar_one()
        # An empty identity retains its original next value (1).
        if maximum is not None:
            dst.exec_driver_sql('SELECT setval(pg_get_serial_sequence(%s, %s), %s, true)',
                                (f'public.{name}', 'rowid', maximum))


def migrate(src_engine, dst_engine, manifest, *, username=None, password=None):
    """Check only unless a new owner is supplied. Commit only when every hash matches."""
    apply = username is not None
    if apply and (not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', username) or not password or not 12 <= len(password) <= 256):
        raise ValueError('Choose a username and unique password of 12–256 characters.')
    salt = secrets.token_hex(16) if apply else None
    hashed = password_hash(password, salt) if apply else None
    with src_engine.connect() as src, dst_engine.begin() as dst:
        begin_snapshot(src)
        if apply:
            begin_write(dst)
        require_empty(dst)
        user_id = validate_source(src, manifest)
        versions = check_versions(src, dst)
        counts = {name: manifest['tables'][name]['rows'] for name in COPY_TABLES}
        if not apply:
            return {'ready_to_copy': True, 'source_major': versions[0], 'target_major': versions[1], 'tables': len(counts), 'total_rows': sum(counts.values())}
        schema(dst)
        dst.exec_driver_sql('''CREATE TABLE model_usage (
            id TEXT PRIMARY KEY, day TEXT NOT NULL, provider TEXT NOT NULL, status TEXT NOT NULL,
            input_tokens BIGINT, output_tokens BIGINT, estimate DOUBLE PRECISION)''')
        dst.exec_driver_sql('CREATE INDEX ix_model_usage_day ON model_usage(day)')
        sm, dm = MetaData(), MetaData()
        for name in COPY_TABLES:
            copy_table(src, dst, name, sm, dm)
        meta, owner, sessions = auth_tables(dst)
        meta.create_all(dst, tables=[owner, sessions], checkfirst=False)
        dst.execute(owner.insert().values(slot=1, user_id=user_id, username=username,
                    salt=salt, password_hash=hashed, failures=0, locked_until=0))
        hashes = fingerprint(dst)
        for name in (*COPY_TABLES, 'fitness_schema'):
            if hashes[name] != manifest['tables'][name]:
                raise RuntimeError('Copied record hashes differ; transaction rolled back.')
        if hashes['auth_owner']['rows'] != 1 or hashes['auth_sessions']['rows'] != 0:
            raise RuntimeError('New owner verification failed; transaction rolled back.')
        return {'verified': True, 'tables': len(counts), 'total_rows': sum(counts.values()),
                'record_counts': counts, 'new_owner': True, 'copied_login_sessions': 0}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backup', required=True)
    p.add_argument('--apply', action='store_true', help='Actually copy to fresh remote database')
    p.add_argument('--username', default='fitness_owner')
    args = p.parse_args()
    src = dst = None
    stage = 'configuration and backup'
    try:
        manifest = load_manifest(args.backup)
        src, dst = make_engines(os.environ['FITNESS_DATABASE_URL'], os.environ['FITNESS_LIVE_DATABASE_URL'])
        stage = 'read-only preflight'
        print(json.dumps(migrate(src, dst, manifest), indent=2), flush=True)
        if not args.apply:
            print('Check only. No rows copied.')
            return
        if input('Type COPY TO fitness_live to transfer private records: ') != 'COPY TO fitness_live':
            raise SystemExit('Cancelled. No records copied.')
        password = getpass.getpass('New live owner password (12+ characters): ')
        if password != getpass.getpass('Confirm new live password: '):
            raise SystemExit('Passwords do not match. No records copied.')
        stage = 'transactional verified copy'
        result = migrate(src, dst, manifest, username=args.username, password=password)
        print(json.dumps(result, indent=2), flush=True)
        print('Cloud copy committed. Local source unchanged. Deployment not switched.')
    except Exception as err:
        # Never expose raw database errors, credentials, record values or paths.
        print(f'FAILED: {stage} ({type(err).__name__}).', flush=True)
        if stage == 'transactional verified copy':
            print('Do not retry blindly: inspect target after any connection failure at commit.', flush=True)
        raise SystemExit('Migration not verified. Keep laptop and staging unchanged; check backup, database names, TLS, connectivity, versions and empty target.') from None
    finally:
        if src is not None: src.dispose()
        if dst is not None: dst.dispose()


if __name__ == '__main__':
    main()
