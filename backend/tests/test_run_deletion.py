import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.main import delete_run
from app.models import AuditLog, ReconRun, ReconRunResult, Role, User


class RunDeletionTests(unittest.TestCase):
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
        self.result = ReconRunResult(
            run_id=self.run.id,
            category="new",
            sale_number="1001",
            ml_total="10.00",
        )
        self.db.add(self.result)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_deletes_run_and_results_and_records_audit(self):
        run_id = self.run.id
        result_id = self.result.id
        response = delete_run(run_id, self.db, self.user)

        self.assertEqual(response, {"ok": True})
        self.assertIsNone(self.db.query(ReconRun).filter_by(id=run_id).first())
        self.assertIsNone(self.db.query(ReconRunResult).filter_by(id=result_id).first())
        self.assertEqual(self.db.query(AuditLog).filter_by(action="runs.delete").count(), 1)

    def test_returns_not_found_for_missing_run(self):
        with self.assertRaises(HTTPException) as error:
            delete_run("missing-run", self.db, self.user)

        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
