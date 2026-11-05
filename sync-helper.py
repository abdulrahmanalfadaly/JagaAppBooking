"""Sends the app's settings to GitHub when you press Save.

VS Code starts this automatically when you open the project (see .vscode/tasks.json).
When you press Save on the app's settings page (running on this computer with Live Server),
the page sends its settings here. This writes them to settings.json, then commits and
pushes that one file, so GitHub Pages (and your phone) get them.
"""
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8766
PROJECT = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(PROJECT, 'settings.json')
# Only the app itself, opened from this computer, may send settings
LOCAL_PAGE = re.compile(r'^http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$')
lock = threading.Lock()


def git(*args):
    # GIT_TERMINAL_PROMPT=0: fail instead of waiting for a password nobody can type
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    return subprocess.run(['git', *args], cwd=PROJECT, capture_output=True, text=True,
                          timeout=120, env=env)


def explain(result):
    """git's error, in plain words where we can."""
    output = result.stderr + '\n' + result.stdout
    lower = output.lower()
    if '[rejected]' in lower or 'non-fast-forward' in lower or 'fetch first' in lower:
        return 'GitHub has newer changes than this computer. Pull them in VS Code (Sync Changes)'
    if 'could not resolve host' in lower or 'unable to access' in lower or 'timed out' in lower:
        return "couldn't connect to GitHub. Check your internet connection"
    if 'authentication failed' in lower or 'terminal prompts disabled' in lower or 'could not read username' in lower:
        return 'GitHub needs you to sign in again. Push once from VS Code to sign in'
    for line in output.splitlines():
        line = line.strip()
        if line.lower().startswith(('fatal:', 'error:')):
            return line.split(':', 1)[1].strip()
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[0] if lines else f'git exited with code {result.returncode}'


def sync(data):
    """Write settings.json and get it onto GitHub. Returns (status, message)."""
    current = None
    if os.path.exists(SETTINGS):
        with open(SETTINGS, 'rb') as f:
            current = f.read()
    if current != data:
        with open(SETTINGS, 'wb') as f:
            f.write(data)

    # Commit settings.json only, whatever else is changed in the project
    if git('status', '--porcelain', '--', 'settings.json').stdout.strip():
        git('add', '--', 'settings.json')
        result = git('commit', '-m', 'Update settings from the app', '--', 'settings.json')
        if result.returncode != 0:
            return 'error', 'the commit failed: ' + explain(result)

    ahead = git('rev-list', '--count', '@{u}..HEAD')
    if ahead.returncode == 0 and ahead.stdout.strip() == '0':
        return 'unchanged', 'GitHub already has these settings'

    result = git('push')
    if result.returncode != 0:
        return 'error', explain(result)
    return 'pushed', 'sent to GitHub'


class Handler(BaseHTTPRequestHandler):
    def cors(self):
        origin = self.headers.get('Origin', '')
        if LOCAL_PAGE.match(origin):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'PUT, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Vary', 'Origin')

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.cors()
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.end_headers()

    def do_PUT(self):
        if self.path != '/settings.json' or not LOCAL_PAGE.match(self.headers.get('Origin', '')):
            return self.reply(403, {'status': 'error', 'message': 'not allowed'})
        try:
            data = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            if json.loads(data).get('app') != 'facility-booking-settings':
                raise ValueError('not the app settings')
        except Exception:
            return self.reply(400, {'status': 'error', 'message': "that isn't the app's settings"})

        with lock:
            try:
                status, message = sync(data)
            except Exception as error:
                status, message = 'error', str(error)
        print(f'Save from the app: {message}', flush=True)
        self.reply(500 if status == 'error' else 200, {'status': status, 'message': message})

    def log_message(self, *args):
        pass  # keep the terminal quiet


if __name__ == '__main__':
    try:
        server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    except OSError:
        print('The settings sync helper is already running.')
        sys.exit(0)
    print('Settings sync helper is running. Press Save in the app to send settings to GitHub.', flush=True)
    server.serve_forever()
