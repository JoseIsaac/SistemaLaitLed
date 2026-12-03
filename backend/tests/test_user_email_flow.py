import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

import app.main as main
from app.database import Base
from app.mailer import MailerConfigurationError, send_temporary_password
from app.models import Role, Session, User
from app.schemas import PasswordChange, UserCreate


class UserEmailFlowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.admin_role = Role(name="Administrador", permissions='["admin"]')
        self.admin = User(
            username="admin",
            full_name="Administrador",
            email=main.LEGACY_USER_EMAIL,
            password_hash="unused",
            roles=[self.admin_role],
        )
        self.db.add(self.admin)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    @patch.dict(
        os.environ,
        {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "mailer@example.com",
            "SMTP_PASSWORD": "smtp-test-password",
            "SMTP_FROM": "LAITLED <mailer@example.com>",
            "SMTP_USE_SSL": "false",
            "SMTP_STARTTLS": "true",
        },
        clear=True,
    )
    @patch("app.mailer.smtplib.SMTP")
    def test_mailer_uses_starttls_and_includes_temporary_credentials(self, smtp_factory):
        smtp = smtp_factory.return_value.__enter__.return_value
        smtp.send_message.return_value = {}

        send_temporary_password("user@example.com", "user1<&", "temporary-secret<&")

        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("mailer@example.com", "smtp-test-password")
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "user@example.com")
        plain_body = message.get_body(preferencelist=("plain",)).get_content()
        html_body = message.get_body(preferencelist=("html",)).get_content()
        self.assertIn("temporary-secret<&", plain_body)
        self.assertIn("user1&lt;&amp;", html_body)
        self.assertIn("temporary-secret&lt;&amp;", html_body)
        self.assertIn('src="cid:laitled-logo"', html_body)
        logo = next(part for part in message.walk() if part.get_content_maintype() == "image")
        self.assertEqual(logo["Content-ID"], "<laitled-logo>")

    @patch.dict(os.environ, {}, clear=True)
    def test_mailer_rejects_missing_smtp_configuration(self):
        with self.assertRaises(MailerConfigurationError):
            send_temporary_password("user@example.com", "user1", "temporary-secret")

    def test_create_user_generates_and_emails_a_temporary_password(self):
        payload = UserCreate(
            username="nuevo",
            full_name="Usuario Nuevo",
            email="Nuevo@Example.com",
        )

        with patch("app.main.send_temporary_password") as send_email:
            result = main.create_user(payload, self.db, self.admin)

        created = self.db.query(User).filter(User.username == "nuevo").one()
        temporary_password = send_email.call_args.args[2]
        self.assertEqual(result["email"], "nuevo@example.com")
        self.assertTrue(result["must_change_password"])
        self.assertTrue(main.pwd_context.verify(temporary_password, created.password_hash))
        self.assertNotIn("password", result)

    def test_email_failure_is_explicit_and_user_is_not_created(self):
        payload = UserCreate(
            username="correo-fallido",
            full_name="Correo Fallido",
            email="fallido@example.com",
        )

        with patch(
            "app.main.send_temporary_password",
            side_effect=MailerConfigurationError("missing SMTP"),
        ):
            with self.assertRaises(HTTPException) as error:
                main.create_user(payload, self.db, self.admin)

        self.assertEqual(error.exception.status_code, 503)
        self.assertFalse(error.exception.detail["user_created"])
        self.assertIsNone(self.db.query(User).filter(User.username == "correo-fallido").first())

    def test_admin_reset_emails_new_temporary_password_and_invalidates_sessions(self):
        target = User(
            username="target",
            full_name="Usuario Objetivo",
            email="target@example.com",
            password_hash="old-hash",
        )
        self.db.add(target)
        self.db.flush()
        self.db.add_all(
            [
                Session(
                    id="old-session",
                    user_id=target.id,
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                ),
                Session(
                    id="admin-session",
                    user_id=self.admin.id,
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                ),
            ]
        )
        self.db.commit()

        with patch("app.main.send_temporary_password") as send_email:
            result = main.reset_user_password(target.id, self.db, self.admin)

        updated = self.db.query(User).filter(User.id == target.id).one()
        self.assertTrue(updated.must_change_password)
        self.assertEqual(result["message"], "Se envió una contraseña temporal a target@example.com")
        self.assertEqual(send_email.call_args.args[:2], ("target@example.com", "target"))
        self.assertIsNotNone(self.db.query(Session).filter(Session.id == "admin-session").first())
        self.assertIsNone(self.db.query(Session).filter(Session.id == "old-session").first())

    def test_failed_reset_email_keeps_existing_password_and_sessions(self):
        target = User(
            username="target",
            full_name="Usuario Objetivo",
            email="target@example.com",
            password_hash="old-hash",
        )
        self.db.add(target)
        self.db.flush()
        self.db.add(
            Session(
                id="old-session",
                user_id=target.id,
                expires_at=datetime.utcnow() + timedelta(hours=1),
            )
        )
        self.db.commit()

        with patch(
            "app.main.send_temporary_password",
            side_effect=MailerConfigurationError("missing SMTP"),
        ):
            with self.assertRaises(HTTPException) as error:
                main.reset_user_password(target.id, self.db, self.admin)

        self.assertEqual(error.exception.status_code, 503)
        self.assertFalse(error.exception.detail["password_reset"])
        self.assertEqual(self.db.query(User).filter(User.id == target.id).one().password_hash, "old-hash")
        self.assertIsNotNone(self.db.query(Session).filter(Session.id == "old-session").first())

    def test_temporary_password_change_keeps_current_session_only(self):
        target = User(
            username="target",
            full_name="Usuario Objetivo",
            email="target@example.com",
            password_hash=main.pwd_context.hash("temporary-password"),
            must_change_password=True,
        )
        self.db.add(target)
        self.db.flush()
        self.db.add_all(
            [
                Session(
                    id="current-session",
                    user_id=target.id,
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                ),
                Session(
                    id="other-session",
                    user_id=target.id,
                    expires_at=datetime.utcnow() + timedelta(hours=1),
                ),
            ]
        )
        self.db.commit()

        updated = main.change_temporary_password(
            PasswordChange(new_password="new-strong-password"),
            "Bearer current-session",
            self.db,
            target,
        )

        self.assertFalse(updated["must_change_password"])
        self.assertTrue(main.pwd_context.verify("new-strong-password", target.password_hash))
        self.assertIsNotNone(self.db.query(Session).filter(Session.id == "current-session").first())
        self.assertIsNone(self.db.query(Session).filter(Session.id == "other-session").first())

    def test_temporary_password_session_cannot_access_other_routes(self):
        target = User(
            username="target",
            full_name="Usuario Objetivo",
            email="target@example.com",
            password_hash="temporary-hash",
            must_change_password=True,
        )
        self.db.add(target)
        self.db.flush()
        self.db.add(
            Session(
                id="temporary-session",
                user_id=target.id,
                expires_at=datetime.utcnow() + timedelta(hours=1),
            )
        )
        self.db.commit()

        def request_for(path):
            return Request(
                {
                    "type": "http",
                    "http_version": "1.1",
                    "method": "GET",
                    "scheme": "http",
                    "path": path,
                    "raw_path": path.encode(),
                    "query_string": b"",
                    "headers": [],
                    "server": ("testserver", 80),
                    "client": ("testclient", 123),
                }
            )

        with self.assertRaises(HTTPException) as error:
            main.require_user(request_for("/api/v1/users"), "Bearer temporary-session", self.db)
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(
            main.require_user(
                request_for("/api/v1/auth/change-password"),
                "Bearer temporary-session",
                self.db,
            ).id,
            target.id,
        )

    def test_migration_backfills_existing_users_without_changing_existing_email(self):
        legacy_engine = create_engine("sqlite:///:memory:")
        with legacy_engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE core_users ("
                    "id VARCHAR PRIMARY KEY, username VARCHAR, full_name VARCHAR, "
                    "password_hash VARCHAR, active BOOLEAN, created_at TIMESTAMP, email VARCHAR)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO core_users (id, username, full_name, password_hash, active) "
                    "VALUES "
                    "('old-user', 'old', 'Usuario Existente', 'hash', 1), "
                    "('old-user-2', 'old2', 'Usuario Existente Dos', 'hash', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO core_users (id, username, full_name, password_hash, active, email) "
                    "VALUES ('user-with-email', 'known', 'Usuario Con Correo', 'hash', 1, 'known@example.com')"
                )
            )
        try:
            main.ensure_user_auth_columns(legacy_engine)
            with legacy_engine.connect() as connection:
                rows = {
                    row.id: row
                    for row in connection.execute(
                        text("SELECT id, email, must_change_password FROM core_users")
                    )
                }
            self.assertEqual(rows["old-user"].email, main.LEGACY_USER_EMAIL)
            self.assertEqual(rows["old-user-2"].email, main.LEGACY_USER_EMAIL)
            self.assertFalse(rows["old-user"].must_change_password)
            self.assertEqual(rows["user-with-email"].email, "known@example.com")
            self.assertIn("email", {column["name"] for column in inspect(legacy_engine).get_columns("core_users")})
        finally:
            legacy_engine.dispose()

    def test_migration_adds_and_backfills_missing_email_column(self):
        legacy_engine = create_engine("sqlite:///:memory:")
        with legacy_engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE core_users ("
                    "id VARCHAR PRIMARY KEY, username VARCHAR, full_name VARCHAR, "
                    "password_hash VARCHAR, active BOOLEAN, created_at TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO core_users (id, username, full_name, password_hash, active) "
                    "VALUES ('old-user', 'old', 'Usuario Existente', 'hash', 1)"
                )
            )
        try:
            main.ensure_user_auth_columns(legacy_engine)
            with legacy_engine.connect() as connection:
                row = connection.execute(
                    text("SELECT email, must_change_password FROM core_users WHERE id = 'old-user'")
                ).one()
            self.assertEqual(row.email, main.LEGACY_USER_EMAIL)
            self.assertFalse(row.must_change_password)
            self.assertIn("email", {column["name"] for column in inspect(legacy_engine).get_columns("core_users")})
        finally:
            legacy_engine.dispose()


if __name__ == "__main__":
    unittest.main()
