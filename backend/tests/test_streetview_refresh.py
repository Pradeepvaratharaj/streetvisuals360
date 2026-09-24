import unittest
from unittest.mock import patch

from routers.streetview import ClickedLocationCheck, check_clicked_location


class ClickedStreetViewRefreshTests(unittest.TestCase):
    def test_refresh_is_opt_in(self):
        request = ClickedLocationCheck(
            road_id=12,
            latitude=11.031,
            longitude=76.973,
        )
        self.assertFalse(request.refresh)

    @patch("routers.streetview.check_clicked_location_streetview")
    def test_refresh_flag_is_forwarded_to_service(self, check_service):
        check_service.return_value = {"availability": "available"}
        request = ClickedLocationCheck(
            road_id=12,
            latitude=11.031,
            longitude=76.973,
            refresh=True,
        )

        result = check_clicked_location(request)

        self.assertEqual(result["availability"], "available")
        check_service.assert_called_once_with(
            12,
            11.031,
            76.973,
            refresh=True,
        )


if __name__ == "__main__":
    unittest.main()
