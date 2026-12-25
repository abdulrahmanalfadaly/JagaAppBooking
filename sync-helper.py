"""Sends the app's settings to GitHub when you press Save.

Double-click "Open Booking App.bat" to start this and open the app; VS Code isn't needed.
(VS Code also starts it when you open the project, see .vscode/tasks.json.)
When you press Save on the app's settings page (on this computer), the page sends its settings here. This writes them to settings.json, then commits and
pushes that one file, so GitHub Pages (and your phone) get them.

It won't replace published settings the page never loaded, and it won't push your other
unfinished commits along with the settings.
"""
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8766
PROJECT = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(PROJECT, 'settings.json')
# Only the app itself, opened from this computer, may send settings
LOCAL_PAGE = re.compile(r'^http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$')
LOCAL_HOST = re.compile(r'^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$')
APP_URL = f'http://127.0.0.1:{PORT}/'
# The only files the app needs. Nothing else in the project (like .git) is served.
APP_FILES = ('index.html', 'facilities.json')
APP_FOLDERS = ('images', 'fonts')
FILE_TYPES = {
    '.html': 'text/html; charset=utf-8', '.json': 'application/json',
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp',
    '.gif': 'image/gif', '.svg': 'image/svg+xml',
    '.ttf': 'font/ttf', '.otf': 'font/otf', '.woff': 'font/woff', '.woff2': 'font/woff2',
}
lock = threading.Lock()


def app_file(url_path):
    """The full path of a file the app may load, or None."""
    name = urllib.parse.unquote(urllib.parse.urlsplit(url_path).path).lstrip('/') or 'index.html'
    path = os.path.realpath(os.path.join(PROJECT, name))
    allowed = [os.path.realpath(os.path.join(PROJECT, folder)) + os.sep for folder in APP_FOLDERS]
    if name not in APP_FILES and not any(path.startswith(folder) for folder in allowed):
        return None
    if os.path.splitext(path)[1].lower() not in FILE_TYPES or not os.path.isfile(path):
        return None
    return path


def git(*args):
    # GIT_TERMINAL_PROMPT=0: fail instead of waiting for a password nobody can type
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    return subprocess.run(['git', *args], cwd=PROJECT, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=120, env=env)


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


def committed_settings():
    """The last committed settings.json, or None. Works even if the file itself was deleted."""
    result = git('show', 'HEAD:./settings.json')
    if result.returncode != 0:
        return None
    try:
        settings = json.loads(result.stdout)
    except ValueError:
        return None
    return settings if isinstance(settings, dict) else None


def sync(data, base_id):
    """Write settings.json and get it onto GitHub. Returns (status, message, committed).

    base_id is the id of the settings the page started from. If that isn't the committed
    version, saving would throw away designs, fonts and text the page never loaded.
    """
    committed = committed_settings()
    if committed and committed.get('id') not in (base_id, json.loads(data).get('id')):
        return 'conflict', "this page doesn't have your newest published settings", False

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
            return 'error', 'the commit failed: ' + explain(result), False

    ahead = git('rev-list', '--count', '@{u}..HEAD')
    if ahead.returncode != 0:
        return 'error', "this branch isn't on GitHub yet. Publish it from VS Code", True
    if ahead.stdout.strip() == '0':
        return 'unchanged', 'GitHub already has these settings', True

    # A push sends every waiting commit, so stop if any of them changes something else
    others = git('log', '--full-history', '--format=%s', '@{u}..HEAD', '--', ':/', ':(exclude)settings.json')
    if others.returncode != 0:
        return 'error', explain(others), True
    titles = others.stdout.splitlines()
    if titles:
        more = f' and {len(titles) - 1} more' if len(titles) > 1 else ''
        return 'error', (f'you have other commits that would go live too ("{titles[0]}"{more}). '
                         "When they're ready, push them from VS Code (Sync Changes)"), True

    result = git('push')
    if result.returncode != 0:
        return 'error', explain(result), True
    return 'pushed', 'sent to GitHub', True


class Handler(BaseHTTPRequestHandler):
    def cors(self):
        origin = self.headers.get('Origin', '')
        if LOCAL_PAGE.match(origin):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET, PUT, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Settings-Base')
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

    def do_GET(self):
        # Only answer this computer's own addresses, and only the app's own pages
        origin = self.headers.get('Origin')
        if not LOCAL_HOST.match(self.headers.get('Host', '')) or (origin and not LOCAL_PAGE.match(origin)):
            return self.reply(403, {'status': 'error', 'message': 'not allowed'})
        if self.path != '/settings.json':
            return self.send_app_file()

        # The published settings, even when settings.json is missing from the project folder
        try:
            with lock:
                settings = committed_settings()
        except Exception as error:
            return self.reply(500, {'status': 'error', 'message': str(error)})
        if settings is None:
            return self.reply(404, {'status': 'error', 'message': 'no published settings'})
        self.reply(200, settings)

    def send_app_file(self):
        path = app_file(self.path)
        if path is None:
            return self.reply(404, {'status': 'error', 'message': 'not found'})
        with open(path, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', FILE_TYPES[os.path.splitext(path)[1].lower()])
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)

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
                status, message, committed = sync(data, self.headers.get('X-Settings-Base', ''))
            except Exception as error:
                status, message, committed = 'error', str(error), False
        print(f'Save from the app: {message}', flush=True)
        code = {'error': 500, 'conflict': 409}.get(status, 200)
        self.reply(code, {'status': status, 'message': message, 'committed': committed})

    def log_message(self, *args):
        pass  # keep the terminal quiet


class Server(ThreadingHTTPServer):
    # On Windows, reusing the address would let two helpers run on the same port
    allow_reuse_address = os.name != 'nt'


if __name__ == '__main__':
    open_app = '--open' in sys.argv[1:]
    try:
        server = Server(('127.0.0.1', PORT), Handler)
    except OSError:
        print('The settings sync helper is already running.')
        if open_app:
            webbrowser.open(APP_URL)
        sys.exit(0)
    print('Settings sync helper is running. Press Save in the app to send settings to GitHub.', flush=True)
    if open_app:
        print(f'The app is open at {APP_URL}', flush=True)
        print('Keep this window open while you use it. Close it when you are done.', flush=True)
        webbrowser.open(APP_URL)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
