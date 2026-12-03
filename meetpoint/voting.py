"""Group vote rules (pure functions, easy to test).

Each friend has one vote among the candidate places. A place wins when:
  * it has a majority of the friends, or
  * everyone has voted and it is the single highest.
If everyone voted and there is a tie, the host decides.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class VoteStatus:
    tallies: dict[str, int]
    voted: int
    total: int
    decided: str | None = None
    tie: list[str] = field(default_factory=list)

    @property
    def all_voted(self) -> bool:
        return self.total > 0 and self.voted >= self.total

    @property
    def leader(self) -> str | None:
        if not self.tallies:
            return None
        top = max(self.tallies.values())
        if top == 0:
            return None
        leaders = [k for k, v in self.tallies.items() if v == top]
        return leaders[0] if len(leaders) == 1 else None


def decide(candidate_ids: list[str], votes: dict[str, str], member_ids: list[str]) -> VoteStatus:
    members = set(member_ids)
    cands = set(candidate_ids)
    valid = {m: v for m, v in votes.items() if m in members and v in cands}
    tallies = {c: 0 for c in candidate_ids}
    for v in valid.values():
        tallies[v] += 1
    total = len(members)
    status = VoteStatus(tallies=tallies, voted=len(valid), total=total)

    if total == 0 or not tallies:
        return status
    top = max(tallies.values())
    if top * 2 > total:
        status.decided = next(c for c in candidate_ids if tallies[c] == top)
        return status
    if status.all_voted and top > 0:
        leaders = [c for c in candidate_ids if tallies[c] == top]
        if len(leaders) == 1:
            status.decided = leaders[0]
        else:
            status.tie = leaders
    return status
