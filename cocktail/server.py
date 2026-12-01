"""Localhost-only JSON service. Ground truth routes are for experiment operators."""
from http.server import BaseHTTPRequestHandler,HTTPServer
from dataclasses import replace
import json
from .engine import Engine
from .model import Config

def serve(cfg,port=8765):
    engine=Engine(cfg)
    class Handler(BaseHTTPRequestHandler):
        def send_json(self,obj,status=200):
            body=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def do_GET(self):
            try:
                if self.path=='/health':return self.send_json({'ok':True})
                if self.path=='/state':return self.send_json(engine.state())
                if self.path=='/grid':return self.send_json({'grid':engine.text()})
                if self.path=='/metrics':return self.send_json(engine.metrics())
                if self.path=='/events':return self.send_json(engine.last_events)
                if self.path.startswith('/observations/'):return self.send_json(engine.observation(self.path.split('/')[-1]).as_dict())
                return self.send_json({'error':'not found'},404)
            except KeyError:return self.send_json({'error':'unknown robot'},404)
        def do_POST(self):
            nonlocal engine
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<=length<=1000000:raise ValueError('invalid body length')
                data=json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(data,dict):raise ValueError('object body required')
                if self.path=='/reset':
                    new=Engine(replace(cfg,**data));engine.close();engine=new;return self.send_json(engine.metrics())
                if self.path=='/step':
                    n=data.get('n',1);actions=data.get('actions')
                    if type(n) is not int or not 1<=n<=10000:raise ValueError('n must be 1..10000')
                    if actions is not None and (engine.cfg.policy!='external' or n!=1):raise ValueError('external actions require external policy and n=1')
                    for _ in range(min(n,engine.cfg.steps-engine.tick)):engine.step(actions)
                    return self.send_json(engine.metrics())
                return self.send_json({'error':'not found'},404)
            except (ValueError,TypeError,KeyError) as exc:return self.send_json({'error':str(exc)},400)
    server=HTTPServer(('127.0.0.1',port),Handler)
    print(f'Local experiment service: http://127.0.0.1:{port}',flush=True)
    try:server.serve_forever()
    finally:engine.close();server.server_close()
