"""Isolated UI test workspace; never confirms rules in the user's database."""
import json
import shutil
import sqlite3
import sys
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Workbench, ROOT, DATA
from app import make_handler

qa=Path(__file__).resolve().parents[1]/'核验记录'
data=Path(tempfile.mkdtemp(prefix='isolated-ui-',dir=qa))
w=Workbench(data,ROOT)
source_db=sqlite3.connect(DATA/'workbench.sqlite3');source_db.row_factory=sqlite3.Row
source=dict(source_db.execute("SELECT * FROM sources WHERE name='批量课1.mp4'").fetchone())
evidence=dict(source_db.execute('SELECT * FROM evidence WHERE source_id=? ORDER BY sample_time LIMIT 1',(source['id'],)).fetchone());source_db.close()
# Copy only images used by this fixture; real media is opened read-only.
analysis=json.loads(source['analysis']);original=DATA/evidence['image'];target=data/evidence['image'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,target)
for n in range(1,7):
    sample=DATA/analysis['sample_directory']/f'{n:06d}.jpg'
    if sample.exists():
        destination=data/analysis['sample_directory']/sample.name;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(sample,destination)
with w.db() as db:
    db.execute('INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',tuple(source.values()))
    db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)',tuple(evidence.values()))
(qa/'fixture_location.json').write_text(json.dumps({'path':str(data),'port':18745}),encoding='utf-8')
print('Isolated UI test server: http://127.0.0.1:18745',flush=True)
ThreadingHTTPServer(('127.0.0.1',18745),make_handler(w,18745)).serve_forever()
