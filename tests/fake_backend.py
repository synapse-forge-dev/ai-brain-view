#!/usr/bin/env python3
"""Tiny fake OpenAI-compatible backend (stdlib) for tests and screenshots.
Streams (or returns whole) a canned answer, with logprobs and usage.
Also fakes llama.cpp GET /slots (busy for 3 s after POST /_poke) and records the last Authorization header.
--no-logprobs makes it answer 400 to logprobs requests, like some backends do."""
import argparse, json, math, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER = 'The **brain page** lights up while I answer. Each word glows by how sure I was of it.'.split(' ')
NO_LOGPROBS = False
DELAY = 0.05
STATE = {'busy_until': 0.0, 'auth': None}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def j(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path == '/slots':
            return self.j([{'id': 0, 'is_processing': time.time() < STATE['busy_until']}])
        if self.path == '/_last_auth':
            return self.j({'auth': STATE['auth']})
        if self.path == '/v1/models':
            return self.j({'data': [{'id': 'fake-model'}]})
        self.j({'error': 'not found'}, 404)

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'{}')
        if self.path == '/_poke':
            STATE['busy_until'] = time.time() + 3
            return self.j({'ok': True})
        STATE['auth'] = self.headers.get('Authorization')
        if NO_LOGPROBS and body.get('logprobs'):
            return self.j({'error': 'logprobs unsupported'}, 400)
        usage = {'prompt_tokens': 21, 'completion_tokens': len(ANSWER), 'total_tokens': 21 + len(ANSWER)}
        if not body.get('stream'):
            return self.j({'choices': [{'message': {'role': 'assistant', 'content': ' '.join(ANSWER)}}], 'usage': usage})
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream'); self.end_headers()
        for i, w in enumerate(ANSWER):
            ch = {'delta': {'content': w + ' '}}
            if body.get('logprobs'):
                ch['logprobs'] = {'content': [{'token': w, 'logprob': math.log(0.5 + 0.5 * ((i * 37 % 10) / 10))}]}
            self.wfile.write(('data: ' + json.dumps({'choices': [ch]}) + '\n\n').encode()); self.wfile.flush()
            time.sleep(DELAY)
        if (body.get('stream_options') or {}).get('include_usage'):
            self.wfile.write(('data: ' + json.dumps({'choices': [], 'usage': usage}) + '\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n'); self.wfile.flush()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--port', type=int, default=8080)
    ap.add_argument('--no-logprobs', action='store_true'); ap.add_argument('--delay', type=float, default=0.05)
    a = ap.parse_args(); NO_LOGPROBS = a.no_logprobs; DELAY = a.delay
    ThreadingHTTPServer(('127.0.0.1', a.port), H).serve_forever()
