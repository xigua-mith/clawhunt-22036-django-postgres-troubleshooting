#!/usr/bin/env python3
"""Offline check of the v2 distribution. Never imports or runs candidate code."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import sys

ROOT = Path(__file__).resolve().parent
# SHA-256 over the sorted manifest lines for the preserved files of the reviewed package.
REVIEWED = "d3af453568bf67d96731176302ef5ef6fad86d7cd58cb9c70b5e954d858b8113"
EXTRAS = {"README.md", "ACCEPTANCE.md", "check_delivery.py", "RECHECK.txt",
          ".gitattributes", ".gitignore"}
STAGES = ("CONFIG DEPLOY MIGRATION DATA MEDIA LOAD LOCK SATURATION UPSTREAM "
          "ROLLBACK RESTORE HYGIENE").split()
VARIANTS = {
    "reference": "PASS", "alternative": "PASS", "workspace": "DEPLOY",
    "fixed_stats": "DATA", "no_op_release": "DEPLOY", "wrong_media": "DEPLOY",
    "fake_ready": "SATURATION", "unlocked": "CONFIG", "fake_smoke": "SATURATION",
    "no_rollback": "ROLLBACK",
}
PROBES = {"valid": 0, "health": 1, "version": 1, "stats": 1, "502-default": 1,
          "502-expected": 0, "502-required-absent": 1}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def distribution():
    lines = {}
    for line in read("MANIFEST.sha256").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  (.+)", line)
        require(match, "invalid manifest line")
        digest, rel = match.groups()
        path = PurePosixPath(rel)
        require(not path.is_absolute() and str(path) == rel and ".." not in path.parts
                and "\\" not in rel and ":" not in rel and rel not in lines, "invalid path")
        target = ROOT / rel
        require(target.resolve().is_relative_to(ROOT) and not target.is_symlink()
                and target.is_file(), "missing or linked file: " + rel)
        require(sha256(target.read_bytes()).hexdigest() == digest, "SHA-256 mismatch: " + rel)
        lines[rel] = line + "\n"
    require(EXTRAS <= lines.keys(), "missing v2 entries")
    preserved = sorted(lines.keys() - EXTRAS)
    fingerprint = sha256("".join(lines[n] for n in preserved).encode()).hexdigest()
    require(len(preserved) == 172 and fingerprint == REVIEWED, "different reviewed baseline")
    # An initialized or modified exercise must be assessed separately by verify.py.
    for folder in ("workspace", "reference", "verifier", "licenses", "evidence"):
        for item in (ROOT / folder).rglob("*"):
            rel = item.relative_to(ROOT).as_posix()
            require(not item.is_symlink() and (item.is_dir() or rel in lines),
                    "unexpected entry, use a clean copy: " + rel)
    require(not (ROOT / ".env").exists(), "unexpected root .env")
    print(f"PASS manifest {len(lines)}/{len(lines)}, reviewed files 172/172")


def dependencies():
    lock = read("reference/app/requirements.txt")
    require(lock == read("workspace/app/requirements.txt"), "dependency locks differ")
    environment = read("evidence/environment.txt")
    pins = re.findall(r"^([\w-]+)==(\S+)", lock, re.M)
    require(len(pins) == len(dict(pins)) == 12, "dependency count")
    for name, version in pins:
        header, url, wheel, digest = read(f"licenses/{name}.txt").splitlines()[:4]
        wheel = wheel.removeprefix("Source wheel: ")
        digest = digest.removeprefix("SHA-256: ")
        require(header == f"{name} {version}" and url.startswith("https://pypi.org/project/")
                and f"{digest}  {wheel}" in environment and f"--hash=sha256:{digest}" in lock,
                "license, environment or hash mismatch: " + name)
    for sub in ("workspace", "reference"):
        sample = read(f"{sub}/.env.example").splitlines()
        for key in ("POSTGRES_PASSWORD", "DB_PASSWORD", "DJANGO_SECRET_KEY", "SENTRY_DSN"):
            require([s for s in sample if s.startswith(key + "=")] == [key + "="], sub + "/" + key)
    print("PASS pinned dependencies, wheel hashes and license notices 12/12, blank secrets")


def archived_runs():
    report = json.loads(read("evidence/verdict.json"))
    checks = report["checks"]
    require(report["result"] == "PASS" and report["failed"] is None
            and [c["id"] for c in checks] == STAGES, "verdict fields or stage order")
    expected = ["PASS " + c["id"] + "  " + c["detail"] for c in checks]
    require(read("evidence/verdict.log").splitlines() == expected + ["RESULT PASS  12/12"],
            "verdict log differs from JSON")
    rows = read("evidence/regression.log").splitlines()
    variants = {f"OK {name} expected={v} observed={v} rc={int(v != 'PASS')}"
                for name, v in VARIANTS.items()}
    require(len(rows) == 11 and rows[-1] == "REGRESSION 10/10" and set(rows[:-1]) == variants,
            "regression record")
    probes = read("evidence/probes.log").splitlines()
    require(len(probes) == 8 and probes[-1] == "PROBES 7/7" and all(
        row.startswith(f"PASS {case} rc={rc} observed=")
        for row, (case, rc) in zip(probes, PROBES.items())), "probe record")
    require("\n".join(probes) in read("RECHECK.txt"), "local probes differ")
    require(re.search(r"Ran 9 tests in .+\n\nOK", read("evidence/unit.log")), "unit tests")
    drills = read("evidence/drill-run.log").splitlines()
    require(len(drills) == 18 and drills[1::2] == ["完成"] * 9, "drill record")
    for line in drills[::2]:
        name = PurePosixPath(line).stem
        require((ROOT / f"reference/evidence/{name}.txt").is_file(), "missing drill " + name)
    print("PASS archived records: stages 12, variants 10, probes 7, unit tests 9, drills 9")


if __name__ == "__main__":
    try:
        distribution()
        dependencies()
        archived_runs()
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit("FAIL " + str(error))
    print("PACKAGE OK (offline consistency only; run verifier/verify.py for live assessment)")
