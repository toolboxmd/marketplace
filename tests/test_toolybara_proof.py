#!/usr/bin/env python3
"""Execute once and authenticate exact promotion proof at the command seam."""
import copy
from contextlib import redirect_stderr
import io
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("toolybara_proof", ROOT / "scripts/toolybara_proof.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)
shared = adapter.shared
sys.path.insert(0, str(ROOT / "scripts"))
import marketplace_version  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, stderr=subprocess.DEVNULL).decode().strip()


class ProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._class_tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._class_tmp.cleanup)
        cls._tpl_root = Path(cls._class_tmp.name)
        cls._tpl_candidate = cls._tpl_root / "candidate"
        cls._tpl_candidate.mkdir()
        _git(cls._tpl_candidate, "init", "-q")
        _git(cls._tpl_candidate, "config", "user.name", "Tests")
        _git(cls._tpl_candidate, "config", "user.email", "tests@example.invalid")
        cls._tpl_counter = cls._tpl_root / "counter"
        cls._tpl_policy = copy.deepcopy(adapter.policy())
        command = ["/bin/sh", "-c", 'printf x >> "$1"', "_", str(cls._tpl_counter)]
        for check in cls._tpl_policy["checks"].values():
            check["argv"] = command
        (cls._tpl_candidate / ".toolboxmd").mkdir()
        (cls._tpl_candidate / adapter.POLICY_PATH).write_text(json.dumps(cls._tpl_policy))
        (cls._tpl_candidate / "catalog.json").write_text('{"version":1}')
        (cls._tpl_candidate / "toolybara").mkdir()
        (cls._tpl_candidate / "toolybara/modules.json").write_bytes((ROOT / "toolybara/modules.json").read_bytes())
        _git(cls._tpl_candidate, "add", ".")
        _git(cls._tpl_candidate, "commit", "-qm", "base candidate")
        cls._tpl_base_sha = _git(cls._tpl_candidate, "rev-parse", "HEAD")
        cls._tpl_base = cls._tpl_root / "base"
        subprocess.run(["git", "clone", "-q", str(cls._tpl_candidate), str(cls._tpl_base)], check=True)
        _git(cls._tpl_base, "config", "user.name", "Tests")
        _git(cls._tpl_base, "config", "user.email", "tests@example.invalid")
        (cls._tpl_candidate / "catalog.json").write_text('{"version":2}')
        _git(cls._tpl_candidate, "add", ".")
        _git(cls._tpl_candidate, "commit", "-qm", "test candidate")
        cls._tpl_head = _git(cls._tpl_candidate, "rev-parse", "HEAD")
        cls._tpl_source = {"release": "v9.0.0", "commit": "a" * 40, "recordSha256": "b" * 64}
        cls._tpl_expected = adapter.identity(cls._tpl_base_sha, cls._tpl_head, cls._tpl_source)
        cls._tpl_env = {
            "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "toolboxmd/marketplace",
            "GITHUB_SHA": cls._tpl_base_sha, "GITHUB_WORKFLOW_SHA": cls._tpl_base_sha,
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
            "TOOLYBARA_PROOF_ATTEMPT": "1",
            "GITHUB_WORKFLOW_REF": "toolboxmd/marketplace/.github/workflows/toolybara-reconciliation.yml@refs/heads/main",
            "ImageOS": "TestOS", "ImageVersion": "20260907.300.1",
        }
        cls._tpl_proof_dir = cls._tpl_root / "proof"
        with (
            patch.object(adapter, "policy", return_value=cls._tpl_policy),
            patch.dict(os.environ, cls._tpl_env),
        ):
            cls._tpl_receipt = adapter.record(
                cls._tpl_base, cls._tpl_candidate, cls._tpl_root / "source",
                cls._tpl_expected, cls._tpl_proof_dir,
            )
        cls._tpl_proof_bytes = (cls._tpl_proof_dir / "proof.json").read_bytes()

    def git(self, *args):
        return _git(self.candidate, *args)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "test candidate")
        return self.git("rev-parse", "HEAD")

    def _clone_mutable_repos(self):
        self.candidate = self.root / "candidate"
        self.base = self.root / "base"
        shutil.copytree(self._tpl_candidate, self.candidate)
        shutil.copytree(self._tpl_base, self.base)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self._tpl_base
        self.candidate = self._tpl_candidate
        self.base_sha = self._tpl_base_sha
        self.head = self._tpl_head
        self.counter = self._tpl_counter
        self.policy = self._tpl_policy
        self.source = self._tpl_source
        self.expected = self._tpl_expected
        self.env = dict(self._tpl_env)
        self.addCleanup(patch.stopall)
        patch.object(adapter, "policy", return_value=self.policy).start()
        patch.dict(os.environ, self.env).start()
        self.output = self.root / "proof"
        self.receipt = dict(self._tpl_receipt)

    def _seed_recorded_proof(self):
        self.output.mkdir(parents=True, exist_ok=True)
        (self.output / "proof.json").write_bytes(self._tpl_proof_bytes)

    def record(self):
        return adapter.record(self.base, self.candidate, self.root / "source", self.expected, self.output)

    def reuse(self, expected=None, digest=None):
        return adapter.reuse(self.base, self.candidate, expected or self.expected,
                             self.output / "proof.json", digest or self.receipt["sha256"])

    def test_failed_execution_reports_the_command_and_preserves_its_stderr(self):
        self._clone_mutable_repos()
        self.counter = self.root / "executions"
        self.counter.mkdir()  # The real generated check now fails on its output.
        command = ["python3", "-c", "from pathlib import Path; p=Path(" + repr(str(self.counter)) + "); p.write_text(p.read_text()+'x' if p.exists() else 'x')"]
        policy = copy.deepcopy(self._tpl_policy)
        for check in policy["checks"].values():
            check["argv"] = command
        (self.candidate / adapter.POLICY_PATH).write_text(json.dumps(policy))
        _git(self.candidate, "add", ".")
        _git(self.candidate, "commit", "-qm", "python policy")
        base_sha = _git(self.candidate, "rev-parse", "HEAD")
        shutil.rmtree(self.base)
        subprocess.run(["git", "clone", "-q", str(self.candidate), str(self.base)], check=True)
        (self.candidate / "catalog.json").write_text('{"version":3}')
        head = self.commit()
        expected = adapter.identity(base_sha, head, self.source)
        diagnostic = io.StringIO()
        with (
            patch.object(adapter, "policy", return_value=policy),
            patch.dict(os.environ, {"GITHUB_SHA": base_sha, "GITHUB_WORKFLOW_SHA": base_sha}),
            redirect_stderr(diagnostic),
            self.assertRaisesRegex(shared.ProofError, "proof command generated failed"),
        ):
            adapter.record(self.base, self.candidate, self.root / "source", expected, self.output)
        self.assertIn("IsADirectoryError", diagnostic.getvalue())
        self.assertIn("IsADirectoryError", (self.output / "generated/stderr").read_text())
        self.assertNotIn("suite", json.loads((self.output / "proof.json").read_bytes())["results"])

    def test_version_check_requires_the_published_base_anchor_before_the_next_patch(self):
        # Reproduce the rollout order: latest tag 1.3.1, merged base 1.4.0,
        # candidate 1.4.1. Publication of only the missing base tag fixes it.
        root = self.root / "version-reproduction"
        root.mkdir()
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL).decode().strip()
        git("init", "-q")
        git("config", "user.name", "Tests")
        git("config", "user.email", "tests@example.invalid")
        (root / ".version-policy.json").write_bytes((ROOT / ".version-policy.json").read_bytes())
        def commit_version(version):
            (root / "VERSION").write_text(version + "\n")
            (root / "CHANGELOG.md").write_text(f"# Changelog\n\n## [{version}] - 2026-09-12\n\n### Changed\n\n- Test version.\n")
            git("add", ".")
            git("commit", "-qm", version)
            return git("rev-parse", "HEAD")
        commit_version("1.3.1")
        git("tag", "-a", "v1.3.1", "-m", "Released prior")
        base = commit_version("1.4.0")
        commit_version("1.4.1")
        with self.assertRaisesRegex(marketplace_version.VersionError, "skips the next valid transition"):
            marketplace_version.release_check(root)
        git("tag", "-a", "v1.4.0", base, "-m", "Published base")
        result = marketplace_version.release_check(root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], "1.4.1")

    def test_exact_complete_execution_is_reused_twice_without_test_execution(self):
        if self.counter.exists():
            self.counter.unlink()
        self.receipt = self.record()
        self.assertEqual(self.counter.read_text(), "xx")
        for _ in range(2):
            result = self.reuse()
            self.assertEqual(result["executedHere"], [])
            self.assertEqual(result["reusedHere"], ["generated", "suite"])
        self.assertEqual(self.counter.read_text(), "xx")

    def test_altered_forged_and_missing_transport_are_rejected(self):
        self._seed_recorded_proof()
        raw = (self.output / "proof.json").read_bytes()
        (self.output / "proof.json").write_bytes(raw + b" ")
        with self.assertRaisesRegex(shared.ProofError, "authenticated reconciliation"):
            self.reuse()
        with self.assertRaisesRegex(shared.ProofError, "protected reconciliation"):
            adapter.reuse(self.base, self.candidate, self.expected, self.output / "proof.json", None)
        (self.output / "proof.json").write_bytes(raw)
        with patch.dict(os.environ, {"GITHUB_WORKFLOW_REF": "attacker/repo/.github/workflows/fake.yml@refs/heads/main"}):
            with self.assertRaisesRegex(shared.ProofError, "unauthorized proof workflow"):
                self.reuse()
        with patch.dict(os.environ, {"TOOLYBARA_PROOF_ATTEMPT": "2"}):
            with self.assertRaisesRegex(shared.ProofError, "issuer"):
                self.reuse()

    def test_queued_run_with_advanced_main_passes_only_when_workflows_unchanged(self):
        self._clone_mutable_repos()
        # Advance base by a non-workflow commit (e.g. an earlier promotion landed while queued).
        (self.base / "catalog.json").write_text('{"version":10}')
        _git(self.base, "add", ".")
        _git(self.base, "commit", "-qm", "earlier promotion")
        new_base = _git(self.base, "rev-parse", "HEAD")
        # Queued run started at old base_sha: GITHUB_SHA == GITHUB_WORKFLOW_SHA == self.base_sha.
        issuer = adapter.workflow_identity(new_base, base_root=self.base)
        self.assertEqual(issuer, "github:toolboxmd/marketplace:123:1:reconcile")
        # If a workflow file changed since GITHUB_WORKFLOW_SHA, fail closed.
        wf = self.base / ".github/workflows/toolybara-reconciliation.yml"
        wf.parent.mkdir(parents=True, exist_ok=True)
        wf.write_text("name: changed\n")
        _git(self.base, "add", ".")
        _git(self.base, "commit", "-qm", "workflow change")
        changed_base = _git(self.base, "rev-parse", "HEAD")
        with self.assertRaisesRegex(shared.ProofError, "trusted Marketplace workflow revision"):
            adapter.workflow_identity(changed_base, base_root=self.base)

    def test_source_release_digest_base_head_and_environment_invalidate(self):
        self._seed_recorded_proof()
        for key, value in {"project": "agent-observer", "repository": "toolboxmd/other", "source": "c" * 40, "recordSha256": "c" * 64, "release": "v10.0.0", "base": self.head, "head": self.base_sha}.items():
            with self.subTest(key=key), self.assertRaises(shared.ProofError):
                self.reuse({**self.expected, key: value})
        # A rolling runner image version alone must not invalidate exact proof
        # reuse across jobs; only the runner OS identity binds the environment.
        with patch.dict(os.environ, {"ImageVersion": "20260920.314.1"}):
            result = self.reuse()
            self.assertEqual(result["executedHere"], [])
            self.assertEqual(sorted(result["reusedHere"]), ["generated", "suite"])
        with patch.dict(os.environ, {"ImageOS": "OtherOS"}):
            with self.assertRaisesRegex(shared.ProofError, "environment"):
                self.reuse()

    def test_authentic_failed_incomplete_or_stale_records_cannot_pass(self):
        self._seed_recorded_proof()
        original = json.loads((self.output / "proof.json").read_bytes())
        for change in ("failed", "incomplete", "stale"):
            record = copy.deepcopy(original)
            if change == "failed":
                record["results"]["suite"]["exitCode"] = 1
            elif change == "incomplete":
                del record["results"]["suite"]
            else:
                record["started"] -= 86401
                record["finished"] -= 86401
            raw = shared.encode(record)
            (self.output / "proof.json").write_bytes(raw)
            with self.subTest(change=change), self.assertRaises(shared.ProofError):
                self.reuse(digest=shared.digest(raw))

    def test_remote_tag_movement_during_proof_is_rejected_before_mutation(self):
        self._clone_mutable_repos()
        _git(self.base, "remote", "set-url", "origin", str(self.candidate))
        spec = importlib.util.spec_from_file_location("promotion", ROOT / "scripts/toolybara_promotion.py")
        promotion = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(promotion)
        self.git("tag", "v9.0.0", self.head)
        subprocess.run(["git", "fetch", "-q", "--tags", "origin"], cwd=self.base, check=True)
        (self.candidate / "catalog.json").write_text('{"version":3}')
        moved = self.commit()
        self.git("tag", "-f", "v9.0.0", moved)
        def inspect(_control, source, tag, project):
            commit = subprocess.check_output(["git", "rev-parse", tag], cwd=source).decode().strip()
            return {"release": tag, "commit": commit, "recordSha256": "b" * 64}
        with patch.object(promotion, "_published_releases", return_value=[{"tag_name": "v9.0.0", "draft": False, "prerelease": False}]), patch.object(promotion, "_current_release", return_value="v8.0.0"), patch.object(promotion, "_inspect_release", side_effect=inspect):
            with self.assertRaisesRegex(promotion.PromotionError, "identity moved"):
                promotion._fresh_source(self.base, self.base, {**self.source, "commit": self.head})
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "v9.0.0"], cwd=self.base).decode().strip(), moved)

    def test_policy_control_tests_and_unknown_paths_never_expand_generated_scope(self):
        self._clone_mutable_repos()
        for path in ("scripts/forged.py", "tests/forged.py", ".github/workflows/forged.yml", "unrelated.txt", "toolybara/modules.json", adapter.POLICY_PATH):
            with self.subTest(path=path):
                self.git("reset", "--hard", self.head)
                target = self.candidate / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("{}")
                changed = self.commit()
                with self.assertRaises(shared.ProofError):
                    adapter.admit(self.base, self.candidate, {**self.expected, "head": changed})


class WorkflowTests(unittest.TestCase):
    def test_validator_pin_and_generated_allowlist_are_exact(self):
        lock = json.loads((ROOT / "scripts/vendor/agentsmd-scoped-proof.json").read_text())
        self.assertEqual(hashlib.sha256((ROOT / "scripts/vendor/scoped_proof.py").read_bytes()).hexdigest(), lock["sha256"])
        policy = adapter.policy()
        self.assertEqual(policy["checks"]["suite"]["argv"], ["bash", "tests/run-all.sh"])
        self.assertEqual(set(policy["rules"][0]["paths"]), {
            "catalog.json", ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json",
            ".grok-plugin/marketplace.json", "VERSION", "CHANGELOG.md",
        })

    def test_same_run_transport_has_no_candidate_selected_run_or_permissions(self):
        workflow = (ROOT / ".github/workflows/toolybara-reconciliation.yml").read_text()
        self.assertEqual(workflow.count("actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"), 1)
        self.assertEqual(workflow.count("actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"), 1)
        self.assertNotIn("run-id:", workflow)
        self.assertNotIn("actions: write", workflow)
        self.assertNotIn("actions: read", workflow)
        self.assertEqual(workflow.count("TOOLYBARA_PROOF_DIGEST: ${{ needs.reconcile.outputs.proof_sha256 }}"), 1)
        self.assertIn("proof_attempt: ${{ steps.reconcile.outputs.proof_attempt }}", workflow)
        self.assertIn("if: needs.reconcile.outputs.state == 'candidate'", workflow)
        self.assertIn("if: always() && steps.reconcile.outcome != 'skipped'", workflow)
        self.assertIn("if-no-files-found: ignore", workflow)


if __name__ == "__main__":
    unittest.main(verbosity=2)
