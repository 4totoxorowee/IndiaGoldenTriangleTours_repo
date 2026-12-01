"""Run one web process and one Telegram polling process in the container."""
import os
import signal
import subprocess
import sys
import threading
import time
from .db import db, migrate
from .seed import seed


def bootstrap_admin():
    password = os.getenv('ADMIN_PASSWORD')
    if not password:
        return
    from argon2 import PasswordHasher
    username = os.getenv('ADMIN_USERNAME', 'admin')
    if len(password) < 12:
        raise ValueError('ADMIN_PASSWORD must contain at least 12 characters')
    with db() as connection:
        connection.execute(
            'INSERT INTO admins(username,password,role) VALUES(?,?,?) ON CONFLICT(username) DO NOTHING',
            (username, PasswordHasher().hash(password), 'admin'),
        )


def main():
    migrate()
    seed()
    bootstrap_admin()
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    processes = []
    try:
        port = os.getenv('PORT', '8000')
        processes.append(subprocess.Popen([
            sys.executable, '-m', 'uvicorn', 'backend.main:app',
            '--host', '0.0.0.0', '--port', port, '--no-access-log',
            '--proxy-headers', '--forwarded-allow-ips', '*',
        ]))
        if os.getenv('TELEGRAM_BOT_TOKEN'):
            processes.append(subprocess.Popen([sys.executable, '-m', 'backend.bot']))
        while not stopping.wait(1):
            if any(process.poll() is not None for process in processes):
                raise RuntimeError('An application process exited; restarting the service is required')
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == '__main__':
    main()
