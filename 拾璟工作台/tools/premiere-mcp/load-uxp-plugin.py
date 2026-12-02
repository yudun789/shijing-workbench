"""Load the already registered Premiere Pro MCP row in Adobe UXP Developer Tools.

This helper only uses the existing UDT installation. The caller verifies the
actual MCP connection afterwards; a successful click alone is not success.
"""
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path


def main():
    if sys.platform != 'win32':
        raise RuntimeError('UXP auto-load requires Windows')
    workspace = Path(os.environ['APPDATA']) / 'Adobe' / 'Adobe UXP Developer Tool' / 'plugins_workspace.json'
    plugins = json.loads(workspace.read_text(encoding='utf-8')).get('plugins', [])
    manifest = (Path(__file__).parent / 'setup' / 'payload' / 'app' / 'plugin' / 'manifest.json').resolve()
    if (len(plugins) != 1 or Path(plugins[0].get('manifestPath', '')).resolve() != manifest
            or plugins[0].get('hostParam') != 'premierepro'):
        raise RuntimeError('UXP workspace does not contain only the registered Premiere Pro MCP plugin')
    log_dir = workspace.parent / 'Logs'
    logs = sorted(log_dir.glob('appLogs-*.log'), key=lambda item: item.stat().st_mtime, reverse=True)
    if not logs:
        raise RuntimeError('UXP Developer Tools log is unavailable')
    log = logs[0]
    user32 = ctypes.windll.user32
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def collect(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, len(title))
        if title.value == 'Adobe UXP Developer Tools':
            windows.append(hwnd)
        return True

    user32.EnumWindows(collect, 0)
    if len(windows) != 1:
        raise RuntimeError(f'Expected one UXP Developer Tools window, found {len(windows)}')
    hwnd = windows[0]
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or rect.right < 800 or rect.bottom < 400:
        raise RuntimeError('UXP Developer Tools window is too small for registered plugin row')
    user32.ShowWindow(hwnd, 3)
    user32.SetForegroundWindow(hwnd)
    time.sleep(.3)
    if user32.GetForegroundWindow() != hwnd:
        raise RuntimeError('Could not focus UXP Developer Tools')
    # The registered plugin is the sole row in this dedicated UDT workspace.
    # The Load action is 243 px from the right edge of its first row.
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    point = wintypes.POINT(rect.right - 243, 224)
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise RuntimeError('Could not locate UXP plugin row')
    log_offset = log.stat().st_size
    user32.SetCursorPos(point.x, point.y)
    time.sleep(.15)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(.08)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        time.sleep(.3)
        with log.open('rb') as stream:
            stream.seek(log_offset)
            events = stream.read().decode('utf-8', errors='replace')
        if 'ui : Plugin Load Successful' in events:
            print(json.dumps({'loaded': True, 'window': 'Adobe UXP Developer Tools', 'point': [point.x, point.y]}))
            return
        if 'ui : Plugin Load Failed.' in events:
            raise RuntimeError('UXP plugin load failed; Premiere may still be starting')
        if 'ui : Unloaded plugin successfully.' in events:
            raise RuntimeError('UXP plugin was unloaded while MCP was disconnected; retrying load')
    raise RuntimeError('UXP Load produced no success event; verify the registered row is visible')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'requested': False, 'error': str(exc)}))
        raise SystemExit(1)
