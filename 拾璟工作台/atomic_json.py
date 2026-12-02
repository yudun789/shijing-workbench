"""Windows-safe atomic snapshots while browser polling reads the same files."""
import json,time,uuid
from pathlib import Path

def read(path):
    path=Path(path)
    for attempt in range(30):
        try:return json.loads(path.read_text(encoding='utf-8'))
        except PermissionError:
            if attempt==29:raise
            time.sleep(.025)

def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex[:8]+'.tmp');temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    for attempt in range(40):
        try:temporary.replace(path);return
        except PermissionError:
            if attempt==39:raise
            time.sleep(.025)
