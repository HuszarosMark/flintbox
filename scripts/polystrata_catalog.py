"""Writes flintbox/polystrata_catalog.py: the models PolyStrata runs, with the figures its own setup uses for its
memory estimates and the speeds its documentation measured.

    uv run python scripts/polystrata_catalog.py <unpacked PolyStrata folder> <tag> <commit> <content hash>

Flintbox reads the list of a newer release itself; run this to refresh the built-in one, after checking SPEEDS against docs/models/*.md there.
The content hash is flintbox.polystrata.content_hash() of the release's source zip.
"""
from __future__ import annotations

import json
import pprint
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flintbox.polystrata import EXTRACT  # noqa: E402

# tokens/s while writing an answer. "lap": an 8 GB laptop card (RTX 4070 Laptop; Qwen4 and Groot: RTX 5060 Laptop) with
# 32 GB of RAM; "big": a card that holds the whole model (RTX 5090; Clover, Groot, Qwen4 and Inkling: RTX 4090 D).
SPEEDS = {
    "qwen36": {"UD-Q2_K_XL": (123, 450), "UD-Q3_K_M": (97, 395), "UD-Q4_K_M": (84, 395)},
    "lfm25": {"UD-Q3_K_XL": (88, 493), "QAD-Q4_0": (77, 498), "UD-Q4_K_XL": (71, 482), "UD-Q6_K_XL": (42, 424),
              "Q8_0": (28, 376)},
    "gemma4": {"UD-Q2_K_XL": (102, 335), "UD-Q3_K_M": (92, 354), "UD-Q4_K_M": (85, 340), "QAT-UD-Q4_K_XL": (None, 363)},
    "tiel": {"UD-IQ3_XXS": (96, 352), "UD-Q3_K_XL": (83, 341), "UD-Q4_K_XL": (76, 319)},
    "ornith": {"APEX-I-MINI": (83, 294), "APEX-I-COMPACT": (79, 317), "APEX-I-QUALITY": (61, 299)},
    "clover": {"APEX-I-NANOPLUS": (74, 250), "Q3_K_M": (70, 250), "Q4_K_M": (48, 250)},
    "minicpmv": {"mix_q3gud_im": (59, 292), "Q4_K_M": (64, 309), "Q6_K": (40, 277)},
    "flint": {"UD-Q3_K_XL": (62, 262), "UD-Q4_K_XL": (None, 251), "Q8_0": (None, 159)},  # Q4 on the laptop: out of RAM
    "kolibri": {"Q2_K": (54, 190)},
    "groot": {"Q4_K_M": (97, 330)},
    "inkling": {"UD-Q3_K_XL": (50, 256), "UD-Q4_K_XL": (None, 220), "UD-Q2_K_XL": (None, 238)},
    "qwen4": {"UD-IQ2_XS": (85, 312), "UD-Q4_K_XL": (64, 216)},  # laptop: with flintbox.polystrata.TUNED
}
LIKE = {"qwen4-gsq": ("qwen4", 1.0), "qwen4-gsq-swift": ("qwen4", 1.0),
        "ornith122": ("ornith", 3.3)}  # not measured: another family's speed, slower by the active parameters
LICENSE = {"lfm25": "Liquid AI's LFM license: commercial use is free only below 10 million USD of yearly revenue"}
SKIP = {"glm", "deepseek"}  # Linux with a 32 GB card only
TITLE = {"lfm25": "LFM2.5 24B-A2B"}


def main(folder: str, tag: str, commit: str, tree: str):
    r = subprocess.run([sys.executable, "-c", EXTRACT, str(Path(folder) / "terminal")], capture_output=True, text=True,
                       encoding="utf-8", check=True)
    out = {}
    for key, fam in json.loads(r.stdout).items():
        if key not in SKIP:
            sizes = {m: {**d, "speed": SPEEDS.get(key, {}).get(m, (None, None))} for m, d in fam["sizes"].items()}
            out[key] = {**fam, "title": TITLE.get(key, fam["title"]), "license": LICENSE.get(key, ""),
                        "like": LIKE.get(key), "sizes": sizes}
    for key, sizes in SPEEDS.items():
        unknown = set(sizes) - set(out[key]["sizes"])
        assert not unknown, f"{key}: no size {unknown}"
    text = ('"""The models PolyStrata runs. Written by scripts/polystrata_catalog.py from PolyStrata\'s setup (MIT license,\n'
            'github.com/simplexai-labs/PolyStrata) and the speeds in its documentation; do not edit by hand."""\n'
            f'TAG = "{tag}"\nCOMMIT = "{commit}"\nCONTENT = "{tree}"\n\nMODELS = '
            + pprint.pformat(out, width=118, sort_dicts=False) + "\n")
    Path(__file__).resolve().parent.parent.joinpath("flintbox/polystrata_catalog.py").write_text(text, "utf-8", newline="\n")
    print(len(out), "families,", sum(len(f["sizes"]) for f in out.values()), "sizes")


if __name__ == "__main__":
    main(*sys.argv[1:])
