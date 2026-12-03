import asyncio
import json
import tempfile
import unittest
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import Headers, UploadFile
from starlette.responses import FileResponse

import app.main as main
from app.database import Base
from app.models import AuditLog, ReferenceChange, Role, ShippingReference, User
from app.schemas import ReferenceCatalogUpdate, ReferenceCreate, ReferencePacking, ReferenceUpdate


class ReferenceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.temp_upload_dir = tempfile.TemporaryDirectory()
        self.original_upload_dir = main.REFERENCE_UPLOAD_DIR
        main.REFERENCE_UPLOAD_DIR = Path(self.temp_upload_dir.name)

        self.vendor_role = Role(
            name="Vendedor",
            permissions=json.dumps(main.REFERENCE_ROLE_PERMISSIONS["Vendedor"]),
        )
        self.accounting_role = Role(
            name="Contabilidad",
            permissions=json.dumps(main.REFERENCE_ROLE_PERMISSIONS["Contabilidad"]),
        )
        self.warehouse_role = Role(
            name="Almacén",
            permissions=json.dumps(main.REFERENCE_ROLE_PERMISSIONS["Almacén"]),
        )
        self.admin_role = Role(name="Administrador", permissions='["admin"]')
        self.vendor = User(
            username="seller",
            full_name="Vendedor Uno",
            password_hash="unused",
            roles=[self.vendor_role],
        )
        self.other_vendor = User(
            username="seller-two",
            full_name="Vendedor Dos",
            password_hash="unused",
            roles=[self.vendor_role],
        )
        self.accountant = User(
            username="accountant",
            full_name="Contabilidad",
            password_hash="unused",
            roles=[self.accounting_role],
        )
        self.warehouse = User(
            username="warehouse",
            full_name="Almacén",
            password_hash="unused",
            roles=[self.warehouse_role],
        )
        self.admin = User(
            username="administrator",
            full_name="Administrador",
            password_hash="unused",
            roles=[self.admin_role],
        )
        self.db.add_all([self.vendor, self.other_vendor, self.accountant, self.warehouse, self.admin])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()
        main.REFERENCE_UPLOAD_DIR = self.original_upload_dir
        self.temp_upload_dir.cleanup()

    def create_reference(self, user=None, **overrides):
        values = {
            "origin": "Mercado Libre",
            "sale_number": "SALE-100",
            "quote_number": "QUOTE-100",
            "amount": "125.50",
        }
        values.update(overrides)
        return main.create_reference(ReferenceCreate(**values), self.db, user or self.vendor)

    def create_complete_reference(self, user=None, **overrides):
        address = {
            "postal_code": "03100",
            "street": "Calle Uno",
            "exterior_number": "10",
            "neighborhood": "Del Valle",
            "municipality": "Benito Juárez",
            "state": "CDMX",
        }
        address.update(overrides)
        return self.create_reference(user=user, **address)

    def test_creates_global_annual_reference_codes_and_rejects_active_duplicates(self):
        first = self.create_reference()
        second = self.create_reference(origin="Amazon", sale_number="SALE-200")

        self.assertRegex(first["reference_code"], r"^LTL-ML-\d{4}-000001$")
        self.assertRegex(second["reference_code"], r"^LTL-AM-\d{4}-000002$")
        with self.assertRaises(HTTPException) as error:
            self.create_reference()
        self.assertEqual(error.exception.status_code, 409)

    def test_requires_complete_address_before_accounting_can_mark_paid(self):
        reference = self.create_reference()

        with self.assertRaises(HTTPException) as error:
            main.mark_reference_paid(reference["id"], self.db, self.accountant)
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.db.query(ShippingReference).one().status, "PENDIENTE")

        main.update_reference(
            reference["id"],
            ReferenceUpdate(
                amount="130.75",
                postal_code="03100",
                street="Calle Uno",
                exterior_number="10",
                neighborhood="Del Valle",
                municipality="Benito Juárez",
                state="CDMX",
            ),
            self.db,
            self.vendor,
        )
        self.assertEqual(self.db.query(ShippingReference).one().amount, Decimal("130.75"))
        updated = main.mark_reference_paid(reference["id"], self.db, self.accountant)
        self.assertEqual(updated["status"], "PAGADO")
        self.assertIsNotNone(updated["paid_at"])

    def test_full_payment_packing_shipping_flow_is_audited(self):
        reference = self.create_complete_reference()
        paid = main.mark_reference_paid(reference["id"], self.db, self.accountant)
        packed = main.start_reference_packing(
            reference["id"],
            ReferencePacking(carrier="DHL", tracking_number="TRACK-1"),
            self.db,
            self.warehouse,
        )
        shipped = main.ship_reference(reference["id"], self.db, self.warehouse)

        self.assertEqual(paid["status"], "PAGADO")
        self.assertEqual(packed["status"], "EN_PROCESO_EMBALAJE")
        self.assertEqual(shipped["status"], "ENVIADO")
        actions = [
            item.action
            for item in self.db.query(ReferenceChange)
            .filter(ReferenceChange.reference_id == reference["id"])
            .order_by(ReferenceChange.created_at)
        ]
        self.assertEqual(actions, ["CREADO", "MARCADO_PAGADO", "INICIADO_EMBALAJE", "MARCADO_ENVIADO"])
        self.assertEqual(self.db.query(AuditLog).filter(AuditLog.action.like("referencias.%")).count(), 4)

    def test_warehouse_view_redacts_financial_fields_and_seller_scope_is_enforced(self):
        reference = self.create_complete_reference()

        with self.assertRaises(HTTPException) as error:
            main.get_reference(reference["id"], self.db, self.other_vendor)
        self.assertEqual(error.exception.status_code, 404)

        main.mark_reference_paid(reference["id"], self.db, self.accountant)
        warehouse_detail = main.get_reference(reference["id"], self.db, self.warehouse)
        self.assertIsNone(warehouse_detail["amount"])
        self.assertIsNone(warehouse_detail["quote_number"])
        self.assertIsNone(warehouse_detail["seller_id"])
        self.assertEqual(warehouse_detail["proofs"], [])

    def test_lists_are_scoped_and_paginated(self):
        first = self.create_reference(sale_number="SALE-1")
        self.create_reference(user=self.other_vendor, sale_number="SALE-2")

        page = main.list_references(
            status="PENDIENTE",
            origin=None,
            search=None,
            seller_id=None,
            created_from=None,
            created_to=None,
            limit=1,
            offset=0,
            db=self.db,
            user=self.vendor,
        )
        self.assertEqual(page["total"], 1)
        self.assertEqual([item["id"] for item in page["items"]], [first["id"]])

        with self.assertRaises(HTTPException) as error:
            main.list_references(
                status="PENDIENTE",
                origin=None,
                search=None,
                seller_id=None,
                created_from=None,
                created_to=None,
                limit=20,
                offset=0,
                db=self.db,
                user=self.warehouse,
            )
        self.assertEqual(error.exception.status_code, 403)

    def test_combined_vendor_and_warehouse_permissions_keep_scope_and_redaction(self):
        hybrid_role = Role(
            name="Vendedor almacén",
            permissions=json.dumps(
                main.REFERENCE_ROLE_PERMISSIONS["Vendedor"] + main.REFERENCE_ROLE_PERMISSIONS["Almacén"]
            ),
        )
        hybrid = User(
            username="seller-warehouse",
            full_name="Vendedor y almacén",
            password_hash="unused",
            roles=[hybrid_role],
        )
        self.db.add(hybrid)
        self.db.commit()
        own = self.create_reference(user=hybrid, sale_number="HYBRID-1")
        other = self.create_complete_reference(user=self.other_vendor, sale_number="OTHER-1")

        pending = main.list_references(
            status=None, origin=None, search=None, seller_id=None,
            created_from=None, created_to=None, limit=20, offset=0,
            db=self.db, user=hybrid,
        )
        self.assertEqual([item["id"] for item in pending["items"]], [own["id"]])

        main.mark_reference_paid(other["id"], self.db, self.accountant)
        operational = main.get_reference(other["id"], self.db, hybrid)
        own_view = main.get_reference(own["id"], self.db, hybrid)
        self.assertIsNone(operational["amount"])
        self.assertEqual(own_view["amount"], "125.50")

    def test_only_accounting_can_confirm_payment(self):
        reference = self.create_complete_reference()

        with self.assertRaises(HTTPException) as error:
            main.mark_reference_paid(reference["id"], self.db, self.vendor)
        self.assertEqual(error.exception.status_code, 403)

    def test_admin_can_assign_seller_and_inactive_origins_are_rejected(self):
        created = self.create_reference(
            user=self.admin,
            seller_id=self.vendor.id,
            origin="Amazon",
        )
        self.assertEqual(created["seller_id"], self.vendor.id)

        main.update_reference_catalog(
            ReferenceCatalogUpdate(
                origins=["Amazon"],
                carriers=["DHL"],
                cancellation_reasons=["Otro"],
                bank_name="Banco",
                account_number="123",
                clabe="",
                account_holder="Laitled",
            ),
            self.db,
            self.admin,
        )
        with self.assertRaises(HTTPException) as error:
            self.create_reference(user=self.vendor, origin="TikTok", sale_number="SALE-300")
        self.assertEqual(error.exception.status_code, 422)

    def test_closed_sale_can_be_reused_but_gets_a_new_global_number(self):
        reference = self.create_complete_reference()
        main.mark_reference_paid(reference["id"], self.db, self.accountant)
        main.start_reference_packing(
            reference["id"],
            ReferencePacking(carrier="DHL", tracking_number="TRACK-1"),
            self.db,
            self.warehouse,
        )
        main.ship_reference(reference["id"], self.db, self.warehouse)
        next_reference = self.create_reference()

        self.assertNotEqual(reference["reference_code"], next_reference["reference_code"])
        self.assertEqual(next_reference["status"], "PENDIENTE")

    def test_payment_proofs_are_private_and_restricted_to_accounting(self):
        reference = self.create_reference()
        file = UploadFile(
            file=BytesIO(b"%PDF-1.7\nproof"),
            filename="proof.pdf",
            headers=Headers({"content-type": "application/pdf"}),
        )
        uploaded = asyncio.run(main.upload_reference_proof(reference["id"], file, self.db, self.accountant))

        with self.assertRaises(HTTPException) as error:
            main.download_reference_proof(reference["id"], uploaded["id"], self.db, self.vendor)
        self.assertEqual(error.exception.status_code, 403)
        response = main.download_reference_proof(reference["id"], uploaded["id"], self.db, self.accountant)
        self.assertIsInstance(response, FileResponse)
        self.assertEqual(Path(response.path).read_bytes(), b"%PDF-1.7\nproof")


if __name__ == "__main__":
    unittest.main()
