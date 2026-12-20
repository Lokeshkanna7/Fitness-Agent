"""Local, user-scoped conversation and action persistence."""
from database.connection import begin_write
import json
from sqlalchemy import select, update, delete, insert, literal_column
from database.repositories import now, uid
from datetime import datetime, timezone, timedelta

def create_pending(repo, user, kind, payload, session_id=None, replace_id=None):
    """Persist a draft; a selected-food transition atomically replaces the selection."""
    a=repo.table('pending_actions'); s=repo.table('conversation_sessions')
    stamp=datetime.now(timezone.utc)
    created=stamp.isoformat(timespec='microseconds')
    expires=(stamp+timedelta(minutes=30)).isoformat(timespec='microseconds')
    data=json.dumps(payload,allow_nan=False)
    with repo.engine.begin() as c:
        begin_write(c)
        if session_id is not None:
            if not c.execute(select(s.c.id).where(s.c.id==session_id,s.c.user_id==user)).first():
                raise ValueError('Conversation unavailable')
            c.execute(update(a).where(a.c.session_id==session_id,a.c.user_id==user,a.c.status=='pending',a.c.expires_at<=created).values(status='cancelled'))
        if replace_id:
            if session_id is None or kind!='meal': raise ValueError('Invalid transition')
            changed=c.execute(update(a).where(a.c.id==replace_id,a.c.user_id==user,a.c.session_id==session_id,a.c.kind=='selection',a.c.status=='pending',a.c.expires_at>created).values(kind=kind,payload=data,created_at=created,expires_at=expires)).rowcount
            if changed!=1: raise ValueError('Food selection no longer available')
            return replace_id
        aid=uid()
        if session_id is not None and c.execute(select(a.c.id).where(a.c.session_id==session_id,a.c.status=='pending')).first():
            raise ValueError('Review existing pending action first')
        c.execute(insert(a).values(id=aid,user_id=user,kind=kind,payload=data,session_id=session_id,created_at=created,expires_at=expires))
        return aid

class Memory:
    def __init__(self,repo,user): self.r,self.user=repo,user
    def sessions(self):
        t=self.r.table('conversation_sessions')
        with self.r.engine.connect() as c:
            return [dict(x) for x in c.execute(select(t).where(t.c.user_id==self.user).order_by(t.c.created_at.desc(),literal_column('rowid').desc())).mappings()]
    def new(self): return self.r.add('conversation_sessions',user_id=self.user,created_at=now())
    def _check(self,c,sid):
        s=self.r.table('conversation_sessions')
        if not c.execute(select(s.c.id).where(s.c.id==sid,s.c.user_id==self.user)).first():
            raise ValueError('Conversation unavailable')
    def history(self,sid,limit=None):
        t=self.r.table('messages')
        with self.r.engine.connect() as c:
            self._check(c,sid)
            q=select(t).where(t.c.session_id==sid)
            if limit is not None:
                q=q.order_by(t.c.created_at.desc(),literal_column('rowid').desc()).limit(limit)
                return list(reversed([dict(x) for x in c.execute(q).mappings()]))
            return [dict(x) for x in c.execute(q.order_by(t.c.created_at,literal_column('rowid'))).mappings()]
    def save(self,sid,role,content):
        if role not in ('user','assistant'): raise ValueError('Invalid role')
        from .reliability import public_text
        if role=='assistant': content=public_text(content)
        with self.r.engine.begin() as c:
            begin_write(c)
            self._check(c,sid)
            c.execute(insert(self.r.table('messages')).values(id=uid(),session_id=sid,role=role,content=content,created_at=now()))
    def pending(self,sid):
        a=self.r.table('pending_actions')
        with self.r.engine.begin() as c:
            begin_write(c)
            self._check(c,sid)
            c.execute(update(a).where(a.c.session_id==sid,a.c.user_id==self.user,a.c.status=='pending',a.c.expires_at<=now()).values(status='cancelled'))
            row=c.execute(select(a).where(a.c.session_id==sid,a.c.user_id==self.user,a.c.status=='pending')).mappings().first()
        if not row: return None
        p=json.loads(row['payload'])
        if row['kind']=='selection': return {'id':row['id'],'kind':'selection','payload':p}
        return {'id':row['id'],'kind':row['kind'],'payload':p}
    def delete(self,sid=None):
        """Erase conversation content and linked previews; preserve committed records and idempotency IDs."""
        a=self.r.table('pending_actions'); s=self.r.table('conversation_sessions')
        with self.r.engine.begin() as c:
            begin_write(c)
            where=s.c.user_id==self.user
            if sid is not None:
                self._check(c,sid); where=where & (s.c.id==sid)
            ids=select(s.c.id).where(where)
            linked=(a.c.user_id==self.user)&a.c.session_id.in_(ids)
            c.execute(update(a).where(linked,a.c.status=='pending').values(status='cancelled'))
            c.execute(update(a).where(linked).values(payload='{}',session_id=None))
            c.execute(delete(s).where(where))
            if sid is None:
                logs=self.r.table('agent_logs')
                c.execute(delete(logs).where(logs.c.user_id==self.user))
