"""The model gateway: the only path from the pipeline to a language model.

Every call:
  1. loads the active prompt version for its step (tenant row first, then shared) and
     takes the model, max_tokens, effort and output JSON Schema from it (blueprint 5.2);
  2. prices the call's worst case (input upper bound + max_tokens) from model_prices and
     refuses it with budget_exceeded if spend so far plus that would pass the run's
     cost_budget_usd (5.3, D-032). No price row: fail closed (D-012);
  3. puts the run facts and client glossary first, behind a cache breakpoint, so the
     analysis and brief calls of one run share a cached prefix (5.3);
  4. validates the reply against the JSON Schema (invalid_json), then runs the claims
     check: every number in `text` must be backed by a referenced numbers key
     (claims_invalid -> one retry with the problems as feedback -> fail closed; 5.5);
  5. logs every attempt to model_calls with tokens, cost and latency, committed at once
     so spend is recorded even when the stage then fails.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Mapping

import jsonschema

from seo_gateway.claims import ClaimsInvalid, validate_claims
from seo_gateway.providers import Provider, ProviderError, ProviderRequest, ProviderResult

MTOK = Decimal(1_000_000)
# Worst-case input tokens: one token per character is a strict upper bound for Arabic
# and English text on Claude tokenizers (real ratios are several characters per token),
# plus fixed overhead for message framing and the output schema.
INPUT_OVERHEAD_TOKENS = 400
# For the pre-Build ceiling (D-032) the facts are not assembled yet: bound them.
ESTIMATE_INPUT_TOKENS = 20_000

# Which prompt steps each artefact kind needs (v1).
KIND_PROMPTS: dict[str, list[str]] = {
    "technical_audit": ["analysis"],
    "content_brief": ["extract_facts", "brief"],
    "ai_visibility": [],
}


class GatewayError(Exception):
    def __init__(self, code: str, detail: str, retryable: bool = False, model_call_id=None):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.retryable = code, detail, retryable
        self.model_call_id = model_call_id


@dataclass
class PromptVersion:
    id: str
    key: str
    version: int
    body: str
    model: str
    max_tokens: int
    effort: str | None
    output_schema: dict


@dataclass
class Price:
    model: str
    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write: Decimal

    def cost(self, r: ProviderResult) -> Decimal:
        c = (r.input_tokens * self.input + r.output_tokens * self.output
             + r.cache_read_tokens * self.cache_read + r.cache_write_tokens * self.cache_write)
        return (c / MTOK).quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP)

    def worst_case(self, input_tokens: int, max_tokens: int) -> Decimal:
        # Input priced at the dearest of plain and cache-write rates.
        rate_in = max(self.input, self.cache_write)
        return ((input_tokens * rate_in + max_tokens * self.output) / MTOK).quantize(
            Decimal("0.00001"), rounding=ROUND_HALF_UP)


@dataclass
class GatewayResult:
    key: str
    output: dict
    model_call_id: str
    prompt_version_id: str
    prompt_version: int
    used_keys: list[str]
    numbers: dict[str, str]             # key -> value the model saw (for build-time recheck)
    attempts: int
    cost_usd: Decimal = Decimal(0)


def _dec(v) -> str:
    return f"{Decimal(v).normalize():f}"


def facts_block(rows: Iterable[Mapping], labels: Mapping[str, str], client: Mapping) -> str:
    """The stable, cacheable prefix: client glossary + every numeric fact of the run.
    Deterministic (sorted keys, fixed formatting) so identical runs hit the cache."""
    lines = ["CLIENT"]
    for k in ("name", "site", "platform", "market", "register", "currency"):
        if client.get(k):
            lines.append(f"{k}: {client[k]}")
    lines += ["", "FACTS (key | value | unit | meaning). Measured by the crawler on the live site.",
              "Only these values may appear as numbers in your text."]
    for r in sorted(rows, key=lambda r: r["key"]):
        if r.get("value_num") is not None:
            value = _dec(r["value_num"])
        elif r.get("value_text") == "not_measured":
            value = "not_measured"
        else:
            continue                     # text facts (dates) are not offered: digits inside
        lines.append(f"{r['key']} | {value} | {r.get('unit') or ''} | {labels.get(r['key'], '')}")
    return "\n".join(lines)


def numeric_facts(rows: Iterable[Mapping]) -> dict[str, Decimal]:
    return {r["key"]: Decimal(r["value_num"]) for r in rows if r.get("value_num") is not None}


class Gateway:
    def __init__(self, conn, provider: Provider, *, tenant_id, run_id, storage=None,
                 commit: bool = True, clock=time.monotonic):
        self.conn, self.provider, self.storage = conn, provider, storage
        self.tenant_id, self.run_id = str(tenant_id), str(run_id)
        self.commit, self.clock = commit, clock

    # ------------------------------------------------------------ lookups
    def prompt(self, key: str) -> PromptVersion:
        cur = self.conn.execute(
            "select v.id, p.key, v.version, v.body, v.model, v.max_tokens, v.effort,"
            " v.output_schema from prompt_versions v join prompts p on p.id = v.prompt_id"
            " where p.key = %s and v.status = 'active'"
            " order by (p.tenant_id is null), v.version desc limit 1", (key,))
        row = cur.fetchone()
        if row is None:
            raise GatewayError("prompt_missing", f"no active prompt version for {key!r}")
        return PromptVersion(str(row[0]), *row[1:])

    def price(self, model: str) -> Price:
        row = self.conn.execute(
            "select model, input_per_mtok, output_per_mtok, cached_input_per_mtok,"
            " cache_write_per_mtok from model_prices where model = %s and effective_from <= now()"
            " order by (tenant_id is null), effective_from desc limit 1", (model,)).fetchone()
        if row is None:
            raise GatewayError("price_missing", f"no model_prices row for {model!r}; "
                               "a call is never logged at $0 (D-012)")
        inp = Decimal(row[1])
        return Price(row[0], inp, Decimal(row[2]),
                     Decimal(row[3]) if row[3] is not None else inp,
                     Decimal(row[4]) if row[4] is not None else inp)

    def spent(self) -> Decimal:
        return Decimal(self.conn.execute(
            "select coalesce(sum(cost_usd), 0) from model_calls where run_id = %s",
            (self.run_id,)).fetchone()[0])

    def budget(self) -> Decimal:
        return Decimal(self.conn.execute("select cost_budget_usd from runs where id = %s",
                                         (self.run_id,)).fetchone()[0])

    # ------------------------------------------------------------ the call
    def call(self, key: str, *, user: str, facts: str | None = None,
             numbers: Mapping[str, Decimal] | None = None, purpose: str | None = None) -> GatewayResult:
        """One step. `facts` is the cacheable prefix (facts_block); `numbers` are the keys
        the claims check accepts (numeric_facts). Raises GatewayError, never returns
        unchecked text."""
        numbers = dict(numbers or {})
        pv = self.prompt(key)
        price = self.price(pv.model)
        system = ([(facts, True)] if facts else []) + [(pv.body.strip(), True)]
        messages = [{"role": "user", "content": user}]
        purpose = purpose or key
        attempt, total = 0, Decimal(0)
        while True:
            attempt += 1
            req = ProviderRequest(model=pv.model, system=system, messages=list(messages),
                                  max_tokens=pv.max_tokens, output_schema=pv.output_schema,
                                  effort=pv.effort)
            self._check_budget(pv, price, req, purpose, attempt)
            res, latency = self._send(pv, req, purpose, attempt)
            cost = price.cost(res)
            total += cost
            base = dict(pv=pv, res=res, cost=cost, latency=latency, purpose=purpose,
                        attempt=attempt, req=req)

            if res.stop_reason == "refusal":
                cid = self._log(status="refused", **base, error="model declined (refusal)")
                raise GatewayError("model_refused", f"{key}: the model declined", model_call_id=cid)
            try:
                if res.stop_reason == "max_tokens":
                    raise ValueError(f"output cut at max_tokens={pv.max_tokens}")
                out = json.loads(res.text)
                jsonschema.validate(out, pv.output_schema)
            except (ValueError, jsonschema.ValidationError) as e:
                cid = self._log(status="invalid_json", **base, error=str(e)[:1000])
                raise GatewayError("invalid_json", f"{key}: {str(e)[:300]}", model_call_id=cid) from e

            try:
                validate_claims(out["text"], out["claims"], numbers)
            except ClaimsInvalid as e:
                cid = self._log(status="claims_invalid", **base, error="; ".join(e.problems)[:2000])
                if attempt >= 2:                                   # one retry, then fail closed
                    raise GatewayError("claims_invalid", f"{key}: " + "; ".join(e.problems)[:1500],
                                       model_call_id=cid) from e
                messages += [
                    {"role": "assistant", "content": res.text},
                    {"role": "user", "content":
                        "Your previous answer was rejected by the numbers check and will not be "
                        "shown to anyone. Every number in `text` must be the value of a FACTS key "
                        "and sit inside a claim span copied exactly from `text`, with that key in "
                        "number_keys. Remove or rewrite every other number (write order and "
                        "quantities in words). Problems found: " + "; ".join(e.problems)[:3000]
                        + "\nReturn the full corrected answer."},
                ]
                continue

            cid = self._log(status="ok", **base, error=None)
            used = sorted({k for c in out["claims"] for k in c["number_keys"]})
            return GatewayResult(key=key, output=out, model_call_id=cid,
                                 prompt_version_id=pv.id, prompt_version=pv.version,
                                 used_keys=used, numbers={k: _dec(numbers[k]) for k in used},
                                 attempts=attempt, cost_usd=total)

    # ------------------------------------------------------------ internals
    def _check_budget(self, pv, price, req: ProviderRequest, purpose, attempt) -> None:
        chars = (sum(len(t) for t, _ in req.system) + sum(len(m["content"]) for m in req.messages)
                 + len(json.dumps(req.output_schema)))
        worst = price.worst_case(chars + INPUT_OVERHEAD_TOKENS, req.max_tokens)
        spent, budget = self.spent(), self.budget()
        if spent + worst > budget:
            cid = self._insert(pv=pv, status="budget_exceeded", purpose=purpose, attempt=attempt,
                               cost=Decimal(0), error=f"spent {spent} + worst case {worst} > "
                               f"budget {budget}")
            raise GatewayError("budget_exceeded",
                               f"{pv.key}: spent ${spent} + worst case ${worst} would pass the "
                               f"run budget ${budget}", model_call_id=cid)

    def _send(self, pv, req, purpose, attempt) -> tuple[ProviderResult, int]:
        t0 = self.clock()
        try:
            res = self.provider.complete(req)
        except ProviderError as e:
            cid = self._insert(pv=pv, status="error", purpose=purpose, attempt=attempt,
                               cost=Decimal(0), latency=int((self.clock() - t0) * 1000),
                               error=f"{e.code}: {e.detail}"[:2000])
            raise GatewayError(e.code, e.detail, retryable=e.retryable, model_call_id=cid) from e
        return res, int((self.clock() - t0) * 1000)

    def _log(self, *, pv, res: ProviderResult, cost, latency, purpose, attempt, req, status,
             error) -> str:
        cid = str(uuid.uuid4())
        req_ref = resp_ref = None
        if self.storage is not None:
            base = f"model_calls/{cid}"
            req_ref, _ = self.storage.put(
                self.conn, tenant_id=self.tenant_id, run_id=self.run_id, name=f"{base}.request.json",
                data=json.dumps({"model": req.model, "max_tokens": req.max_tokens,
                                 "effort": req.effort, "system": [t for t, _ in req.system],
                                 "messages": req.messages}, ensure_ascii=False).encode(),
                mime="application/json")
            resp_ref, _ = self.storage.put(
                self.conn, tenant_id=self.tenant_id, run_id=self.run_id,
                name=f"{base}.response.json", data=res.text.encode(), mime="application/json")
        return self._insert(id=cid, pv=pv, status=status, purpose=purpose, attempt=attempt,
                            cost=cost, latency=latency, res=res, error=error,
                            request_ref=req_ref, response_ref=resp_ref)

    def _insert(self, *, pv, status, purpose, attempt, cost, id=None, latency=None, res=None,
                error=None, request_ref=None, response_ref=None) -> str:
        cid = id or str(uuid.uuid4())
        self.conn.execute(
            "insert into model_calls (id, tenant_id, run_id, prompt_version_id, model, purpose,"
            " input_tokens, output_tokens, cached_tokens, cache_write_tokens, cost_usd, latency_ms,"
            " status, attempt, stop_reason, error_detail, request_ref, response_ref)"
            " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (cid, self.tenant_id, self.run_id, pv.id, (res.model if res and res.model else pv.model),
             purpose, res.input_tokens if res else None, res.output_tokens if res else None,
             res.cache_read_tokens if res else None, res.cache_write_tokens if res else None,
             cost, latency, status, attempt, res.stop_reason if res else None, error,
             request_ref, response_ref))
        if self.commit:
            self.conn.commit()
        return cid


# ------------------------------------------------------------ pre-Build estimate
def estimate(conn, run_id, kinds: Iterable[str]) -> dict:
    """D-032: spend so far plus a ceiling for the selected kinds (one attempt per step,
    input bounded by ESTIMATE_INPUT_TOKENS, output by each step's max_tokens)."""
    gw = Gateway(conn, provider=None, tenant_id="00000000-0000-0000-0000-000000000000",
                 run_id=run_id, commit=False)
    steps, ceiling = [], Decimal(0)
    for kind in kinds:
        for key in KIND_PROMPTS.get(kind, []):
            try:
                pv = gw.prompt(key)
                c = gw.price(pv.model).worst_case(ESTIMATE_INPUT_TOKENS, pv.max_tokens)
            except GatewayError as e:
                steps.append({"kind": kind, "step": key, "error": e.code})
                continue
            ceiling += c
            steps.append({"kind": kind, "step": key, "prompt_version": pv.version,
                          "max_tokens": pv.max_tokens, "ceiling_usd": str(c)})
    spent, budget = gw.spent(), gw.budget()
    return {"spent_usd": str(spent), "ceiling_usd": str(ceiling), "budget_usd": str(budget),
            "within_budget": spent + ceiling <= budget, "steps": steps}
