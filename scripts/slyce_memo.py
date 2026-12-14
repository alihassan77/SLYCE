"""SLYCE results memo: the slow, pure image decisions (slicing, header splits, the duplicate search) kept between
runs in <out>/.slyce/cache/_results.json, so a re-run after a rule change only works on what changed.

Each result is keyed by the pixels it was computed from (sha1 of the image) and its arguments, and the whole file
by a fingerprint of the code that computes them: any change to that code starts the memo afresh. Results are the
same with or without numpy, so one memo serves both. Entries not used by a run are dropped when it saves.
"""
import copy
import hashlib
import json
import os

CODE = ("slyce_imaging.py", "slyce_dupes.py", "slyce_fast.py", "slyce_png.py", "slyce_shapes.py", "slyce_memo.py")
NAME = "_results.json"

_state = {"path": None, "old": {}, "new": {}, "code": None}


def code_sig():
    h = hashlib.sha1()
    here = os.path.dirname(os.path.abspath(__file__))
    for name in CODE:
        with open(os.path.join(here, name), "rb") as f:
            h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def open_memo(cache_dir):
    """Starts a run's memo in cache_dir (None: no memo, every result is computed)."""
    _state.update(path=None, old={}, new={}, code=None)
    if not cache_dir:
        return
    _state["code"] = code_sig()
    _state["path"] = os.path.join(cache_dir, NAME)
    try:
        with open(_state["path"], encoding="utf-8") as f:
            data = json.load(f)
        if data.get("code") == _state["code"]:
            _state["old"] = data.get("results") or {}
    except (OSError, ValueError):
        pass


def get(key):
    """(True, result) when key was computed before (this run or the last), else (False, None)."""
    if _state["path"] is None:
        return False, None
    for d in (_state["new"], _state["old"]):
        if key in d:
            _state["new"][key] = d[key]
            return True, copy.deepcopy(d[key])
    return False, None


def put(key, value):
    if _state["path"] is not None:
        _state["new"][key] = copy.deepcopy(value)
    return value


def save():
    """Writes the results this run used or computed (atomically); older entries are dropped."""
    path = _state["path"]
    if path is None:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"code": _state["code"], "results": _state["new"]}, f, separators=(",", ":"))
    os.replace(tmp, path)
