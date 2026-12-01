import os
import tempfile
from pathlib import Path
_test_dir=tempfile.TemporaryDirectory(prefix='india-tests-')
os.environ['INDIA_DB']=str(Path(_test_dir.name)/'test.sqlite3')
os.environ['TELEGRAM_BOT_TOKEN']=''
os.environ['TELEGRAM_ADMIN_ID']=''

import pytest

@pytest.fixture(autouse=True)
def isolate_login_rate_limits():
    from backend.db import db,migrate
    migrate()
    with db() as c:c.execute('DELETE FROM login_attempts')
