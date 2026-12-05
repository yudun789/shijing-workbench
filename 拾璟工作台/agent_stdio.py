"""Bounded stdio JSON-RPC used for CLI discovery and ACP sessions."""
import itertools
import json
import queue
import subprocess
import threading
import time


class RpcError(RuntimeError):
    pass


class StdioRpc:
    def __init__(self, command, cwd, stderr=None, on_update=None, on_deny=None):
        self.process = subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=stderr or subprocess.DEVNULL, encoding='utf-8', errors='replace',
        )
        self.updates = queue.Queue()
        self.ids = itertools.count(1)
        self.on_update = on_update
        self.on_deny = on_deny
        self.deadline = None
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                self.updates.put(item)
        self.updates.put(None)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.stdin.close()
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=1)
        self.process.stdout.close()

    def send(self, **message):
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', **message}) + '\n')
        self.process.stdin.flush()

    def call(self, method, params, timeout=25):
        deadline = time.monotonic() + timeout
        if self.deadline is not None:
            deadline = min(deadline, self.deadline)
            if time.monotonic() >= deadline:
                raise RpcError(f'{method} timed out before send')
        request_id = next(self.ids)
        self.send(id=request_id, method=method, params=params)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise RpcError(f'{method} timed out after {timeout} seconds')
            try:
                message = self.updates.get(timeout=left)
            except queue.Empty as exc:
                raise RpcError(f'{method} timed out after {timeout} seconds') from exc
            if message is None:
                raise RpcError(f'CLI exited before replying to {method}')
            if 'method' in message and 'id' in message:
                self._deny(message)
                continue
            if message.get('id') == request_id:
                if 'error' in message:
                    raise RpcError(str(message['error'].get('message', method)))
                result = message.get('result')
                if not isinstance(result, dict):
                    raise RpcError(f'{method} returned an invalid JSON result')
                return result
            if self.on_update is not None:
                self.on_update(message)

    def _deny(self, message):
        if message['method'] == 'session/request_permission':
            self.send(id=message['id'], result={'outcome': {'outcome': 'cancelled'}})
        else:
            self.send(id=message['id'], error={'code': -32601, 'message': 'This client provides no editing or shell access'})
        if self.on_deny:
            params = message.get('params')
            tool = params.get('toolCall') if isinstance(params, dict) else None
            tool = tool if isinstance(tool, dict) else {}
            self.on_deny({'id': message['id'], 'method': message['method'],
                          **{k: str(tool[k])[:160] for k in ('toolCallId', 'kind', 'title') if k in tool}})
