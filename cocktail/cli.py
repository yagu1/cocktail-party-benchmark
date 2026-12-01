from dataclasses import replace
import argparse,csv,json,statistics,sqlite3
from pathlib import Path
from .model import Config
from .engine import Engine

def run(cfg,output=None,show=False):
    e=Engine(cfg)
    try:
        if show:print(e.text())
        for _ in range(cfg.steps):e.step()
        if show:print('\nFinal grid:\n'+e.text())
        m=e.metrics()
        if output:
            p=Path(output);p.mkdir(parents=True,exist_ok=True)
            (p/'config.json').write_text(json.dumps(cfg.to_dict(),indent=2),encoding='utf-8')
            (p/'metrics.json').write_text(json.dumps(m,indent=2),encoding='utf-8')
            (p/'state.json').write_text(json.dumps(e.state(),indent=2),encoding='utf-8')
            (p/'events.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in e.events),encoding='utf-8')
            (p/'grid.txt').write_text(e.text()+'\n',encoding='utf-8')
            dbdir=p/'agent_db';dbdir.mkdir(exist_ok=True)
            for rid,memory in e.memories.items():
                with sqlite3.connect(dbdir/f'{rid}.sqlite3') as dest:memory.conn.backup(dest)
        return m
    finally:e.close()

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True)
    for name in ('run','compare'):
        q=sub.add_parser(name);q.add_argument('--config',required=True);q.add_argument('--out',required=True)
        q.add_argument('--steps',type=int)
        if name=='run':q.add_argument('--policy');q.add_argument('--show',action='store_true')
        else:q.add_argument('--policies',nargs='+',default=['random','gr','gric','nearest']);q.add_argument('--seeds',type=int,default=10)
    q=sub.add_parser('serve');q.add_argument('--config',required=True);q.add_argument('--port',type=int,default=8765)
    args=p.parse_args();cfg=Config.load(args.config)
    if args.cmd=='serve':
        from .server import serve
        serve(cfg,args.port);return
    if args.steps is not None:cfg=replace(cfg,steps=args.steps)
    if args.cmd=='run':
        if args.policy:cfg=replace(cfg,policy=args.policy)
        print(json.dumps(run(cfg,args.out,args.show),indent=2));return
    if args.seeds<1:p.error('--seeds must be positive')
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True);rows=[]
    for policy in args.policies:
        for s in range(cfg.seed,cfg.seed+args.seeds):rows.append(run(replace(cfg,policy=policy,seed=s),out/policy/f'seed_{s}'))
    with (out/'comparison.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    for policy in args.policies:
        r=[m['served_fraction'] for m in rows if m['policy']==policy and m['served_fraction'] is not None]
        print(policy, 'mean served fraction:',round(statistics.mean(r),4) if r else 'n/a','n=',len(r))

if __name__=='__main__':main()
