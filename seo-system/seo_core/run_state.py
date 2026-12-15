"""Run lifecycle as a transition table (blueprint 3.4, D-019).

Anything not in TRANSITIONS is illegal and maps to HTTP 409 illegal_transition.
The database update is conditional on the current status, so two workers (or a
worker and a cancel request) can never both move the same run.
"""
from __future__ import annotations

TRANSITIONS: dict[str, frozenset[str]] = {
    "queued":            frozenset({"measuring", "failed", "canceled"}),
    "measuring":         frozenset({"awaiting_evidence", "failed", "canceled"}),
    "awaiting_evidence": frozenset({"generating", "failed", "canceled"}),
    "generating":        frozenset({"ready_for_review", "failed", "canceled"}),
    "ready_for_review":  frozenset({"generating", "delivered"}),     # rebuild -> new version
    "failed":            frozenset({"measuring", "awaiting_evidence", "generating"}),  # retry
    "delivered":         frozenset(),
    "canceled":          frozenset(),
}
ACTIVE = frozenset({"queued", "measuring", "awaiting_evidence", "generating"})
TERMINAL = frozenset({"delivered", "canceled"})

# Which run status a stage belongs to (used to resume a failed run at the right phase).
STAGE_PHASE = {
    "crawl": "measuring", "catalog": "measuring", "render": "measuring", "measure": "measuring",
    "aivis_score": "awaiting_evidence",
    "model_analysis": "generating", "build": "generating",
}


class IllegalTransition(Exception):
    code = "illegal_transition"
    status = 409

    def __init__(self, current: str | None, target: str):
        super().__init__(f"illegal_transition: {current} -> {target}")
        self.current, self.target = current, target


def allowed(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, frozenset())


def sources_of(target: str) -> list[str]:
    return sorted(s for s, targets in TRANSITIONS.items() if target in targets)


def transition(conn, run_id, target: str, *, error_code: str | None = None,
               error_detail=None) -> str:
    """Atomically move a run to `target`; raise IllegalTransition otherwise.

    Returns the previous status.
    """
    from psycopg.types.json import Jsonb

    sources = sources_of(target)
    row = conn.execute(
        "with prev as (select status from runs where id = %(id)s for update)"
        " update runs set status = %(to)s,"
        "   started_at = coalesce(started_at, case when %(to)s = 'measuring' then now() end),"
        "   finished_at = case when %(to)s in ('delivered','canceled','failed') then now()"
        "                      else null end,"
        "   error_code = case when %(to)s = 'failed' then %(code)s else null end,"
        "   error_detail = case when %(to)s = 'failed' then %(detail)s::jsonb else null end"
        " where id = %(id)s and status = any(%(from)s)"
        " returning (select status from prev)",
        {"id": run_id, "to": target, "from": sources, "code": error_code,
         "detail": Jsonb(error_detail) if error_detail is not None else None},
    ).fetchone()
    if row is None:
        cur = conn.execute("select status from runs where id = %s", (run_id,)).fetchone()
        raise IllegalTransition(cur[0] if cur else None, target)
    return row[0]
