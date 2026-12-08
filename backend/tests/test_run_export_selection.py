import asyncio
import io
import json
import unittest
from datetime import datetime
from unittest.mock import patch

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.main import (
    backfill_exported_sales,
    delete_run,
    export_odoo_only_run,
    export_run,
    list_run_results,
)
from app.models import ExportedSale, ReconRun, ReconRunResult, Role, User
from app.schemas import RunExportRequest


def export_details(sku):
    return json.dumps({
        "order_date": None,
        "shipment_id": None,
        "reference_sku": sku,
        "order_lines": [{
            "sku": sku,
            "units": 1,
            "suggested_unit_price": 10,
        }],
    })


class RunExportSelectionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine)()
        role = Role(name="Test administrator", permissions='["admin"]')
        self.user = User(
            username="test-admin",
            full_name="Test administrator",
            password_hash="unused",
            roles=[role],
        )
        self.run = ReconRun(
            ml_batch_id="ml-batch",
            odoo_batch_id="odoo-batch",
            created_by="test-admin",
        )
        self.db.add_all([role, self.user, self.run])
        self.db.flush()
        self.first_result = ReconRunResult(
            run_id=self.run.id,
            category="new",
            sale_number="200001",
            ml_total="10.00",
            export_details=export_details("SKU-1"),
        )
        self.second_result = ReconRunResult(
            run_id=self.run.id,
            category="new",
            sale_number="200002",
            ml_total="20.00",
            export_details=export_details("SKU-2"),
        )
        self.odoo_only_result = ReconRunResult(
            run_id=self.run.id,
            category="odoo_only",
            sale_number="300001",
            odoo_total="45.50",
            reason="No se encontró # de venta en el reporte de Mercado Libre",
            export_details=json.dumps({"order_date": "2026-11-18T11:00:00"}),
        )
        self.db.add_all([self.first_result, self.second_result, self.odoo_only_result])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_exports_selected_odoo_only_sales_without_changing_export_state(self):
        response = export_odoo_only_run(
            self.run.id,
            RunExportRequest(result_ids=[self.odoo_only_result.id]),
            self.db,
            self.user,
        )
        async def read_body():
            return b"".join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        workbook = load_workbook(io.BytesIO(body), data_only=True)
        sheet = workbook["Ventas solo en Odoo"]
        self.assertEqual(sheet["A1"].value, "Número de venta")
        self.assertEqual(sheet["B1"].value, "Total Odoo")
        self.assertEqual(sheet["C1"].value, "Detalle")
        self.assertEqual(sheet["A2"].value, "300001")
        self.assertEqual(sheet["B2"].value, "45.50")
        self.assertIsNone(self.odoo_only_result.exported_at)

    def test_lists_sale_date_for_results(self):
        result = next(
            item for item in list_run_results(self.run.id, self.db, self.user)
            if item["id"] == self.odoo_only_result.id
        )

        self.assertEqual(result["sale_date"], "2026-11-18T11:00:00")

    def test_exports_only_selected_new_sales(self):
        response = export_run(
            self.run.id,
            RunExportRequest(result_ids=[self.second_result.id]),
            self.db,
            self.user,
        )
        self.assertIsNotNone(self.second_result.exported_at)
        self.assertIsNone(self.first_result.exported_at)
        exported_result = next(
            item for item in list_run_results(self.run.id, self.db, self.user)
            if item["id"] == self.second_result.id
        )
        self.assertIsNotNone(exported_result["exported_at"])
        self.assertEqual(exported_result["ml_total"], "20.00")
        self.assertEqual(exported_result["export_unit_price"], 20)

        async def read_body():
            return b"".join([chunk async for chunk in response.body_iterator])

        workbook = load_workbook(io.BytesIO(asyncio.run(read_body())), data_only=True)
        sheet = workbook["Quotations"]

        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet["Q2"].value, "200002")
        self.assertEqual(sheet["E2"].value, "SKU-2")
        self.assertEqual(sheet["I2"].value, "Sitio web")
        self.assertEqual(sheet["J2"].value, "Isaac Garcia Rivera")
        self.assertEqual(sheet["K2"].value, "ML Full")
        self.assertEqual(sheet["L2"].value, "Gastos en general")
        self.assertEqual(sheet["M2"].value, "MercadoLibre")
        self.assertEqual(sheet["G2"].value, 20)

    def test_exports_every_selected_sale_across_query_batches(self):
        extra_results = [
            ReconRunResult(
                run_id=self.run.id,
                category="new",
                sale_number=f"{200000 + number:06}",
                ml_total="10.00",
                export_details=export_details(f"SKU-{number}"),
            )
            for number in range(3, 1203)
        ]
        self.db.add_all(extra_results)
        self.db.commit()
        selected_results = [self.first_result, self.second_result, *extra_results]

        with patch("app.main.EXPORT_QUERY_BATCH_SIZE", 500):
            response = export_run(
                self.run.id,
                RunExportRequest(result_ids=[item.id for item in selected_results]),
                self.db,
                self.user,
            )

        async def read_body():
            return b"".join([chunk async for chunk in response.body_iterator])

        workbook = load_workbook(io.BytesIO(asyncio.run(read_body())), data_only=True)
        sheet = workbook["Quotations"]
        exported_sale_numbers = [sheet.cell(row=row, column=17).value for row in range(2, 1204)]
        self.assertEqual(
            exported_sale_numbers,
            [f"{200000 + number:06}" for number in range(1, 1203)],
        )

        exported_ids = {
            item.id
            for item in self.db.query(ReconRunResult).filter(
                ReconRunResult.id.in_([result.id for result in selected_results]),
                ReconRunResult.exported_at.isnot(None),
            )
        }
        self.assertEqual(exported_ids, {item.id for item in selected_results})

    def test_export_unit_price_uses_sale_total_across_all_product_quantities(self):
        self.first_result.export_details = json.dumps({
            "order_date": None,
            "shipment_id": None,
            "reference_sku": "SKU-1",
            "order_lines": [
                {"sku": "SKU-1", "units": 1, "suggested_unit_price": 17.5},
                {"sku": "SKU-2", "units": 1, "suggested_unit_price": 29},
            ],
        })
        self.db.commit()

        response = export_run(
            self.run.id,
            RunExportRequest(result_ids=[self.first_result.id]),
            self.db,
            self.user,
        )

        async def read_body():
            return b"".join([chunk async for chunk in response.body_iterator])

        workbook = load_workbook(io.BytesIO(asyncio.run(read_body())), data_only=True)
        exported_price = workbook["Quotations"]["G2"].value
        second_line_price = workbook["Quotations"]["G3"].value
        listed_result = next(
            item for item in list_run_results(self.run.id, self.db, self.user)
            if item["id"] == self.first_result.id
        )

        self.assertEqual(exported_price, 5)
        self.assertEqual(second_line_price, 5)
        self.assertEqual(exported_price + second_line_price, 10)
        self.assertEqual(listed_result["export_unit_price"], 5)

    def test_lists_first_sku_and_units_for_other_result_categories(self):
        matched_result = ReconRunResult(
            run_id=self.run.id,
            category="matched",
            sale_number="200003",
            ml_total="30.00",
            odoo_total="30.00",
            export_details=json.dumps({
                "order_lines": [
                    {"sku": "SKU-MATCHED", "units": 4, "suggested_unit_price": 7.5},
                    {"sku": "SKU-SECOND", "units": 2, "suggested_unit_price": 9},
                ],
            }),
        )
        self.db.add(matched_result)
        self.db.commit()

        listed_result = next(
            item for item in list_run_results(self.run.id, self.db, self.user)
            if item["id"] == matched_result.id
        )

        self.assertEqual(listed_result["sku"], "SKU-MATCHED")
        self.assertEqual(listed_result["units"], 4)

    def test_package_quantity_stays_in_package_details(self):
        package_result = ReconRunResult(
            run_id=self.run.id,
            category="new",
            sale_number="200004",
            ml_total="30.00",
            package_details=json.dumps([
                {"sku": "SKU-COMPONENT", "units": 2, "suggested_unit_price": 15},
            ]),
            export_details=json.dumps({
                "order_lines": [
                    {"sku": "SKU-COMPONENT", "units": 2, "suggested_unit_price": 15},
                ],
            }),
        )
        self.db.add(package_result)
        self.db.commit()

        listed_result = next(
            item for item in list_run_results(self.run.id, self.db, self.user)
            if item["id"] == package_result.id
        )

        self.assertEqual(listed_result["sku"], "SKU-COMPONENT")
        self.assertIsNone(listed_result["units"])
        self.assertEqual(listed_result["package_details"][0]["units"], 2)

    def test_rejects_reexporting_a_previously_exported_sale(self):
        export_run(
            self.run.id,
            RunExportRequest(result_ids=[self.first_result.id]),
            self.db,
            self.user,
        )

        with self.assertRaises(HTTPException) as error:
            export_run(
                self.run.id,
                RunExportRequest(result_ids=[self.first_result.id]),
                self.db,
                self.user,
            )

        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("ya fueron exportadas", error.exception.detail)

    def test_prevents_exporting_a_sale_again_in_another_run(self):
        sale_number = self.first_result.sale_number
        export_run(
            self.run.id,
            RunExportRequest(result_ids=[self.first_result.id]),
            self.db,
            self.user,
        )
        delete_run(self.run.id, self.db, self.user)
        other_run = ReconRun(
            ml_batch_id="ml-batch-2",
            odoo_batch_id="odoo-batch-2",
            created_by="test-admin",
        )
        self.db.add(other_run)
        self.db.flush()
        repeated_result = ReconRunResult(
            run_id=other_run.id,
            category="new",
            sale_number=sale_number,
            ml_total="10.00",
            export_details=export_details("SKU-1"),
        )
        self.db.add(repeated_result)
        self.db.commit()

        listed_result = next(
            item for item in list_run_results(other_run.id, self.db, self.user)
            if item["id"] == repeated_result.id
        )
        self.assertIsNotNone(listed_result["exported_at"])

        with self.assertRaises(HTTPException) as error:
            export_run(
                other_run.id,
                RunExportRequest(result_ids=[repeated_result.id]),
                self.db,
                self.user,
            )

        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("200001", error.exception.detail)
        self.assertIn("otra corrida", error.exception.detail)

    def test_backfills_existing_export_timestamps_idempotently(self):
        self.first_result.exported_at = datetime(2026, 12, 3, 12, 0)
        self.db.commit()

        backfill_exported_sales(self.db)
        backfill_exported_sales(self.db)

        registry_entries = self.db.query(ExportedSale).filter(
            ExportedSale.company_id == self.run.company_id,
            ExportedSale.sale_number == self.first_result.sale_number,
        ).all()
        self.assertEqual(len(registry_entries), 1)
        self.assertEqual(registry_entries[0].source_run_id, self.run.id)
        self.assertEqual(registry_entries[0].exported_at, self.first_result.exported_at)

    def test_rejects_ids_that_are_not_new_results_in_this_run(self):
        with self.assertRaises(HTTPException) as error:
            export_run(
                self.run.id,
                RunExportRequest(result_ids=["not-a-result"]),
                self.db,
                self.user,
            )

        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("no son ventas nuevas", error.exception.detail)

    def test_rejects_duplicate_selected_ids(self):
        with self.assertRaises(HTTPException) as error:
            export_run(
                self.run.id,
                RunExportRequest(result_ids=[self.first_result.id, self.first_result.id]),
                self.db,
                self.user,
            )

        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("duplicados", error.exception.detail)


if __name__ == "__main__":
    unittest.main()
