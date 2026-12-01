import csv
import io
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException, Depends, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, Response, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, field_validator
from PIL import Image, UnidentifiedImageError
import pyotp
from .db import ROOT, db, migrate
from .seed import seed
from .services import tours, tour, analytics, prune, change_status

load_dotenv(ROOT/'.env')
SITE=os.getenv('SITE_URL','http://127.0.0.1:8000').rstrip('/')
SECURE=os.getenv('COOKIE_SECURE','false').lower()=='true'
templates=Jinja2Templates(directory=str(ROOT/'frontend/templates'))
hasher=PasswordHasher()

@asynccontextmanager
async def lifespan(app):
    migrate(); seed(); prune(int(os.getenv('RETENTION_DAYS','90')))
    yield

app=FastAPI(title='India Golden Triangle',lifespan=lifespan)

@app.get('/static/uploads/{filename}')
def uploaded_image(filename: str):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+\.webp', filename):
        raise HTTPException(404)
    with db() as connection:
        row = connection.execute('SELECT content FROM uploads WHERE name=?', (filename,)).fetchone()
    if row:
        return Response(bytes(row['content']), media_type='image/webp', headers={'Cache-Control': 'public, max-age=31536000, immutable'})
    legacy = ROOT / 'frontend/static/uploads' / filename
    if legacy.is_file():
        return FileResponse(legacy, media_type='image/webp')
    raise HTTPException(404)

app.mount('/static',StaticFiles(directory=ROOT/'frontend/static'),name='static')

@app.middleware('http')
async def security_headers(request,call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    response.headers['Permissions-Policy']='camera=(), microphone=(), geolocation=()'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://*.tile.openstreetmap.org; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if request.url.path.startswith(('/admin','/api/admin')): response.headers['Cache-Control']='no-store'
    return response

def render(request,name,**ctx):
    credit_file=ROOT/'frontend/static/image-credits.json'
    credits=json.loads(credit_file.read_text(encoding='utf-8')) if credit_file.exists() else []
    return templates.TemplateResponse(request=request,name=name,context=dict(site=SITE,credits=credits,**ctx))

def auth(request:Request):
    token=request.cookies.get('india_session','')
    with db() as c:
        row=c.execute('SELECT s.*,a.role FROM sessions s JOIN admins a ON a.username=s.username WHERE token=? AND expires>?',(token,int(time.time()))).fetchone()
    if not row: raise HTTPException(401,'Требуется вход')
    if request.method not in ('GET','HEAD'):
        if not secrets.compare_digest(request.headers.get('x-csrf-token',''),row['csrf']): raise HTTPException(403,'Обновите страницу: неверный CSRF токен')
        if request.headers.get('origin') not in (None,SITE): raise HTTPException(403,'Недопустимый источник')
        if row['role']!='admin' and request.url.path not in ('/api/admin/logout','/api/admin/password'): raise HTTPException(403,'Недостаточно прав')
    return dict(row)

def audit(actor,action,target):
    with db() as c: c.execute('INSERT INTO audit(actor,action,target) VALUES(?,?,?)',(actor,action,target))

@app.get('/',response_class=HTMLResponse)
def home(request:Request): return render(request,'home.html',tours=tours())

@app.get('/tours/{slug}',response_class=HTMLResponse)
def trip(request:Request,slug:str):
    t=tour(slug)
    if not t: raise HTTPException(404,'Путешествие не найдено')
    schema={'@context':'https://schema.org','@type':'TouristTrip','name':t['title'],'description':t['description'],'itinerary':{'@type':'ItemList','itemListElement':[{'@type':'ListItem','position':i+1,'name':d['title']} for i,d in enumerate(t['days'])]}}
    breadcrumb={'@context':'https://schema.org','@type':'BreadcrumbList','itemListElement':[{'@type':'ListItem','position':1,'name':'Главная','item':SITE},{'@type':'ListItem','position':2,'name':t['title'],'item':SITE+'/tours/'+slug}]}
    return render(request,'tour.html',tour=t,schema=schema,breadcrumb=breadcrumb)

@app.get('/privacy',response_class=HTMLResponse)
def privacy(request:Request): return render(request,'privacy.html')

@app.get('/credits',response_class=HTMLResponse)
def credits(request:Request): return render(request,'credits.html')

@app.get('/admin',response_class=HTMLResponse)
def admin(request:Request): return render(request,'admin.html')

@app.get('/api/health')
def health(): return {'status':'ok','bot_configured':bool(os.getenv('TELEGRAM_BOT_TOKEN'))}

@app.get('/api/tours')
def list_tours(): return tours()

class Login(BaseModel):
    username:str=Field(max_length=80)
    password:str=Field(max_length=300)
    code:str=''

@app.post('/api/login')
def login(data:Login,request:Request):
    if request.headers.get('origin') not in (None,SITE): raise HTTPException(403,'Недопустимый источник')
    now=int(time.time()); keys=['ip:'+request.client.host,'user:'+data.username.lower()]
    with db() as c:
        for key in keys:
            row=c.execute('SELECT * FROM login_attempts WHERE key=?',(key,)).fetchone()
            if row and row['until_at']>now: raise HTTPException(429,'Слишком много попыток. Повторите через 15 минут.')
        user=c.execute('SELECT * FROM admins WHERE username=?',(data.username,)).fetchone()
        ok=False
        try: ok=hasher.verify(user['password'] if user else DUMMY_HASH,data.password) and bool(user)
        except VerificationError: pass
        if ok and user['totp']: ok=pyotp.TOTP(user['totp']).verify(data.code,valid_window=1)
        if not ok:
            for key in keys:
                c.execute('INSERT INTO login_attempts(key) VALUES(?) ON CONFLICT(key) DO NOTHING',(key,))
                c.execute('UPDATE login_attempts SET failures=CASE WHEN until_at>0 AND until_at<? THEN 1 ELSE failures+1 END,until_at=CASE WHEN failures>=4 THEN ? ELSE 0 END WHERE key=?',(now,now+900,key))
        else:
            for key in keys: c.execute('DELETE FROM login_attempts WHERE key=?',(key,))
            token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(32)
            c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(token,data.username,csrf,now+8*3600))
    if not ok: raise HTTPException(401,'Неверные данные для входа')
    audit(data.username,'login','session')
    response=Response(content=json.dumps({'csrf':csrf,'role':user['role']}),media_type='application/json')
    response.set_cookie('india_session',token,httponly=True,secure=SECURE,samesite='strict',max_age=8*3600)
    return response

DUMMY_HASH=hasher.hash(secrets.token_hex(20))

@app.get('/api/admin/me')
def me(user=Depends(auth)): return {'username':user['username'],'csrf':user['csrf'],'role':user['role']}

@app.post('/api/admin/logout')
def logout(user=Depends(auth)):
    with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(user['token'],))
    response=Response('{}',media_type='application/json'); response.delete_cookie('india_session'); return response

class PasswordChange(BaseModel):
    current:str
    password:str=Field(min_length=12,max_length=300)
    code:str=''

@app.post('/api/admin/password')
def password(data:PasswordChange,user=Depends(auth)):
    with db() as c:
        row=c.execute('SELECT * FROM admins WHERE username=?',(user['username'],)).fetchone()
        try: valid=hasher.verify(row['password'],data.current)
        except VerificationError: valid=False
        if row['totp'] and not pyotp.TOTP(row['totp']).verify(data.code,valid_window=1): valid=False
        if not valid: raise HTTPException(400,'Неверный текущий пароль или код')
        c.execute('UPDATE admins SET password=? WHERE username=?',(hasher.hash(data.password),user['username']))
        c.execute('DELETE FROM sessions WHERE username=?',(user['username'],))
    audit(user['username'],'password','self'); return {'ok':True}

class Place(BaseModel):
    id:str=Field(pattern=r'^[a-z0-9-]{1,80}$')
    name:str=Field(min_length=1,max_length=200)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    city:str=Field(max_length=100)
    story:str=Field(min_length=20,max_length=10000)
    duration:str=Field(max_length=80)
    image:str=Field(pattern=r'^/static/(images|uploads)/[a-zA-Z0-9_-]+\.webp$')
    activity:str=Field(max_length=1000)

class Day(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    transfer:str=Field(max_length=2000)
    places:list[Place]=Field(min_length=1,max_length=15)

class Tour(BaseModel):
    id:str=Field(pattern=r'^[a-z0-9-]{1,80}$')
    title:str=Field(min_length=3,max_length=200)
    theme:str=Field(max_length=100)
    description:str=Field(max_length=2000)
    image:str=Field(pattern=r'^/static/(images|uploads)/[a-zA-Z0-9_-]+\.webp$')
    duration:int=Field(ge=1,le=60)
    price:int|None=Field(default=None,ge=0,le=10000000)
    dates:list[str]=Field(max_length=100)
    seats:int|None=Field(default=None,ge=0,le=1000)
    group_size:int=Field(ge=1,le=20)
    cities:str=Field(max_length=300)
    included:list[str]=Field(max_length=50)
    excluded:list[str]=Field(max_length=50)
    days:list[Day]=Field(min_length=1,max_length=60)
    seo_title:str=Field(max_length=200)
    seo_description:str=Field(max_length=400)
    published:bool=True
    @field_validator('dates')
    @classmethod
    def dates_valid(cls,values):
        from datetime import date
        for value in values: date.fromisoformat(value)
        return values

@app.get('/api/admin/tours')
def admin_tours(user=Depends(auth)): return tours(False)

@app.put('/api/admin/tours/{slug}')
def save_tour(slug:str,data:Tour,user=Depends(auth)):
    if slug!=data.id or data.duration!=len(data.days): raise HTTPException(400,'Slug и число дней должны совпадать с программой')
    payload=data.model_dump(); published=payload.pop('published')
    with db() as c: c.execute('INSERT INTO tours(id,data,published) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,published=excluded.published',(slug,json.dumps(payload,ensure_ascii=False),int(published)))
    audit(user['username'],'tour:save',slug); return {'ok':True}

@app.post('/api/admin/upload')
async def upload(file:UploadFile=File(...),user=Depends(auth)):
    content=await file.read(8*1024*1024+1)
    if len(content)>8*1024*1024: raise HTTPException(400,'Файл больше 8 МБ')
    try:
        im=Image.open(io.BytesIO(content))
        if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>40000000: raise ValueError()
        im.load(); im=im.convert('RGB'); im.thumbnail((1920,1920))
    except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError): raise HTTPException(400,'Нужен корректный JPG, PNG или WebP до 40 мегапикселей')
    name = secrets.token_hex(12) + '.webp'
    with db() as connection:
        for width in (None, 640, 960):
            variant = im.copy()
            filename = name
            if width:
                variant.thumbnail((width, width))
                filename = name[:-5] + f'-{width}.webp'
            output = io.BytesIO()
            variant.save(output, 'WEBP', quality=83)
            connection.execute('INSERT INTO uploads(name,content) VALUES(?,?)', (filename, output.getvalue()))
    audit(user['username'],'image:upload',name); return {'url':'/static/uploads/'+name}

@app.get('/api/admin/bookings')
def bookings(user=Depends(auth)):
    with db() as c: return [dict(r) for r in c.execute('SELECT * FROM bookings ORDER BY created DESC')]

class Status(BaseModel): status:str

@app.patch('/api/admin/bookings/{booking}')
def status(booking:str,data:Status,user=Depends(auth)):
    try: change_status(booking,data.status,user['username'])
    except ValueError as e: raise HTTPException(400,str(e))
    return {'ok':True}

@app.delete('/api/admin/bookings/{booking}')
def delete_booking(booking:str,user=Depends(auth)):
    try: change_status(booking,'cancelled',user['username'])
    except ValueError as e: raise HTTPException(400,str(e))
    with db() as c: c.execute('DELETE FROM bookings WHERE id=?',(booking,))
    audit(user['username'],'booking:delete',booking); return {'ok':True}

@app.get('/api/admin/bookings/{booking}/export')
def export_booking(booking:str,user=Depends(auth)):
    with db() as c: row=c.execute('SELECT * FROM bookings WHERE id=?',(booking,)).fetchone()
    if not row: raise HTTPException(404)
    audit(user['username'],'booking:export',booking)
    return Response(json.dumps(dict(row),ensure_ascii=False),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="booking-{booking}.json"'})

@app.get('/api/admin/analytics')
def stats(days:int=30,source:str='',demo:bool=False,user=Depends(auth)):
    if not 1<=days<=366: raise HTTPException(400)
    return analytics(days,source,demo)

@app.get('/api/admin/analytics.csv')
def stats_csv(days:int=30,source:str='',demo:bool=False,user=Depends(auth)):
    if not 1<=days<=366: raise HTTPException(400)
    data=analytics(days,source,demo); output=io.StringIO(); w=csv.writer(output); w.writerow(['section','key','value'])
    for section in ('daily','sources','popular','pages','devices','browsers','geography'):
        for key,value in data[section].items(): w.writerow([section,("'"+key if key.startswith(('=','+','-','@')) else key),value])
    return Response('\ufeff'+output.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="analytics.csv"'})

@app.get('/api/admin/audit')
def logs(user=Depends(auth)):
    with db() as c: return [dict(r) for r in c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 200')]

class Event(BaseModel):
    kind:str=Field(pattern='^(visit|tour_view|place|day)$')
    visitor:str=Field(pattern=r'^[a-zA-Z0-9-]{1,80}$')
    path:str=Field(max_length=200)
    tour:str=Field(default='',max_length=80)
    place:str=Field(default='',max_length=80)
    referrer:str=Field(default='',max_length=500)
    utm:dict[str,str]=Field(default_factory=dict)
    device:str=Field(default='',max_length=30)
    browser:str=Field(default='',max_length=30)

@app.post('/api/events')
def event(data:Event,request:Request):
    if request.cookies.get('india_analytics')!='yes': raise HTTPException(403,'Аналитика отключена')
    if request.headers.get('origin') not in (None,SITE): raise HTTPException(403)
    utm={k:v[:100] for k,v in data.utm.items() if k in ('utm_source','utm_medium','utm_campaign','utm_content','utm_term')}
    host=urlparse(data.referrer).hostname or ''
    source='campaign' if utm.get('utm_campaign') else 'social' if any(x in host for x in ('t.me','vk.com','instagram','facebook')) else 'search' if any(x in host for x in ('google.','yandex.','bing.')) else 'referral' if host and host!=urlparse(SITE).hostname else 'direct'
    with db() as c:
        # One event of the same kind per visitor/path/place per second; no IP storage.
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=1)).strftime('%Y-%m-%d %H:%M:%S')
        recent=c.execute('SELECT 1 FROM events WHERE visitor=? AND kind=? AND path=? AND place=? AND created>=?',(data.visitor,data.kind,data.path,data.place,cutoff)).fetchone()
        if not recent: c.execute('INSERT INTO events(kind,visitor,path,tour,place,source,utm,device,browser) VALUES(?,?,?,?,?,?,?,?,?)',(data.kind,data.visitor,data.path,data.tour,data.place,source,json.dumps(utm),data.device,data.browser))
    return {'ok':True}

@app.get('/book/{slug}')
def booking_link(slug:str,request:Request):
    if not tour(slug): raise HTTPException(404)
    if not os.getenv('TELEGRAM_BOT_TOKEN'): return render(request,'message.html',title='Свяжитесь с организатором',message='Приём заявок через Telegram скоро откроется. Вы можете пока изучить программу путешествия.')
    token=secrets.token_urlsafe(18); visitor=None; source='direct'
    if request.cookies.get('india_analytics')=='yes':
        candidate=request.query_params.get('v','')
        if re.fullmatch(r'[a-zA-Z0-9-]{1,80}',candidate): visitor=candidate
        with db() as c:
            prev=c.execute('SELECT source FROM events WHERE visitor=? ORDER BY id DESC LIMIT 1',(visitor,)).fetchone()
            if prev: source=prev['source']
            c.execute('INSERT INTO events(kind,visitor,tour,source) VALUES(?,?,?,?)',('telegram',visitor,slug,source))
    with db() as c: c.execute('INSERT INTO links VALUES(?,?,?,?,?)',(token,slug,visitor,source,int(time.time())))
    return RedirectResponse('https://t.me/'+os.getenv('TELEGRAM_BOT_USERNAME','IndiaGoldenTriangleTours_bot')+'?start='+token,status_code=302)

@app.get('/robots.txt')
def robots(): return Response('User-agent: *\nDisallow: /admin\nDisallow: /api/\nSitemap: '+SITE+'/sitemap.xml\n',media_type='text/plain')

@app.get('/sitemap.xml')
def sitemap():
    from xml.sax.saxutils import escape
    urls=[SITE,SITE+'/privacy']+[SITE+'/tours/'+t['id'] for t in tours()]
    return Response('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join('<url><loc>'+escape(u)+'</loc></url>' for u in urls)+'</urlset>',media_type='application/xml')
