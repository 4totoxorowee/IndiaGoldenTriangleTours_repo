import io
from PIL import Image
from fastapi.testclient import TestClient
from backend.main import app, hasher
from backend.db import db


def test_uploaded_photo_is_read_back_from_database():
    image = io.BytesIO()
    Image.new('RGB', (20, 20), 'orange').save(image, 'PNG')
    with TestClient(app) as client:
        with db() as connection:
            connection.execute('INSERT OR REPLACE INTO admins VALUES(?,?,?,NULL)', ('uploader', hasher.hash('upload-test-password'), 'admin'))
        login = client.post('/api/login', json={'username': 'uploader', 'password': 'upload-test-password'})
        response = client.post('/api/admin/upload', files={'file': ('test.png', image.getvalue(), 'image/png')}, headers={'X-CSRF-Token': login.json()['csrf']})
        assert response.status_code == 200
        url = response.json()['url']
        for path in [url, url.replace('.webp', '-640.webp'), url.replace('.webp', '-960.webp')]:
            restored = client.get(path)
            assert restored.status_code == 200
            assert restored.headers['content-type'] == 'image/webp'
            assert Image.open(io.BytesIO(restored.content)).size == (20, 20)
