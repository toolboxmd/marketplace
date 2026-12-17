#!/usr/bin/env python3
"""Self-contained Marketplace version preparation and release checks.

Decouples Marketplace CI, promotion, and release scripts from the generated
`cursor/agentsmd/` tree while preserving `.version-policy.json` invariants.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
ENTRY_RE = re.compile(
    r"^## \[(?P<version>[^]]+)\] - (?P<date>\d{4}-\d{2}-\d{2})$", re.MULTILINE
)
CHANGELOG_PATH = "CHANGELOG.md"
POLICY_PATH = ".version-policy.json"


class VersionError(RuntimeError):
    """A Marketplace version transition or release check failed."""


def _parse_semver(text: str, *, label: str = "version") -> tuple[int, int, int]:
    value = text.strip()
    match = SEMVER_RE.fullmatch(value)
    if not match:
        raise VersionError(f"invalid {label}: {value!r}")
    return tuple(int(part) for part in match.groups())


def _format_semver(version: tuple[int, int, int]) -> str:
    return f"{version[0]}.{version[1]}.{version[2]}"


def _transition_impact(
    base: tuple[int, int, int], target: tuple[int, int, int]
) -> str | None:
    if target == (base[0], base[1], base[2] + 1):
        return "patch"
    if target == (base[0], base[1] + 1, 0):
        return "minor"
    if target == (base[0] + 1, 0, 0):
        return "major"
    return None


def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
    )
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise VersionError(f"git {' '.join(args)} failed: {detail}")
    return result


def _load_policy(root: Path) -> dict:
    path = root / POLICY_PATH
    try:
        policy = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise VersionError(f"cannot read {POLICY_PATH}: {error}") from error
    if not isinstance(policy, dict) or policy.get("schema") != 1:
        raise VersionError(f"unsupported {POLICY_PATH} schema")
    version_source = policy.get("versionSource")
    tag_pattern = policy.get("tagPattern")
    mirrors = policy.get("mirrors", [])
    if not isinstance(version_source, str) or not version_source:
        raise VersionError(f"{POLICY_PATH} missing versionSource")
    if not isinstance(tag_pattern, str) or "{version}" not in tag_pattern:
        raise VersionError(f"{POLICY_PATH} invalid tagPattern")
    if mirrors:
        raise VersionError(
            "marketplace_version.py supports only empty mirrors in .version-policy.json"
        )
    return policy


def _tag_for(policy: dict, version: str) -> str:
    return policy["tagPattern"].replace("{version}", version)


def _tag_regex(policy: dict) -> re.Pattern[str]:
    pattern = policy["tagPattern"]
    prefix, suffix = pattern.split("{version}", 1)
    return re.compile(
        rf"^{re.escape(prefix)}(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*){re.escape(suffix)}$"
    )


def _list_version_tags(
    root: Path, policy: dict
) -> list[tuple[tuple[int, int, int], str, str, str]]:
    """Return sorted (semver, tag_name, object_type, commit_sha) tuples in one git call."""
    regex = _tag_regex(policy)
    output = _git(
        root,
        "for-each-ref",
        "--format=%(refname:short)\t%(objecttype)\t%(objectname)\t%(*objectname)",
        "refs/tags",
    ).stdout
    tags: list[tuple[tuple[int, int, int], str, str, str]] = []
    for line in output.splitlines():
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        name, obj_type, obj_sha, peeled_sha = parts
        match = regex.fullmatch(name)
        if not match:
            continue
        version = tuple(int(part) for part in match.groups())
        commit_sha = peeled_sha if obj_type == "tag" else obj_sha
        tags.append((version, name, obj_type, commit_sha))
    tags.sort(key=lambda item: item[0])
    return tags


def _changed_files(root: Path) -> list[str]:
    output = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    tokens = output.split("\0")
    changed: list[str] = []
    index = 0
    while index < len(tokens):
        entry = tokens[index]
        index += 1
        if not entry:
            continue
        status = entry[:2]
        path = entry[3:]
        changed.append(path)
        if "R" in status or "C" in status:
            if index < len(tokens):
                changed.append(tokens[index])
                index += 1
    return sorted(set(changed))


def _changelog_entry(text: str, version: str) -> tuple[str, str] | None:
    matches = list(ENTRY_RE.finditer(text))
    for index, match in enumerate(matches):
        if match.group("version") != version:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        return match.group("date"), text[match.start() : end].rstrip() + "\n"
    return None


def _update_changelog(text: str, *, version: str, reason: str) -> str:
    clean_reason = " ".join(reason.split()).strip()
    if not clean_reason:
        raise VersionError("reason must not be empty")
    today = dt.date.today().isoformat()
    category = "Changed"
    bullet = f"- {clean_reason}"

    existing = _changelog_entry(text, version)
    if existing is not None:
        if bullet in existing[1]:
            return text
        heading = f"## [{version}] - {existing[0]}"
        section_start = text.index(heading)
        next_match = ENTRY_RE.search(text, section_start + len(heading))
        section_end = next_match.start() if next_match else len(text)
        section = text[section_start:section_end].rstrip()
        category_heading = f"### {category}"
        if category_heading in section:
            insert_at = section.index(category_heading) + len(category_heading)
            section = section[:insert_at] + f"\n\n{bullet}" + section[insert_at:]
        else:
            section += f"\n\n{category_heading}\n\n{bullet}"
        suffix = "\n\n" if next_match else "\n"
        return (
            text[:section_start] + section + suffix + text[section_end:].lstrip("\n")
        )

    block = f"## [{version}] - {today}\n\n### {category}\n\n{bullet}\n"
    first = ENTRY_RE.search(text)
    if first:
        return (
            text[: first.start()].rstrip()
            + "\n\n"
            + block
            + "\n"
            + text[first.start() :].lstrip()
        )
    return text.rstrip() + "\n\n" + block


def _atomic_write(root: Path, updates: dict[Path, str]) -> None:
    with tempfile.TemporaryDirectory(prefix=".version-", dir=root) as tmp:
        stage = Path(tmp)
        staged: list[tuple[Path, Path]] = []
        for idx, (dest, content) in enumerate(updates.items()):
            temp_file = stage / f"file-{idx}"
            temp_file.write_text(content, encoding="utf-8")
            staged.append((temp_file, dest))
        for temp_file, dest in staged:
            os.replace(temp_file, dest)


def prepare_patch(root: Path, reason: str, *, dry_run: bool = False) -> dict:
    """Prepare one idempotent patch transition and matching CHANGELOG.md entry."""
    root = root.resolve()
    policy = _load_policy(root)
    version_source = policy["versionSource"]
    version_path = root / version_source
    try:
        current = _parse_semver(
            version_path.read_text(encoding="utf-8"), label=version_source
        )
    except OSError as error:
        raise VersionError(f"cannot read {version_source}: {error}") from error

    head_show = _git(root, "show", f"HEAD:{version_source}", check=False)
    if head_show.returncode:
        raise VersionError("canonical version is not committed")
    head_version = _parse_semver(head_show.stdout, label=f"HEAD {version_source}")

    managed = {version_source, CHANGELOG_PATH}
    changed = _changed_files(root)
    content_changes = sorted(set(changed) - managed)
    if not content_changes:
        current_tag = _tag_for(policy, _format_semver(current))
        tag_res = _git(root, "rev-parse", "--verify", f"refs/tags/{current_tag}^{{commit}}", check=False)
        head_sha = _git(root, "rev-parse", "HEAD").stdout.strip()
        if tag_res.returncode == 0 and tag_res.stdout.strip() != head_sha:
            since = _git(root, "diff", "--name-only", f"{current_tag}..HEAD").stdout.splitlines()
            content_changes = sorted(set(since) - managed)
    if not content_changes:
        raise VersionError("no deliverable content change exists to version")

    if current == head_version:
        target = (current[0], current[1], current[2] + 1)
    else:
        pending_impact = _transition_impact(head_version, current)
        if pending_impact is None:
            raise VersionError("working VERSION is not one valid transition from HEAD")
        target = current

    target_text = _format_semver(target)
    target_tag = _tag_for(policy, target_text)
    existing_tag = _git(root, "rev-parse", "--verify", f"refs/tags/{target_tag}", check=False)
    if existing_tag.returncode == 0:
        raise VersionError(f"target version is already used by {target_tag}")

    changelog_path = root / CHANGELOG_PATH
    try:
        changelog_text = changelog_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        changelog_text = "# Changelog\n"
    updated_changelog = _update_changelog(
        changelog_text, version=target_text, reason=reason
    )

    if not dry_run:
        _atomic_write(
            root,
            {
                version_path: f"{target_text}\n",
                changelog_path: updated_changelog,
            },
        )
    return {
        "schema": 1,
        "command": "prepare",
        "ok": True,
        "dryRun": dry_run,
        "impact": "patch",
        "version": {"before": _format_semver(current), "after": target_text},
        "reason": " ".join(reason.split()),
        "contentChanges": content_changes,
    }


def release_check(root: Path, *, sha: str | None = None) -> dict:
    """Validate clean tree, canonical VERSION, CHANGELOG entry, and SemVer tag continuity."""
    root = root.resolve()
    policy = _load_policy(root)
    version_source = policy["versionSource"]
    changed = _changed_files(root)
    if changed:
        raise VersionError("release-check requires a clean working tree")

    head = _git(root, "rev-parse", "HEAD").stdout.strip()
    if sha:
        resolved = _git(root, "rev-parse", f"{sha}^{{commit}}", check=False)
        if resolved.returncode:
            raise VersionError(f"release SHA does not resolve to a commit: {sha}")
        if resolved.stdout.strip() != head:
            raise VersionError("proposed distribution SHA is not exact HEAD")

    try:
        current = _parse_semver(
            (root / version_source).read_text(encoding="utf-8"), label=version_source
        )
    except OSError as error:
        raise VersionError(f"cannot read {version_source}: {error}") from error
    head_show = _git(root, "show", f"HEAD:{version_source}", check=False)
    if head_show.returncode:
        raise VersionError("HEAD has no canonical version file")
    head_version = _parse_semver(head_show.stdout, label=f"HEAD {version_source}")
    if current != head_version:
        raise VersionError("HEAD does not contain the declared working-tree version")

    current_text = _format_semver(current)
    changelog_path = root / CHANGELOG_PATH
    try:
        entry = _changelog_entry(changelog_path.read_text(encoding="utf-8"), current_text)
    except FileNotFoundError:
        entry = None
    if entry is None:
        raise VersionError(f"CHANGELOG.md has no entry for {current_text}")
    entry_date, notes = entry

    expected_tag = _tag_for(policy, current_text)
    tags = _list_version_tags(root, policy)
    tag_exists = False
    tag_sha: str | None = None
    prior_tags: list[tuple[tuple[int, int, int], str]] = []
    for version, name, obj_type, commit_sha in tags:
        if version > current:
            raise VersionError(f"a newer repository version tag already exists: {name}")
        if version == current:
            if commit_sha != head:
                raise VersionError(
                    f"{name} already references different content ({commit_sha})"
                )
            if name == expected_tag:
                if obj_type != "tag":
                    raise VersionError(f"{expected_tag} exists but is not an annotated tag")
                tag_exists = True
                tag_sha = commit_sha
        else:
            prior_tags.append((version, name))

    if prior_tags and _transition_impact(prior_tags[-1][0], current) is None:
        raise VersionError(
            "declared version skips the next valid transition from the latest prior tag "
            f"({prior_tags[-1][1]} -> {expected_tag})"
        )

    return {
        "schema": 1,
        "command": "release-check",
        "ok": True,
        "version": current_text,
        "sha": head,
        "tag": expected_tag,
        "tagExists": tag_exists,
        "tagSha": tag_sha,
        "changelogDate": entry_date,
        "changelogEntry": notes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prep = subparsers.add_parser("prepare")
    prep.add_argument("impact", choices=("patch",))
    prep.add_argument("--reason", required=True)
    prep.add_argument("--dry-run", action="store_true")
    prep.add_argument("--root", type=Path, default=Path.cwd())

    check = subparsers.add_parser("release-check")
    check.add_argument("--sha")
    check.add_argument("--root", type=Path, default=Path.cwd())

    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            result = prepare_patch(args.root, args.reason, dry_run=args.dry_run)
        else:
            result = release_check(args.root, sha=args.sha)
    except (VersionError, OSError, ValueError) as error:
        print(f"version check failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
