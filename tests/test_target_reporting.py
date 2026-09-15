import unittest

from volume_targets import validate_target_paths


class TargetReportingTests(unittest.TestCase):

    def test_separates_coverage_from_barrier_and_tracks_provenance(self):
        stock = {
            "trend": "BULLISH",
            "entry_reference": 100,
            "target_1": 105,
            "target_2": 110,
            "entry_volume_zone": None
        }
        base_profile = {
            "profiles": {
                "20D": {"profile_low": 90, "profile_high": 104},
                "60D": {"profile_low": 90, "profile_high": 104},
                "120D": {"profile_low": 90, "profile_high": 104}
            },
            "confluence_clusters": []
        }
        validation_context = {
            "status": "AVAILABLE",
            "reason": None,
            "sessions_requested": 504,
            "sessions_available": 504,
            "sessions_used": 504,
            "profile_low": 80,
            "profile_high": 120,
            "validation_clusters": [
                {
                    "low": 103,
                    "high": 104,
                    "center": 103.5,
                    "strength": "STRONG",
                    "timeframes": ["20D", "504D"],
                    "level_types": ["VAH"]
                }
            ]
        }

        result = validate_target_paths(
            stock,
            base_profile,
            comparisons={},
            validation_context=validation_context
        )

        target_1 = result["targets"]["TARGET_1"]
        self.assertEqual(target_1["coverage_status"], "FULLY_COVERED")
        self.assertEqual(target_1["barrier_status"], "BARRIER")
        self.assertEqual(target_1["extension_status"], "APPLIED")
        self.assertEqual(
            target_1["barriers"][0]["profile_source"],
            "MIXED"
        )
        self.assertEqual(result["coverage_status"], "FULLY_COVERED")
        self.assertEqual(result["barrier_status"], "BARRIER")
        self.assertEqual(
            result["extension_coverage_gain_targets"],
            ["TARGET_1", "TARGET_2"]
        )


if __name__ == "__main__":
    unittest.main()
