"""Synchronous, fully connected auction-consensus reference policies.
Independent implementation inspired by Rodriguez et al. (IEEE MRS 2025),
DOI 10.1109/MRS66243.2025.11357252. This is NOT the original ACALM solver.
Rectangular next-site assignment, finite outside option and bounded rounds.
"""
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class Bid:
    agent: str
    site: str | None
    value: float
    round: int


def wins(a, b):
    """Deterministic total order; same rule at every receiver."""
    return b is None or a.value > b.value or (a.value == b.value and a.agent < b.agent)


class AuctionAgent:
    def __init__(self, agent, utility, loss_aware):
        self.agent = agent
        self.utility = {k: float(v) for k,v in utility.items() if isfinite(v) and v > 0}
        self.order = sorted(self.utility, key=lambda k:(-self.utility[k], k))
        self.loss_aware = loss_aware
        self.loss = {}
        for i, site in enumerate(self.order):
            alternative = self.utility[self.order[i+1]] if i+1 < len(self.order) else 0.
            self.loss[site] = self.utility[site]-alternative
        self.propagated = set()
        self.known = {}  # local high-water bid/winner table, populated only by messages
        self.current = None

    def receive(self, messages):
        for b in messages:
            if b.site is not None and wins(b,self.known.get(b.site)):
                self.known[b.site] = b

    def is_winner(self):
        return self.current is not None and self.current.site is not None and self.known.get(self.current.site, self.current).agent == self.agent

    def propose(self, epoch_round):
        if self.is_winner():
            return Bid(self.agent,self.current.site,self.current.value,epoch_round)
        # ACALM-inspired: if a lower-ranked alternative is also blocked,
        # propagate its initial marginal loss once to all earlier options.
        # Restart ranking after propagation; finite since each rank is used once.
        while True:
            changed=False
            for rank, site in enumerate(self.order):
                value=self.loss[site] if self.loss_aware else self.utility[site]
                candidate=Bid(self.agent,site,value,epoch_round)
                incumbent=self.known.get(site)
                if incumbent is None or incumbent.agent==self.agent or wins(candidate,incumbent):
                    self.current=candidate
                    return candidate
                if self.loss_aware and rank>0 and rank not in self.propagated:
                    self.propagated.add(rank)
                    increment=self.loss[site]
                    for earlier in self.order[:rank]:
                        self.loss[earlier]+=increment
                    changed=True
                    break
            if not changed:
                self.current=Bid(self.agent,None,0.,epoch_round)
                return self.current


def coordinate(utilities, loss_aware=False, max_rounds=64):
    """All-to-all synchronous message transport, no central winner/score solver.

    Each robot has a separate bid table and decides whether it owns its claim
    from received bid messages. The caller only collects these decisions.
    A bounded run may leave tasks/robots unmatched. Full reliable connectivity
    is essential for the uniqueness assertion; do not use this as a lossy protocol.
    """
    if max_rounds<1: raise ValueError('max_rounds must be positive')
    agents={i:AuctionAgent(i,u,loss_aware) for i,u in sorted(utilities.items())}
    trace=[]
    if not agents: return {},trace,True
    converged=False
    for r in range(max_rounds):
        bids=[a.propose(r) for a in agents.values()]
        for recipient,a in agents.items():
            # explicit messages, including an announcement that no task was selected
            inbox=[]
            for b in bids:
                inbox.append(b)
                if b.agent!=recipient: trace.append((recipient,b))
            a.receive(inbox)
        if all(a.current.site is None or a.is_winner() for a in agents.values()):
            converged=True;break
    assignments={i:a.current.site for i,a in agents.items() if a.is_winner()}
    assert len(set(assignments.values()))==len(assignments)
    return assignments,trace,converged
