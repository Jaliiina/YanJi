"""Shared planning state passed between agents."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TraceEntry:
    agent: str
    action: str
    detail: str = ""

    def as_dict(self):
        return {"agent": self.agent, "action": self.action, "detail": self.detail[:500]}


@dataclass
class PlanState:
    project_id: str
    request: object
    datasets: list
    study: dict | None
    snap: dict
    answered: list = field(default_factory=list)
    accepted: list = field(default_factory=list)
    keep: tuple | None = None
    plan: object | None = None
    origin: str = "guided"
    raw_cards: list | None = None
    model_questions: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    intent: str = "explicit"
    prior_theme: str = ""

    def log(self, agent: str, action: str, detail: str = ""):
        self.trace.append(TraceEntry(agent, action, detail))
        return self
