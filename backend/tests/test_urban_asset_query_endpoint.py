import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers.intelligence import router


class UrbanAssetQueryEndpointTests(unittest.TestCase):
    def test_query_requires_session_before_invoking_billable_model(self):
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        with patch(
            "routers.intelligence.query_urban_asset_inventory"
        ) as query_inventory:
            response = client.post(
                "/intelligence/queries/urban-assets",
                json={"query": "Show speed limit signs", "street_id": "street-1"},
            )

        self.assertEqual(response.status_code, 401)
        query_inventory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
