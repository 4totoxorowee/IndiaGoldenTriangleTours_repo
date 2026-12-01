import asyncio,json,time
from types import SimpleNamespace
from unittest.mock import AsyncMock

def test_admin_link_is_single_use_and_rejects_wrong_token(tmp_path,monkeypatch):
    from backend import bot
    monkeypatch.setattr(bot,'ROOT',tmp_path)
    monkeypatch.setenv('TELEGRAM_ADMIN_ID','')
    (tmp_path/'data').mkdir();(tmp_path/'.env').write_text('TELEGRAM_ADMIN_ID=\n')
    pairing=tmp_path/'data/admin-pairing.json'
    pairing.write_text(json.dumps(dict(token='admin_random-token',expires=time.time()+60)))
    update=SimpleNamespace(effective_user=SimpleNamespace(id=123456),message=SimpleNamespace(reply_text=AsyncMock()))
    asyncio.run(bot.start(update,SimpleNamespace(args=['admin_wrong-token'])))
    assert pairing.exists()
    assert '123456' not in (tmp_path/'.env').read_text()
    asyncio.run(bot.start(update,SimpleNamespace(args=['admin_random-token'])))
    assert not pairing.exists()
    assert '123456' in (tmp_path/'.env').read_text()
    asyncio.run(bot.start(update,SimpleNamespace(args=['admin_random-token'])))
    assert 'недействительна' in update.message.reply_text.call_args.args[0]
