import asyncio
import io
import json
import unittest

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.main import export_run
from app.models import ReconRun, ReconRunResult, Role, User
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
        self.db.add_all([self.first_result, self.second_result])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_exports_only_selected_new_sales(self):
        response = export_run(
            self.run.id,
            RunExportRequest(result_ids=[self.second_result.id]),
            self.db,
            self.user,
        )

        async def read_body():
            return b"".join([chunk async for chunk in response.body_iterator])

        workbook = load_workbook(io.BytesIO(asyncio.run(read_body())), data_only=True)
        sheet = workbook["Quotations"]

        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet["P2"].value, "200002")
        self.assertEqual(sheet["F2"].value, "SKU-2")
        self.assertEqual(sheet["J2"].value, "Sitio web")
        self.assertEqual(sheet["K2"].value, "ML Full")
        self.assertEqual(sheet["L2"].value, "Gastos en general")
        self.assertEqual(sheet["M2"].value, "MercadoLibre")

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
