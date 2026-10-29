import unittest

from services import large_solar_screening_service as service


class LargeSolarScreeningTests(unittest.TestCase):
    def test_parser_accepts_only_coarse_candidate_contract(self):
        result = service._parse(
            '{"classification":"large_array_candidate","confidence":0.72,'
            '"evidence":"Coherent multi-pixel dark rectangular pattern."}'
        )
        self.assertEqual(result[0], "large_array_candidate")
        self.assertEqual(result[1], 0.72)

    def test_parser_rejects_installed_solar_claim(self):
        with self.assertRaises(ValueError):
            service._parse(
                '{"classification":"installed","confidence":0.9,'
                '"evidence":"Panels installed."}'
            )

    def test_failure_diagnostic_allows_only_sanitized_validation_codes(self):
        self.assertEqual(
            service._failure_diagnostic(ValueError("invalid_classification")),
            "invalid_classification",
        )
        self.assertIsNone(service._failure_diagnostic(ValueError("raw provider output")))
        self.assertIsNone(service._failure_diagnostic(RuntimeError("network details")))

    def test_migration_keeps_candidate_results_separate(self):
        sql = service.MIGRATION_PATH.read_text(encoding="utf-8").upper()
        self.assertIn("LARGE_SOLAR_SCREENING_RESULTS", sql)
        self.assertIn("LARGE_ARRAY_CANDIDATE", sql)
        self.assertNotIn("SOLAR_OBSERVATIONS", sql)


if __name__ == "__main__":
    unittest.main()
