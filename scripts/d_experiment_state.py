#!/usr/bin/env python3
"""State machine, write-ahead anchoring and lock of the single D-versus-B evaluation (protocol ``d-registry-3``).

States, derived ONLY from the hash-chained registry (``runs/d_experiment/registry.jsonl``)::

    unfrozen --freeze_written--> frozen --run_started--> started --run_finished--> finished   (terminal, forever)
                                   ^  |                    |  ^
                                   +--+ (re-freeze)        |  +--run_started{resume|restart_from_zero}-- interrupted
                                                           +--run_interrupted-------------^

* ``freeze_written``  the frozen configuration was registered; only allowed before ``run_started``.
* ``run_started``     the model may be called. A continuation is a ``run_started`` with ``resume: true`` (results exist)
  or ``restart_from_zero: true`` (the interrupted run produced no manifest and no result), accepted ONLY from ``started``
  (crash without a terminal event) or ``interrupted``. Neither counts as a fresh evaluation.
* ``run_interrupted`` the run stopped without a complete, valid result set (exit code, incomplete or invalid results, exception).
* ``run_finished``    exactly the 150 expected, distinct, valid results exist. Nothing may follow it except an administrative
  ``anchor_recovery``: no fresh run, no ``--resume``, whatever the output files look like.
* ``anchor_recovery`` administrative, state-neutral: records an explicit, traceable repair of the anchors.

Write order of ONE event (write-ahead; every file write is temp + fsync + rename + directory fsync):

    1. announce  anchor(local) then anchor(external): confirmed entries + ``pending`` = {index, hash, event} of the entry
    2. record    registry append (fsync)
    3. confirm   anchor(local) then anchor(external): the new entry becomes confirmed, ``pending`` is cleared

The next entry hash is computable before the write (it depends only on index, previous hash and payload), so the anchors
can announce it. Consequences, for every crash point:

* before step 1 completes        nothing changed;
* steps 1-2 (announced, absent)  the event never landed. NOTHING HAS HAPPENED: effects (the model call) start only after
  step 3, so a lost announced event had no effect. It is still reported and needs an explicit ``recover``;
* steps 2-3 (landed, unconfirmed) the entry is real; ``recover`` confirms it;
* the two anchors disagree       (crash between two anchor writes, or one anchor edited/restored) -> every new
  transition is refused until ``recover`` runs. ``recover`` NEVER rewrites history: it archives each anchor it replaces
  (``<anchor>.superseded-<hash>``), appends an ``anchor_recovery`` event describing exactly what it found, then re-anchors.
* HARD failures are never auto-repaired: registry shorter than a confirmed anchor, a confirmed hash that differs, entries
  the anchors never announced (an older anchor restored, or the registry extended outside the tool), a corrupted
  anchor, a missing anchor after the evaluation started, a broken chain, an unknown or contradictory event.

Limits (stated, not hidden). Local files cannot stop someone who controls the machine: rewriting the registry AND both
anchors consistently, or restoring an older registry together with both older anchors, is not detectable by code. The
defences left are ``--expected-registry-head`` (any hash of the valid chain, recorded elsewhere; refused when absent), the
Git commit pinned in ``run_started`` and the Git history of ``D_FREEZE.json``.

Lock. ``experiment_lock`` takes an exclusive, non-blocking ``flock`` on ``runs/d_experiment/lock`` around every command
that can write (freeze, register, run, recover). The operating system releases it when the process dies (no stale lock);
a second process, including a ``--resume`` of the active run, is refused immediately.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from scripts import protocol_common as common

PROTOCOL = "d-registry-3"
READABLE_ANCHOR_PROTOCOLS = ("d-registry-2", "d-registry-3")
EVENTS = ("freeze_written", "run_started", "run_interrupted", "run_finished", "anchor_recovery")
STATES = ("unfrozen", "frozen", "started", "interrupted", "finished")


class ExperimentError(RuntimeError):
    """A precondition of the D experiment is not met."""


class AnchorDisagreement(ExperimentError):
    """The anchors and the registry disagree in a way a crash can explain: ``recover`` is required before any transition."""


# --------------------------------------------------------------------------- state machine


def state_of(payloads: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Validate the event sequence and return the resulting state. Raises on any unknown or contradictory event."""
    state = "unfrozen"
    freeze: dict[str, Any] = {}
    starts = fresh_starts = 0
    for i, p in enumerate(payloads):
        event = p.get("event")
        if event not in EVENTS:
            raise ExperimentError(f"registry entry {i}: unknown event {event!r}")
        if event == "anchor_recovery":
            continue
        if state == "finished":
            raise ExperimentError(f"registry entry {i}: event {event!r} after run_finished (a finished evaluation is final)")
        if event == "freeze_written":
            if state in ("started", "interrupted"):
                raise ExperimentError(f"registry entry {i}: freeze_written after run_started")
            freeze = {k: p.get(k) for k in ("freeze_sha256", "guard_sha256", "configuration_sha256")}
            state = "frozen"
        elif event == "run_started":
            if state == "unfrozen":
                raise ExperimentError(f"registry entry {i}: run_started without a frozen configuration")
            resume, restart = bool(p.get("resume")), bool(p.get("restart_from_zero"))
            if resume and restart:
                raise ExperimentError(f"registry entry {i}: run_started cannot be both resume and restart_from_zero")
            if state == "frozen" and (resume or restart):
                raise ExperimentError(f"registry entry {i}: resume/restart without an earlier run_started")
            if state in ("started", "interrupted") and not (resume or restart):
                raise ExperimentError(f"registry entry {i}: second evaluation (run_started without resume after a start)")
            for key, value in freeze.items():
                if p.get(key) != value:
                    raise ExperimentError(f"registry entry {i}: run_started {key} differs from the registered freeze")
            starts += 1
            fresh_starts += 0 if (resume or restart) else 1
            state = "started"
        elif event == "run_interrupted":
            if state != "started":
                raise ExperimentError(f"registry entry {i}: run_interrupted while the state is {state}")
            state = "interrupted"
        else:  # run_finished
            if state != "started":
                raise ExperimentError(f"registry entry {i}: run_finished while the state is {state}")
            if p.get("freeze_sha256") != freeze.get("freeze_sha256"):
                raise ExperimentError(f"registry entry {i}: run_finished freeze_sha256 differs from the registered freeze")
            state = "finished"
    return {"state": state, "starts": starts, "fresh_starts": fresh_starts, "freeze": freeze}


# --------------------------------------------------------------------------- durable writes


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _durable_write(path: Path, payload: Mapping[str, Any]) -> None:
    """Temp file + fsync + atomic rename + directory fsync: a reader sees the old or the new anchor, never half of one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_dir(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()


# --------------------------------------------------------------------------- anchors


def anchor_paths(registry: Path, anchor_dir: Path, experiment_id: str) -> list[Path]:
    return [Path(registry).parent / "anchor.json", Path(anchor_dir) / f"{experiment_id}.anchor.json"]


def _anchor_body(experiment_id: str, entries: Sequence[Mapping[str, Any]], pending: Mapping[str, Any] | None) -> dict[str, Any]:
    hashes = [e["entry_sha256"] for e in entries]
    return {"protocol": PROTOCOL, "experiment_id": experiment_id, "count": len(hashes), "entry_sha256": hashes,
            "head": hashes[-1] if hashes else None, "pending": dict(pending) if pending else None}


def write_anchors(paths: Sequence[Path], experiment_id: str, entries: Sequence[Mapping[str, Any]],
                  pending: Mapping[str, Any] | None = None) -> None:
    """Write the anchors one after the other (local, then external). A crash between the two is a classified state."""
    body = _anchor_body(experiment_id, entries, pending)
    anchor = {**body, "anchor_sha256": common.sha256_bytes(common.canonical_json(body))}
    for path in paths:
        _durable_write(Path(path), anchor)


def load_anchor(path: Path) -> dict[str, Any] | None:
    path = Path(path)
    if not path.is_file():
        return None
    try:
        anchor = json.loads(path.read_text(encoding="utf-8"))
        keys = ["protocol", "experiment_id", "count", "entry_sha256", "head"]
        if anchor.get("protocol") not in READABLE_ANCHOR_PROTOCOLS:
            raise KeyError("protocol")
        if "pending" in anchor:
            keys.append("pending")
        body = {k: anchor[k] for k in keys}
        ok = (common.sha256_bytes(common.canonical_json(body)) == anchor["anchor_sha256"]
              and anchor["count"] == len(anchor["entry_sha256"]))
        anchor.setdefault("pending", None)
    except (ValueError, KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise ExperimentError(f"anchor {path} is corrupted or was edited")
    return anchor


def _next_entry(entries: Sequence[Mapping[str, Any]], payload: Mapping[str, Any]) -> dict[str, Any]:
    """The entry ``registry_append`` will write, computed in advance (same body, same canonical hash)."""
    previous = entries[-1]["entry_sha256"] if entries else "0" * 64
    body = {"index": len(entries), "prev_sha256": previous, "payload": dict(payload)}
    return {**body, "entry_sha256": common.sha256_bytes(common.canonical_json(body))}


def _assess(entries: Sequence[Mapping[str, Any]], anchors: Mapping[Path, Mapping[str, Any]]) -> list[str]:
    """Raise :class:`ExperimentError` on a HARD inconsistency; return the SOFT findings a crash can explain."""
    soft: list[str] = []
    for path, anchor in anchors.items():
        name, n, pending = Path(path).name, anchor["count"], anchor["pending"]
        if len(entries) < n:
            raise ExperimentError(f"the registry has {len(entries)} entries but anchor {name} confirmed {n}: "
                                  "truncated or replaced by an older registry")
        for i, digest in enumerate(anchor["entry_sha256"]):
            if entries[i]["entry_sha256"] != digest:
                raise ExperimentError(f"registry entry {i} differs from anchor {name}: registry replaced or modified")
        if pending is not None:
            if pending.get("index") != n:
                raise ExperimentError(f"anchor {name}: pending index {pending.get('index')} is inconsistent with its count {n}")
            if len(entries) > n + 1:
                raise ExperimentError(f"the registry holds entries the anchor {name} never announced")
            if len(entries) == n + 1:
                if entries[n]["entry_sha256"] != pending["entry_sha256"]:
                    raise ExperimentError(f"anchor {name} announced another entry than the one in the registry: registry modified")
                soft.append(f"{name}: announced {pending['event']} landed in the registry but was not confirmed")
            else:
                soft.append(f"{name}: announced {pending['event']} is absent from the registry (never landed, or removed)")
        elif len(entries) > n:
            raise ExperimentError(f"the registry holds {len(entries) - n} entries anchor {name} never announced: "
                                  "an older anchor was restored, or the registry was extended outside the tool")
    if len(anchors) > 1:
        signatures = {json.dumps([a["count"], a["head"], a["pending"]], sort_keys=True) for a in anchors.values()}
        if len(signatures) > 1:
            soft.append("the anchors disagree: " + "; ".join(
                f"{Path(p).name} count={a['count']} pending={'yes' if a['pending'] else 'no'}" for p, a in anchors.items()))
    return soft


def check_integrity(registry: Path, paths: Sequence[Path], experiment_id: str, *, expected_head: str | None = None,
                    allow_historical_head: bool = False, allow_soft: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return ``(entries, info)`` or raise (see the module docstring). ``info`` has ``state``, ``soft``, ``head_position``."""
    registry = Path(registry)
    anchors = {}
    for path in paths:
        anchor = load_anchor(path)
        if anchor is not None:
            if anchor["experiment_id"] != experiment_id:
                raise ExperimentError(f"anchor {path} belongs to another experiment")
            anchors[Path(path)] = anchor
    if not registry.is_file():
        if anchors:
            raise ExperimentError("the registry is missing but an anchor remembers it: registry deleted, evaluation refused")
        if expected_head:
            raise ExperimentError("--expected-registry-head given but the registry is missing")
        return [], {**state_of([]), "soft": [], "head_position": None}
    try:
        entries = common.registry_read(registry)
    except common.RegistryError as exc:
        raise ExperimentError(f"the registry is broken or was modified: {exc}") from exc
    soft = _assess(entries, anchors)
    info = {**state_of([e["payload"] for e in entries]), "soft": soft, "head_position": None}
    missing = [Path(p).name for p in paths if Path(p) not in anchors]
    if anchors and missing:
        if info["state"] not in ("unfrozen", "frozen"):
            raise ExperimentError(f"the evaluation has started but anchor(s) {missing} are missing: the registry cannot be verified")
        soft.append(f"anchor(s) {missing} missing while the other exists")
    if not anchors and entries and info["state"] not in ("unfrozen", "frozen"):
        raise ExperimentError("the evaluation has started but no anchor exists: the registry cannot be verified")
    if expected_head:
        hashes = [e["entry_sha256"] for e in entries]
        if expected_head not in hashes:
            raise ExperimentError("--expected-registry-head is not in the registry chain: another or a modified registry")
        behind = len(hashes) - 1 - hashes.index(expected_head)
        info["head_position"] = {"index": hashes.index(expected_head), "entries_after": behind}
        if behind and not allow_historical_head:
            raise ExperimentError(f"--expected-registry-head is a HISTORICAL head ({behind} entries behind the current one): "
                                  "pass --allow-historical-head to accept it explicitly")
    if soft and not allow_soft:
        raise AnchorDisagreement("anchors and registry disagree after an interrupted write (" + " | ".join(soft)
                                 + "): no transition is accepted until `recover --confirm-recovery` records the repair")
    return entries, info


# --------------------------------------------------------------------------- append and recovery


def _append(registry: Path, paths: Sequence[Path], experiment_id: str, payload: Mapping[str, Any], *, allow_soft: bool) -> dict[str, Any]:
    entries, _ = check_integrity(registry, paths, experiment_id, allow_soft=allow_soft)
    state_of([e["payload"] for e in entries] + [dict(payload)])
    nxt = _next_entry(entries, payload)
    announce = {"index": nxt["index"], "entry_sha256": nxt["entry_sha256"], "event": payload["event"]}
    write_anchors(paths, experiment_id, entries, announce)           # 1. announce
    entry = common.registry_append(registry, payload)                # 2. record (fsync)
    _fsync_dir(Path(registry).parent)
    if entry["entry_sha256"] != nxt["entry_sha256"]:
        raise ExperimentError("the appended registry entry differs from the announced one")
    write_anchors(paths, experiment_id, entries + [entry])           # 3. confirm
    return entry


def append_event(registry: Path, paths: Sequence[Path], experiment_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Check integrity (soft disagreements refused), validate the transition, then announce / record / confirm."""
    return _append(registry, paths, experiment_id, payload, allow_soft=False)


def recover(registry: Path, paths: Sequence[Path], experiment_id: str, *, confirm: bool, output_dir: Path | None = None,
            reason: str = "") -> dict[str, Any]:
    """Explicit, traceable repair of a SOFT disagreement. Hard failures are never repaired here."""
    if not confirm:
        raise ExperimentError("recovery changes anchors: pass --confirm-recovery")
    entries, info = check_integrity(registry, paths, experiment_id, allow_soft=True)
    if not info["soft"]:
        return {"recovered": False, "detail": "anchors and registry agree: nothing to recover"}
    anchors = {Path(p): load_anchor(p) for p in paths}
    lost = [dict(a["pending"]) for a in anchors.values() if a and a["pending"] and len(entries) == a["count"]]
    if any(p["event"] == "run_started" for p in lost) and output_dir is not None and Path(output_dir).exists() \
            and any(Path(output_dir).iterdir()):
        raise ExperimentError("an announced run_started is absent from the registry but the output directory is not empty: "
                              "the model may have run; this cannot be repaired automatically")
    before = []
    for path, anchor in anchors.items():
        if anchor is None:
            before.append({"file": path.name, "present": False})
            continue
        archive = path.with_name(f"{path.name}.superseded-{anchor['anchor_sha256'][:12]}")
        if not archive.exists():
            archive.write_bytes(path.read_bytes())
        before.append({"file": path.name, "present": True, "count": anchor["count"], "head": anchor["head"],
                       "pending": anchor["pending"], "anchor_sha256": anchor["anchor_sha256"], "archived_as": archive.name})
    payload = {"event": "anchor_recovery", "classification": "interrupted_write", "findings": list(info["soft"]),
               "registry_entries_before": len(entries), "anchors_before": before, "announced_events_not_landed": lost,
               "reason": reason}
    entry = _append(registry, paths, experiment_id, payload, allow_soft=True)
    return {"recovered": True, "findings": info["soft"], "registry_head": entry["entry_sha256"]}


# --------------------------------------------------------------------------- lock


@contextlib.contextmanager
def experiment_lock(registry: Path) -> Iterator[Path]:
    """Exclusive, non-blocking, process-lifetime lock (``flock``): released by the OS if the process dies."""
    import fcntl

    path = Path(registry).parent / "lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            holder = os.pread(fd, 200, 0).decode("utf-8", "replace").strip()
            raise ExperimentError(f"another process of the D experiment holds the lock ({holder or 'holder unknown'}): refused") from None
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"pid": os.getpid()}).encode("utf-8"))
        try:
            yield path
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
