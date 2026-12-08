import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import PatternFill
from sqlalchemy import create_engine, inspect, text

from app.main import (
    MERCADO_LIBRE_COLUMNS,
    ensure_recon_export_details_column,
    ensure_recon_exported_at_column,
    ensure_recon_package_details_column,
    read_mercado_libre_match_rows,
)


PACKAGE_HEADER_FILL = PatternFill(fill_type="solid", fgColor="FFB7B7B7")
PACKAGE_HEADER_UNITS_FILL = PatternFill(fill_type="solid", fgColor="FFF4CCCC")
PACKAGE_COMPONENT_FILL = PatternFill(fill_type="solid", fgColor="FFF3F3F3")


def create_report(rows):
    file_descriptor, filename = tempfile.mkstemp(suffix=".xlsx")
    os.close(file_descriptor)
    path = Path(filename)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Ventas MX"
    for column, header in enumerate(MERCADO_LIBRE_COLUMNS, start=1):
        sheet.cell(row=6, column=column, value=header)

    for row_number, row in enumerate(rows, start=7):
        sale_number, total, status, row_type, *details = row
        sku, title, units, suggested_unit_price, order_date, shipment_id, buyer = (
            details + [None, None, None, None, None, None, None]
        )[:7]
        sheet.cell(row=row_number, column=1, value=sale_number)
        sheet.cell(row=row_number, column=4, value=status)
        sheet.cell(row=row_number, column=9, value=units)
        sheet.cell(row=row_number, column=18, value=total)
        sheet.cell(row=row_number, column=21, value=sku)
        sheet.cell(row=row_number, column=24, value=title)
        sheet.cell(row=row_number, column=26, value=suggested_unit_price)
        sheet.cell(
            row=row_number,
            column=MERCADO_LIBRE_COLUMNS.index("Fecha de venta") + 1,
            value=order_date,
        )
        sheet.cell(
            row=row_number,
            column=MERCADO_LIBRE_COLUMNS.index("Identificador de envío") + 1,
            value=shipment_id,
        )
        sheet.cell(
            row=row_number,
            column=MERCADO_LIBRE_COLUMNS.index("Comprador") + 1,
            value=buyer,
        )
        if row_type == "package":
            sheet.cell(row=row_number, column=4).fill = PACKAGE_HEADER_FILL
            sheet.cell(row=row_number, column=51).fill = PACKAGE_HEADER_UNITS_FILL
        elif row_type == "component":
            sheet.cell(row=row_number, column=4).fill = PACKAGE_COMPONENT_FILL
            sheet.cell(row=row_number, column=51).fill = PACKAGE_COMPONENT_FILL

    workbook.save(path)
    return path


class MercadoLibreMatchRowsTests(unittest.TestCase):
    def test_package_rows_are_attached_to_the_header_and_not_compared_separately(self):
        path = create_report([
            (
                "package-1",
                120,
                "Paquete de 2 productos",
                "package",
                "SKU-PACK",
                "Paquete",
                1,
                120,
                datetime(2025, 6, 17, 14, 41, 14, 997000),
                "SHIP-1",
                "Comprador paquete",
            ),
            ("item-1", None, "En camino", "component", "SKU-A", "Producto A", 1, 25.5),
            ("item-2", None, "Entregado", "component", "SKU-B", "Producto B", 2, 30),
            (
                "sale-2",
                25,
                "Entregado",
                "normal",
                "SKU-C",
                "Producto C",
                3,
                10.25,
                datetime(2025, 6, 18, 9, 0),
                "SHIP-2",
                "Comprador 2",
            ),
        ])
        try:
            self.assertEqual(
                read_mercado_libre_match_rows(path),
                [
                    (
                        "package-1",
                        120,
                        "Paquete de 2 productos",
                        2,
                        [
                            {
                                "sku": "SKU-A",
                                "title": "Producto A",
                                "units": 1,
                                "suggested_unit_price": 25.5,
                            },
                            {
                                "sku": "SKU-B",
                                "title": "Producto B",
                                "units": 2,
                                "suggested_unit_price": 30,
                            },
                        ],
                        {
                            "order_date": "2025-06-17T14:41:14.997000",
                            "shipment_id": "SHIP-1",
                            "buyer": "Comprador paquete",
                            "reference_sku": "SKU-PACK",
                            "order_lines": [
                                {
                                    "sku": "SKU-A",
                                    "title": "Producto A",
                                    "units": 1,
                                    "suggested_unit_price": 25.5,
                                },
                                {
                                    "sku": "SKU-B",
                                    "title": "Producto B",
                                    "units": 2,
                                    "suggested_unit_price": 30,
                                },
                            ],
                        },
                    ),
                    (
                        "sale-2",
                        25,
                        "Entregado",
                        0,
                        None,
                        {
                            "order_date": "2025-06-18T09:00:00",
                            "shipment_id": "SHIP-2",
                            "buyer": "Comprador 2",
                            "reference_sku": "SKU-C",
                            "order_lines": [
                                {
                                    "sku": "SKU-C",
                                    "title": "Producto C",
                                    "units": 3,
                                    "suggested_unit_price": 10.25,
                                }
                            ],
                        },
                    ),
                ],
            )
        finally:
            path.unlink(missing_ok=True)

    def test_rejects_package_without_expected_component_format(self):
        path = create_report([
            ("package-1", 120, "Paquete de 2 productos", "package"),
            ("item-1", None, "En camino", "component"),
            ("item-2", None, "Entregado", "normal"),
        ])
        try:
            with self.assertRaises(HTTPException) as error:
                read_mercado_libre_match_rows(path)
            self.assertEqual(error.exception.status_code, 409)
            self.assertIn("formato esperado", error.exception.detail)
        finally:
            path.unlink(missing_ok=True)

    def test_adds_package_details_column_to_existing_result_table(self):
        test_engine = create_engine("sqlite:///:memory:")
        table_name = "cruce_recon_run_results"
        with test_engine.begin() as connection:
            connection.execute(text(f"CREATE TABLE {table_name} (id VARCHAR PRIMARY KEY)"))

        try:
            ensure_recon_package_details_column(test_engine)
            ensure_recon_export_details_column(test_engine)
            ensure_recon_exported_at_column(test_engine)
            ensure_recon_package_details_column(test_engine)
            ensure_recon_export_details_column(test_engine)
            ensure_recon_exported_at_column(test_engine)

            columns = {column["name"] for column in inspect(test_engine).get_columns(table_name)}
            self.assertIn("package_details", columns)
            self.assertIn("export_details", columns)
            self.assertIn("exported_at", columns)
        finally:
            test_engine.dispose()


if __name__ == "__main__":
    unittest.main()
