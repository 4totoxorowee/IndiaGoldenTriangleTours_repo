import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from backend.bot import start, message, draft, my, cancel_booking, edit, own
from backend.db import db
from backend.main import app
from fastapi.testclient import TestClient

def update(text='',uid=98765):
    return SimpleNamespace(effective_user=SimpleNamespace(id=uid),message=SimpleNamespace(text=text,reply_text=AsyncMock()))

def test_complete_bot_conversation():
    async def scenario():
        with db() as c:c.execute('INSERT OR REPLACE INTO links VALUES(?,?,?,?,?)',('flow-token','royal-india','browser-flow','search',__import__('time').time()))
        ctx=SimpleNamespace(args=['flow-token'],bot=SimpleNamespace(send_message=AsyncMock()))
        await start(update(),ctx)
        assert draft(98765)['stage']=='date'
        for text,stage in [('Согласовать дату','people'),('2','name'),('Анна','contact'),('@anna','confirm')]:
            await message(update(text),ctx);assert draft(98765)['stage']==stage
        final=update('Подтверждаю и согласен');await message(final,ctx)
        assert draft(98765) is None
        with db() as c:r=c.execute('SELECT * FROM bookings WHERE tg_id=98765 ORDER BY created DESC LIMIT 1').fetchone()
        assert r['source']=='search' and r['people']==2
        assert r['id'] in final.message.reply_text.call_args.args[0]
        other=update(uid=111);ctx.args=[r['id']];await cancel_booking(other,ctx)
        assert own(98765,r['id'])['status']=='new'
        await edit(update(),ctx);assert draft(98765)['stage']=='date'
        await cancel_booking(update(),ctx);assert own(98765,r['id'])['status']=='cancelled'
    with TestClient(app):asyncio.run(scenario())
