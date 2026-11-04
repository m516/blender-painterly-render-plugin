# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Print the Results tables of experiment 014 from results.json as Markdown.

<venv python> -P -s tables.py results.json > tables.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def fmt(x) -> str:
    if x is None:
        return "undef"
    return f"{x:.6g}"


def main() -> None:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(
        "| scene | ghost | region | ch | R | per-seed sd | 99% PI | Cycles rel sd "
        "| Painterly mean | Cycles mean |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for scene, block in report["scenes"].items():
        for region, entry in block["regions"].items():
            for key, data in entry.items():
                if not key.startswith("ghost_"):
                    continue
                for ch in ("R", "G", "B"):
                    d = data[ch]
                    pi = (
                        "undef"
                        if d["pi99_lo"] is None
                        else f"[{fmt(d['pi99_lo'])}, {fmt(d['pi99_hi'])}]"
                    )
                    print(
                        f"| {scene} | {key[6:]} | {region} | {ch} | {fmt(d['R'])} | "
                        f"{fmt(d['sd_over_seeds'])} | {pi} | {fmt(d['cycles_rel_sd'])} | "
                        f"{fmt(d['painterly_mean'])} | {fmt(d['cycles_mean'])} |"
                    )


main()
