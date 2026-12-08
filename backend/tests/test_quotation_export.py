import io
import json
import unittest
from datetime import datetime
from types import SimpleNamespace

from fastapi import HTTPException
from openpyxl import load_workbook

from app.main import QUOTATION_COLUMNS, build_quotations_workbook


class QuotationExportTests(unittest.TestCase):
    def test_exports_spanish_marketplace_datetime_for_odoo(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="2000016331088447",
                ml_total="10.00",
                export_details=json.dumps({
                    "order_date": "1 de diciembre de 2026 13:12 hs.",
                    "buyer": "Comprador de ejemplo",
                    "reference_sku": "SKU-1",
                    "order_lines": [{"sku": "SKU-1", "units": 1, "suggested_unit_price": 10}],
                }),
            ),
        ])

        self.assertEqual(
            workbook["Quotations"]["B2"].value,
            datetime(2026, 12, 1, 13, 12),
        )
        self.assertEqual(workbook["Quotations"]["A2"].value, "MERCADO LIBRE P. EN GRAL.")
        self.assertEqual(workbook["Quotations"]["G2"].value, 10)
        self.assertEqual(workbook["Quotations"]["J2"].value, "Isaac Garcia Rivera")
        self.assertEqual(workbook["Quotations"]["O2"].value, "Comprador de ejemplo")

    def test_exports_sales_and_package_components_as_quotation_lines(self):
        results = [
            SimpleNamespace(
                sale_number="200001",
                ml_total="140.00",
                export_details=json.dumps({
                    "order_date": "2025-06-17T14:41:14.997000",
                    "shipment_id": "SHIP-1",
                    "buyer": "Comprador 1",
                    "reference_sku": "SKU-ONE",
                    "order_lines": [{
                        "sku": "SKU-ONE",
                        "units": 2,
                        "suggested_unit_price": 70,
                    }],
                }),
            ),
            SimpleNamespace(
                sale_number="200002",
                ml_total="100.00",
                export_details=json.dumps({
                    "order_date": "2025-06-18",
                    "shipment_id": "SHIP-2",
                    "buyer": "Comprador 2",
                    "reference_sku": "SKU-PACK",
                    "order_lines": [
                        {"sku": "SKU-A", "units": 1, "suggested_unit_price": 25.5},
                        {"sku": "SKU-B", "units": 2, "suggested_unit_price": 30},
                    ],
                }),
            ),
        ]

        workbook = build_quotations_workbook(results)
        output = io.BytesIO()
        workbook.save(output)
        output.seek(0)
        workbook = load_workbook(output, data_only=True)
        sheet = workbook["Quotations"]

        self.assertEqual(
            [cell.value for cell in sheet[1]],
            QUOTATION_COLUMNS,
        )
        self.assertNotIn("Order Reference", QUOTATION_COLUMNS)
        self.assertEqual(sheet.max_column, len(QUOTATION_COLUMNS))
        self.assertEqual(sheet.max_row, 4)
        self.assertEqual(sheet["A2"].value, "MERCADO LIBRE P. EN GRAL.")
        self.assertEqual(sheet["A3"].value, "MERCADO LIBRE P. EN GRAL.")
        self.assertIsNone(sheet["A4"].value)
        self.assertEqual(sheet["B2"].value, datetime(2025, 6, 17, 14, 41, 14, 997000))
        self.assertEqual(sheet["E2"].value, "SKU-ONE")
        self.assertEqual(sheet["F2"].value, 2)
        self.assertEqual(sheet["G2"].value, 70)
        self.assertEqual(sheet["I2"].value, "Sitio web")
        self.assertEqual(sheet["J2"].value, "Isaac Garcia Rivera")
        self.assertEqual(sheet["K2"].value, "ML Full")
        self.assertEqual(sheet["L2"].value, "Gastos en general")
        self.assertEqual(sheet["M2"].value, "MercadoLibre")
        self.assertEqual(sheet["N2"].value, "SKU-ONE / SHIP-1")
        self.assertEqual(sheet["O2"].value, "Comprador 1")
        self.assertEqual(sheet["Q2"].value, "200001")

        self.assertEqual(sheet["E3"].value, "SKU-A")
        self.assertEqual(sheet["F3"].value, 1)
        self.assertEqual(sheet["G3"].value, 33.33)
        self.assertEqual(sheet["I3"].value, "Sitio web")
        self.assertEqual(sheet["J3"].value, "Isaac Garcia Rivera")
        self.assertEqual(sheet["K3"].value, "ML Full")
        self.assertEqual(sheet["L3"].value, "Gastos en general")
        self.assertEqual(sheet["M3"].value, "MercadoLibre")
        self.assertEqual(sheet["N3"].value, "SKU-PACK / SHIP-2")
        self.assertEqual(sheet["O3"].value, "Comprador 2")
        self.assertEqual(sheet["Q3"].value, "200002")
        self.assertEqual(sheet["E4"].value, "SKU-B")
        self.assertEqual(sheet["F4"].value, 2)
        self.assertEqual(sheet["G4"].value, 33.335)
        self.assertAlmostEqual(
            sheet["F3"].value * sheet["G3"].value + sheet["F4"].value * sheet["G4"].value,
            100.00,
        )
        self.assertIsNone(sheet["A4"].value)
        self.assertIsNone(sheet["I4"].value)
        self.assertIsNone(sheet["J4"].value)
        self.assertIsNone(sheet["O4"].value)
        self.assertIsNone(sheet["Q4"].value)

    def test_write_only_workbook_preserves_all_rows_and_date_format(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="200008",
                ml_total="10.00",
                export_details=json.dumps({
                    "order_date": "2025-06-17T14:41:14.997000",
                    "order_lines": [{"sku": "SKU-8", "units": 1}],
                }),
            ),
        ], write_only=True)
        output = io.BytesIO()
        workbook.save(output)
        output.seek(0)
        exported = load_workbook(output, data_only=True)
        sheet = exported["Quotations"]

        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet["Q2"].value, "200008")
        self.assertEqual(sheet["E2"].value, "SKU-8")
        self.assertEqual(sheet["B2"].value, datetime(2025, 6, 17, 14, 41, 14, 997000))
        self.assertEqual(sheet["B2"].number_format, "yyyy-mm-dd hh:mm:ss.000")

    def test_unit_price_uses_market_total_divided_by_quantity(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="200006",
                ml_total="259.76",
                export_details=json.dumps({
                    "order_lines": [{
                        "sku": "SKU-6",
                        "units": 4,
                        "suggested_unit_price": 119,
                    }],
                }),
            ),
        ])

        self.assertEqual(workbook["Quotations"]["G2"].value, 64.94)

    def test_preserves_empty_sku_side_when_package_has_only_shipment_id(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="200003",
                ml_total="0.00",
                export_details=json.dumps({
                    "order_date": None,
                    "shipment_id": "SHIP-3",
                    "reference_sku": None,
                    "order_lines": [{"sku": "COMPONENT", "units": 1, "suggested_unit_price": 0}],
                }),
            ),
        ])

        self.assertEqual(workbook["Quotations"]["N2"].value, " / SHIP-3")
        self.assertEqual(workbook["Quotations"]["I2"].value, "Sitio web")
        self.assertEqual(workbook["Quotations"]["J2"].value, "Isaac Garcia Rivera")
        self.assertEqual(workbook["Quotations"]["K2"].value, "ML Full")
        self.assertEqual(workbook["Quotations"]["L2"].value, "Gastos en general")
        self.assertEqual(workbook["Quotations"]["M2"].value, "MercadoLibre")

    def test_omits_separator_when_shipment_id_is_missing(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="200005",
                ml_total="10.00",
                export_details=json.dumps({
                    "order_date": None,
                    "shipment_id": None,
                    "reference_sku": "SKU-5",
                    "order_lines": [{"sku": "SKU-5", "units": 1, "suggested_unit_price": 10}],
                }),
            ),
        ])

        self.assertEqual(workbook["Quotations"]["N2"].value, "SKU-5")
        self.assertEqual(workbook["Quotations"]["I2"].value, "Sitio web")
        self.assertEqual(workbook["Quotations"]["J2"].value, "Isaac Garcia Rivera")
        self.assertEqual(workbook["Quotations"]["K2"].value, "ML Full")
        self.assertEqual(workbook["Quotations"]["L2"].value, "Gastos en general")
        self.assertEqual(workbook["Quotations"]["M2"].value, "MercadoLibre")

    def test_rejects_non_positive_quantity_for_unit_price_calculation(self):
        with self.assertRaises(HTTPException) as error:
            build_quotations_workbook([
                SimpleNamespace(
                    sale_number="200007",
                    ml_total="10.00",
                    export_details=json.dumps({
                        "order_lines": [{"sku": "SKU-7", "units": 0}],
                    }),
                ),
            ])

        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("mayor que cero", error.exception.detail)

    def test_rejects_results_without_persisted_product_details(self):
        with self.assertRaises(HTTPException) as error:
            build_quotations_workbook([SimpleNamespace(sale_number="200004", export_details=None)])

        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("vuelva a ejecutar el cruce", error.exception.detail)


if __name__ == "__main__":
    unittest.main()
