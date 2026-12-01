"""Per-agent SQLite observation store. Only observations/messages are written."""
import sqlite3
from .model import SiteView

class Memory:
    def __init__(self, path=':memory:'):
        self.conn=sqlite3.connect(path,check_same_thread=False)
        self.conn.execute('CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, count INTEGER, tick INTEGER, source TEXT)')
    def update(self, rows):
        self.conn.executemany('''INSERT INTO observations VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET count=excluded.count,tick=excluded.tick,source=excluded.source WHERE excluded.tick>=observations.tick''',rows)
        self.conn.commit()
    def clear(self):
        self.conn.execute("DELETE FROM observations");self.conn.commit()
    def discovery_views(self,sites,tick,rate,dt,profile,predict):
        records={r[0]:r[1:] for r in self.records()};out=[]
        for s in sites:
            if s.id not in records:
                out.append(SiteView(s.id,s.pos,None,None,"unknown",None,0.));continue
            count,t,source=records[s.id]
            estimate=count+(max(0,tick-t)*rate*dt if profile=="bl" and predict else 0.)
            out.append(SiteView(s.id,s.pos,count,t,source,estimate,rate if profile=="bl" and predict else 0.))
        return tuple(out)
    def records(self): return list(self.conn.execute('SELECT id,count,tick,source FROM observations ORDER BY id'))
    def views(self,sites,tick,rate,dt,profile):
        records={r[0]:r[1:] for r in self.records()}; out=[]
        for s in sites:
            count,t,source=records.get(s.id,(0,0,'prior'))
            estimate=count+(max(0,tick-t)*rate*dt if profile=='bl' else 0)
            out.append(SiteView(s.id,s.pos,count,t,source,estimate,rate if profile=='bl' else 0))
        return tuple(out)
    def close(self): self.conn.close()
