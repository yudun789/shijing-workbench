"""All local inference workers use the same OS-released GPU lease."""
import time
from pathlib import Path
from contextlib import contextmanager

@contextmanager
def gpu_lease(waiting=None):
    import msvcrt
    path=Path(__file__).resolve().parent.parent/'工具/本地语义验证/semantic-worker.lock'
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as f:
        f.seek(0);f.write(b'1');f.flush();f.seek(0)
        while True:
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1);break
            except OSError:
                if waiting:waiting()
                time.sleep(1)
        try:yield
        finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
