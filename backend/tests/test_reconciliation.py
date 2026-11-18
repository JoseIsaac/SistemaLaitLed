import unittest

from app.reconciliation import UnconfiguredStatusError, reconcile_sales


CROSS_STATUSES = {"Entregado": "cross"}


class ReconciliationTests(unittest.TestCase):
    def test_grouped_marketplace_rows_sum_before_comparison(self):
        results, summary = reconcile_sales(
            [("1001", 30)],
            [("1001", 10, "Entregado"), ("1001", 20, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results, [])
        self.assertEqual(summary["sin_cambios"], 1)

    def test_new_sale_is_listed_when_odoo_does_not_have_its_key(self):
        results, summary = reconcile_sales([], [("1002", 25.5, "Entregado")], CROSS_STATUSES)

        self.assertEqual(results[0]["category"], "new")
        self.assertEqual(results[0]["sale_number"], "1002")
        self.assertEqual(results[0]["ml_total"], "25.50")
        self.assertEqual(summary["nuevas"], 1)

    def test_changed_total_is_special(self):
        results, summary = reconcile_sales(
            [("1003", 30)],
            [("1003", 31, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "special")
        self.assertEqual(results[0]["odoo_total"], "30.00")
        self.assertEqual(results[0]["ml_total"], "31.00")
        self.assertEqual(summary["casos_especiales"], 1)

    def test_duplicate_odoo_key_is_special_and_missing_odoo_keys_are_ignored(self):
        results, summary = reconcile_sales(
            [("1004", 10), ("1004", 10), (None, 5)],
            [("1004", 10, "Entregado")],
            CROSS_STATUSES,
        )

        self.assertEqual(results[0]["category"], "special")
        self.assertIn("duplicado", results[0]["reason"])
        self.assertEqual(summary["odoo_sin_numero_ignorados"], 1)

    def test_marketplace_row_without_sale_number_is_special(self):
        results, summary = reconcile_sales([], [(None, 10, "Entregado")], CROSS_STATUSES)

        self.assertEqual(results[0]["category"], "special")
        self.assertEqual(results[0]["sale_number"], None)
        self.assertEqual(summary["casos_especiales"], 1)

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
