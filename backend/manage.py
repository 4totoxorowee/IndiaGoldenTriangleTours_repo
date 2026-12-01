import argparse
import getpass
import json
import os
import shutil
import sqlite3
import secrets
from datetime import datetime
from dotenv import load_dotenv
from argon2 import PasswordHasher
from .db import ROOT, DB_PATH, db, migrate
from .seed import seed
from .services import seed_analytics, prune

def main():
    load_dotenv(ROOT/'.env')
    parser=argparse.ArgumentParser(); parser.add_argument('action',choices=['init','admin','backup','prune','configure-bot','sample-analytics']); args=parser.parse_args()
    migrate(); seed()
    if args.action=='init':
        if not (ROOT/'.env').exists(): shutil.copy(ROOT/'.env.example',ROOT/'.env')
        seed_analytics(); print('Database initialized. Run setup-admin.bat to create an administrator.')
    elif args.action=='admin':
        username=input('Username: ').strip()
        if not username or len(username)>80: raise SystemExit('Invalid username')
        password=getpass.getpass('Password (12+ characters): ')
        if len(password)<12 or password!=getpass.getpass('Repeat password: '): raise SystemExit('Passwords do not match or are too short')
        role=input('Role admin/viewer [admin]: ').strip() or 'admin'
        if role not in ('admin','viewer'): raise SystemExit('Invalid role')
        totp=None
        if input('Enable TOTP 2FA? y/N: ').strip().lower()=='y':
            import pyotp
            totp=pyotp.random_base32(); print('Enter this secret into your authenticator locally: '+totp)
            if not pyotp.TOTP(totp).verify(input('Current authenticator code: ').strip(),valid_window=1): raise SystemExit('Invalid code. Account not saved.')
        with db() as c:
            c.execute('INSERT INTO admins VALUES(?,?,?,?) ON CONFLICT(username) DO UPDATE SET password=excluded.password,role=excluded.role,totp=excluded.totp',(username,PasswordHasher().hash(password),role,totp))
            c.execute('DELETE FROM sessions WHERE username=?',(username,))
            c.execute('INSERT INTO audit(actor,action,target) VALUES(?,?,?)',('local-setup','admin:save',username))
        print('Administrator saved.')
    elif args.action=='configure-bot':
        from dotenv import set_key
        env=ROOT/'.env'
        if not env.exists(): shutil.copy(ROOT/'.env.example',env)
        token=getpass.getpass('Telegram token (hidden input): ').strip()
        if not token or ':' not in token: raise SystemExit('Invalid token format')
        username=input('Bot username [IndiaGoldenTriangleTours_bot]: ').strip().lstrip('@') or 'IndiaGoldenTriangleTours_bot'
        admin=input('Administrator Telegram ID (optional; /id in your bot): ').strip()
        if admin and not admin.lstrip('-').isdigit(): raise SystemExit('ID must be numeric')
        set_key(str(env),'TELEGRAM_BOT_TOKEN',token); set_key(str(env),'TELEGRAM_BOT_USERNAME',username); set_key(str(env),'TELEGRAM_ADMIN_ID',admin)
        print('Saved locally. Restart services for changes to take effect.')
    elif args.action=='backup':
        folder=ROOT/'data/backups';folder.mkdir(exist_ok=True)
        dest=folder/('india-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.sqlite3')
        source=sqlite3.connect(DB_PATH); target=sqlite3.connect(dest)
        source.backup(target); target.close();source.close();print('Backup: '+str(dest))
    elif args.action=='prune': prune(int(os.getenv('RETENTION_DAYS','90'))); print('Retention applied.')
    elif args.action=='sample-analytics': seed_analytics(); print('Sample analytics prepared, separate from actual traffic.')

if __name__=='__main__': main()
