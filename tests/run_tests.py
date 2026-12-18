#!/usr/bin/env python3
"""End-to-end test: fake backend + real server, ask one question, check streaming and token counting.
Run:  python tests/run_tests.py"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def wait(port):
    for _ in range(50):
        try:
            socket.create_connection(('127.0.0.1', port), 0.2).close(); return
        except OSError:
            time.sleep(0.1)
    raise SystemExit('server did not start on %d' % port)


def get(port, path):
    return json.load(urllib.request.urlopen('http://127.0.0.1:%d%s' % (port, path)))


def ask(port, q):
    req = urllib.request.Request('http://127.0.0.1:%d/ask' % port, json.dumps({'q': q, 'history': []}).encode(),
                                 {'Content-Type': 'application/json'})
    events = []
    for raw in urllib.request.urlopen(req):
        if raw.startswith(b'data:'):
            events.append(json.loads(raw[5:]))
    return events


def check(name, ok):
    print(('PASS ' if ok else 'FAIL ') + name)
    if not ok:
        check.bad += 1
check.bad = 0


def scenario(label, backend_args):
    print('--- ' + label)
    tmp = tempfile.mkdtemp(); data = os.path.join(tmp, 'tokens.json')
    bp, sp = free_port(), free_port(); procs = []
    try:
        procs.append(subprocess.Popen([sys.executable, os.path.join(ROOT, 'tests', 'fake_backend.py'), '--port', str(bp)] + backend_args))
        wait(bp)
        procs.append(subprocess.Popen([sys.executable, os.path.join(ROOT, 'server.py'), '--port', str(sp), '--api',
                                       'http://127.0.0.1:%d/v1' % bp, '--name', 'TestModel', '--data', data], stdout=subprocess.DEVNULL))
        wait(sp)
        check('page served', b'<canvas' in urllib.request.urlopen('http://127.0.0.1:%d/' % sp).read())
        check('config name', get(sp, '/config.json')['name'] == 'TestModel')
        before = get(sp, '/tokens.json')['all']
        ev = ask(sp, 'What is the capital of France?')
        text = ''.join(e.get('w', '') for e in ev if e['kind'] == 'token')
        print('streamed text:', text.strip())
        check('tokens streamed', 'brain page' in text and sum(e['kind'] == 'token' for e in ev) > 5)
        done = [e for e in ev if e['kind'] == 'done']
        check('done event with exact usage', bool(done) and done[0]['exact'] and done[0]['in'] == 21)
        has_p = any(isinstance(e.get('p'), float) for e in ev if e['kind'] == 'token')
        check('logprobs ' + ('present' if not backend_args else 'absent, fell back'), has_p == (not backend_args))
        after = get(sp, '/tokens.json')
        print('tokens before/after:', before, after['all'])
        check('tokens.json increased', after['all']['in'] > before['in'] and after['all']['out'] > before['out'] and after['all']['tasks'] == before['tasks'] + 1)
        check('compare price present', after['compare']['name'].startswith('Claude'))
    finally:
        for p in procs:
            p.terminate()


def log_parser():
    print('--- llama-server log parser')
    import server
    sample = ('prompt eval time =     50.00 ms /    30 tokens (    1.67 ms per token)\n'
              '       eval time =    900.00 ms /    80 tokens (   11.25 ms per token)\n'
              '      total time =    950.00 ms /   110 tokens\n')
    check('parse in/out/tasks', server.parse_log_text(sample) == (30, 80, 1))
    tmp = tempfile.mkdtemp(); log = os.path.join(tmp, 's.log')
    server.CFG.update(data=os.path.join(tmp, 't.json'))
    open(log, 'w').write(sample); server.log_tick(log)
    open(log, 'a').write(sample); server.log_tick(log)
    check('counts appended lines', server.load_state()['days'][server.today()]['in'] == 60)
    open(log, 'w').write(sample); server.log_tick(log)   # server restarted: file rewritten, smaller
    check('handles log restart', server.load_state()['days'][server.today()]['in'] == 90)


def update_check():
    print('--- update check (fake release feed, no real network)')
    import http.server, threading
    class R(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            b = json.dumps({'tag_name': 'v9.9.9', 'html_url': 'http://127.0.0.1/release'}).encode()
            self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    fk = http.server.HTTPServer(('127.0.0.1', 0), R); threading.Thread(target=fk.serve_forever, daemon=True).start()
    cache = os.path.join(ROOT, 'update-cache.json')
    def run(extra_env):
        if os.path.exists(cache): os.remove(cache)
        env = dict(os.environ, BRAIN_UPDATE_REPO='test/repo', BRAIN_UPDATE_URL='http://127.0.0.1:%d/' % fk.server_address[1], **extra_env)
        sp = free_port(); tmp = tempfile.mkdtemp()
        pr = subprocess.Popen([sys.executable, os.path.join(ROOT, 'server.py'), '--port', str(sp), '--data', os.path.join(tmp, 't.json')], env=env, stdout=subprocess.DEVNULL)
        try:
            wait(sp); return get(sp, '/update.json')
        finally:
            pr.terminate()
    u = run({})
    print(u)
    check('newer release reported', u['available'] and u['latest'] == 'v9.9.9')
    u = run({'BRAIN_NO_UPDATE_CHECK': '1'})
    check('opt-out makes no check', not u['available'])
    if os.path.exists(cache): os.remove(cache)
    import server
    check('version compare', server.vtuple('v0.10.0') > server.vtuple('0.9.3'))


def proxy_and_watch():
    print('--- proxy mode + activity watch')
    import threading
    tmp = tempfile.mkdtemp(); data = os.path.join(tmp, 'tokens.json')
    bp, sp = free_port(), free_port(); procs = []; events = []
    try:
        procs.append(subprocess.Popen([sys.executable, os.path.join(ROOT, 'tests', 'fake_backend.py'), '--port', str(bp)]))
        wait(bp)
        procs.append(subprocess.Popen([sys.executable, os.path.join(ROOT, 'server.py'), '--port', str(sp), '--api', 'http://127.0.0.1:%d/v1' % bp,
                                       '--data', data, '--no-update-check'], stdout=subprocess.DEVNULL))
        wait(sp)
        def listen():
            try:
                for raw in urllib.request.urlopen('http://127.0.0.1:%d/events' % sp):
                    if raw.startswith(b'data:'):
                        events.append(json.loads(raw[5:]))
            except OSError:
                pass   # server stopped at the end of the test
        threading.Thread(target=listen, daemon=True).start(); time.sleep(0.5)
        base = 'http://127.0.0.1:%d/v1' % sp
        def post(path, body, **hdr):
            return urllib.request.urlopen(urllib.request.Request(base + path, json.dumps(body).encode(), dict({'Content-Type': 'application/json'}, **hdr)))
        check('GET /v1/models passes through', json.load(urllib.request.urlopen(base + '/models'))['data'][0]['id'] == 'fake-model')
        t0 = get(sp, '/tokens.json')['all']
        msgs = [{'role': 'user', 'content': 'Write a python function to reverse a string'}]
        raw = post('/chat/completions', {'messages': msgs, 'stream': True}, Authorization='Bearer secret-123').read().decode()
        check('proxy stream relayed untouched', 'page**' in raw and raw.rstrip().endswith('data: [DONE]'))
        check('auth header passed through', get(bp, '/_last_auth')['auth'] == 'Bearer secret-123')
        time.sleep(0.4)
        toks = [e for e in events if e['kind'] == 'token']; st = [e for e in events if e['kind'] == 'start']
        check('stream: start + token-by-token events', len(st) == 1 and len(toks) >= 10 and st[0]['src'] == 'app')
        check('region guessed from last user message', st[0]['region'] == 'code')
        t1 = get(sp, '/tokens.json')['all']
        print('tokens after stream:', t1)
        check('stream: tokens.json increased', t1['tasks'] == t0['tasks'] + 1 and t1['in'] > t0['in'] and t1['out'] > t0['out'])
        n_ev = len(events)
        r = json.load(post('/chat/completions', {'messages': [{'role': 'user', 'content': 'Translate hello to French'}]}))
        check('non-stream reply returned intact', r['usage']['prompt_tokens'] == 21 and 'brain page' in r['choices'][0]['message']['content'])
        time.sleep(0.4)
        new = events[n_ev:]
        check('non-stream: start + end events', [e['kind'] for e in new if e['kind'] != 'token'] == ['start', 'end'] and new[0]['region'] == 'language' and not new[-1]['streamed'])
        t2 = get(sp, '/tokens.json')['all']
        check('non-stream: tokens.json increased by usage', t2['in'] == t1['in'] + 21 and t2['tasks'] == t1['tasks'] + 1)
        check('no prompt text in tokens.json', 'reverse' not in open(data).read() and 'Translate' not in open(data).read())
        n_ev = len(events)
        urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/_poke' % bp, b'{}', {'Content-Type': 'application/json'}))
        time.sleep(2.2)
        busy_on = [e for e in events[n_ev:] if e['kind'] == 'busy']
        check('activity watch: busy on (fake /slots)', bool(busy_on) and busy_on[0]['on'])
        time.sleep(3.0)
        busy = [e for e in events[n_ev:] if e['kind'] == 'busy']
        check('activity watch: busy off again', len(busy) >= 2 and not busy[-1]['on'])
        check('last activity time reported', get(sp, '/config.json')['last'] > 0)
    finally:
        for p in procs:
            p.terminate()


def update_cmd():
    print('--- --update installs the latest release tag, not main')
    import server
    server.CFG.setdefault('update_repo', 'synapse-forge-dev/ai-brain-view')
    tmp = tempfile.mkdtemp(); A = os.path.join(tmp, 'origin'); B = os.path.join(tmp, 'clone'); os.makedirs(A)
    def g(cwd, *a):
        return subprocess.run(['git', '-C', cwd, '-c', 'user.name=t', '-c', 'user.email=test'] + list(a), capture_output=True, text=True, check=True).stdout
    def commit(ver, tag=None):
        open(os.path.join(A, 'VERSION'), 'w').write(ver + '\n')
        open(os.path.join(A, 'CHANGELOG.md'), 'a').write('\n## [%s] - 2026-01-01\n- notes for %s\n' % (ver, ver))
        g(A, 'add', '-A'); g(A, 'commit', '-qm', 'v' + ver)
        if tag: g(A, 'tag', tag)
    g(A, 'init', '-q'); commit('0.1.0', 'v0.1.0')
    subprocess.run(['git', 'clone', '-q', A, B], check=True)
    commit('0.2.0', 'v0.2.0'); commit('0.10.0', 'v0.10.0'); commit('0.11.0-dev')   # untagged tip of main must NOT be installed
    open(os.path.join(B, 'config.local.json'), 'w').write('{"update_check": false}')
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = server.do_update(B)
    out = buf.getvalue(); print(out.strip().splitlines()[0])
    check('update exit ok', rc == 0)
    check('installed newest tag (semver: 0.10.0 > 0.2.0), not main tip', open(os.path.join(B, 'VERSION')).read().strip() == '0.10.0')
    check('showed changelog section', 'notes for 0.10.0' in out and 'detached' in out)
    check('local config untouched', open(os.path.join(B, 'config.local.json')).read() == '{"update_check": false}')
    with contextlib.redirect_stdout(io.StringIO()) as b2:
        server.do_update(B)
    check('second run says up to date', 'Already on the latest' in b2.getvalue())


update_check()
update_cmd()
proxy_and_watch()
scenario('backend with logprobs + usage', [])
scenario('backend that rejects logprobs', ['--no-logprobs'])
log_parser()
print('FAILED' if check.bad else 'ALL PASSED')
sys.exit(1 if check.bad else 0)
