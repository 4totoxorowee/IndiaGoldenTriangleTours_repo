from fastapi.testclient import TestClient
from backend.main import app,hasher
from backend.db import db
from backend.services import book,change_status,tour

def admin(client):
    with db() as c:c.execute('INSERT OR REPLACE INTO admins VALUES(?,?,?,NULL)',('owner',hasher.hash('long-test-password'),'admin'))
    response=client.post('/api/login',json={'username':'owner','password':'long-test-password'})
    assert response.status_code==200
    return {'X-CSRF-Token':response.json()['csrf']}

def test_public_routes():
    with TestClient(app) as client:
        assert client.get('/').status_code==200
        for t in client.get('/api/tours').json():
            r=client.get('/tours/'+t['id']);assert r.status_code==200;assert t['title'] in r.text
            assert len(t['days'])==t['duration']
            assert all(-90<=p['lat']<=90 and -180<=p['lon']<=180 for d in t['days'] for p in d['places'])
        assert client.get('/sitemap.xml').status_code==200
        assert client.get('/tours/not-a-tour').status_code==404

def test_auth_csrf_and_editing():
    with TestClient(app) as client:
        assert client.get('/api/admin/bookings').status_code==401
        headers=admin(client);t=client.get('/api/admin/tours').json()[0];t['price']=123456
        assert client.put('/api/admin/tours/'+t['id'],json=t).status_code==403
        assert client.put('/api/admin/tours/'+t['id'],json=t,headers=headers).status_code==200
        assert client.get('/api/tours').json()[0]['price']==123456
        t['days'][0]['places'][0]['lat']=120
        assert client.put('/api/admin/tours/'+t['id'],json=t,headers=headers).status_code==422
        assert client.post('/api/admin/logout',headers=headers).status_code==200
        assert client.get('/api/admin/me').status_code==401

def test_consent_and_statistics():
    with TestClient(app) as client:
        payload=dict(kind='visit',visitor='visitor-test',path='/')
        assert client.post('/api/events',json=payload).status_code==403
        client.cookies.set('india_analytics','yes')
        assert client.post('/api/events',json=payload).status_code==200
        headers=admin(client)
        stats=client.get('/api/admin/analytics').json();assert stats['visits']>=1
        assert client.get('/api/admin/analytics.csv').status_code==200

def test_booking_lifecycle():
    with TestClient(app) as client:
        headers=admin(client);t=client.get('/api/admin/tours').json()[0];t['seats']=3
        assert client.put('/api/admin/tours/'+t['id'],json=t,headers=headers).status_code==200
        data=dict(tour=t['id'],departure='Согласовать дату',people=2,name='Ирина',contact='@irina',consent=True)
        booking=book(123,data)
        change_status(booking,'confirmed','test')
        assert tour(t['id'])['seats']==1
        change_status(booking,'confirmed','test')
        assert tour(t['id'])['seats']==1
        change_status(booking,'cancelled','test')
        assert tour(t['id'])['seats']==3
        assert client.get('/api/admin/bookings/'+booking+'/export').status_code==200
        assert client.delete('/api/admin/bookings/'+booking,headers=headers).status_code==200

def test_upload_and_lockout():
    with TestClient(app) as client:
        headers=admin(client)
        assert client.post('/api/admin/upload',files={'file':('x.html',b'<script>bad</script>','text/html')},headers=headers).status_code==400
        for _ in range(5): assert client.post('/api/login',json={'username':'unknown','password':'wrong'}).status_code==401
        assert client.post('/api/login',json={'username':'unknown','password':'wrong'}).status_code==429

def test_bot_drafts_and_ownership():
    from backend.bot import draft,own
    with TestClient(app):
        draft(999,{'stage':'name','tour':'first-meeting'})
        assert draft(999)['stage']=='name'
        booking=book(999,dict(tour='first-meeting',departure='Согласовать дату',people=1,name='Тест',contact='@test',consent=True))
        assert own(999,booking)
        assert own(1000,booking) is None

def test_viewer_can_read_and_logout_but_cannot_edit():
    with TestClient(app) as client:
        with db() as c:c.execute('INSERT OR REPLACE INTO admins VALUES(?,?,?,NULL)',('reader',hasher.hash('reader-test-password'),'viewer'))
        response=client.post('/api/login',json={'username':'reader','password':'reader-test-password'})
        assert response.status_code==200
        headers={'X-CSRF-Token':response.json()['csrf']}
        ts=client.get('/api/admin/tours');assert ts.status_code==200
        t=ts.json()[0]
        assert client.put('/api/admin/tours/'+t['id'],json=t,headers=headers).status_code==403
        assert client.post('/api/admin/logout',headers=headers).status_code==200
