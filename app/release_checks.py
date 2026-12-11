import re

from app import inventory, policies, releases
from app.access import Actor
from app.domain.contracts import DEMOS
from app.errors import BusinessError, Conflict
from app.jsoncodec import digest, integer, object_value, text
from app.search import context_for, execute, validate_examples


CHECKSUM = re.compile(r"[0-9a-f]{64}")
RECEIPT_KIND = "rehearsal_receipt"
TICKET_KINDS = ("renewal", "compare")
MAX_TICKETS = 500


def _snapshot(db):
    snapshot = inventory.rows_at_head(db)
    return [row[2] for row in snapshot], inventory.change_number(db), inventory.snapshot_digest(snapshot)


def _draft(actor, generation, revision, policy, snapshot, examples):
    rows, high_water, checksum = snapshot
    report = validate_examples(rows, policy, actor, examples,
                               {"revision": revision, "generation": generation})
    signature = digest({"policy": policy, "revision": revision, "generation": generation,
                        "high_water": high_water, "checksum": checksum,
                        "examples": examples if examples is not None else DEMOS, "checks": report["cases"]})
    return {**report, "generation": generation, "revision": revision, "high_water": high_water,
            "checksum": checksum, "preview_checksum": signature}


def preview(db, actor, payload):
    payload = object_value(payload)
    if "tickets" in payload:
        return rehearse(db, payload)
    current = releases.active(db) or {"generation": 0, "revision": 0}
    revision = payload.get("revision", current["revision"])
    return _draft(actor, current["generation"], revision, policies.get(db, revision),
                  _snapshot(db), payload.get("examples"))


def _candidate_revisions(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 16:
        raise BusinessError("Supply 1–16 distinct candidate revisions")
    revisions = [integer(item, "candidate revision", 1) for item in raw]
    if len(set(revisions)) != len(revisions):
        raise BusinessError("Candidate revisions must be distinct")
    return revisions


def _tickets(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_TICKETS:
        raise BusinessError(f"Supply between 1 and {MAX_TICKETS} spot-check tickets")
    tickets = []
    for item in raw:
        item = object_value(item, "ticket")
        if set(item) - {"query", "expected", "seat", "kind"}:
            raise BusinessError("Ticket has unknown fields")
        query = object_value(item.get("query"), "ticket query")
        expected = item.get("expected")
        if expected is not None and not isinstance(expected, str):
            raise BusinessError("Expected first card must be a string or null")
        kind = item.get("kind")
        if kind not in TICKET_KINDS:
            raise BusinessError("Ticket kind must be renewal or compare")
        tickets.append({"query": query, "expected": expected,
                        "seat": text(item.get("seat"), "seat", 80), "kind": kind})
    return tickets


def _selected(candidates, raw):
    selected = integer(raw, "selected", 1)
    if selected not in candidates:
        raise BusinessError("Selected revision must be one of the candidates")
    return selected


def _seat_outcomes(tickets, rows, policy, current):
    # Every ticket is answered at its own recorded seat; the signer's identity
    # never enters the ranking, so re-signing cannot change the tallies.
    outcomes = []
    for ticket in tickets:
        seat = Actor(ticket["seat"], "viewer")
        result = execute(ticket["query"], rows, policy, context_for(seat, current, ticket["query"]))
        outcomes.append(result["items"][0]["id"] if result["items"] else None)
    return outcomes


def _tally(tickets, outcomes, kind):
    hits = [outcome == ticket["expected"]
            for ticket, outcome in zip(tickets, outcomes) if ticket["kind"] == kind]
    matched = sum(hits)
    return {"matched": matched, "total": len(hits),
            "rate": matched / len(hits) if hits else None}


def _signature(tickets, candidates, selected, outcomes):
    return digest({"tickets": tickets, "candidates": candidates,
                   "selected": selected, "outcomes": outcomes})


def _current(db):
    return releases.active(db) or {"revision": 0, "generation": 0}


def _draft_rows(db):
    return [row[2] for row in inventory.rows_at_head(db)]


def rehearse(db, payload):
    if set(payload) - {"candidates", "selected", "tickets"}:
        raise BusinessError("Rehearsal takes candidates, selected and tickets only")
    candidates = _candidate_revisions(payload.get("candidates"))
    selected = _selected(candidates, payload.get("selected"))
    tickets = _tickets(payload.get("tickets"))
    for revision in candidates:
        policies.get(db, revision)
    policy = policies.get(db, selected)
    rows = _draft_rows(db)
    outcomes = _seat_outcomes(tickets, rows, policy, _current(db))
    return {"kind": RECEIPT_KIND, "selected_revision": selected, "candidates": candidates,
            "ticket_count": len(tickets), "tickets": tickets,
            "renewal": _tally(tickets, outcomes, "renewal"),
            "compare": _tally(tickets, outcomes, "compare"),
            "signature": _signature(tickets, candidates, selected, outcomes)}


def _stated_tally(raw, kind):
    summary = object_value(raw, kind)
    matched = integer(summary.get("matched"), f"{kind} matched")
    total = integer(summary.get("total"), f"{kind} total")
    rate = summary.get("rate")
    if rate is not None and (isinstance(rate, bool) or not isinstance(rate, (int, float))
                             or not 0 <= rate <= 1):
        raise BusinessError(f"{kind} rate must be a number from 0 through 1")
    return matched, total


def release_receipt(db, actor, receipt):
    receipt = object_value(receipt, "receipt")
    if set(receipt) - {"kind", "selected_revision", "candidates", "ticket_count",
                       "tickets", "renewal", "compare", "signature"}:
        raise BusinessError("Receipt has unknown fields")
    if receipt.get("kind") != RECEIPT_KIND:
        raise BusinessError("Unknown receipt kind")
    candidates = _candidate_revisions(receipt.get("candidates"))
    selected = _selected(candidates, receipt.get("selected_revision"))
    tickets = _tickets(receipt.get("tickets"))
    if receipt.get("ticket_count") != len(tickets):
        raise BusinessError("Receipt ticket count does not match its tickets")
    signature = receipt.get("signature")
    if not isinstance(signature, str) or not CHECKSUM.fullmatch(signature):
        raise BusinessError("Receipt signature must be a lowercase SHA-256 digest")
    stated = {kind: _stated_tally(receipt.get(kind), kind) for kind in TICKET_KINDS}
    for revision in candidates:
        policies.get(db, revision)
    policy = policies.get(db, selected)
    current = _current(db)
    rows = _draft_rows(db)
    outcomes = _seat_outcomes(tickets, rows, policy, current)
    if _signature(tickets, candidates, selected, outcomes) != signature:
        raise Conflict("Rehearsal receipt no longer matches the first-card outcomes")
    for kind in TICKET_KINDS:
        tally = _tally(tickets, outcomes, kind)
        if stated[kind] != (tally["matched"], tally["total"]):
            raise BusinessError("Receipt tallies do not match its tickets")
    return releases.publish(db, selected, current["generation"], actor.name)


def _expect(body, field, actual):
    if field not in body:
        return
    expected = body[field]
    if field == "expected_high_water":
        expected = integer(expected, field)
    elif not isinstance(expected, str) or not CHECKSUM.fullmatch(expected):
        raise BusinessError(f"{field} must be a lowercase SHA-256 digest")
    if actual != expected:
        raise Conflict("Draft changed after preview", details={field.removeprefix("expected_"): actual})


def publish(db, actor, body):
    if "receipt" in body:
        if set(body) - {"receipt"}:
            raise BusinessError("Receipt release takes no other fields")
        return release_receipt(db, actor, body["receipt"])
    current = releases.require_generation(db, body.get("expected_generation")) or {"generation": 0}
    revision = integer(body.get("revision"), "revision", 1)
    require_match = body.get("require_match", False)
    if type(require_match) is not bool:
        raise BusinessError("require_match must be boolean")
    snapshot = _snapshot(db)
    _, high_water, checksum = snapshot
    _expect(body, "expected_high_water", high_water)
    _expect(body, "expected_checksum", checksum)
    policy = policies.get(db, revision)
    # Always exercise the application's supported query shapes. Explicit examples add checks,
    # so a passing custom case cannot promote a policy with unrelated broken query handling.
    default = _draft(actor, current["generation"], revision, policy, snapshot, None)
    examples = body.get("examples")
    report = default if examples is None else _draft(actor, current["generation"], revision, policy, snapshot, examples)
    _expect(body, "expected_preview_checksum", report["preview_checksum"])
    if require_match and report["matched"] != report["total"]:
        failures = [case for case in report["cases"] if not case["pass"]]
        raise Conflict("Draft failed requested release checks", details={
            "matched": report["matched"], "total": report["total"], "failures": failures,
        })
    return releases.publish(db, revision, body["expected_generation"], actor.name)
