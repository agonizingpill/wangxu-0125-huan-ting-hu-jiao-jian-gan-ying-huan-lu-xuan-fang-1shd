"""Business and revision contract for 无障碍选房."""
from domain import recommendations
from runtime.errors import BusinessError
from tests.support import BusinessCase


class RecommendationsTests(BusinessCase):
    kind = 'recommendations'

    def test_seeded_record_applies_domain_rules(self):
        row = recommendations.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(row["status"], "current")
        self.assertEqual(row["revision"], 1)
        for field, expected in {'rank': 1, 'score': 95}.items():
            self.assertEqual(row[field], expected, field)

    def test_dirty_input_domain_branch(self):
        value = recommendations.apply(self.conn, {**self.payload, **{'fallback': True}, "ref": "dirty"}, "operator")
        for field, expected in {'score': 72}.items():
            self.assertEqual(value[field], expected)

    def test_rejects_field_of_wrong_type(self):
        payload = {**self.payload, "ref": "wrong-type", 'contract_key': None}
        with self.assertRaises(BusinessError) as failure:
            recommendations.apply(self.conn, payload, "operator")
        self.assertEqual(failure.exception.status, 400)
        self.assertIsNone(recommendations.current(self.conn, "wrong-type"))

    def test_stale_editor_does_not_replace_current_revision(self):
        with self.assertRaises(BusinessError) as failure:
            recommendations.apply(self.conn, self.payload, "operator")
        self.assertEqual(failure.exception.code, "stale_revision")
        self.assertEqual(recommendations.current(self.conn, self.payload["ref"])["revision"], 1)

    def test_revision_chain_retains_source_and_paginates(self):
        ref = self.payload["ref"]
        row = recommendations.apply(self.conn, {**self.payload, "expected_revision": 1, "source": "proof review"}, "operator")
        self.assertEqual((row["revision"], row["prior"], row["source"]), (2, 1, "proof review"))
        history = recommendations.history(self.conn, {"ref": ref, "before_revision": 2, "limit": 1}, "operator")
        self.assertEqual([previous["revision"] for previous in history["revisions"]], [1])
        entries = recommendations.available(self.conn, {"limit": 1}, "viewer")
        self.assertEqual(entries["after"], ref)
        self.assertFalse(recommendations.available(self.conn, {"after": ref}, "viewer")["entries"])

    def test_withdrawal_closes_reference_and_erases_public_fields(self):
        ref = self.payload["ref"]
        result = recommendations.withdraw(self.conn, {"ref": ref, "expected_revision": 1, "reason": "source withdrawn"}, "admin")
        self.assertEqual(result["revision"], 2)
        self.assertEqual(recommendations.inspect(self.conn, {"ref": ref}, "viewer")["status"], "unavailable")
        self.assertEqual(recommendations.available(self.conn, {}, "viewer")["entries"], [])
        with self.assertRaises(BusinessError) as failure:
            recommendations.apply(self.conn, {**self.payload, "expected_revision": 2}, "operator")
        self.assertEqual(failure.exception.code, "withdrawn")

    def test_stale_parent_hides_derived_record(self):
        from domain import contracts
        reference = self.payload['contracts']
        contracts.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "field correction"}, "admin")
        inspected = recommendations.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(inspected, {"ref": self.payload["ref"], "revision": 1, "status": "unavailable"})
        self.assertEqual(recommendations.available(self.conn, {}, "viewer")["entries"], [])

    def test_live_domain_outcome(self):
        from domain import hearing_features

        result = hearing_features.search_loops(self.conn, {'building': '南塔', 'people': 4, 'feature_version': 2}, "viewer")
        for field, expected in {'status': 'verified', 'manual_check': []}.items():
            self.assertEqual(result[field], expected, field)

    def test_live_dirty_request(self):
        from domain import hearing_features

        result = hearing_features.search_loops(self.conn, {'building': '南塔', 'people': 4, 'feature_version': 9}, "viewer")
        for field, expected in {'status': 'manual_check', 'confirmed': []}.items():
            self.assertEqual(result[field], expected, field)

    def test_source_change_for_live_command(self):
        from domain import hearing_features
        from domain.seed import MODULES, samples

        first_name = next(iter(MODULES))
        source = MODULES[first_name]
        reference = samples()[first_name]["ref"]
        source.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "retracted"}, "admin")
        result = hearing_features.search_loops(self.conn, {'building': '南塔', 'people': 4, 'feature_version': 2}, "viewer")
        self.assertNotEqual(result, {'status': 'verified', 'manual_check': []})
        self.assertNotEqual(result['status'], 'verified')

    def test_future_and_stale_measurements_are_not_certified(self):
        from datetime import date
        from domain.hearing_features import level
        sample = {'recorded_at': '2026-12-09 00:00:00', 'value': 82, 'unit': 'dB'}
        contract = {'version': 2}
        stale = level(sample, contract, 2, date(2026, 12, 20))
        future = level(sample, contract, 2, date(2026, 12, 8))
        self.assertEqual(stale.basis, 'stale_measurement')
        self.assertEqual(future.basis, 'measurement_from_future')
        self.assertFalse(stale.compatible)
        self.assertFalse(future.compatible)

    def test_old_contract_does_not_project_later_voltage_representation(self):
        from datetime import date
        from domain.hearing_features import level
        sample = {'recorded_at': '2026-12-09 00:00:00', 'value': 100, 'unit': 'mV'}
        day = date(2026, 12, 9)
        projection = level(sample, {'version': 3}, 3, day)
        denied = level(sample, {'version': 3}, 2, day)
        self.assertAlmostEqual(projection.measured, 80.0)
        self.assertFalse(denied.compatible)

    def test_voltage_sample_contract_and_online_projection_use_normal_entry_points(self):
        from runtime import dispatch
        from domain import contracts, recommendations, samples
        from domain.seed import samples as fixtures
        source = fixtures()
        voltage = {**source['samples'], 'ref':'voltage-4','value':100,'unit':'mV'}
        obs = samples.apply(self.conn, voltage, 'operator')
        self.assertEqual(obs['score'], 100)
        proposed = {**source['contracts'], 'ref':'contract-v3','version':2,'samples':obs['ref'],'sample_key':obs['ref']}
        with self.assertRaises(BusinessError) as failure:
            contracts.apply(self.conn, proposed, 'operator')
        self.assertEqual(failure.exception.code, 'domain_rejection')
        contract = contracts.apply(self.conn, {**proposed,'version':3}, 'operator')
        recommendations.apply(self.conn, {**source['recommendations'], 'expected_revision':1,
                              'contracts':contract['ref'],'contract_key':contract['ref']}, 'operator')
        handler, roles = dispatch.operations()['find-hearing-rooms']
        self.assertIn('viewer', roles)
        room = handler(self.conn, {'building':'南塔','feature_version':3}, 'viewer')
        self.assertEqual(room['confirmed'][0]['calibrated_level'], 80.0)
        older = handler(self.conn, {'building':'南塔','feature_version':2}, 'viewer')
        self.assertEqual(older['manual_check'][0]['reason'], 'incompatible_measurement_unit')
