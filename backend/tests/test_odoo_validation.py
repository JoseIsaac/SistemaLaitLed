import os
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from openpyxl import Workbook

from app.main import ODOO_COLUMNS, read_odoo_match_rows, validate_odoo_report


def create_report(headers):
    file_descriptor, filename = tempfile.mkstemp(suffix=".xlsx")
    os.close(file_descriptor)
    path = Path(filename)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(headers)
    sheet.append(["S123", "2026-11-17 10:00:00", "Cliente", "2000012345", 125, "Orden de venta"])
    workbook.save(path)
    return path


class OdooValidationTests(unittest.TestCase):
    def test_accepts_the_fixed_six_column_layout(self):
        path = create_report(ODOO_COLUMNS)
        try:
            result = validate_odoo_report(path)
            self.assertEqual(result["row_count"], 1)
            self.assertEqual(result["ml_sale_number_count"], 1)
            self.assertEqual(read_odoo_match_rows(path), [("2000012345", 125, "2026-11-17 10:00:00")])
        finally:
            path.unlink(missing_ok=True)

    def test_rejects_reordered_and_extra_columns(self):
        invalid_headers = [
            list(reversed(ODOO_COLUMNS)),
            ODOO_COLUMNS + ["Columna extra"],
        ]
        for headers in invalid_headers:
            with self.subTest(headers=headers):
                path = create_report(headers)
                try:
                    with self.assertRaises(HTTPException) as error:
                        validate_odoo_report(path)
                    self.assertEqual(error.exception.status_code, 400)
                finally:
                    path.unlink(missing_ok=True)

    def test_match_reader_rejects_a_stale_layout(self):
        path = create_report(ODOO_COLUMNS[:3] + ODOO_COLUMNS[4:])
        try:
            with self.assertRaises(HTTPException) as error:
                read_odoo_match_rows(path)
            self.assertEqual(error.exception.status_code, 409)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
