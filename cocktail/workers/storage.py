"""Independent actor knowledge and decision audit, separate from true state."""
import json
import sqlite3

class WorkerStore:
    def __init__(self,path=":memory:"):
        self.conn=sqlite3.connect(str(path),check_same_thread=False)
        self.conn.executescript("""
            CREATE TABLE snapshot (id INTEGER PRIMARY KEY CHECK(id=1), tick INTEGER, payload TEXT);
            CREATE TABLE decisions (seq INTEGER PRIMARY KEY AUTOINCREMENT, tick INTEGER, phase TEXT, payload TEXT);
            CREATE TABLE messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, tick INTEGER, payload TEXT);
        """)
    @staticmethod
    def encode(value):return json.dumps(value,allow_nan=False)
    def snapshot(self,tick,payload):
        with self.conn:self.conn.execute("INSERT OR REPLACE INTO snapshot VALUES (1,?,?)",(tick,self.encode(payload)))
    def decision(self,tick,phase,payload):
        with self.conn:self.conn.execute("INSERT INTO decisions(tick,phase,payload) VALUES (?,?,?)",(tick,phase,self.encode(payload)))
    def message(self,tick,payload):
        with self.conn:self.conn.execute("INSERT INTO messages(tick,payload) VALUES (?,?)",(tick,self.encode(payload)))
    def get(self):
        row=self.conn.execute("SELECT payload FROM snapshot WHERE id=1").fetchone()
        return json.loads(row[0]) if row else None
    def decisions(self,limit=100):
        if type(limit) is not int or not 1<=limit<=10000:raise ValueError("limit must be 1..10000")
        rows=self.conn.execute("SELECT tick,phase,payload FROM decisions ORDER BY seq DESC LIMIT ?",(limit,)).fetchall()
        return [{"tick":t,"phase":p,**json.loads(v)} for t,p,v in reversed(rows)]
    def close(self):self.conn.close()
