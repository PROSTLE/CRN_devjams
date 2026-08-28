"""
ml/validation/hrv_reference.py — validate the HRV mapping against REAL data.

WHY THIS EXISTS
---------------
Every physiological constant in this system was, until now, a plausible-
looking guess: `DEMO_BPM_RANGE`, `DEMO_SDNN_RANGE_MS`, and the whole
SDNN → `hrv_tension` normalisation the firmware spec describes. No sensor is
available to check them against, and a range that is merely plausible will
happily produce a well-behaved [0,1] signal that means nothing.

So this checks them against real recordings instead.

THE DATA
--------
PhysioNet, "RR interval time series from healthy subjects"
(https://physionet.org/content/rr-interval-healthy-subjects/1.0.0/) — one
inter-beat interval per line, in milliseconds, per subject. Open access.

COHORT SELECTION MATTERS HERE, AND THE FIRST PASS GOT IT WRONG
--------------------------------------------------------------
The dataset covers volunteers "aged between 1 month and 55 years", and the
majority of its 147 records are infants. Pooling them produced a reference
range of 50–166 bpm, against which the configured adult range looked badly
wrong — but the mismatch was mostly the cohort, not the config. A sustained
135 bpm with 12 ms SDNN is textbook infant physiology and says nothing about
an adult in a therapy check-in.

So `patient-info.csv` is used to keep only subjects at or above
`MIN_AGE_YEARS`. The excluded cohort is still reported, because an exclusion
you cannot see is indistinguishable from a result you cherry-picked.

WHAT THIS DOES AND DOES NOT ESTABLISH
-------------------------------------
It DOES establish the realistic range and distribution of 30-second-window
SDNN and heart rate in healthy people, computed exactly the way Section 6
says the firmware computes them. That is enough to say whether the
configured ranges cover real physiology or whether they were invented badly.

It does NOT validate anything clinical. These are healthy subjects going
about their day, not a labelled stress protocol, so nothing here says that
"high hrv_tension" corresponds to psychological distress. That claim needs a
stress-labelled dataset and clinician input, and is not made anywhere.

Run:  python -m ml.validation.hrv_reference
"""

from __future__ import annotations

import json
import os
import statistics
import urllib.error
import urllib.request
from typing import Dict, List, Optional

BASE_URL = "https://physionet.org/files/rr-interval-healthy-subjects/1.0.0"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
REPORT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hrv_reference_report.json")

PATIENT_INFO_URL = f"{BASE_URL}/patient-info.csv"

#: CRN's population is adults in a clinical check-in. Anyone younger is a
#: different physiology, not a noisy version of the same one.
MIN_AGE_YEARS = 18

#: How many qualifying subjects to pull. Enough for a stable distribution
#: without downloading the whole archive.
MAX_SUBJECTS = 16

#: Standard physiological plausibility filter for inter-beat intervals.
#: 300 ms is 200 bpm, 2000 ms is 30 bpm — anything outside is an ectopic beat
#: or a detection artefact, and including them would inflate SDNN wildly.
RR_MIN_MS = 300.0
RR_MAX_MS = 2000.0

#: The firmware computes SDNN over a rolling 30-second window (Section 6).
WINDOW_SECONDS = 30.0
#: A window with too few beats gives a meaningless standard deviation.
MIN_BEATS_PER_WINDOW = 15


def download(filename: str, timeout: int = 60) -> Optional[str]:
    """Fetch one record by FILENAME (e.g. "003.txt"), cached on disk."""
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, filename)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    url = f"{BASE_URL}/{filename}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = resp.read()
        with open(path, "wb") as f:
            f.write(data)
        return path
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"  {filename}: download failed ({exc})")
        return None


def load_rr(path: str) -> List[float]:
    """Parse and clean one subject's inter-beat intervals, in ms."""
    out: List[float] = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                v = float(line)
            except ValueError:
                continue
            # Some records are in seconds rather than milliseconds; detect and
            # normalise rather than silently treating 0.79 s as 0.79 ms.
            if 0.3 <= v <= 2.0:
                v *= 1000.0
            if RR_MIN_MS <= v <= RR_MAX_MS:
                out.append(v)
    return out


def rolling_windows(rr: List[float]) -> List[Dict[str, float]]:
    """Non-overlapping 30-second windows, each with its SDNN and mean HR.

    Non-overlapping rather than sliding: overlapping windows share most of
    their beats, so their SDNN values are heavily autocorrelated and quoting
    percentiles over them would overstate how much independent data there is.
    """
    windows: List[Dict[str, float]] = []
    buf: List[float] = []
    total = 0.0
    for v in rr:
        buf.append(v)
        total += v
        if total >= WINDOW_SECONDS * 1000.0:
            if len(buf) >= MIN_BEATS_PER_WINDOW:
                mean_rr = statistics.fmean(buf)
                windows.append(
                    {
                        "sdnn_ms": statistics.stdev(buf),
                        "bpm": 60000.0 / mean_rr,
                        "beats": len(buf),
                    }
                )
            buf = []
            total = 0.0
    return windows


def percentiles(values: List[float], points=(1, 5, 25, 50, 75, 95, 99)) -> Dict[str, float]:
    if not values:
        return {}
    s = sorted(values)
    out = {}
    for p in points:
        idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
        out[f"p{p}"] = round(s[idx], 2)
    return out


def _record_filename(file_id: str) -> str:
    """The CSV lists `0`, `2`, `4000`; the files are `000.txt`, `4000.txt`."""
    n = int(file_id)
    return f"{n:03d}.txt" if n < 1000 else f"{n}.txt"


def load_cohort() -> Optional[List[dict]]:
    """Subject ids with ages, from the dataset's own metadata."""
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, "patient-info.csv")
    if not (os.path.exists(path) and os.path.getsize(path) > 0):
        try:
            with urllib.request.urlopen(PATIENT_INFO_URL, timeout=60) as resp:
                data = resp.read()
            with open(path, "wb") as f:
                f.write(data)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"Could not fetch patient-info.csv ({exc})")
            return None

    import csv

    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            file_id = (r.get("File") or "").strip()
            age_raw = (r.get("Age (years)") or "").strip()
            if not file_id or not age_raw:
                continue
            try:
                age = float(age_raw)
            except ValueError:
                continue
            rows.append({"id": file_id, "age": age, "file": _record_filename(file_id)})
    return rows


def build_report() -> Optional[dict]:
    cohort = load_cohort()
    if cohort is None:
        return None

    adults = sorted([c for c in cohort if c["age"] >= MIN_AGE_YEARS], key=lambda c: c["id"])
    excluded = [c for c in cohort if c["age"] < MIN_AGE_YEARS]
    print(
        f"Cohort: {len(cohort)} records, {len(adults)} aged >= {MIN_AGE_YEARS}, "
        f"{len(excluded)} excluded as under-age (median age {statistics.median([c['age'] for c in excluded]):.1f}y)."
        if excluded
        else f"Cohort: {len(cohort)} records, {len(adults)} aged >= {MIN_AGE_YEARS}."
    )

    selected = adults[:MAX_SUBJECTS]
    print(f"Using {len(selected)} adult subjects (cached in {DATA_DIR})…")

    all_sdnn: List[float] = []
    all_bpm: List[float] = []
    per_subject = []

    for sub in selected:
        path = download(sub["file"])
        if not path:
            continue
        rr = load_rr(path)
        if len(rr) < 200:
            print(f"  {sub['id']}: too few usable intervals ({len(rr)}), skipping")
            continue
        w = rolling_windows(rr)
        if not w:
            continue
        sdnn = [x["sdnn_ms"] for x in w]
        bpm = [x["bpm"] for x in w]
        all_sdnn += sdnn
        all_bpm += bpm
        per_subject.append(
            {
                "subject": sub["id"],
                "age": sub["age"],
                "beats": len(rr),
                "windows": len(w),
                "sdnn_median": round(statistics.median(sdnn), 2),
                "bpm_median": round(statistics.median(bpm), 2),
            }
        )
        print(
            f"  {sub['id']:>4} ({sub['age']:>4.0f}y): {len(rr):>7} beats -> {len(w):>5} windows  "
            f"SDNN median {statistics.median(sdnn):6.1f} ms   HR median {statistics.median(bpm):5.1f} bpm"
        )

    if not all_sdnn:
        print("No data could be fetched — is the network available?")
        return None

    report = {
        "source": BASE_URL,
        "description": (
            "30-second non-overlapping windows over real inter-beat intervals from "
            "healthy ADULT subjects. SDNN and mean heart rate computed per window, "
            "exactly as Section 6 specifies the firmware computes them."
        ),
        "cohort": {
            "min_age_years": MIN_AGE_YEARS,
            "records_in_dataset": len(cohort),
            "adults_available": len(adults),
            "adults_used": len(per_subject),
            "excluded_under_age": len(excluded),
            "exclusion_reason": (
                "The dataset spans 1 month to 55 years and is mostly infants. Pooling "
                "them gives a 50-166 bpm reference range that describes no adult. CRN's "
                "population is adults in a clinical check-in."
            ),
        },
        "caveat": (
            "Healthy adults in daily life, NOT a labelled stress protocol. This "
            "establishes realistic RANGES for SDNN and heart rate. It does not "
            "establish that high hrv_tension corresponds to psychological distress — "
            "that claim needs stress-labelled data and clinician input, and is not "
            "made anywhere in this system."
        ),
        "total_windows": len(all_sdnn),
        "rr_filter_ms": [RR_MIN_MS, RR_MAX_MS],
        "window_seconds": WINDOW_SECONDS,
        "sdnn_ms": percentiles(all_sdnn),
        "bpm": percentiles(all_bpm),
        "per_subject": per_subject,
    }
    with open(REPORT_PATH, "w") as f:
        json.dump(report, f, indent=2)
    return report


def compare_to_config(report: dict) -> None:
    from config import settings

    sdnn_lo, sdnn_hi = settings.DEMO_SDNN_RANGE_MS
    bpm_lo, bpm_hi = settings.DEMO_BPM_RANGE
    s = report["sdnn_ms"]
    b = report["bpm"]

    print("\n" + "=" * 68)
    print("REAL DATA vs CONFIGURED RANGES")
    print("=" * 68)
    print(f"  SDNN  real p1–p99: {s['p1']:6.1f} – {s['p99']:6.1f} ms    "
          f"median {s['p50']:6.1f}")
    print(f"        configured : {sdnn_lo:6.1f} – {sdnn_hi:6.1f} ms")
    print(f"  HR    real p1–p99: {b['p1']:6.1f} – {b['p99']:6.1f} bpm   "
          f"median {b['p50']:6.1f}")
    print(f"        configured : {bpm_lo:6.1f} – {bpm_hi:6.1f} bpm")

    def verdict(name, real_lo, real_hi, cfg_lo, cfg_hi):
        covered = cfg_lo <= real_lo and cfg_hi >= real_hi
        if covered:
            print(f"  {name}: configured range COVERS the real p1–p99 spread.")
        else:
            print(f"  {name}: configured range DOES NOT cover real physiology "
                  f"(real {real_lo:.1f}–{real_hi:.1f} vs configured {cfg_lo:.1f}–{cfg_hi:.1f}).")
        return covered

    verdict("SDNN", s["p1"], s["p99"], sdnn_lo, sdnn_hi)
    verdict("HR  ", b["p1"], b["p99"], bpm_lo, bpm_hi)
    print("=" * 68)
    print(report["caveat"])


if __name__ == "__main__":
    r = build_report()
    if r:
        compare_to_config(r)
        print(f"\nWrote {REPORT_PATH}")
