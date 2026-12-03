import io
import json
import unittest
from datetime import datetime
from types import SimpleNamespace

from fastapi import HTTPException
from openpyxl import load_workbook

from app.main import QUOTATION_COLUMNS, build_quotations_workbook


class QuotationExportTests(unittest.TestCase):
    def test_exports_sales_and_package_components_as_quotation_lines(self):
        results = [
            SimpleNamespace(
                sale_number="200001",
                export_details=json.dumps({
                    "order_date": "2025-06-17T14:41:14.997000",
                    "shipment_id": "SHIP-1",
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
                export_details=json.dumps({
                    "order_date": "2025-06-18",
                    "shipment_id": "SHIP-2",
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
        self.assertEqual(sheet.max_row, 4)
        self.assertEqual(sheet["B2"].value, "MERCADO LIBRE P. EN GRAL.")
        self.assertEqual(sheet["C2"].value, datetime(2025, 6, 17, 14, 41, 14, 997000))
        self.assertEqual(sheet["F2"].value, "SKU-ONE")
        self.assertEqual(sheet["G2"].value, 2)
        self.assertEqual(sheet["H2"].value, 70)
        self.assertEqual(sheet["J2"].value, "Sitio web")
        self.assertEqual(sheet["K2"].value, "ML Full")
        self.assertEqual(sheet["L2"].value, "Gastos en general")
        self.assertEqual(sheet["M2"].value, "MercadoLibre")
        self.assertEqual(sheet["N2"].value, "SKU-ONE / SHIP-1")
        self.assertEqual(sheet["P2"].value, "200001")

        self.assertEqual(sheet["F3"].value, "SKU-A")
        self.assertEqual(sheet["G3"].value, 1)
        self.assertEqual(sheet["H3"].value, 25.5)
        self.assertEqual(sheet["J3"].value, "Sitio web")
        self.assertEqual(sheet["K3"].value, "ML Full")
        self.assertEqual(sheet["L3"].value, "Gastos en general")
        self.assertEqual(sheet["M3"].value, "MercadoLibre")
        self.assertEqual(sheet["N3"].value, "SKU-PACK / SHIP-2")
        self.assertEqual(sheet["P3"].value, "200002")
        self.assertEqual(sheet["F4"].value, "SKU-B")
        self.assertEqual(sheet["G4"].value, 2)
        self.assertEqual(sheet["H4"].value, 30)
        self.assertIsNone(sheet["B4"].value)
        self.assertIsNone(sheet["J4"].value)
        self.assertIsNone(sheet["K4"].value)
        self.assertIsNone(sheet["P4"].value)

    def test_preserves_empty_sku_side_when_package_has_only_shipment_id(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="200003",
                export_details=json.dumps({
                    "order_date": None,
                    "shipment_id": "SHIP-3",
                    "reference_sku": None,
                    "order_lines": [{"sku": "COMPONENT", "units": 1, "suggested_unit_price": 0}],
                }),
            ),
        ])

        self.assertEqual(workbook["Quotations"]["N2"].value, " / SHIP-3")
        self.assertEqual(workbook["Quotations"]["J2"].value, "Sitio web")
        self.assertEqual(workbook["Quotations"]["K2"].value, "ML Full")
        self.assertEqual(workbook["Quotations"]["L2"].value, "Gastos en general")
        self.assertEqual(workbook["Quotations"]["M2"].value, "MercadoLibre")

    def test_omits_separator_when_shipment_id_is_missing(self):
        workbook = build_quotations_workbook([
            SimpleNamespace(
                sale_number="200005",
                export_details=json.dumps({
                    "order_date": None,
                    "shipment_id": None,
                    "reference_sku": "SKU-5",
                    "order_lines": [{"sku": "SKU-5", "units": 1, "suggested_unit_price": 10}],
                }),
            ),
        ])

        self.assertEqual(workbook["Quotations"]["N2"].value, "SKU-5")
        self.assertEqual(workbook["Quotations"]["J2"].value, "Sitio web")
        self.assertEqual(workbook["Quotations"]["K2"].value, "ML Full")
        self.assertEqual(workbook["Quotations"]["L2"].value, "Gastos en general")
        self.assertEqual(workbook["Quotations"]["M2"].value, "MercadoLibre")

    def test_rejects_results_without_persisted_product_details(self):
        with self.assertRaises(HTTPException) as error:
            build_quotations_workbook([SimpleNamespace(sale_number="200004", export_details=None)])

        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("vuelva a ejecutar el cruce", error.exception.detail)


if __name__ == "__main__":
    unittest.main()
