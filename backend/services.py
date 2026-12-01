import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from .db import db, begin_write

def tours(published=True):
    with db() as c:
        rows=c.execute('SELECT * FROM tours'+(' WHERE published=1' if published else '')).fetchall()
    return [dict(json.loads(r['data']),published=bool(r['published'])) for r in rows]

def tour(slug,public=True):
    return next((t for t in tours(public) if t['id']==slug),None)

def book(tg_id,data):
    with db() as c:
        row=c.execute('SELECT data FROM tours WHERE id=? AND published=1',(data['tour'],)).fetchone()
        if not row: raise ValueError('Тур больше недоступен.')
        t=json.loads(row['data'])
        if t['dates'] and data['departure'] not in t['dates']: raise ValueError('Выберите актуальную дату.')
        people=int(data['people'])
        if not 1<=people<=min(20,t['group_size']): raise ValueError('Проверьте количество туристов.')
        if t.get('seats') is not None and people>t['seats']: raise ValueError('Недостаточно свободных мест. Свяжитесь с организатором.')
        if not data.get('consent'): raise ValueError('Необходимо согласие на обработку заявки.')
        booking=secrets.token_hex(4).upper()
        c.execute('INSERT INTO bookings(id,tg_id,tour,departure,people,name,contact,source,visitor) VALUES(?,?,?,?,?,?,?,?,?)',(booking,tg_id,t['id'],data['departure'][:100],people,data['name'][:120],data['contact'][:200],data.get('source','direct'),data.get('visitor')))
        c.execute('INSERT INTO events(kind,visitor,tour,source) VALUES(?,?,?,?)',('application',data.get('visitor'),t['id'],data.get('source','direct')))
        c.execute('DELETE FROM drafts WHERE tg_id=?',(tg_id,))
    return booking

def change_status(booking,status,actor):
    if status not in ('new','confirmed','cancelled','contacted'): raise ValueError('Неизвестный статус')
    with db() as c:
        begin_write(c)
        row=c.execute('SELECT * FROM bookings WHERE id=?',(booking,)).fetchone()
        if not row: raise ValueError('Заявка не найдена')
        trow=c.execute('SELECT data FROM tours WHERE id=?',(row['tour'],)).fetchone()
        t=json.loads(trow['data'])
        if t.get('seats') is not None:
            if row['status']!='confirmed' and status=='confirmed':
                if t['seats']<row['people']: raise ValueError('Недостаточно мест')
                t['seats']-=row['people']
            elif row['status']=='confirmed' and status!='confirmed': t['seats']+=row['people']
            c.execute('UPDATE tours SET data=? WHERE id=?',(json.dumps(t,ensure_ascii=False),row['tour']))
        c.execute('UPDATE bookings SET status=?,updated=CURRENT_TIMESTAMP WHERE id=?',(status,booking))
        if status=='confirmed' and row['status']!='confirmed': c.execute('INSERT INTO events(kind,visitor,tour,source) VALUES(?,?,?,?)',('confirmation',row['visitor'],row['tour'],row['source']))
        c.execute('INSERT INTO audit(actor,action,target) VALUES(?,?,?)',(actor,'booking:'+status,booking))

def prune(days=90):
    cutoff=(datetime.now(timezone.utc)-timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
    with db() as c:
        c.execute('DELETE FROM events WHERE created<?',(cutoff,))
        c.execute("DELETE FROM bookings WHERE created<? AND status IN ('cancelled','confirmed')",(cutoff,))
        c.execute('DELETE FROM links WHERE created<?',(int(time.time())-7*86400,))
        c.execute('DELETE FROM drafts WHERE updated<?',(int(time.time())-86400,))
        c.execute('DELETE FROM sessions WHERE expires<?',(int(time.time()),))

def analytics(days=30,source='',demo=False):
    cutoff=(datetime.now(timezone.utc)-timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
    with db() as c:
        rows=[dict(r) for r in c.execute('SELECT * FROM events WHERE created>=? AND demo=?'+(' AND source=?' if source else ''),(cutoff,int(demo),source) if source else (cutoff,int(demo)))]
    from collections import Counter
    kinds=Counter(r['kind'] for r in rows)
    return dict(total=len(rows),visits=kinds['visit'],unique=len({r['visitor'] for r in rows if r['visitor']}),funnel=[kinds[k] for k in ('visit','tour_view','telegram','application','confirmation')],daily=dict(sorted(Counter(r['created'][:10] for r in rows if r['kind']=='visit').items())),sources=dict(Counter(r['source'] or 'direct' for r in rows)),popular=dict(Counter(r['tour'] for r in rows if r['kind']=='tour_view' and r['tour'])),places=dict(Counter(r['place'] for r in rows if r['kind']=='place' and r['place'])),pages=dict(Counter(r['path'] for r in rows if r['path'])),devices=dict(Counter(r['device'] or 'unknown' for r in rows)),browsers=dict(Counter(r['browser'] or 'unknown' for r in rows)),geography=dict(Counter(' / '.join(filter(None,[r['country'],r['region'],r['city']])) or 'Не определено' for r in rows)),heatmap=[[sum(1 for r in rows if datetime.fromisoformat(r['created']).weekday()==d and int(r['created'][11:13])==h) for h in range(24)] for d in range(7)])

def seed_analytics():
    import random
    rng=random.Random(42)
    with db() as c:
        if c.execute('SELECT 1 FROM events WHERE demo=1 LIMIT 1').fetchone(): return
        for i in range(600):
            stamp=datetime.now(timezone.utc)-timedelta(days=rng.randrange(28),hours=rng.randrange(24))
            for kind in ['visit']+(['tour_view'] if i%3 else [])+(['telegram'] if i%7==0 else [])+(['application'] if i%17==0 else [])+(['confirmation'] if i%29==0 else []):
                c.execute('INSERT INTO events(created,kind,visitor,tour,source,device,browser,country,demo) VALUES(?,?,?,?,?,?,?,?,1)',(stamp.strftime('%Y-%m-%d %H:%M:%S'),kind,'sample-'+str(i%390),rng.choice([t['id'] for t in tours()]),rng.choice(['direct','search','social','campaign']),rng.choice(['mobile','desktop']),'Chrome',rng.choice(['Россия','Индия','Не определено'])))
