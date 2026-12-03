import json
import unittest

from fastapi import HTTPException

import app.main as main
from app.models import Role, User


class RolePermissionTests(unittest.TestCase):
    def make_user(self, permission_list, role_name="Operador"):
        role = Role(name=role_name, permissions=json.dumps(permission_list))
        return User(
            username="operator",
            full_name="Operador",
            password_hash="unused",
            roles=[role],
        )

    def test_write_permission_implies_read_and_access(self):
        normalized = main.normalize_role_permissions(["module.cruce.write"])

        self.assertEqual(
            normalized,
            ["module.cruce.access", "module.cruce.read", "module.cruce.write"],
        )

    def test_read_only_user_cannot_write_or_perform_specific_reference_actions(self):
        user = self.make_user(["module.referencias.read"])

        main.require_module_permission("referencias", "read", user)
        with self.assertRaises(HTTPException) as error:
            main.require_module_permission("referencias", "write", user)
        self.assertEqual(error.exception.status_code, 403)

        with self.assertRaises(HTTPException) as error:
            main.require_permission("referencias.confirmar_pago", user)
        self.assertEqual(error.exception.status_code, 403)

    def test_access_only_does_not_grant_module_consultation(self):
        user = self.make_user(["module.configuracion.access"])

        main.require_module_permission("configuracion", "access", user)
        with self.assertRaises(HTTPException) as error:
            main.require_module_permission("configuracion", "read", user)
        self.assertEqual(error.exception.status_code, 403)

    def test_generic_reference_write_allows_create_but_not_workflow_actions(self):
        user = self.make_user(["module.referencias.write"])

        main.require_module_permission("referencias", "read", user)
        main.require_module_permission("referencias", "write", user)
        main.require_permission("referencias.crear", user)

        with self.assertRaises(HTTPException) as error:
            main.require_permission("referencias.confirmar_pago", user)
        self.assertEqual(error.exception.status_code, 403)

    def test_admin_always_has_module_permissions(self):
        user = self.make_user([], role_name="Administrador")

        main.require_module_permission("cruce", "write", user)


if __name__ == "__main__":
    unittest.main()
