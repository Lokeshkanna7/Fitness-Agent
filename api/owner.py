"""Private single-owner login; local provisioning only, no registration endpoint."""
import argparse, getpass, hashlib, hmac, os, re, secrets, time
from pathlib import Path
from sqlalchemy import MetaData, Table, Column, Text, Integer, Float, ForeignKey, CheckConstraint, select, insert, update, delete
from database.connection import begin_write, configured_engine
from database.repositories import Repository, uid, now

SESSION_TTL=12*60*60
MAX_FAILURES=5
LOCK_SECONDS=300
class LoginError(Exception): pass
class LoginLocked(LoginError): pass
class AccountUnavailable(LoginError): pass

def auth_tables(engine):
    meta=MetaData()
    Table('users',meta,autoload_with=engine)
    owner=Table('auth_owner',meta,
        Column('slot',Integer,primary_key=True,autoincrement=False),
        Column('user_id',Text,ForeignKey('users.id',ondelete='CASCADE'),nullable=False,unique=True),
        Column('username',Text,nullable=False),Column('salt',Text,nullable=False),
        Column('password_hash',Text,nullable=False),Column('failures',Integer,nullable=False),
        Column('locked_until',Float,nullable=False),CheckConstraint('slot=1'))
    sessions=Table('auth_sessions',meta,Column('digest',Text,primary_key=True),
        Column('slot',Integer,ForeignKey('auth_owner.slot',ondelete='CASCADE'),nullable=False),
        Column('expires_at',Float,nullable=False))
    return meta,owner,sessions

def password_hash(password,salt):
    return hashlib.scrypt(password.encode('utf-8'),salt=bytes.fromhex(salt),n=2**17,r=8,p=1,maxmem=256*1024*1024).hex()

def provision(engine,username,password,reset=False):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',username): raise ValueError('Choose a username of 1–64 letters, digits, dots, underscores or hyphens.')
    if not 12<=len(password)<=256: raise ValueError('Choose a password of 12–256 characters.')
    meta,a,s=auth_tables(engine)
    salt=secrets.token_hex(16); hashed=password_hash(password,salt)
    with engine.begin() as c:
        begin_write(c)
        meta.create_all(c,tables=[a,s],checkfirst=True)
        u=meta.tables['users']; users=c.execute(select(u.c.id)).scalars().all()
        if len(users)>1: raise ValueError('Single-owner database required.')
        existing=c.execute(select(a)).mappings().first()
        if bool(existing)!=reset: raise ValueError('Account already exists; use --reset to replace credentials.' if existing else 'No existing account; omit --reset.')
        user=users[0] if users else uid()
        if not users: c.execute(insert(u).values(id=user,timezone='America/Chicago',created_at=now()))
        fields=dict(user_id=user,username=username,salt=salt,password_hash=hashed,failures=0,locked_until=0)
        if existing:
            c.execute(update(a).where(a.c.slot==1).values(**fields))
            c.execute(delete(s))
        else: c.execute(insert(a).values(slot=1,**fields))

def digest(token): return hashlib.sha256(token.encode()).hexdigest()

class OwnerAuth:
    def __init__(self,repo):
        self.r=repo
        try: self.a=repo.table('auth_owner'); self.s=repo.table('auth_sessions')
        except KeyError: raise AccountUnavailable('Provision the owner account and restart FastAPI.') from None
    def login(self,username,password):
        a,s=self.a,self.s; success=None; locked=False; unavailable=False
        with self.r.engine.begin() as c:
            begin_write(c)
            row=c.execute(select(a)).mappings().first(); current=time.time()
            if row is None: unavailable=True
            elif row['locked_until']>current: locked=True
            else:
                # Check password even for an incorrect username.
                matching=hmac.compare_digest(password_hash(password,row['salt']),row['password_hash'])
                valid=matching and hmac.compare_digest(username.encode(),row['username'].encode())
                users=c.execute(select(self.r.table('users').c.id)).scalars().all()
                if users!=[row['user_id']]: unavailable=True
                elif valid:
                    token=secrets.token_urlsafe(32); expiry=current+SESSION_TTL
                    c.execute(update(a).values(failures=0,locked_until=0))
                    c.execute(delete(s).where(s.c.expires_at<=current))
                    c.execute(insert(s).values(digest=digest(token),slot=1,expires_at=expiry))
                    success={'token':token,'expires_in':SESSION_TTL}
                else:
                    failures=(0 if row['locked_until'] else row['failures'])+1
                    c.execute(update(a).values(failures=failures,locked_until=current+LOCK_SECONDS if failures>=MAX_FAILURES else 0))
        if unavailable: raise AccountUnavailable('Owner account unavailable; check local setup.')
        if locked: raise LoginLocked('Too many login attempts. Wait five minutes and try again.')
        if success is None: raise LoginError('Invalid username or password.')
        return success
    def authenticate(self,token):
        if not token or not re.fullmatch(r'[A-Za-z0-9_-]{43}',token): raise LoginError('Sign in required.')
        a,s=self.a,self.s
        with self.r.engine.connect() as c:
            owner=c.execute(select(a.c.user_id).join(s,s.c.slot==a.c.slot).where(s.c.digest==digest(token),s.c.expires_at>time.time())).scalar_one_or_none()
            users=c.execute(select(self.r.table('users').c.id)).scalars().all()
        if owner is None or users!=[owner]: raise LoginError('Sign in required.')
        return owner
    def logout(self,token):
        if token and re.fullmatch(r'[A-Za-z0-9_-]{43}',token):
            with self.r.engine.begin() as c: c.execute(delete(self.s).where(self.s.c.digest==digest(token)))

def main():
    p=argparse.ArgumentParser(description='Create or reset the sole local owner login')
    p.add_argument('--username',required=True); p.add_argument('--reset',action='store_true'); args=p.parse_args()
    password=getpass.getpass('New password (12+ characters): ')
    if password!=getpass.getpass('Confirm password: '): raise SystemExit('Passwords do not match.')
    try:
        e=configured_engine(Path(__file__).resolve().parents[1]/'data'/'fitness.db')
        try: provision(e,args.username,password,args.reset)
        finally: e.dispose()
    except (ValueError,RuntimeError) as error: raise SystemExit(str(error)) from None
    except Exception: raise SystemExit('Owner setup failed; check database configuration.') from None
    print('Owner account configured. Restart FastAPI in owner mode. Existing sessions revoked if reset.')
if __name__=='__main__': main()
