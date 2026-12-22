#!/usr/bin/env python3
r"""
One-off repair: mark an existing capture as COMPLETE when the data proves it.

A target is complete if the capture contains, for every scraped price band, the first page
of Divar's "extra results" layer (pagination.data has a layer_id and layer_page == 1),
which only appears after the filtered list is exhausted. Sets the flag to True OR False
according to that evidence.

Usage:
  py scripts\fix_capture_meta.py data\raw\capture_2026-12-12.json
"""

import json
import sys
from pathlib import Path


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if len(sys.argv) != 2:
        print("usage: fix_capture_meta.py <capture.json>")
        return 1
    path = Path(sys.argv[1])
    cap = json.loads(path.read_text(encoding="utf-8"))
    targets = (cap.get("meta") or {}).get("targets") or {}
    changed = False
    for name, tm in targets.items():
        n_layer2 = 0
        for r in cap.get("responses", []):
            if r.get("_target") != name:
                continue
            data = (r.get("pagination") or {}).get("data") or {}
            if data.get("layer_id") not in (None, "", 0) and int(data.get("layer_page", 0) or 0) == 1:
                n_layer2 += 1
        bands = int(tm.get("bands", 1))
        ok = n_layer2 >= bands
        print(f"{name}: bands={bands}, extra-layer starts found: {n_layer2} -> "
              f"{'COMPLETE' if ok else 'NOT proven complete'}")
        if bool(tm.get("complete")) != ok:
            tm["complete"] = ok
            changed = True
    if changed:
        cap["meta"]["complete"] = all(v.get("complete") for v in targets.values())
        backup = path.with_suffix(".json.bak")
        backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        path.write_text(json.dumps(cap, ensure_ascii=False), encoding="utf-8")
        print(f"Updated {path} (backup: {backup})")
    else:
        print("No change.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
