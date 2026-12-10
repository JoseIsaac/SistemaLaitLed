import unittest

from app.reconciliation import UnconfiguredStatusError, normalize_sale_number, reconcile_sales


CROSS_STATUSES = {"Entregado": "cross"}


class ReconciliationTests(unittest.TestCase):
    def test_duplicate_marketplace_rows_with_same_total_are_not_summed(self):
        results, summary = reconcile_sales(
            [("1001", 30)],
            [("1001", 30, "Entregado"), ("1001", 30, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "matched")
        self.assertEqual(results[0]["ml_total"], "30.00")
        self.assertEqual(results[0]["odoo_total"], "30.00")
        self.assertEqual(results[0]["ml_row_count"], 2)
        self.assertEqual(summary["sin_cambios"], 1)
        self.assertEqual(summary["coincidencias"], 1)

    def test_duplicate_marketplace_rows_with_different_totals_need_review(self):
        results, summary = reconcile_sales(
            [("1001", 30)],
            [("1001", 10, "Entregado"), ("1001", 20, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "non_comparable")
        self.assertIsNone(results[0]["ml_total"])
        self.assertIn("$10.00", results[0]["reason"])
        self.assertIn("$20.00", results[0]["reason"])
        self.assertEqual(summary["no_comparables"], 1)

    def test_matched_sale_keeps_product_details_for_result_lists(self):
        export_details = {
            "order_date": "2025-06-17T14:41:14",
            "shipment_id": "SHIP-1",
            "buyer": "Comprador 1",
            "reference_sku": "SKU-1",
            "order_lines": [{"sku": "SKU-1", "units": 3, "suggested_unit_price": 10}],
        }

        results, _ = reconcile_sales(
            [("1001", 30)],
            [("1001", 30, "Entregado", 0, None, export_details)],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "matched")
        self.assertEqual(results[0]["export_details"], {**export_details, "ml_status": "Entregado"})

    def test_package_compares_parent_total_once_and_counts_component_rows(self):
        package_details = [{
            "sku": "SKU-A",
            "title": "Producto A",
            "units": 1,
            "suggested_unit_price": 25.5,
        }]
        export_details = {
            "order_date": "2025-06-17T14:41:14",
            "shipment_id": "SHIP-1",
            "buyer": "Comprador paquete",
            "reference_sku": "SKU-PACK",
            "order_lines": package_details,
        }
        results, summary = reconcile_sales(
            [("package-1", 120)],
            [("package-1", 120, "Paquete de 2 productos", 2, package_details, export_details)],
            {"Paquete de 2 productos": "cross"},
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["category"], "matched")
        self.assertEqual(results[0]["ml_total"], "120.00")
        self.assertEqual(results[0]["ml_row_count"], 3)
        self.assertEqual(results[0]["package_details"], package_details)
        self.assertEqual(summary["coincidencias"], 1)

    def test_new_package_keeps_export_details(self):
        export_details = {
            "order_date": "2025-06-17T14:41:14",
            "shipment_id": "SHIP-1",
            "buyer": "Comprador paquete",
            "reference_sku": "SKU-PACK",
            "order_lines": [{
                "sku": "SKU-A",
                "units": 1,
                "suggested_unit_price": 25.5,
            }],
        }
        results, _ = reconcile_sales(
            [],
            [("package-1", 120, "Paquete de 1 productos", 1, None, export_details)],
            {"Paquete de 1 productos": "cross"},
        )

        self.assertEqual(results[0]["category"], "new")
        self.assertEqual(results[0]["export_details"], {**export_details, "ml_status": "Paquete de 1 productos"})

    def test_new_sale_combines_export_lines_from_rows_with_the_same_sale_number(self):
        first_details = {
            "order_date": "2025-06-17T14:41:14",
            "shipment_id": "SHIP-1",
            "buyer": "Comprador 1",
            "reference_sku": "SKU-A",
            "order_lines": [{"sku": "SKU-A", "units": 1, "suggested_unit_price": 12}],
        }
        second_details = {
            "order_date": "2025-06-17T14:41:14",
            "shipment_id": "SHIP-1",
            "buyer": "Comprador 2",
            "reference_sku": "SKU-B",
            "order_lines": [{"sku": "SKU-B", "units": 2, "suggested_unit_price": 9}],
        }
        results, _ = reconcile_sales(
            [],
            [
                ("1003", 12, "Entregado", 0, None, first_details),
                ("1003", 12, "Entregado", 0, None, second_details),
            ],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "new")
        self.assertEqual(results[0]["ml_total"], "12.00")
        self.assertEqual(results[0]["export_details"]["reference_sku"], "SKU-A")
        self.assertEqual(results[0]["export_details"]["buyer"], "Comprador 1")
        self.assertEqual(
            results[0]["export_details"]["order_lines"],
            first_details["order_lines"] + second_details["order_lines"],
        )

    def test_package_with_missing_parent_total_is_not_comparable(self):
        results, summary = reconcile_sales(
            [],
            [("package-2", None, "Paquete de 3 productos", 3)],
            {"Paquete de 3 productos": "cross"},
        )

        self.assertEqual(results[0]["category"], "non_comparable")
        self.assertEqual(results[0]["ml_row_count"], 4)
        self.assertEqual(summary["no_comparables"], 1)

    def test_zero_package_total_is_a_valid_amount(self):
        results, summary = reconcile_sales(
            [("package-3", 0)],
            [("package-3", 0, "Paquete de 2 productos", 2)],
            {"Paquete de 2 productos": "cross"},
        )

        self.assertEqual(results[0]["category"], "matched")
        self.assertEqual(results[0]["ml_total"], "0.00")
        self.assertEqual(summary["coincidencias"], 1)

    def test_new_sale_is_listed_when_odoo_does_not_have_its_key(self):
        export_details = {
            "order_date": "2025-06-17T14:41:14",
            "shipment_id": None,
            "buyer": None,
            "reference_sku": "SKU-1002",
            "order_lines": [{
                "sku": "SKU-1002",
                "title": "Producto",
                "units": 1,
                "suggested_unit_price": 25.5,
            }],
        }
        results, summary = reconcile_sales(
            [],
            [("1002", 25.5, "Entregado", 0, None, export_details)],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "new")
        self.assertEqual(results[0]["sale_number"], "1002")
        self.assertEqual(results[0]["ml_total"], "25.50")
        self.assertEqual(results[0]["export_details"], {**export_details, "ml_status": "Entregado"})
        self.assertEqual(summary["nuevas"], 1)

    def test_changed_total_has_its_own_category(self):
        results, summary = reconcile_sales(
            [("1003", 30)],
            [("1003", 31, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "amount_mismatch")
        self.assertEqual(results[0]["odoo_total"], "30.00")
        self.assertEqual(results[0]["ml_total"], "31.00")
        self.assertEqual(summary["diferencias_importe"], 1)

    def test_duplicate_odoo_key_is_not_comparable_and_missing_odoo_keys_are_ignored(self):
        results, summary = reconcile_sales(
            [("1004", 10), ("1004", 10), (None, 5)],
            [("1004", 10, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "non_comparable")
        self.assertIn("duplicado", results[0]["reason"])
        self.assertEqual(summary["odoo_sin_numero_ignorados"], 1)
        self.assertEqual(summary["no_comparables"], 1)

    def test_odoo_sale_without_marketplace_match_is_listed(self):
        results, summary = reconcile_sales(
            [("00101", 45.5)],
            [("102", 20, "Entregado")],
            CROSS_STATUSES,
        )

        odoo_only = next(result for result in results if result["category"] == "odoo_only")
        self.assertEqual(odoo_only["sale_number"], "00101")
        self.assertIsNone(odoo_only["ml_total"])
        self.assertEqual(odoo_only["odoo_total"], "45.50")
        self.assertEqual(summary["odoo_sin_ml"], 1)

    def test_sale_date_prefers_marketplace_and_uses_odoo_date_for_odoo_only_sales(self):
        results, _ = reconcile_sales(
            [
                ("1001", 30, "2026-11-17T10:00:00"),
                ("1002", 45.5, "2026-11-18T11:00:00"),
            ],
            [(
                "1001",
                30,
                "Entregado",
                0,
                None,
                {"order_date": "2026-11-16T09:00:00"},
            )],
            CROSS_STATUSES,
        )

        matched = next(result for result in results if result["category"] == "matched")
        odoo_only = next(result for result in results if result["category"] == "odoo_only")
        self.assertEqual(matched["export_details"]["order_date"], "2026-11-16T09:00:00")
        self.assertEqual(odoo_only["export_details"]["order_date"], "2026-11-18T11:00:00")

    def test_unmatched_odoo_rows_with_invalid_or_duplicate_totals_are_not_comparable(self):
        results, summary = reconcile_sales(
            [("103", None), ("104", 10), ("104", 11)],
            [],
            CROSS_STATUSES,
        )

        self.assertEqual({result["category"] for result in results}, {"non_comparable"})
        self.assertEqual(len(results), 2)
        self.assertEqual(summary["odoo_sin_ml"], 0)
        self.assertEqual(summary["no_comparables"], 2)

    def test_sale_numbers_keep_leading_zeroes_remove_hash_prefix_and_trim_whitespace(self):
        self.assertEqual(normalize_sale_number(" 001.0 "), "001.0")
        self.assertEqual(normalize_sale_number(" 001 "), "001")
        self.assertEqual(normalize_sale_number(" # 001 "), "001")
        self.assertEqual(normalize_sale_number(1.0), "1")

    def test_sale_number_with_hash_matches_same_number_without_hash(self):
        results, summary = reconcile_sales(
            [("2000016289177439", 10)],
            [("#2000016289177439", 10, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "matched")
        self.assertEqual(results[0]["sale_number"], "2000016289177439")
        self.assertEqual(summary["coincidencias"], 1)

    def test_sales_with_different_leading_zeroes_do_not_match(self):
        results, summary = reconcile_sales(
            [("00105", 10)],
            [("105", 10, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual({result["category"] for result in results}, {"new", "odoo_only"})
        self.assertEqual(summary["coincidencias"], 0)

    def test_marketplace_row_without_sale_number_is_special(self):
        results, summary = reconcile_sales([], [(None, 10, "Entregado")], CROSS_STATUSES)

        self.assertEqual(results[0]["category"], "non_comparable")
        self.assertEqual(results[0]["sale_number"], None)
        self.assertEqual(summary["no_comparables"], 1)

    def test_configured_special_and_pending_states_are_separated(self):
        results, summary = reconcile_sales(
            [],
            [
                ("1005", 20, "Cancelada"),
                ("1006", 30, "En camino"),
            ],
            {"Cancelada": "special", "En camino": "pending"},
        )

        self.assertEqual({result["category"] for result in results}, {"special", "pending"})
        self.assertEqual(summary["casos_especiales"], 1)
        self.assertEqual(summary["pendientes_logisticos"], 1)
        self.assertEqual(summary["nuevas"], 0)

    def test_unconfigured_status_stops_the_run(self):
        with self.assertRaises(UnconfiguredStatusError):
            reconcile_sales([], [("1007", 25, "Estado nuevo")], CROSS_STATUSES)

    def test_unconfigured_status_is_checked_before_odoo_rows(self):
        def unexpected_odoo_rows():
            raise AssertionError("Odoo rows should not be read before status configuration")
            yield

        with self.assertRaises(UnconfiguredStatusError):
            reconcile_sales(unexpected_odoo_rows(), [("1008", 25, "Estado nuevo")], {})


if __name__ == "__main__":
    unittest.main()
