#!/usr/bin/env python3
"""Ingest one released Project Record into accepted Marketplace state."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Iterator

from render_catalog import MARKETPLACE_HOSTS, published_documents

ROOT = Path(__file__).resolve().parents[1]
RECORD_PATH = ".toolboxmd/project.json"
SCHEMA_ID = (
    "https://raw.githubusercontent.com/toolboxmd/marketplace/"
    "v0.3.0/schemas/project-record-v1.schema.json"
)
PROJECT_KEYS = {"$schema", "id", "kind", "outcome", "factSources"}
JSON_DELIVERY_HOSTS = frozenset((*MARKETPLACE_HOSTS, "package"))
FACT_SOURCE_KEYS = {
    "version",
    "delivery",
    "skills",
    "documentation",
    "requirements",
    "proof",
}
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
PROJECT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class IngestionError(RuntimeError):
    """The candidate release cannot become accepted Marketplace state."""


def _git(source: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(source), *args],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise IngestionError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout.strip()


def _safe_path(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise IngestionError("Project Record paths must be non-empty strings")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value:
        raise IngestionError(f"Project Record path escapes the release tree: {value}")
    return value


def _json_bytes(data: dict) -> bytes:
    return (json.dumps(data, indent=2) + "\n").encode("utf-8")


def _read_tree_bytes(source: Path, commit: str, relative_path: str) -> bytes:
    path = _safe_path(relative_path)
    result = subprocess.run(
        ["git", "-C", str(source), "show", f"{commit}:{path}"],
        capture_output=True,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise IngestionError(f"missing released file {path}: {detail}")
    return result.stdout


def _read_tree_json(source: Path, commit: str, relative_path: str) -> dict:
    raw = _read_tree_bytes(source, commit, relative_path)
    return _parse_json_object(raw, relative_path)


def _parse_json_object(raw: bytes, relative_path: str) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise IngestionError(f"malformed JSON in {relative_path}: {error}") from error
    if not isinstance(value, dict):
        raise IngestionError(f"expected a JSON object in {relative_path}")
    return value


def _tree_blobs(source: Path, commit: str) -> dict[str, tuple[str, str]]:
    """Map every path in commit's tree to (mode, blob_sha) in one git call."""
    result = subprocess.run(
        ["git", "-C", str(source), "ls-tree", "-r", "-z", commit],
        capture_output=True,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise IngestionError(f"git ls-tree failed for {commit}: {detail}")
    blobs: dict[str, tuple[str, str]] = {}
    for entry in result.stdout.split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode_text, kind, obj_sha = meta.decode("ascii").split(" ", 2)
        if kind == "blob":
            blobs[raw_path.decode("utf-8", errors="strict")] = (mode_text, obj_sha)
    return blobs


def _read_blobs_batch(
    source: Path,
    object_ids: list[str],
) -> dict[str, bytes]:
    """Read multiple Git blob objects in a single `git cat-file --batch` call."""
    if not object_ids:
        return {}
    unique_ids = list(dict.fromkeys(object_ids))
    result = subprocess.run(
        ["git", "-C", str(source), "cat-file", "--batch"],
        input=("\n".join(unique_ids) + "\n").encode("ascii"),
        capture_output=True,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise IngestionError(f"git cat-file --batch failed: {detail}")
    data = result.stdout
    pos = 0
    contents: dict[str, bytes] = {}
    for oid in unique_ids:
        nl = data.index(b"\n", pos)
        header = data[pos:nl].decode("ascii")
        pos = nl + 1
        parts = header.split()
        if len(parts) < 3 or parts[1] == "missing":
            raise IngestionError(f"missing released object {oid}")
        size = int(parts[2])
        contents[oid] = data[pos : pos + size]
        pos += size + 1  # trailing newline after each object payload
    return contents


def _path_list(value: object, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise IngestionError(f"factSources.{field} must be a non-empty list")
    paths = [_safe_path(item) for item in value]
    if len(paths) != len(set(paths)):
        raise IngestionError(f"factSources.{field} contains duplicate paths")
    return paths


def _validate_record(record: dict, project_id: str) -> dict:
    if set(record) != PROJECT_KEYS:
        raise IngestionError(
            "Project Record must contain only $schema, id, kind, outcome, and factSources"
        )
    if record["$schema"] != SCHEMA_ID:
        raise IngestionError(f"unsupported Project Record schema: {record['$schema']}")
    if record["id"] != project_id:
        raise IngestionError(
            f"Project Record id {record['id']!r} does not match {project_id!r}"
        )
    if not PROJECT_ID_RE.fullmatch(project_id):
        raise IngestionError(f"invalid Project id: {project_id!r}")
    if record["kind"] != "agent-module":
        raise IngestionError(f"unsupported Project kind: {record['kind']!r}")
    if not isinstance(record["outcome"], str) or not record["outcome"].strip():
        raise IngestionError("Project Record outcome must be a non-empty string")

    sources = record["factSources"]
    if not isinstance(sources, dict):
        raise IngestionError("factSources must be an object")
    if set(sources) - FACT_SOURCE_KEYS:
        raise IngestionError("factSources contains unsupported fields")
    if not {"version", "delivery", "documentation"} <= set(sources):
        raise IngestionError(
            "factSources must contain version, delivery, and documentation"
        )
    _safe_path(sources["version"])
    delivery = sources["delivery"]
    if not isinstance(delivery, dict) or not delivery:
        raise IngestionError("factSources.delivery must be a non-empty object")
    for host, path in delivery.items():
        if not isinstance(host, str) or not host:
            raise IngestionError("delivery host names must be non-empty strings")
        _safe_path(path)
    for field in ("skills", "documentation", "requirements", "proof"):
        if field in sources:
            _path_list(sources[field], field)
    return sources


def _resolve_commit(source: Path, release: str) -> str:
    commit = _git(source, "rev-parse", "--verify", f"refs/tags/{release}^{{commit}}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise IngestionError(f"release did not resolve to a full commit: {release}")
    return commit


def _load_candidate_with_tree(
    source: Path,
    project_id: str,
    release: str,
) -> tuple[dict, str, str, dict[str, tuple[str, str]], dict[str, bytes]]:
    commit = _resolve_commit(source, release)
    tree = _tree_blobs(source, commit)

    if RECORD_PATH not in tree:
        raise IngestionError(f"missing released file {RECORD_PATH}")
    record_bytes = _read_blobs_batch(source, [tree[RECORD_PATH][1]])[tree[RECORD_PATH][1]]
    record = _parse_json_object(record_bytes, RECORD_PATH)
    sources = _validate_record(record, project_id)

    version_path = _safe_path(sources["version"])
    if version_path not in tree:
        raise IngestionError(f"missing released file {version_path}")

    json_delivery_paths: list[tuple[str, str]] = []
    for host, path in sources["delivery"].items():
        safe = _safe_path(path)
        if host in JSON_DELIVERY_HOSTS:
            if safe not in tree:
                raise IngestionError(f"missing released file {safe}")
            json_delivery_paths.append((host, safe))
        else:
            prefix = safe.rstrip("/") + "/"
            if safe not in tree and not any(
                tree_path.startswith(prefix) for tree_path in tree
            ):
                raise IngestionError(f"missing released file {safe}")

    for field in ("skills", "documentation", "requirements", "proof"):
        for path in sources.get(field, []):
            safe = _safe_path(path)
            if safe not in tree:
                raise IngestionError(f"missing released file {safe}")

    needed_oids = [tree[version_path][1]] + [
        tree[path][1] for _, path in json_delivery_paths
    ]
    blobs = _read_blobs_batch(source, needed_oids)
    blobs[tree[RECORD_PATH][1]] = record_bytes

    try:
        version = blobs[tree[version_path][1]].decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise IngestionError(f"version source is not UTF-8: {version_path}") from error
    if not VERSION_RE.fullmatch(version):
        raise IngestionError(f"invalid released version: {version!r}")
    if release != f"v{version}":
        raise IngestionError(
            f"release ref {release!r} does not match version source {version!r}"
        )

    for host, path in json_delivery_paths:
        manifest = _parse_json_object(blobs[tree[path][1]], path)
        name = manifest.get("name")
        valid_name = name == project_id or (
            host == "package" and isinstance(name, str)
            and re.fullmatch(r"@[a-z0-9][a-z0-9._-]*/" + re.escape(project_id), name)
        )
        if not valid_name:
            raise IngestionError(f"delivery identity mismatch in {path}")
        if manifest.get("version") != version:
            raise IngestionError(f"delivery version mismatch in {path}")

    digest = hashlib.sha256(record_bytes).hexdigest()
    return record, commit, digest, tree, blobs


def _load_candidate(
    source: Path,
    project_id: str,
    release: str,
) -> tuple[dict, str, str]:
    record, commit, digest, _, _ = _load_candidate_with_tree(source, project_id, release)
    return record, commit, digest


@contextlib.contextmanager
def _release_source(github: str, supplied: Path | None) -> Iterator[Path]:
    if supplied is not None:
        yield supplied.resolve()
        return
    with tempfile.TemporaryDirectory(prefix="toolboxmd-project-") as tmp:
        source = Path(tmp) / "source"
        result = subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                "--filter=blob:none",
                "--no-checkout",
                f"https://github.com/{github}.git",
                str(source),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode:
            raise IngestionError(result.stderr.strip() or "git clone failed")
        yield source


def _accepted_outputs(catalog: dict) -> dict[str, bytes]:
    outputs = {"catalog.json": _json_bytes(catalog)}
    outputs.update(
        {
            path: _json_bytes(document)
            for path, document in published_documents(catalog).items()
        }
    )
    return outputs


def _write_outputs(root: Path, outputs: dict[str, bytes]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ingest-", dir=root) as tmp:
        stage = Path(tmp)
        for relative_path, content in outputs.items():
            destination = stage / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
        for relative_path in outputs:
            destination = root / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / relative_path, destination)


def ingest(
    marketplace_root: Path,
    project_id: str,
    release: str,
    supplied_source: Path | None,
) -> dict:
    catalog_path = marketplace_root / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    matches = [item for item in catalog.get("plugins", []) if item.get("name") == project_id]
    if len(matches) != 1:
        raise IngestionError(f"Project is not uniquely curated: {project_id}")
    current = matches[0]
    github = current.get("github")
    if not isinstance(github, str) or not github:
        raise IngestionError(f"curated Project has no GitHub source: {project_id}")

    with _release_source(github, supplied_source) as source:
        record, commit, digest = _load_candidate(source, project_id, release)

    entry = next(item for item in catalog["plugins"] if item["name"] == project_id)
    entry["description"] = record["outcome"].strip()
    entry["kind"] = record["kind"]
    entry["release"] = release
    entry["sha"] = commit
    hosts = [host for host in MARKETPLACE_HOSTS if host in record["factSources"]["delivery"]]
    if not hosts:
        raise IngestionError("Project has no supported marketplace delivery host")
    if hosts == list(MARKETPLACE_HOSTS):
        entry.pop("hosts", None)
    else:
        entry["hosts"] = hosts
    entry["projectRecord"] = {"path": RECORD_PATH, "sha256": digest}
    _write_outputs(marketplace_root, _accepted_outputs(catalog))
    return {
        "project": project_id,
        "release": release,
        "commit": commit,
        "recordSha256": digest,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", help="Curated Project id from catalog.json")
    parser.add_argument("release", help="Exact immutable release tag")
    parser.add_argument(
        "--source",
        type=Path,
        help="Local Git source for deterministic acceptance; defaults to curated GitHub",
    )
    parser.add_argument(
        "--marketplace-root",
        type=Path,
        default=ROOT,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()
    try:
        result = ingest(
            args.marketplace_root.resolve(),
            args.project,
            args.release,
            args.source,
        )
    except (IngestionError, OSError, ValueError, json.JSONDecodeError) as error:
        print(f"ingestion rejected: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
