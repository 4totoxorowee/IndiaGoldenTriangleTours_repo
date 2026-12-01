import json
import urllib.request
from pathlib import Path
state=Path(__file__).resolve().parent.parent/'data/service.json'
if not state.exists(): print('Services are not running.');raise SystemExit(0)
try:
    data=json.loads(state.read_text(encoding='utf-8'))
    req=urllib.request.Request('http://127.0.0.1:'+str(data['control'])+'/stop',headers={'Authorization':data['token']})
    with urllib.request.urlopen(req,timeout=3):print('Stop requested. Services will stop in a few seconds.')
except Exception as e:print('Cannot reach service supervisor. Check logs and close its own processes if needed.');raise SystemExit(1)
