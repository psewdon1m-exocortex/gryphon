"""Bind Gryphon qualification to the immutable Part 12 catalog and assets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess


CATALOG_REPOSITORY = "https://github.com/psewdon1m-exocortex/general"
CATALOG_REVISION = "65b2f5461a4499243024f4125fb7d4db3df89ad6"
CATALOG_PATH = "PART_12_KNOWN_DEPLOYMENT_AND_OPERATIONS_PROBLEMS.md"
CATALOG_SHA256 = "413cd04e0a7c082a9d1cd3b33236230f4047338321e5f5f44230e8f356c45d65"
ID_SHA256 = "66650a766bc6f36830fe109ee47d218b973bb93f53295b35dc16a864c36d9bd7"
NATIVE_RUNTIME = "scripts/verify-release-candidate.py: exact packaged Linux AMD64 CLI, HTTP and Unix socket health"
PRE = {
    "REL-01": ".github/workflows/ci.yml and release.yml: read-only ordinary quality and dedicated tag publication",
    "REL-02": ".github/workflows/release.yml: qualified tag and package version equality",
    "REL-03": ".github/workflows/release.yml: candidate commit matched remote main before signing",
    "REL-04": NATIVE_RUNTIME,
    "REL-07": "scripts/build-host-bootstrap.py: pinned exact Gryphon and Servitor versioned release URLs",
    "REL-08": ".github/workflows/release.yml: exact Servitor bundle/anchor verified and host protocol exercised before signing",
    "REL-11": "scripts/test-release-download.py: bounded retry, Retry-After and atomic publication regressions",
    "BST-03": ".github/workflows/release.yml and bootstrap.sh: anchored key from the pinned Servitor installer embedded in bootstrap",
}
FINAL = {
    "REL-05": "Candidate checksums preserved across signing and anonymous immutable release asset verification",
    "REL-06": "scripts/verify-published-assets.py: final anonymous signatures, manifest and archive hashes",
    "REL-09": "scripts/verify-published-assets.py: complete anonymous release bytes and tag/source",
    "TRUST-06": ".github/workflows/release.yml: Servitor rejects altered signed inputs and installs the exact signed AMD64 release before publication",
}
NOT_APPLICABLE = {
    "BST-08": "Operators use the local admin socket without an operator Access Key.",
    "BST-13": "Gryphon has no operator Access Key login or rotation workflow.",
    "DATA-01": "Gryphon has no large-file upload route. Webhooks have a bounded JSON body.",
    "DATA-02": "Gryphon has no file upload staging or remote object storage.",
    "DATA-03": "Gryphon creates no upload sessions or objects in remote storage.",
    "DATA-04": "Gryphon has no remote file upload or finalization API.",
    "DATA-09": "Backup scheduling belongs to the backup service. Gryphon exposes no backup scheduler.",
    "DATA-10": "Independent backup replicas belong to the backup infrastructure deployment.",
    "HLT-02": "Public readiness through the site's ingress is verified at deployment.",
    "HLT-04": "Gryphon's src/http.ts exposes webhook and protocol endpoints without an operator dashboard or utilization percentages.",
    "HLT-05": "Gryphon's src/http.ts and src/gateway.ts expose no browser dashboard or uptime metrics.",
    "HLT-06": "Gryphon's src/http.ts and src/gateway.ts expose no CPU or RAM dashboard metrics.",
    "HLT-10": "Gryphon's src/http.ts and src/gateway.ts expose no disk-usage dashboard metrics.",
    "INT-04": "Gryphon has no project/server mirror pipelines.",
    "INT-10": "Live Telegram delivery requires the deployment's public endpoint and bot.",
    "INT-13": "Gryphon enrollment does not publish secrets to the vault.",
    "INT-14": "Gryphon has no browser Connect form.",
    "NET-08": "Nginx vhost, DNS and TLS belong to the deployment.",
    "NET-10": "Gryphon accepts bounded JSON webhooks without streaming uploads.",
    "NET-12": "Gryphon's src/http.ts public listener serves webhook and health routes without a SPA or static UI assets.",
    "NET-13": "The Gryphon release has no browser self-update/rollback upload. The helper is updated by the pinned Servitor host CLI.",
    "OPS-11": "This native Gryphon release has no browser-driven container update job.",
    "PERM-10": "Saturn managed update paths are outside the Gryphon installation.",
    "PERM-11": "Kernel managed update paths are outside the Gryphon installation.",
}
UNSIGNED = {"bootstrap.sh", "gryphon.pem", *(f"gryphon-linux-{runtime}.tar.gz" for runtime in ("linux-x64", "linux-arm64")),
            *(f"gryphon-linux-release-{runtime}.json" for runtime in ("linux-x64", "linux-arm64"))}
SIGNATURES = {name + ".sig.json" for name in UNSIGNED if name.endswith(".json")}
EVIDENCE_FILE = "part12-evidence.json"
MAX_EVIDENCE_BYTES = 48 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(directory, *arguments):
    return subprocess.check_output(["git", "-C", str(directory), *arguments])


def catalog_ids(docs):
    if git(docs, "rev-parse", "HEAD").decode().strip() != CATALOG_REVISION:
        raise ValueError("Central catalog checkout differs from the immutable pin")
    body = git(docs, "show", f"{CATALOG_REVISION}:{CATALOG_PATH}")
    if sha(body) != CATALOG_SHA256:
        raise ValueError("Part 12 catalog digest differs from the immutable pin")
    text = body.decode("utf-8")
    ids = []
    for line in text.splitlines():
        if not re.match(r"^\| \*\*[A-Z]+-[0-9]+\*\* \|", line):
            continue
        row = re.fullmatch(r"\| \*\*([A-Z]+-[0-9]+)\*\* \| (.+) \| (.+) \|\s*", line)
        if not row or row[1] in ids or not row[2].strip() or not row[3].strip():
            raise ValueError("Duplicate, malformed or empty catalog row")
        ids.append(row[1])
    if sha(("\n".join(sorted(ids)) + "\n").encode()) != ID_SHA256:
        raise ValueError("Catalog ID inventory changed without review")
    for link in re.findall(r"\]\(([^)]+)\)", text):
        if not link.startswith(("https://", "http://", "mailto:", "#")):
            destination = posixpath.normpath(link.split("#", 1)[0])
            if not git(docs, "ls-tree", CATALOG_REVISION, "--", destination):
                raise ValueError(f"Broken local Part 12 link: {link}")
    inventories = [set(group) for group in (PRE, FINAL, NOT_APPLICABLE)]
    if sum(map(len, inventories)) != len(set.union(*inventories)) or not set.union(*inventories) <= set(ids):
        raise ValueError("Duplicate or undeclared Gryphon problem classification")
    return sorted(ids)


def asset_hashes(directory, names):
    result = {}
    for name in sorted(names):
        with (directory / name).open("rb") as handle:
            result[name] = hashlib.file_digest(handle, "sha256").hexdigest()
    return result


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate property in Part 12 evidence JSON")
    return result


def evidence_text(value, max_length):
    return isinstance(value, str) and len(value) <= max_length and bool(value.strip())


def load_evidence(path, identity, ids):
    with path.open("rb") as handle:
        data = handle.read(MAX_EVIDENCE_BYTES + 1)
    if len(data) > MAX_EVIDENCE_BYTES:
        raise ValueError("Part 12 evidence exceeds 48 KiB")
    value = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(value, dict) or set(value) != set(identity) | {"profile", "checks"}:
        raise ValueError("Invalid Part 12 evidence schema")
    for key, expected in identity.items():
        if type(value[key]) is not type(expected) or value[key] != expected:
            raise ValueError(f"Part 12 evidence does not match candidate {key}")
    if not evidence_text(value["profile"], 512) or not isinstance(value["checks"], list):
        raise ValueError("Part 12 evidence requires a deployment profile and checks")
    eligible = set(ids) - set(PRE) - set(FINAL) - set(NOT_APPLICABLE)
    rows = {}
    for entry in value["checks"]:
        if not isinstance(entry, dict) or set(entry) != {"id", "status", "reason", "evidence"}:
            raise ValueError("Invalid Part 12 evidence check")
        row = entry["id"]
        if not isinstance(row, str) or row not in eligible or row in rows:
            raise ValueError("Unknown, reserved or duplicate Part 12 evidence ID")
        if entry["status"] not in ("PASS", "FAIL", "N/A") or not evidence_text(entry["reason"], 1024):
            raise ValueError(f"Part 12 evidence for {row} requires a verdict and reason")
        references = entry["evidence"]
        if not isinstance(references, list) or not 1 <= len(references) <= 8 or not all(
            evidence_text(ref, 512) for ref in references
        ):
            raise ValueError(f"Part 12 evidence for {row} requires test or review references")
        rows[row] = entry
    return {"sha256": sha(data), "profile": value["profile"]}, rows


def report(identity, ids, run, hashes, qualification=None, final=False, diagnostic=False):
    evidence_header, evidence_rows = qualification or (None, {})
    checks = []
    for row in ids:
        if row in NOT_APPLICABLE:
            status, evidence, reason = "N/A", [], NOT_APPLICABLE[row]
        elif row == "REL-03" and diagnostic:
            status, evidence, reason = "UNKNOWN", [], "Tag alignment is checked in the release run."
        elif row in PRE:
            status, evidence, reason = "PASS", [PRE[row], run], None
        elif row in FINAL:
            status, evidence, reason = ("PASS" if final else "PENDING_FINAL"), [FINAL[row], run], None
        elif row in evidence_rows:
            checks.append(evidence_rows[row])
            continue
        else:
            status, evidence, reason = "UNKNOWN", [], "No candidate-specific Gryphon qualification evidence is available."
        checks.append(dict(id=row, status=status, evidence=evidence, reason=reason))
    result = dict(identity, catalog_repository=CATALOG_REPOSITORY, catalog_path=CATALOG_PATH,
                  checks=checks, asset_sha256=hashes)
    if evidence_header is not None:
        result["external_evidence"] = evidence_header
    return result


def require_ready(value):
    failed = [row["id"] for row in value["checks"] if row["status"] == "FAIL"]
    missing = [row["id"] for row in value["checks"] if row["status"] == "UNKNOWN"]
    problems = [f"{status}: {', '.join(rows)}" for status, rows in (("FAIL", failed), ("UNKNOWN", missing)) if rows]
    if problems:
        raise ValueError("Gryphon qualification blocked by " + "; ".join(problems))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase", choices=("lint", "pre", "verify", "final"))
    p.add_argument("--docs", type=Path, required=True)
    p.add_argument("--assets", type=Path)
    p.add_argument("--revision", default=os.environ.get("GITHUB_SHA"))
    p.add_argument("--tag")
    p.add_argument("--pre-report", type=Path)
    p.add_argument("--report", type=Path)
    p.add_argument("--evidence", type=Path, help=f"Optional candidate-bound evidence (default: {EVIDENCE_FILE} in --assets)")
    p.add_argument("--diagnostic", action="store_true")
    args = p.parse_args()
    ids = catalog_ids(args.docs)
    if args.phase == "lint":
        print(f"Pinned Part 12 catalog validated: {len(ids)} active IDs")
        return
    if not re.fullmatch(r"gryphon-v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", args.tag or ""):
        raise ValueError("Exact Gryphon release tag required")
    if not re.fullmatch(r"[a-f0-9]{40}", args.revision or ""):
        raise ValueError("Exact Gryphon source revision required")
    run_id = os.environ["GITHUB_RUN_ID"]
    run_attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    run = f"https://github.com/psewdon1m-exocortex/gryphon/actions/runs/{run_id}/attempts/{run_attempt}"
    hashes = asset_hashes(args.assets, UNSIGNED)
    identity = dict(schema_version=1, service="gryphon", revision=args.revision, release_tag=args.tag,
                    catalog_revision=CATALOG_REVISION, catalog_sha256=CATALOG_SHA256, asset_sha256=hashes)
    evidence_path = args.evidence or args.assets / EVIDENCE_FILE
    evidence = load_evidence(evidence_path, identity, ids) if args.evidence or evidence_path.exists() else None
    pre = report(identity, ids, run, hashes, evidence, diagnostic=args.diagnostic)
    if args.phase == "pre":
        args.report.write_text(json.dumps(pre, indent=2) + "\n", encoding="utf-8")
        if args.diagnostic:
            gaps = sum(row["status"] in ("FAIL", "UNKNOWN") for row in pre["checks"])
            print(f"Candidate diagnostic completed. Blocking qualification IDs: {gaps}.")
            return
    elif json.loads(args.pre_report.read_bytes()) != pre:
        raise ValueError("Current candidate differs from the exact pre-signing report")
    require_ready(pre)
    if args.phase == "final":
        final = report(identity, ids, run, hashes | asset_hashes(args.assets, SIGNATURES), evidence, final=True)
        args.report.write_text(json.dumps(final, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
