"""Create a new local backup. Keep DATA_KEY separately in protected storage."""
import os,subprocess,sqlite3
from datetime import datetime
from config import URL,ROOT
folder=ROOT/'instance'/'backups'
folder.mkdir(parents=True,exist_ok=True)
dest=folder/datetime.now().strftime('growth-%Y%m%d-%H%M%S')
if URL:
    from urllib.parse import urlparse,unquote
    p=urlparse(URL)
    env=dict(os.environ,PGHOST=p.hostname,PGPORT=str(p.port or 5432),PGUSER=unquote(p.username),PGPASSWORD=unquote(p.password),PGDATABASE=p.path[1:],PGSSLMODE='require')
    subprocess.run(['pg_dump','-Fc','--no-owner','-f',str(dest)+'.dump'],env=env,check=True)
else:
    with sqlite3.connect(f'file:{(ROOT/"instance"/"growth.db").as_posix()}?mode=ro',uri=True) as source,sqlite3.connect(str(dest)+'.db') as target:
        source.backup(target)
print('Backup written to',folder)
