"""Read-only regression tests for inventory visibility policy."""
import unittest

from services.ai_observation_service import _inventory_filter_sql


class InventoryConfidenceFilterTests(unittest.TestCase):
    def test_inventory_can_be_restricted_to_one_model_provider(self):
        sql, parameters = _inventory_filter_sql(model_provider="amazon-bedrock")
        self.assertIn("model.provider = %s", sql)
        self.assertEqual(parameters[-1], "amazon-bedrock")

    def test_inventory_rejects_unsupported_model_provider(self):
        with self.assertRaisesRegex(ValueError, "Unsupported urban asset model provider"):
            _inventory_filter_sql(model_provider="another-model")

    def test_all_categories_keep_dustbin_confidence_guard(self):
        for category in (None, "dustbin", "road_sign", "electric_pole", "street_light", "street_board"):
            with self.subTest(category=category):
                sql, parameters = _inventory_filter_sql(asset_type=category)
                self.assertIn(
                    "(urban.asset_type <> 'dustbin' OR observation.confidence > 0.90)",
                    sql,
                )
                if category is not None:
                    self.assertEqual(parameters[-1], category)
