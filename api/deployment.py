"""Explicit production profile. Local mode remains loopback-only."""
import os,re,secrets
from urllib.parse import urlsplit
from starlette.responses import JSONResponse

def profile(mode=None):
    mode=mode or os.getenv('FITNESS_DEPLOYMENT','local')
    if mode not in ('local','production'): raise RuntimeError('FITNESS_DEPLOYMENT must be local or production.')
    return mode

def secure_settings(mode,auth_mode):
    if mode=='local': return None
    secret=os.getenv('FITNESS_PROXY_SECRET','')
    host=os.getenv('FITNESS_BACKEND_HOST','')
    if auth_mode!='owner' or len(secret)<32 or not re.fullmatch(r'[A-Za-z0-9.-]{1,253}',host) or host in ('localhost','127.0.0.1'):
        raise RuntimeError('Production requires owner authentication, backend hostname and a strong proxy secret.')
    if not os.getenv('FITNESS_DATABASE_URL'): raise RuntimeError('Production requires PostgreSQL.')
    return dict(secret=secret,host=host)

class RequestGuard:
    """Bound request bodies and require the private proxy on production routes."""
    def __init__(self,app,settings=None): self.app,self.settings=app,settings
    async def __call__(self,scope,receive,send):
        if scope['type']!='http': return await self.app(scope,receive,send)
        headers=dict(scope['headers'])
        async def reject(status,detail):
            await JSONResponse({'detail':detail},status_code=status,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})(scope,receive,send)
        if self.settings and scope.get('path')!='/health':
            actual=headers.get(b'x-fitness-proxy-secret',b'')
            if not secrets.compare_digest(actual,self.settings['secret'].encode()): return await reject(403,'Private API proxy required.')
        if scope['method'] in ('POST','PUT','PATCH'):
            try:
                if int(headers.get(b'content-length',b'0'))>65536: return await reject(413,'Request too large.')
            except ValueError: return await reject(400,'Invalid content length.')
            body=bytearray()
            while True:
                msg=await receive()
                if msg['type']!='http.request': return
                body.extend(msg.get('body',b''))
                if len(body)>65536: return await reject(413,'Request too large.')
                if not msg.get('more_body'): break
            delivered=False
            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered=True
                    return {'type':'http.request','body':bytes(body),'more_body':False}
                return await receive()
            return await self.app(scope,replay,send)
        return await self.app(scope,receive,send)
