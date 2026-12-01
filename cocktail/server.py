"""Localhost-only administrative JSON API; not an authorization boundary."""
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlsplit,unquote
import json
from .session import SimulationSession
from .status import KINDS


def make_server(session,port=8765):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self,obj,status=200):
            body=json.dumps(obj,ensure_ascii=False).encode()
            self.send_response(status);self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)

        def parts(self):
            return [unquote(p) for p in urlsplit(self.path).path.split("/") if p]

        def body(self):
            length=int(self.headers.get("Content-Length","0"))
            if not 0<=length<=1000000:raise ValueError("invalid body length")
            data=json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data,dict):raise ValueError("object body required")
            return data

        def do_GET(self):
            try:
                p=self.parts();e=session.engine
                if p==["health"]:return self.send_json({"ok":True})
                if p==["state"]:return self.send_json(e.state())
                if p==["grid"]:return self.send_json({"grid":e.text()})
                if p==["metrics"]:return self.send_json(session.metrics())
                if p==["events"]:return self.send_json(e.last_events)
                if len(p)==2 and p[0]=="observations":return self.send_json(e.observation(p[1]).as_dict())
                if p==["map","environment"]:return self.send_json(session.get_environment_map())
                if len(p)==3 and p[0]=="workers" and p[2]=="map":return self.send_json(session.get_worker_map(p[1]))
                if p==["workers"]:return self.send_json(session.get_worker_models())
                if len(p)==2 and p[0]=="workers":return self.send_json(session.get_worker_models(p[1]))
                if len(p)==3 and p[0]=="workers" and p[2]=="decisions":
                    return self.send_json(session.get_worker_decisions(p[1]))
                if p==["objects"]:return self.send_json({kind:session.get_status(kind) for kind in KINDS})
                if p and p[0]=="objects" and len(p) in (2,3):
                    return self.send_json(session.get_status(p[1],p[2] if len(p)==3 else None))
                return self.send_json({"error":"not found"},404)
            except KeyError:return self.send_json({"error":"unknown object"},404)

        def do_PATCH(self):
            try:
                p=self.parts();data=self.body()
                if len(p)==3 and p[0]=="objects":
                    if p[1]=="kitchen" and set(data)&{"x","y","width","height"}:
                        return self.send_json(session.set_kitchen(p[2],**data))
                    return self.send_json(session.set_status(p[1],p[2],data))
                if p==["kitchens"]:
                    if set(data)!={"kitchens"}:raise ValueError("provide kitchens list only")
                    return self.send_json(session.set_kitchens(data["kitchens"]))
                return self.send_json({"error":"not found"},404)
            except KeyError:return self.send_json({"error":"unknown object"},404)
            except (ValueError,TypeError,RuntimeError) as exc:return self.send_json({"error":str(exc)},400)

        def do_POST(self):
            try:
                p=self.parts();data=self.body()
                if p==["reset"]:return self.send_json(session.reset(**data))
                if p==["step"]:return self.send_json(session.step(data.get("n",1),data.get("actions")))
                if p==["workers","configure"]:
                    if set(data)-{"workers","decisions"}:raise ValueError("provide workers and decisions only")
                    return self.send_json(session.configure_workers(data.get("workers"),data.get("decisions")))
                if len(p)==3 and p[0]=="workers" and p[2]=="command":
                    if set(data)!={"destination"}:raise ValueError("provide destination only")
                    return self.send_json(session.submit_command(p[1],data["destination"]))
                return self.send_json({"error":"not found"},404)
            except (ValueError,TypeError,KeyError,RuntimeError) as exc:return self.send_json({"error":str(exc)},400)
    return HTTPServer(("127.0.0.1",port),Handler)


def serve(cfg,port=8765,**options):
    with SimulationSession(cfg,**options) as session:
        server=make_server(session,port)
        print(f"Local administrative service: http://127.0.0.1:{server.server_port}",flush=True)
        try:server.serve_forever()
        finally:server.server_close()
