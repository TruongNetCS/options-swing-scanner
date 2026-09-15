import unittest

from claude_volume import calculate_entry_structure

from volume_targets import (
    build_entry_plan,
    calculate_entry_range_status,
    plan_target_profile_extension,
    validate_target_paths
)


def make_profile(
    clusters,
    low=80.0,
    high=140.0
):
    return {
        "profiles": {
            "20D": {
                "profile_low": low,
                "profile_high": high
            },
            "60D": {
                "profile_low": low,
                "profile_high": high
            }
        },
        "confluence_clusters": clusters
    }


def make_cluster(
    low,
    high,
    center,
    level_types=None,
    strength="STRONG",
    timeframes=None
):
    return {
        "low": low,
        "high": high,
        "center": center,
        "strength": strength,
        "timeframes": (
            timeframes
            or ["20D", "60D", "120D"]
        ),
        "level_types": (
            level_types
            or ["HVN"]
        )
    }


class VolumeEntryPlanTests(unittest.TestCase):

    def test_bullish_breakout_uses_confirmation_range(self):
        stock = {
            "trend": "BULLISH",
            "structure": "BREAKOUT CANDIDATE",
            "price": 100.0,
            "atr": 4.0,
            "technical_entry": 102.0,
            "technical_stop": 95.0
        }

        result = build_entry_plan(
            stock,
            None
        )

        self.assertEqual(
            result["entry_method"],
            "TECHNICAL_BREAKOUT_RANGE"
        )
        self.assertEqual(
            result["entry_range_low"],
            102.0
        )
        self.assertEqual(
            result["entry_range_high"],
            102.51
        )
        self.assertEqual(
            result["entry_reference"],
            102.51
        )
        self.assertEqual(
            result["entry_breakout_level"],
            102.0
        )
        self.assertIsNone(
            result["entry_volume_zone"]
        )

    def test_bearish_breakdown_uses_confirmation_range(self):
        stock = {
            "trend": "BEARISH",
            "structure": "BEARISH BREAKDOWN",
            "price": 100.0,
            "atr": 4.0,
            "technical_entry": 98.0,
            "technical_stop": 105.0
        }

        result = build_entry_plan(
            stock,
            None
        )

        self.assertEqual(
            result["entry_method"],
            "TECHNICAL_BREAKDOWN_RANGE"
        )
        self.assertEqual(
            result["entry_range_low"],
            97.51
        )
        self.assertEqual(
            result["entry_range_high"],
            98.0
        )
        self.assertEqual(
            result["entry_reference"],
            97.51
        )
        self.assertLess(
            result["target_1"],
            result["entry_reference"]
        )

    def test_breakout_structure_takes_setup_priority(self):
        stock = {
            "trend": "BULLISH",
            "structure": "BULLISH BREAKOUT",
            "price": 105.0,
            "atr": 4.0,
            "technical_entry": 106.0,
            "technical_stop": 96.0
        }

        result = build_entry_plan(
            stock,
            make_profile(
                [
                    make_cluster(
                        100.0,
                        101.0,
                        100.5
                    )
                ]
            )
        )

        self.assertEqual(
            result["entry_method"],
            "TECHNICAL_BREAKOUT_RANGE"
        )
        self.assertEqual(
            result["entry_range_low"],
            106.0
        )

    def test_bullish_plan_uses_support_range(self):
        stock = {
            "trend": "BULLISH",
            "price": 105.0,
            "atr": 4.0,
            "technical_entry": 108.0,
            "technical_stop": 96.0
        }

        profile = make_profile(
            [
                make_cluster(
                    100.0,
                    101.0,
                    100.5
                ),
                make_cluster(
                    108.0,
                    109.0,
                    108.5
                )
            ]
        )

        result = build_entry_plan(
            stock,
            profile
        )

        self.assertEqual(
            result["entry_method"],
            "VOLUME_SUPPORT_RANGE"
        )
        self.assertEqual(
            result["entry_range_status"],
            "VALIDATED"
        )
        self.assertEqual(
            result["entry_range_low"],
            100.0
        )
        self.assertEqual(
            result["entry_range_high"],
            101.0
        )
        self.assertEqual(
            result["entry_reference"],
            101.0
        )
        self.assertNotEqual(
            result["entry_reference"],
            stock["technical_entry"]
        )
        self.assertEqual(result["stop"], 96.0)
        self.assertEqual(result["target_1"], 108.5)
        self.assertEqual(result["target_2"], 113.5)

    def test_bearish_plan_uses_rejection_range(self):
        stock = {
            "trend": "BEARISH",
            "price": 95.0,
            "atr": 4.0,
            "technical_entry": 92.0,
            "technical_stop": 105.0
        }

        profile = make_profile(
            [
                make_cluster(
                    99.0,
                    100.0,
                    99.5
                ),
                make_cluster(
                    90.0,
                    91.0,
                    90.5
                )
            ]
        )

        result = build_entry_plan(
            stock,
            profile
        )

        self.assertEqual(
            result["entry_method"],
            "VOLUME_REJECTION_RANGE"
        )
        self.assertEqual(
            result["entry_range_low"],
            99.0
        )
        self.assertEqual(
            result["entry_range_high"],
            100.0
        )
        self.assertEqual(
            result["entry_reference"],
            99.0
        )
        self.assertEqual(result["stop"], 105.0)
        self.assertEqual(result["target_1"], 90.0)
        self.assertEqual(result["target_2"], 84.0)

    def test_no_strong_directional_zone_has_no_fallback(self):
        stock = {
            "trend": "BULLISH",
            "price": 100.0,
            "atr": 3.0,
            "technical_entry": 104.0,
            "technical_stop": 95.0
        }

        profile = make_profile(
            [
                make_cluster(
                    95.0,
                    96.0,
                    95.5,
                    strength="MODERATE"
                ),
                make_cluster(
                    103.0,
                    104.0,
                    103.5
                )
            ]
        )

        result = build_entry_plan(
            stock,
            profile
        )

        self.assertEqual(
            result["entry_range_status"],
            "NO_STRONG_SUPPORT_ZONE"
        )
        self.assertIsNone(result["entry"])
        self.assertIsNone(result["entry_range_low"])
        self.assertIsNone(result["target_1"])

    def test_entry_status_uses_range_not_breakout(self):
        inside = calculate_entry_range_status(
            {
                "trend": "BULLISH",
                "price": 100.5,
                "entry_range_low": 100.0,
                "entry_range_high": 101.0
            }
        )

        waiting = calculate_entry_range_status(
            {
                "trend": "BEARISH",
                "price": 95.0,
                "entry_range_low": 99.0,
                "entry_range_high": 100.0
            }
        )

        self.assertEqual(
            inside["entry_status"],
            "IN SUPPORT RANGE"
        )
        self.assertEqual(
            inside["entry_distance_pct"],
            0.0
        )
        self.assertEqual(
            waiting["entry_status"],
            "WAITING FOR REJECTION RETEST"
        )
        self.assertGreater(
            waiting["entry_distance_pct"],
            0
        )

    def test_breakout_status_waits_for_confirmation(self):
        result = calculate_entry_range_status(
            {
                "trend": "BULLISH",
                "price": 100.0,
                "entry_method":
                    "TECHNICAL_BREAKOUT_RANGE",
                "entry_range_low": 102.0,
                "entry_range_high": 102.5
            }
        )

        self.assertEqual(
            result["entry_status"],
            "WAITING FOR BREAKOUT"
        )

    def test_selected_three_timeframe_zone_is_favorable(self):
        result = calculate_entry_structure(
            {
                "entry_range_status": "VALIDATED",
                "entry_volume_zone": {
                    "strength": "STRONG",
                    "timeframes": [
                        "20D",
                        "60D",
                        "120D"
                    ]
                }
            }
        )

        self.assertEqual(
            result,
            "STRONGLY FAVORABLE"
        )


class VolumeTargetValidationTests(unittest.TestCase):

    def test_extension_plan_only_requests_uncovered_target(self):
        result = plan_target_profile_extension(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0
            },
            make_profile(
                [],
                low=90.0,
                high=115.0
            )
        )

        self.assertTrue(result["required"])
        self.assertEqual(
            result["uncovered_targets"],
            ["TARGET_2"]
        )
        self.assertEqual(
            result["targets"]["TARGET_1"][
                "base_coverage_pct"
            ],
            100.0
        )
        self.assertEqual(
            result["targets"]["TARGET_2"][
                "base_coverage_pct"
            ],
            75.0
        )

    def test_extension_plan_skips_fully_covered_targets(self):
        result = plan_target_profile_extension(
            {
                "trend": "BEARISH",
                "entry_reference": 100.0,
                "target_1": 90.0,
                "target_2": 80.0
            },
            make_profile(
                [],
                low=75.0,
                high=125.0
            )
        )

        self.assertFalse(result["required"])
        self.assertEqual(
            result["reason"],
            "ALL_TARGET_PATHS_COVERED_BY_BASE"
        )

    def test_extended_history_completes_target_coverage(self):
        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0,
                "entry_volume_zone": None
            },
            make_profile(
                [],
                low=90.0,
                high=115.0
            ),
            {},
            validation_context={
                "status": "AVAILABLE",
                "sessions_requested": 504,
                "sessions_available": 420,
                "sessions_used": 420,
                "profile_low": 80.0,
                "profile_high": 130.0,
                "validation_clusters": []
            }
        )

        target_1 = result["targets"]["TARGET_1"]
        target_2 = result["targets"]["TARGET_2"]

        self.assertEqual(target_1["status"], "CLEAR")
        self.assertEqual(
            target_1["coverage_source"],
            "BASE"
        )
        self.assertEqual(target_2["status"], "CLEAR")
        self.assertEqual(
            target_2["base_coverage_pct"],
            75.0
        )
        self.assertEqual(
            target_2["coverage_pct"],
            100.0
        )
        self.assertEqual(
            target_2["coverage_source"],
            "EXTENDED"
        )
        self.assertEqual(
            target_2["extension_status"],
            "APPLIED"
        )
        self.assertEqual(
            result["extension_sessions_used"],
            420
        )

    def test_target_beyond_extended_range_stays_partial(self):
        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 140.0,
                "entry_volume_zone": None
            },
            make_profile(
                [],
                low=90.0,
                high=115.0
            ),
            {},
            validation_context={
                "status": "AVAILABLE",
                "profile_low": 80.0,
                "profile_high": 125.0,
                "validation_clusters": []
            }
        )

        target_2 = result["targets"]["TARGET_2"]

        self.assertEqual(
            target_2["status"],
            "PARTIALLY_VALIDATED"
        )
        self.assertEqual(
            target_2["coverage_pct"],
            62.5
        )
        self.assertEqual(
            target_2["profile_boundary"],
            125.0
        )
        self.assertEqual(
            target_2["reason"],
            "PATH_PARTIALLY_OUTSIDE_AVAILABLE_HISTORY"
        )

    def test_extended_multi_timeframe_cluster_is_barrier(self):
        barrier = make_cluster(
            117.0,
            118.0,
            117.5,
            level_types=["POC"],
            timeframes=["252D", "420D"]
        )

        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0,
                "entry_volume_zone": None
            },
            make_profile(
                [],
                low=90.0,
                high=115.0
            ),
            {},
            validation_context={
                "status": "AVAILABLE",
                "profile_low": 80.0,
                "profile_high": 130.0,
                "validation_clusters": [barrier]
            }
        )

        self.assertEqual(
            result["targets"]["TARGET_1"]["status"],
            "CLEAR"
        )
        self.assertEqual(
            result["targets"]["TARGET_2"]["status"],
            "BARRIER"
        )

    def test_single_timeframe_acceptance_is_mixed_not_barrier(self):
        low_confidence_level = make_cluster(
            117.0,
            118.0,
            117.5,
            level_types=["HVN"],
            timeframes=["252D"]
        )

        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0,
                "entry_volume_zone": None
            },
            make_profile(
                [],
                low=90.0,
                high=115.0
            ),
            {},
            validation_context={
                "status": "AVAILABLE",
                "profile_low": 80.0,
                "profile_high": 130.0,
                "validation_clusters": [
                    low_confidence_level
                ]
            }
        )

        target_2 = result["targets"]["TARGET_2"]

        self.assertEqual(target_2["status"], "MIXED")
        self.assertEqual(target_2["barrier_count"], 0)
        self.assertEqual(
            target_2[
                "low_confidence_acceptance_count"
            ],
            1
        )

    def test_extension_failure_fails_closed(self):
        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0,
                "entry_volume_zone": None
            },
            make_profile(
                [],
                low=90.0,
                high=115.0
            ),
            {},
            validation_context={
                "status": "FAILED",
                "reason": "EXTENDED_HISTORY_FETCH_FAILED",
                "validation_clusters": []
            }
        )

        target_2 = result["targets"]["TARGET_2"]

        self.assertEqual(
            target_2["status"],
            "PARTIALLY_VALIDATED"
        )
        self.assertEqual(
            target_2["extension_status"],
            "FAILED"
        )
        self.assertEqual(
            target_2["reason"],
            "EXTENDED_HISTORY_UNAVAILABLE"
        )

    def test_breakout_does_not_hide_nearest_path_barrier(self):
        barrier = make_cluster(
            101.0,
            102.0,
            101.5,
            level_types=["VAH"]
        )

        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0,
                "entry_volume_zone": None
            },
            make_profile([barrier]),
            {
                "ENTRY": {
                    "nearest_zone_low": 101.0,
                    "nearest_zone_high": 102.0
                }
            }
        )

        self.assertEqual(
            result["targets"]["TARGET_1"]["status"],
            "BARRIER"
        )

    def test_t1_and_t2_are_validated_independently(self):
        entry_zone = make_cluster(
            99.0,
            101.0,
            100.0
        )

        t2_barrier = make_cluster(
            114.0,
            115.0,
            114.5,
            level_types=["POC"]
        )

        stock = {
            "trend": "BULLISH",
            "entry_reference": 100.0,
            "target_1": 110.0,
            "target_2": 120.0,
            "entry_volume_zone": entry_zone
        }

        comparisons = {
            "ENTRY": {
                "nearest_zone_low": 99.0,
                "nearest_zone_high": 101.0
            },
            "TARGET_1": {
                "profile_boundary": None
            },
            "TARGET_2": {
                "profile_boundary": None
            }
        }

        result = validate_target_paths(
            stock,
            make_profile(
                [entry_zone, t2_barrier]
            ),
            comparisons
        )

        self.assertEqual(
            result["mode"],
            "REPORT_ONLY"
        )
        self.assertEqual(
            result["targets"]["TARGET_1"]["status"],
            "CLEAR"
        )
        self.assertEqual(
            result["targets"]["TARGET_2"]["status"],
            "BARRIER"
        )
        self.assertEqual(
            result["targets"]["TARGET_2"]["barrier_count"],
            1
        )

    def test_outside_target_reports_partial_coverage(self):
        stock = {
            "trend": "BULLISH",
            "entry_reference": 100.0,
            "target_1": 110.0,
            "target_2": 120.0
        }

        entry_zone = make_cluster(
            99.0,
            101.0,
            100.0
        )

        stock["entry_volume_zone"] = (
            entry_zone
        )

        result = validate_target_paths(
            stock,
            make_profile(
                [entry_zone],
                low=90.0,
                high=115.0
            ),
            {
                "ENTRY": {
                    "nearest_zone_low": 99.0,
                    "nearest_zone_high": 101.0
                },
                "TARGET_1": {
                    "profile_boundary": None
                },
                "TARGET_2": {
                    "profile_boundary": 115.0
                }
            }
        )

        self.assertEqual(
            result["targets"]["TARGET_1"]["status"],
            "CLEAR"
        )
        self.assertEqual(
            result["targets"]["TARGET_2"]["status"],
            "PARTIALLY_VALIDATED"
        )
        self.assertEqual(
            result["targets"]["TARGET_2"]["coverage_pct"],
            75.0
        )
        self.assertEqual(
            result["overall_status"],
            "PARTIALLY_VALIDATED"
        )

    def test_bearish_target_path_uses_inverse_direction(self):
        entry_zone = make_cluster(
            99.0,
            101.0,
            100.0
        )

        t2_barrier = make_cluster(
            84.0,
            85.0,
            84.5,
            level_types=["VAL"]
        )

        result = validate_target_paths(
            {
                "trend": "BEARISH",
                "entry_reference": 100.0,
                "target_1": 90.0,
                "target_2": 80.0,
                "entry_volume_zone": entry_zone
            },
            make_profile(
                [entry_zone, t2_barrier],
                low=75.0,
                high=125.0
            ),
            {
                "ENTRY": {
                    "nearest_zone_low": 99.0,
                    "nearest_zone_high": 101.0
                }
            }
        )

        self.assertEqual(
            result["targets"]["TARGET_1"]["status"],
            "CLEAR"
        )
        self.assertEqual(
            result["targets"]["TARGET_2"]["status"],
            "BARRIER"
        )

    def test_lvn_only_zone_is_transition_not_barrier(self):
        entry_zone = make_cluster(
            99.0,
            101.0,
            100.0
        )

        transition_zone = make_cluster(
            105.0,
            106.0,
            105.5,
            level_types=["LVN"]
        )

        result = validate_target_paths(
            {
                "trend": "BULLISH",
                "entry_reference": 100.0,
                "target_1": 110.0,
                "target_2": 120.0,
                "entry_volume_zone": entry_zone
            },
            make_profile(
                [entry_zone, transition_zone]
            ),
            {
                "ENTRY": {
                    "nearest_zone_low": 99.0,
                    "nearest_zone_high": 101.0
                }
            }
        )

        self.assertEqual(
            result["targets"]["TARGET_1"]["status"],
            "MIXED"
        )
        self.assertEqual(
            result["targets"]["TARGET_1"]["barrier_count"],
            0
        )


if __name__ == "__main__":
    unittest.main()
