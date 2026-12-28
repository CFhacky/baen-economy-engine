"""Read-only staging check for privately recovered campaign source files.

Raw recovery schemas may vary. An operator's separately prepared acceptance
manifest supplies explicit field fragments and identifies their source read.
No files are imported, no original source text is returned, and no economic
or research scenario is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat

from .campaign_intake import assemble_intake, preflight, PACKET_OPTIONAL

SCHEMA = "tnp.economy.recovery-acceptance/1"
RECOVERY_FILES = frozenset({
    "SOURCE_MANIFEST.json", "FINANCIAL_STATE.json", "BIOLOGICAL_COHORTS.json",
    "MATERIAL_INVENTORY.json", "PROCUREMENT_REGISTER.json",
    "MANUFACTURING_RECIPES.json", "RESEARCH_STATE.json", "GM_CHECKPOINT_MAP.json",
})
CHECKPOINT_FIELDS = {"universe", "lane", "checkpoint_id", "campaign_date",
                     "scope", "opening_period", "gm_clock"}
FRAGMENT_FIELDS = {"field", "value", "source_role", "source_sha256",
                   "origin_file", "checkpoint"}
MAX_JSON_BYTES = 32 * 1024 * 1024
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DOS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)", re.IGNORECASE)


def _duplicates(pairs):
    result = {}
    for k, value in pairs:
        if k in result:
            raise ValueError("Duplicate JSON key")
        result[k] = value
    return result


def _reject_number(_):
    raise ValueError("Use finite decimal strings, not JSON floating point")


def _decode(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_duplicates,
                      parse_float=_reject_number, parse_constant=_reject_number)


def _read_json(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("Recovery JSON size limit exceeded")
    return raw, _decode(raw)


def _sha(value):
    return type(value) is str and _SHA256.fullmatch(value) is not None


def _checkpoint(value):
    return (type(value) is dict and set(value) == CHECKPOINT_FIELDS
            and all(type(value[k]) is str and value[k].strip()
                    for k in CHECKPOINT_FIELDS - {"opening_period", "gm_clock"})
            and all(type(value[k]) is int and value[k] >= 0
                    for k in {"opening_period", "gm_clock"}))


def _checkpoint_equal(value, expected):
    return _checkpoint(value) and _checkpoint(expected) and value == expected


def _path(root, relative):
    # Source references must be vault relative, not original Windows paths.
    # Reject links and Windows junctions, parent traversal, devices/ADS and
    # nonportable separators. Case/drive remapping belongs to the operator.
    if type(relative) is not str or not relative:
        raise ValueError("Invalid relative path")
    parts = relative.split("/")
    if any(not p or p in {".", ".."} or any(c in '\\:<>|?*"' or ord(c)<32 for c in p)
           or p.rstrip(". ") != p or _DOS_DEVICE.fullmatch(p.split(".",1)[0])
           for p in parts):
        raise ValueError("Unsafe relative path")
    path = root
    for component in parts:
        path /= component
        try:
            meta = path.lstat()
        except FileNotFoundError:
            # Missing paths are reported as missing by the caller.
            continue
        if (stat.S_ISLNK(meta.st_mode)
            or getattr(meta,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024)):
            raise ValueError("Linked recovery path")
        if not path.resolve().is_relative_to(root):
            raise ValueError("Recovery path escapes private directory")
    return path


def _regular(path):
    if not path.is_file():
        raise FileNotFoundError("Recovery evidence is not a regular file")
    return path


def _hash_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_recovery(directory, manifest, *, trusted):
    """Prove package integrity and exercise only the existing opening gate.

    The trusted checkpoint and read receipts must be prepared independently;
    the recovery package cannot grant that authority to itself. A passing
    result is neither a completeness claim about raw documents nor permission
    to post a transaction or run an optional engine.
    """
    root = Path(directory).resolve()
    issues = []

    def issue(path, code, message):
        issues.append(dict(path=path, code=code, message=message))

    result = dict(schema="tnp.economy.recovery-acceptance-report/1",
                  status="BLOCKED", opening_ready=False, issues=issues,
                  future_simulation_validated=False, canonical=False,
                  writes=0, campaign_time_advanced=False, dice_rolled=0,
                  verified_recovered_files=0, verified_source_roles=0,
                  retained_not_mapped=[], optional_payloads_unvalidated=[])
    if (type(trusted) is not dict or set(trusted) != {"checkpoint","prepared_sources"}
        or not _checkpoint(trusted.get("checkpoint"))
        or type(trusted.get("prepared_sources")) is not dict
        or not trusted["prepared_sources"]
        or not all(type(k) is str and k and _sha(v)
                   for k,v in trusted["prepared_sources"].items())):
        issue("trusted", "TRUSTED", "Independent checkpoint and prepared source read hashes required")
        return result
    if (type(manifest) is not dict
        or set(manifest) != {"schema","checkpoint","files","source_files","fragments"}
        or manifest.get("schema") != SCHEMA):
        issue("manifest", "SCHEMA", "Explicit recovery acceptance manifest required")
        return result

    cp = trusted["checkpoint"]
    sources = trusted["prepared_sources"]
    if not _checkpoint_equal(manifest["checkpoint"],cp):
        issue("manifest.checkpoint","CHECKPOINT","Manifest checkpoint differs from selected authoritative opening")

    files = manifest["files"]
    if type(files) is not dict or set(files) != RECOVERY_FILES:
        issue("manifest.files","FILES","A hash for every named recovered JSON is required")
        files = files if type(files) is dict else {}
    for name in sorted(RECOVERY_FILES):
        if not _sha(files.get(name)):
            issue(name,"FILE_HASH","Recovered file digest missing or invalid")
            continue
        try:
            path = _path(root, name)
            data, _ = _read_json(_regular(path))
        except OSError:
            issue(name,"FILE","Recovered file missing or unavailable")
            continue
        except (ValueError, RecursionError, RuntimeError):
            issue(name,"JSON","Recovered file is not strict, unlinked exact-decimal JSON")
            continue
        if hashlib.sha256(data).hexdigest() != files[name]:
            issue(name,"FILE_HASH","Recovered file differs from staged digest")
        else:
            result["verified_recovered_files"] += 1

    source_files = manifest["source_files"]
    if type(source_files) is not dict or set(source_files) != set(sources):
        issue("manifest.source_files","SOURCE","All independently prepared source roles require a local source copy")
        source_files = source_files if type(source_files) is dict else {}
    for index, (role, sha) in enumerate(sorted(sources.items())):
        label = f"manifest.source_files[{index}]"
        try:
            path = _path(root, source_files.get(role))
            if not path.is_relative_to(root/"sources"):
                raise ValueError("Source copy must be in sources/")
        except (ValueError, OSError, RuntimeError):
            issue(label,"SOURCE_PATH","Safe unlinked source copy under sources/ required")
            continue
        try:
            actual = _hash_file(_regular(path))
        except OSError:
            issue(label,"SOURCE_FILE","Prepared source copy missing or unavailable")
            continue
        if actual != sha:
            issue(label,"SOURCE_HASH","Source copy differs from independently prepared receipt")
        else:
            result["verified_source_roles"] += 1

    raw = manifest["fragments"]
    if type(raw) is not list or not 1 <= len(raw) <= 500:
        issue("manifest.fragments","ASSEMBLY","One to 500 explicitly transcribed sections required")
        return result
    fragments = []
    used = set()
    for i, f in enumerate(raw):
        path = f"manifest.fragments[{i}]"
        if type(f) is not dict or set(f) != FRAGMENT_FIELDS:
            issue(path,"ASSEMBLY","Invalid recovery fragment envelope")
            continue
        if not _checkpoint_equal(f["checkpoint"],cp):
            issue(path,"CHECKPOINT","Fragment belongs to a different checkpoint or lane")
        name = f["origin_file"]
        if type(name) is not str or name not in RECOVERY_FILES:
            issue(path,"SOURCE","Fragment must identify a recovered data file")
        else:
            used.add(name)
        fragments.append({k:f[k] for k in FRAGMENT_FIELDS-{"origin_file","checkpoint"}})
    result["retained_not_mapped"] = sorted(RECOVERY_FILES-used)

    # Don't read or transcribe unverified data into an opening after any
    # integrity or scope failure. Unknown values are left visible downstream.
    if issues:
        return result
    try:
        candidate = assemble_intake(fragments, allowed_sources=sources)
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
        issue("manifest.fragments","ASSEMBLY","Sections duplicate, conflict or lack independent source evidence")
        return result
    m = candidate["packet"]["materials"]
    scope_fields = [(m,"scope","scope"), (m,"opening_period","opening_period"),
                    (candidate["gm_opening"],"clock","gm_clock")]
    if any(key in row and (type(row[key]) is not type(cp[target])
                          or row[key] != cp[target]) for row,key,target in scope_fields):
        issue("packet.materials","CHECKPOINT","Assembled scope, period or GM clock conflicts with selected checkpoint")
        return result
    optional = set(candidate["packet"]) & PACKET_OPTIONAL
    result["optional_payloads_unvalidated"] = sorted(optional)
    try:
        checked = preflight(candidate, allowed_sources=sources)
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError, AttributeError):
        issue("packet","RECONCILIATION","Invalid assembled opening")
        return result
    issues.extend(checked["issues"])
    result["opening_ready"] = checked["opening_ready"]
    result["status"] = checked["status"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--manifest", type=Path, required=True,
                        help="operator-prepared recovery staging manifest")
    parser.add_argument("--trusted", type=Path, required=True,
                        help="independently prepared source-role hashes and selected checkpoint")
    args = parser.parse_args()
    try:
        _, manifest = _read_json(args.manifest)
        _, trusted = _read_json(args.trusted)
        result = check_recovery(args.directory,manifest,trusted=trusted)
    except (OSError, ValueError, RecursionError, RuntimeError):
        # Do not print a malformed raw record or private path.
        result = dict(status="BLOCKED", opening_ready=False,
                      issues=[dict(path="input", code="JSON", message="Input manifest unreadable or invalid")],
                      future_simulation_validated=False, canonical=False,
                      writes=0, campaign_time_advanced=False, dice_rolled=0)
    print(json.dumps(result,indent=2,ensure_ascii=True,allow_nan=False))
    return 0 if result["opening_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
