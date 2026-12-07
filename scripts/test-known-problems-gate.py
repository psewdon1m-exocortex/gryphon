import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location("gate", Path(__file__).with_name("known-problems-gate.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class QualificationTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.path = self.root / gate.EVIDENCE_FILE
        for name in gate.UNSIGNED:
            (self.root / name).write_text(name, encoding="utf-8")
        self.hashes = gate.asset_hashes(self.root, gate.UNSIGNED)
        self.identity = dict(schema_version=1, service="gryphon", release_tag="gryphon-v0.1.10", revision="a" * 40,
                             catalog_revision=gate.CATALOG_REVISION, catalog_sha256=gate.CATALOG_SHA256,
                             asset_sha256=self.hashes)
        self.ids = ["BST-12", "PERM-06", "REL-05", "REL-01", "HLT-04"]
        self.record = dict(id="BST-12", status="PASS", reason="Observed setup output", evidence=["bootstrap test log"])
        self.input = dict(self.identity, profile="Linux stage", checks=[self.record])

    def evidence(self, value=None, identity=None):
        self.path.write_text(json.dumps(self.input if value is None else value), encoding="utf-8")
        return gate.load_evidence(self.path, self.identity if identity is None else identity, self.ids)

    def test_external_evidence_bound_to_candidate_and_carried_through_reports(self):
        self.input["checks"].append(dict(id="PERM-06", status="N/A", reason="Reviewed alternative deployment",
                                         evidence=["Profile review"]))
        qualified = self.evidence()
        pre = gate.report(self.identity, self.ids, "test run", self.hashes, qualified)
        self.assertEqual(pre["checks"][0], self.record)
        self.assertEqual(pre["checks"][2]["status"], "PENDING_FINAL")
        self.assertEqual(pre["external_evidence"]["sha256"], gate.sha(self.path.read_bytes()))
        gate.require_ready(pre)
        final = gate.report(self.identity, self.ids, "test run", self.hashes, qualified, final=True)
        self.assertEqual(final["checks"][0], pre["checks"][0])
        self.assertEqual(final["external_evidence"], pre["external_evidence"])
        self.assertEqual(final["checks"][2]["status"], "PASS")

    def test_one_changed_architecture_rejects_the_entire_evidence(self):
        (self.root / "gryphon-linux-linux-arm64.tar.gz").write_bytes(b"different archive")
        with self.assertRaisesRegex(ValueError, "asset_sha256"):
            self.evidence(identity=dict(self.identity, asset_sha256=gate.asset_hashes(self.root, gate.UNSIGNED)))

    def test_wrong_revision_tag_or_catalog_rejected(self):
        for field in ("revision", "release_tag", "catalog_revision", "catalog_sha256"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                self.evidence(dict(self.input, **{field: "different"}))

    def test_reserved_duplicate_and_incomplete_decisions_rejected(self):
        rows = [[self.record, self.record], [dict(self.record, id="HLT-04")], [dict(self.record, id="REL-05")],
                [dict(self.record, id="REL-01")], [dict(self.record, id="ZZ-01")], [dict(self.record, reason=" ")],
                [dict(self.record, evidence=[])], [dict(self.record, status="PENDING_FINAL")]]
        for checks in rows:
            with self.subTest(checks=checks), self.assertRaises(ValueError):
                self.evidence(dict(self.input, checks=checks))

    def test_evidenced_failure_and_missing_id_both_block(self):
        self.record["status"] = "FAIL"
        qualified = self.evidence()
        pre = gate.report(self.identity, self.ids, "test run", self.hashes, qualified)
        with self.assertRaisesRegex(ValueError, "FAIL: BST-12; UNKNOWN: PERM-06"):
            gate.require_ready(pre)

    def test_owner_bypass_only_accepts_approved_external_checks_for_exact_candidate(self):
        self.ids = sorted(gate.OWNER_BYPASS_IDS)
        self.input["checks"] = [
            dict(self.record, id=row, status="BYPASS", reason="Owner waived this exact candidate check")
            for row in self.ids
        ]
        report = gate.report(self.identity, self.ids, "test run", self.hashes, self.evidence())
        self.assertEqual({row["status"] for row in report["checks"]}, {"BYPASS"})
        gate.require_ready(report)
        with self.assertRaisesRegex(ValueError, "revision"):
            self.evidence(dict(self.input, revision="b" * 40))
        self.ids.append("OPS-09")
        self.input["checks"].append(dict(self.record, id="OPS-09", status="BYPASS"))
        with self.assertRaisesRegex(ValueError, "OPS-09"):
            self.evidence()

    def test_changed_evidence_bytes_change_pre_signing_report(self):
        original = gate.report(self.identity, self.ids, "test run", self.hashes, self.evidence())
        alternate = copy.deepcopy(self.input)
        alternate["checks"][0]["reason"] = "New operator observation"
        modified = gate.report(self.identity, self.ids, "test run", self.hashes, self.evidence(alternate))
        self.assertNotEqual(original["external_evidence"]["sha256"], modified["external_evidence"]["sha256"])


if __name__ == "__main__":
    unittest.main()
