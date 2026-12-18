#!/usr/bin/env python3
"""ai-brain-view server. Python 3.11+, standard library only.

Serves the brain page and relays questions to ANY OpenAI-compatible endpoint
(llama.cpp llama-server, Ollama, LM Studio, ...). Counts tokens locally.
Nothing is sent anywhere except to the endpoint you configure.
"""
import argparse, datetime as dt, json, math, os, re, sys, threading, time
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, 'web')
STATIC = {'/': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js'}
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8'}
MAX_BODY = 64 * 1024
CFG = {}
CAPS = {'logprobs': True, 'usage': True}   # flipped off when a backend rejects them
LOCK = threading.Lock()


# ---------------------------------------------------------------- token counting
def today():
    return dt.date.today().isoformat()


def load_prices():
    for name in ('prices.local.json', 'prices.json'):   # your own file wins; updates never touch it
        try:
            with open(os.path.join(HERE, name), encoding='utf-8') as f:
                return json.load(f).get('compare')
        except Exception:
            continue
    return None


def read_json(name):
    try:
        with open(os.path.join(HERE, name), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def version():
    try:
        with open(os.path.join(HERE, 'VERSION'), encoding='utf-8') as f:
            return f.read().strip()
    except Exception:
        return '0.0.0'


# ---------------------------------------------------------------- update check (the ONE outside call)
def vtuple(v):
    return tuple(int(x) for x in re.findall(r'\d+', v)[:3])


def update_status():
    """Cached answer from the GitHub 'latest release' API, refreshed at most once a day. Never downloads or runs anything."""
    out = {'current': version(), 'available': False}
    if not CFG['update_check'] or CFG['update_repo'].startswith('OWNER/'):
        return out
    cache = os.path.join(HERE, 'update-cache.json')
    try:
        with open(cache, encoding='utf-8') as f:
            c = json.load(f)
    except Exception:
        c = {}
    if time.time() - c.get('at', 0) > 86400 or c.get('repo') != CFG['update_repo']:
        c = {'at': time.time(), 'repo': CFG['update_repo'], 'tag': '', 'url': ''}
        try:
            url = CFG['update_url'] or 'https://api.github.com/repos/%s/releases/latest' % CFG['update_repo']
            req = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'ai-brain-view'})
            with urllib.request.urlopen(req, timeout=5) as r:
                d = json.load(r)
            c['tag'], c['url'] = str(d.get('tag_name', '')), str(d.get('html_url', ''))
        except Exception:
            pass   # offline or rate-limited: try again tomorrow
        try:
            with open(cache, 'w', encoding='utf-8') as f:
                json.dump(c, f)
        except OSError:
            pass
    try:
        if c.get('tag') and vtuple(c['tag']) > vtuple(out['current']):
            out.update(available=True, latest=c['tag'], url=c.get('url', ''))
    except Exception:
        pass
    return out


def do_update(root=None):
    """Install the newest RELEASE tag (vX.Y.Z), never the tip of main. Your own files (config.local.json etc.) are untouched."""
    import subprocess
    root = root or HERE
    link = 'https://github.com/%s/releases/latest' % CFG['update_repo']
    if not os.path.isdir(os.path.join(root, '.git')):
        print('Not a git clone. Download the latest release here and replace the program files:\n  ' + link)
        print('Your settings (config.local.json, prices.local.json, tokens.json) are separate files and stay yours.')
        return 0

    def git(*a):
        return subprocess.run(['git', '-C', root] + list(a), capture_output=True, text=True)
    f = git('fetch', '--tags', '--quiet')
    if f.returncode:
        print('git fetch failed:', f.stderr.strip()); return 1
    tags = [t for t in git('tag', '--list', 'v*.*.*').stdout.split() if re.fullmatch(r'v\d+\.\d+\.\d+', t)]
    if not tags:
        print('No release has been published yet. Release page: ' + link); return 0
    tag = max(tags, key=vtuple)
    try:
        with open(os.path.join(root, 'VERSION'), encoding='utf-8') as fh:
            cur = fh.read().strip()
    except OSError:
        cur = '0.0.0'
    if vtuple(tag) <= vtuple(cur):
        print('Already on the latest release (version %s).' % cur); return 0
    if git('status', '--porcelain', '--untracked-files=no').stdout.strip():
        print('You have local edits to program files; commit or stash them first, then run --update again.'); return 1
    print('Latest release: %s (you have %s). Changes:' % (tag, cur))
    print(git('log', '--oneline', 'HEAD..' + tag).stdout)
    cl = git('show', tag + ':CHANGELOG.md').stdout
    m = re.search(r'^## \[%s\].*?(?=^## \[|^\[[^\]]+\]: |\Z)' % re.escape(tag[1:]), cl, re.M | re.S)
    if m:
        print(m.group(0).strip() + '\n')
    p = git('checkout', '--quiet', tag)
    if p.returncode:
        print('Update failed:', p.stderr.strip()); return 1
    print('Now on release %s. (Git calls this a detached HEAD: that is expected. Run --update again for future releases.)' % tag)
    return 0


def load_state():
    try:
        with open(CFG['data'], encoding='utf-8') as f:
            s = json.load(f)
        s.setdefault('days', {})
        return s
    except Exception:
        return {'since': dt.datetime.now().strftime('%Y-%m-%d %H:%M'), 'days': {}, 'log': {'offset': 0}}


def save_state(s):
    days = s['days']
    t = days.get(today(), {'in': 0, 'out': 0, 'tasks': 0})
    allt = {k: sum(v.get(k, 0) for v in days.values()) for k in ('in', 'out', 'tasks')}
    s['updated'] = dt.datetime.now().strftime('%H:%M:%S')
    s['today'], s['all'], s['compare'] = t, allt, load_prices()
    tmp = CFG['data'] + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(s, f)
    os.replace(tmp, CFG['data'])


def add_tokens(n_in, n_out, tasks=1):
    with LOCK:
        s = load_state()
        d = s['days'].setdefault(today(), {'in': 0, 'out': 0, 'tasks': 0})
        d['in'] += int(n_in); d['out'] += int(n_out); d['tasks'] += int(tasks)
        save_state(s)


# llama-server timing lines, e.g. "prompt eval time =  12.3 ms /  45 tokens" and "eval time = ... / 80 tokens"
PROMPT = re.compile(r'prompt eval time =\s*[\d.]+ ms /\s*(\d+) tokens')
GEN = re.compile(r'^(?!.*prompt).*\beval time =\s*[\d.]+ ms /\s*(\d+) tokens')


def parse_log_text(text):
    """Return (prompt_tokens, generated_tokens, requests) found in a block of llama-server log text."""
    n_in = n_out = tasks = 0
    for line in text.splitlines():
        m = PROMPT.search(line)
        if m:
            n_in += int(m.group(1)); tasks += 1
            continue
        m = GEN.search(line)
        if m:
            n_out += int(m.group(1))
    return n_in, n_out, tasks


def log_tick(path):
    """Count new complete lines of a llama-server log. A shrinking file means the server restarted."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return
    with LOCK:
        s = load_state()
        lg = s.setdefault('log', {'offset': 0})
        if lg.get('path') != path:
            lg['path'], lg['offset'] = path, 0
        if size < lg['offset']:
            lg['offset'] = 0
        if size == lg['offset']:
            return
        with open(path, 'rb') as f:
            f.seek(lg['offset'])
            chunk = f.read(size - lg['offset'])
        cut = chunk.rfind(b'\n') + 1
        if cut == 0:
            return
        lg['offset'] += cut
        a, b, c = parse_log_text(chunk[:cut].decode('utf-8', 'replace'))
        d = s['days'].setdefault(today(), {'in': 0, 'out': 0, 'tasks': 0})
        d['in'] += a; d['out'] += b; d['tasks'] += c
        save_state(s)


def log_loop(path):
    while True:
        try:
            log_tick(path)
        except Exception as e:
            print('log read failed:', e, flush=True)
        time.sleep(5)


# ---------------------------------------------------------------- activity bus (brain events)
import queue
SUBS = []
STATE = {'active': 0, 'last': 0.0, 'last_end': 0.0, 'rid': 0, 'watch': 'off'}


def publish(ev):
    for q in list(SUBS):
        try:
            q.put_nowait(ev)
        except queue.Full:
            pass


def begin(src, region):
    with LOCK:
        STATE['rid'] += 1; STATE['active'] += 1; STATE['last'] = time.time()
        rid = STATE['rid']
    publish({'kind': 'start', 'id': rid, 'src': src, 'region': region})
    return rid


def finish(rid, n_in, n_out, streamed):
    with LOCK:
        STATE['active'] = max(0, STATE['active'] - 1); STATE['last'] = STATE['last_end'] = time.time()
    publish({'kind': 'end', 'id': rid, 'in': n_in, 'out': n_out, 'streamed': streamed})


# ---------------------------------------------------------------- region guess (light keyword heuristic, never real brain regions)
REGION_RULES = [
    ('code', r'```|\bcode\b|\bpython\b|javascript|typescript|\bsql\b|\bregex\b|\bbug\b|compile|stack trace|function\b|\bapi\b|\bclass\b|refactor|\bgit\b|def \w+\('),
    ('planning', r'\bplan\b|schedule|roadmap|step[- ]by[- ]step|steps to|strategy|organi[sz]e|agenda|checklist|milestone|how (do|can|should) i\b|\bgoal'),
    ('creativity', r'\bstory\b|\bpoem\b|\bsong\b|lyrics|imagine|creative|slogan|\bname ideas|brainstorm|fiction|character|\bjoke'),
    ('reasoning', r'\bwhy\b|\bprove\b|\bsolve\b|calculat|equation|\d\s*[-+*/^=x]\s*\d|\bcompare\b|puzzle|logic|\bif\b.+\bthen\b|probabilit|trade-?off|pros and cons'),
    ('language', r'translate|summari[sz]e|rewrite|proofread|grammar|paraphrase|\bemail\b|\btone\b|rephrase|\bessay\b|\bdraft\b'),
]
REGION_RES = [(k, re.compile(r, re.I)) for k, r in REGION_RULES]


def last_user_text(body):
    """The latest user message (or prompt). Used only to pick a region; never stored."""
    try:
        msgs = body.get('messages')
        if msgs:
            for m in reversed(msgs):
                if m.get('role') == 'user':
                    c = m.get('content')
                    if isinstance(c, list):
                        c = ' '.join(p.get('text', '') for p in c if isinstance(p, dict))
                    return str(c)[:3000]
            return ''
        p = body.get('prompt')
        return (p if isinstance(p, str) else ' '.join(map(str, p or [])))[-3000:]
    except Exception:
        return ''


def guess_region(text):
    for k, rx in REGION_RES:
        if rx.search(text):
            return k
    return 'knowledge'


# ---------------------------------------------------------------- stream parsing shared by chat box and proxy
def chunk_prob(choice):
    """Average probability of the token(s) in this chunk, or None when the backend gave no logprobs."""
    lp = choice.get('logprobs') or {}
    items = lp.get('content') if isinstance(lp, dict) else None
    vals = [math.exp(i['logprob']) for i in (items or []) if isinstance(i, dict) and isinstance(i.get('logprob'), (int, float))]
    return sum(vals) / len(vals) if vals else None


class Tally:
    """Reads OpenAI-style stream lines or a whole JSON reply; keeps usage and token counts. Stores no text."""
    def __init__(self, chars_in):
        self.chars_in, self.usage, self.n_toks, self.out_chars = chars_in, None, 0, 0

    def feed(self, obj):
        """Returns brain token events for one decoded chunk/response object."""
        evs = []
        if obj.get('usage'):
            self.usage = obj['usage']
        for ch in obj.get('choices') or []:
            delta = ch.get('delta') or ch.get('message') or {}
            text = delta.get('content') or ch.get('text') or ''
            think = delta.get('reasoning_content') or delta.get('reasoning') or ''
            if not text and not think:
                continue
            self.n_toks += 1; self.out_chars += len(text) + len(think)
            evs.append({'w': text, 'p': chunk_prob(ch), 'think': bool(think and not text)})
        return evs

    def result(self):
        u = self.usage
        if u and isinstance(u.get('prompt_tokens'), int) and isinstance(u.get('completion_tokens'), int):
            return u['prompt_tokens'], u['completion_tokens'], True
        return max(1, self.chars_in // 4), max(self.n_toks, self.out_chars // 4), False   # about 4 characters per token


def data_obj(raw):
    line = raw.decode('utf-8', 'replace').strip()
    if not line.startswith('data:'):
        return None
    payload = line[5:].strip()
    if payload == '[DONE]':
        return None
    try:
        return json.loads(payload)
    except ValueError:
        return None


def count(n_in, n_out):
    if not CFG['llama_log']:   # in log mode the log already counts every request
        add_tokens(n_in, n_out)


# ---------------------------------------------------------------- chat box upstream
def upstream(messages, with_logprobs, with_usage):
    body = {'messages': messages, 'stream': True}
    if CFG['model']:
        body['model'] = CFG['model']
    if with_logprobs:
        body['logprobs'] = True
    if with_usage:
        body['stream_options'] = {'include_usage': True}
    headers = {'Content-Type': 'application/json', 'Accept': 'text/event-stream'}
    if CFG['key']:
        headers['Authorization'] = 'Bearer ' + CFG['key']
    req = urllib.request.Request(CFG['api'].rstrip('/') + '/chat/completions',
                                 data=json.dumps(body).encode(), headers=headers, method='POST')
    return urllib.request.urlopen(req, timeout=600)


def open_upstream(messages):
    """Try with logprobs + usage; if the backend refuses, drop them and remember."""
    while True:
        try:
            return upstream(messages, CAPS['logprobs'], CAPS['usage'])
        except urllib.error.HTTPError as e:
            if e.code in (400, 422) and (CAPS['logprobs'] or CAPS['usage']):
                if CAPS['logprobs']:
                    CAPS['logprobs'] = False
                else:
                    CAPS['usage'] = False
                continue
            raise


# ---------------------------------------------------------------- activity watch (no-setup fallback)
def root_url():
    a = CFG['api'].rstrip('/')
    return a[:-3] if a.endswith('/v1') else a


def get_json(path):
    headers = {'Authorization': 'Bearer ' + CFG['key']} if CFG['key'] else {}
    with urllib.request.urlopen(urllib.request.Request(root_url() + path, headers=headers), timeout=1.5) as r:
        return json.load(r)


def watch_loop():
    """Poll the backend for 'busy' once a second: llama.cpp /slots, or Ollama /api/ps (its keep-alive timer moves when a request runs)."""
    mode, tried, last_exp, pulse_until, busy_prev = None, 0.0, None, 0.0, False
    while True:
        time.sleep(1)
        now = time.time()
        busy = False
        try:
            if mode is None:
                if now - tried < 30:
                    continue
                tried = now
                for m, p in (('slots', '/slots'), ('ps', '/api/ps')):
                    try:
                        get_json(p); mode = m; break
                    except Exception:
                        pass
                STATE['watch'] = mode or 'off'
                if mode is None:
                    continue
            if mode == 'slots':
                d = get_json('/slots')
                busy = any(isinstance(s, dict) and (s.get('is_processing') or s.get('state') == 1) for s in (d if isinstance(d, list) else []))
            else:
                exp = tuple(str(m.get('expires_at')) for m in (get_json('/api/ps').get('models') or []))
                if STATE['active'] or now - STATE['last_end'] < 5 or last_exp is None:
                    last_exp = exp   # our own traffic moves the timer; not new activity
                elif exp != last_exp:
                    pulse_until = now + 3; last_exp = exp
                busy = now < pulse_until
        except Exception:
            mode = None; STATE['watch'] = 'off'
            continue
        if STATE['active']:
            busy = False   # real traffic through us already lights the brain
        if busy:
            STATE['last'] = now
        if busy != busy_prev:
            busy_prev = busy
            publish({'kind': 'busy', 'on': busy})


# ---------------------------------------------------------------- http
def loopback(h):
    return h in ('127.0.0.1', 'localhost', '::1')


HOP = {'transfer-encoding', 'connection', 'content-length', 'keep-alive', 'content-encoding'}


class Handler(BaseHTTPRequestHandler):
    server_version = 'ai-brain-view'

    def log_message(self, *a):
        pass

    def host_ok(self, proxy=False):
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0].strip('[]')
        if loopback(CFG['host']) and not loopback(host):
            return False   # DNS-rebinding guard
        origin = self.headers.get('Origin')
        if origin:
            oh = origin.split('://', 1)[-1]
            if proxy:   # other local web apps may call /v1; other sites may not
                return loopback(oh.rsplit(':', 1)[0].strip('[]')) or not loopback(CFG['host'])
            return oh == self.headers.get('Host')
        return True

    def send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def cors(self):
        o = self.headers.get('Origin')
        return {'Access-Control-Allow-Origin': o, 'Vary': 'Origin'} if o else {}

    def is_v1(self):
        p = self.path.split('?', 1)[0]
        return p == '/v1' or p.startswith('/v1/')

    def do_OPTIONS(self):
        if not (self.is_v1() and self.host_ok(True)):
            return self.send(403, b'forbidden', 'text/plain')
        self.send(204, b'', 'text/plain', dict(self.cors(), **{'Access-Control-Allow-Headers': self.headers.get('Access-Control-Request-Headers') or '*',
                                                             'Access-Control-Allow-Methods': 'GET, POST, OPTIONS'}))

    def do_GET(self):
        if self.is_v1():
            return self.proxy('GET')
        if not self.host_ok():
            return self.send(403, b'forbidden', 'text/plain')
        path = self.path.split('?', 1)[0]
        if path in STATIC:
            fp = os.path.join(WEB, STATIC[path])
            with open(fp, 'rb') as f:
                return self.send(200, f.read(), TYPES[os.path.splitext(fp)[1]])
        if path == '/events':
            return self.events()
        if path == '/tokens.json':
            with LOCK:
                s = load_state(); save_state(s)
            body = json.dumps({k: s.get(k) for k in ('updated', 'since', 'today', 'all', 'compare')}).encode()
            return self.send(200, body, 'application/json')
        if path == '/update.json':
            return self.send(200, json.dumps(update_status()).encode(), 'application/json')
        if path == '/config.json':
            body = json.dumps({'name': CFG['name'], 'logs': bool(CFG['llama_log']), 'version': version(),
                               'last': STATE['last'], 'now': time.time(), 'watch': STATE['watch']}).encode()
            return self.send(200, body, 'application/json')
        self.send(404, b'not found', 'text/plain')

    def events(self):
        q = queue.Queue(maxsize=500); SUBS.append(q)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream'); self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close'); self.end_headers()
        try:
            self.wfile.write(b'data: {"kind":"hello"}\n\n'); self.wfile.flush()
            while True:
                try:
                    ev = q.get(timeout=15)
                    self.wfile.write(('data: ' + json.dumps(ev) + '\n\n').encode())
                except queue.Empty:
                    self.wfile.write(b': keepalive\n\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            SUBS.remove(q)

    def do_POST(self):
        if self.is_v1():
            return self.proxy('POST')
        if not self.host_ok():
            return self.send(403, b'forbidden', 'text/plain')
        if self.path.split('?', 1)[0] != '/ask':
            return self.send(404, b'not found', 'text/plain')
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if n > MAX_BODY:
                return self.send(413, b'too big', 'text/plain')
            data = json.loads(self.rfile.read(n) or b'{}')
            q = str(data.get('q', '')).strip()[:4000]
            hist = data.get('history') or []
        except Exception:
            return self.send(400, b'bad request', 'text/plain')
        if not q:
            return self.send(400, b'empty question', 'text/plain')
        messages = []
        for pair in hist[-4:]:
            try:
                messages += [{'role': 'user', 'content': str(pair[0])[:4000]},
                             {'role': 'assistant', 'content': str(pair[1])[:8000]}]
            except Exception:
                pass
        messages.append({'role': 'user', 'content': q})
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close')
        self.end_headers()

        def emit(obj):
            self.wfile.write(('data: ' + json.dumps(obj) + '\n\n').encode())
            self.wfile.flush()
        rid = begin('chat', guess_region(q)); tally = Tally(sum(len(m['content']) for m in messages)); n_in = n_out = 0
        try:
            with open_upstream(messages) as resp:
                for raw in resp:
                    obj = data_obj(raw)
                    for ev in (tally.feed(obj) if obj else []):
                        publish(dict(ev, kind='token', id=rid)); emit(dict(ev, kind='token'))
            n_in, n_out, exact = tally.result()
            count(n_in, n_out)
            emit({'kind': 'done', 'in': n_in, 'out': n_out, 'exact': exact, 'logprobs': CAPS['logprobs']})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                emit({'kind': 'error', 'text': 'Could not reach your model at %s (%s)' % (CFG['api'], getattr(e, 'reason', e))})
            except Exception:
                pass
        finally:
            finish(rid, n_in, n_out, True)

    # ---- proxy mode: /v1/* passes straight through to your model, lighting the brain on the way
    def proxy(self, method):
        if not self.host_ok(True):
            return self.send(403, b'forbidden', 'text/plain')
        rest = self.path.split('/v1', 1)[1]
        body = b''
        if method == 'POST':
            n = int(self.headers.get('Content-Length') or 0)
            if n > MAX_PROXY_BODY:
                return self.send(413, b'too big', 'text/plain')
            body = self.rfile.read(n)
        gen = method == 'POST' and rest.split('?', 1)[0] in ('/chat/completions', '/completions')
        jb = {}
        if gen:
            try:
                jb = json.loads(body)
            except ValueError:
                gen = False
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ('host', 'content-length', 'connection', 'accept-encoding', 'origin', 'referer')}
        headers['Accept-Encoding'] = 'identity'
        if CFG['key'] and not any(k.lower() == 'authorization' for k in headers):
            headers['Authorization'] = 'Bearer ' + CFG['key']
        req = urllib.request.Request(CFG['api'].rstrip('/') + rest, data=body if method == 'POST' else None, headers=headers, method=method)
        rid = begin('app', guess_region(last_user_text(jb))) if gen else None
        tally = Tally(len(body)); streamed = False
        try:
            try:
                resp = urllib.request.urlopen(req, timeout=600)
            except urllib.error.HTTPError as e:
                resp = e   # relay the backend's own error untouched
            self.send_response(resp.status if hasattr(resp, 'status') else resp.code)
            for k, v in resp.headers.items():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            for k, v in self.cors().items():
                self.send_header(k, v)
            streamed = 'text/event-stream' in (resp.headers.get('Content-Type') or '')
            if streamed:
                self.send_header('Connection', 'close'); self.end_headers()
                for raw in resp:
                    try:
                        self.wfile.write(raw); self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    if gen:
                        obj = data_obj(raw)
                        for ev in (tally.feed(obj) if obj else []):
                            publish(dict(ev, kind='token', id=rid))
            else:
                data = resp.read()
                self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
                if gen:
                    try:
                        tally.feed(json.loads(data))
                    except ValueError:
                        pass
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self.send(502, ('Could not reach your model at %s (%s)' % (CFG['api'], getattr(e, 'reason', e))).encode(), 'text/plain', self.cors())
            except Exception:
                pass
        finally:
            if gen:
                n_in, n_out, _ = tally.result()
                if tally.n_toks or tally.usage:
                    count(n_in, n_out)
                finish(rid, n_in, n_out, streamed)


MAX_PROXY_BODY = 32 * 1024 * 1024


def main(argv=None):
    ap = argparse.ArgumentParser(description='Brain view for any OpenAI-compatible local AI.')
    ap.add_argument('--port', type=int, default=8777)
    ap.add_argument('--host', default='127.0.0.1', help='default 127.0.0.1 (this PC only)')
    ap.add_argument('--api', default=os.environ.get('BRAIN_API', 'http://127.0.0.1:8080/v1'))
    ap.add_argument('--model', default=os.environ.get('BRAIN_MODEL', ''))
    ap.add_argument('--name', default=os.environ.get('BRAIN_NAME', ''), help='name shown on the savings card')
    ap.add_argument('--llama-log', default=os.environ.get('BRAIN_LLAMA_LOG', ''), help='llama-server log file: count every request')
    ap.add_argument('--data', default=os.environ.get('BRAIN_DATA', os.path.join(HERE, 'tokens.json')))
    ap.add_argument('--no-watch', action='store_true', help='do not poll the backend for busy/idle')
    ap.add_argument('--no-update-check', action='store_true', help='never contact GitHub (also BRAIN_NO_UPDATE_CHECK=1)')
    ap.add_argument('--update', action='store_true', help='install the newest tagged release (git checkout vX.Y.Z) and exit')
    ap.add_argument('--version', action='store_true')
    a = ap.parse_args(argv)
    file_cfg = dict(read_json('config.json')); file_cfg.update(read_json('config.local.json'))
    CFG.update(update_repo=os.environ.get('BRAIN_UPDATE_REPO') or file_cfg.get('update_repo', 'synapse-forge-dev/ai-brain-view'),
               update_url=os.environ.get('BRAIN_UPDATE_URL', ''),
               update_check=bool(file_cfg.get('update_check', True)) and not a.no_update_check and os.environ.get('BRAIN_NO_UPDATE_CHECK') != '1')
    if a.version:
        print(version()); return
    if a.update:
        sys.exit(do_update())
    CFG.update(host=a.host, api=a.api, model=a.model, key=os.environ.get('BRAIN_API_KEY', ''),
               name=a.name or a.model or 'Your AI', llama_log=a.llama_log, data=a.data)
    if not loopback(a.host):
        print('WARNING: --host %s makes the page and your model reachable by other devices on your network.' % a.host)
    if a.llama_log:
        threading.Thread(target=log_loop, args=(a.llama_log,), daemon=True).start()
    if not a.no_watch:
        threading.Thread(target=watch_loop, daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print('Brain view: http://%s:%d   (model endpoint: %s)' % (a.host, a.port, a.api), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
