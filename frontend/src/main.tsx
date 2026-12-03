import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import References from "./References";
import "./styles.css";

const API = "";

type User = {
  id: string;
  username: string;
  full_name: string;
  email: string;
  active: boolean;
  must_change_password: boolean;
  roles: { id: string; name: string }[];
  permissions: string[];
};

type Role = {
  id: string;
  name: string;
  permissions: string[];
};

type PermissionModule = {
  id: string;
  name: string;
  admin_only: boolean;
  actions: { id: "access" | "read" | "write"; label: string }[];
  specific_permissions: { id: string; label: string }[];
};

type Batch = {
  id: string;
  source: string;
  filename: string;
  fingerprint: string;
  status: string;
  file_size: number;
  row_count?: number;
  period_start?: string;
  period_end?: string;
  created_at: string;
};

type ReconRun = {
  id: string;
  ml_batch_id: string;
  odoo_batch_id: string;
  status: string;
  progress: number;
  summary: {
    nuevas: number;
    casos_especiales?: number;
    pendientes_logisticos?: number;
    sin_cambios?: number;
    coincidencias?: number;
    diferencias_importe?: number;
    odoo_sin_ml?: number;
    no_comparables?: number;
    odoo_sin_numero_ignorados?: number;
    por_revisar?: number;
  };
  error_message?: string;
  created_at: string;
};

type ReconRunResult = {
  id: string;
  category: "new" | "matched" | "amount_mismatch" | "odoo_only" | "special" | "non_comparable" | "pending";
  sale_number: string | null;
  ml_total: string | null;
  odoo_total: string | null;
  amount_difference: string | null;
  ml_row_count: number;
  reason: string | null;
  package_details: PackageProduct[] | null;
};

type PackageProduct = {
  sku: string | null;
  title: string | null;
  units: number | string | null;
  suggested_unit_price: number | string | null;
};

type MarketplaceStatusAction = "unconfigured" | "cross" | "special" | "pending";

type MarketplaceStatusRule = {
  id: string;
  status_value: string;
  action: MarketplaceStatusAction;
  row_count: number;
};

function userIsAdmin(user: User): boolean {
  return user.permissions.includes("admin")
    || user.roles.some((role) => ["admin", "administrador"].includes(role.name.toLowerCase()));
}

function hasModulePermission(user: User, moduleId: string, action: "access" | "read" | "write"): boolean {
  if (userIsAdmin(user)) return true;

  const permissions = new Set(user.permissions);
  const levels = action === "access"
    ? ["access", "read", "write"]
    : action === "read"
      ? ["read", "write"]
      : ["write"];
  if (levels.some((level) => permissions.has(`module.${moduleId}.${level}`))) return true;

  if (moduleId === "cruce") {
    const legacy = action === "access"
      ? ["cargas.ver", "cargas.subir", "cruce.ver"]
      : action === "read"
        ? ["cargas.ver", "cruce.ver"]
        : ["cargas.subir", "cruce.ver"];
    return legacy.some((permission) => permissions.has(permission));
  }
  if (moduleId === "referencias") {
    if (action === "access") {
      return [...permissions].some((permission) => permission.startsWith("referencias."));
    }
    const legacy = action === "read"
      ? ["referencias.ver_propias", "referencias.ver_todas", "referencias.ver_operacion", "referencias.historico"]
      : ["referencias.crear", "referencias.editar_propia"];
    return legacy.some((permission) => permissions.has(permission));
  }
  return false;
}

function marketplaceStatusAction(value: string): MarketplaceStatusAction | null {
  switch (value) {
    case "unconfigured":
    case "cross":
    case "special":
    case "pending":
      return value;
    default:
      return null;
  }
}

function marketplaceStatusRulesChanged(
  current: MarketplaceStatusRule[],
  saved: MarketplaceStatusRule[],
): boolean {
  if (current.length !== saved.length) return true;
  const savedActions = new Map(saved.map((rule) => [rule.id, rule.action]));
  return current.some((rule) => savedActions.get(rule.id) !== rule.action);
}

class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function api(path: string, options: RequestInit = {}) {
  const token = localStorage.getItem("laitled_token");
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail: unknown = body.detail;
    const details = detail && typeof detail === "object"
      ? detail as Record<string, unknown>
      : undefined;
    const message = typeof detail === "string"
      ? detail
      : typeof details?.message === "string"
        ? details.message
        : "Ocurrió un error";
    throw new ApiError(
      message,
      response.status,
      typeof details?.code === "string" ? details.code : undefined,
      details,
    );
  }
  return body;
}

function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [showForgotMessage, setShowForgotMessage] = useState(false);

  async function submitLogin(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const body = await api("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      localStorage.setItem("laitled_token", body.token);
      onLogin(body.user);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={submitLogin}>
        <img className="brand-logo login-logo" src="/images/laitled-logo.png" alt="LAIT-LED, dedicados a iluminar el mundo" />
        <h1>Iniciar sesión</h1>
        {error && <div className="alert error">{error}</div>}
        <label>Usuario<input value={username} onChange={(event) => setUsername(event.target.value)} required /></label>
        <label>Contraseña<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>
        <button type="submit">Entrar</button>
        <button className="text-button" type="button" onClick={() => setShowForgotMessage(true)}>
          Olvidé mi contraseña
        </button>
        {showForgotMessage && (
          <p className="login-help" role="status">Contactate con el administrador.</p>
        )}
      </form>
    </main>
  );
}

function TemporaryPasswordChange({
  user,
  onComplete,
}: {
  user: User;
  onComplete: (user: User) => void;
}) {
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (newPassword !== confirmPassword) {
      setError("Las contraseñas no coinciden.");
      return;
    }
    setSaving(true);
    try {
      const updatedUser = await api("/api/v1/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ new_password: newPassword }),
      });
      onComplete(updatedUser);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={submit}>
        <img className="brand-logo login-logo" src="/images/laitled-logo.png" alt="LAIT-LED, dedicados a iluminar el mundo" />
        <h1>Cambia tu contraseña</h1>
        <p className="login-help">
          Hola {user.full_name}. Para continuar, crea una contraseña nueva de al menos 12 caracteres.
        </p>
        {error && <div className="alert error">{error}</div>}
        <label>
          Nueva contraseña
          <input
            type="password"
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
            minLength={12}
            maxLength={72}
            autoComplete="new-password"
            required
          />
        </label>
        <label>
          Confirma la contraseña
          <input
            type="password"
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            minLength={12}
            maxLength={72}
            autoComplete="new-password"
            required
          />
        </label>
        <button type="submit" disabled={saving}>
          {saving ? "Guardando..." : "Guardar contraseña"}
        </button>
      </form>
    </main>
  );
}

function PackageProducts({ details }: { details: PackageProduct[] | null }) {
  if (!details?.length) return null;

  return (
    <div className="package-products">
      <span className="package-badge">Paquete · {details.length} productos</span>
      <details>
        <summary>Ver productos</summary>
        <ul>
          {details.map((product, index) => {
            const metadata = [
              product.sku ? `SKU: ${product.sku}` : null,
              product.units !== null && product.units !== undefined
                ? `Unidades: ${product.units}`
                : null,
            ].filter(Boolean).join(" · ");
            return (
              <li key={`${product.sku ?? "producto"}-${index}`}>
                <span>{product.title || product.sku || `Producto ${index + 1}`}</span>
                <small>{metadata || "Sin SKU ni unidades"}</small>
              </li>
            );
          })}
        </ul>
      </details>
    </div>
  );
}

function App() {
  const [user, setUser] = useState<User | null>(null);
  const [page, setPage] = useState("dashboard");
  const [batches, setBatches] = useState<Batch[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [permissionModules, setPermissionModules] = useState<PermissionModule[]>([]);
  const [rolePermissionDrafts, setRolePermissionDrafts] = useState<Record<string, string[]>>({});
  const [savingRoleId, setSavingRoleId] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [runNotice, setRunNotice] = useState("");
  const [isRunRunning, setIsRunRunning] = useState(false);
  const [userFormOpen, setUserFormOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<User | null>(null);
  const [formUsername, setFormUsername] = useState("");
  const [formFullName, setFormFullName] = useState("");
  const [formEmail, setFormEmail] = useState("");
  const [formRoleIds, setFormRoleIds] = useState<string[]>([]);
  const [formActive, setFormActive] = useState(true);
  const [userFormNotice, setUserFormNotice] = useState("");
  const [userFormNoticeType, setUserFormNoticeType] = useState<"success" | "error">("success");
  const [isResettingUserPassword, setIsResettingUserPassword] = useState(false);
  const [runs, setRuns] = useState<ReconRun[]>([]);
  const [selectedMlBatch, setSelectedMlBatch] = useState("");
  const [selectedOdooBatch, setSelectedOdooBatch] = useState("");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [runResults, setRunResults] = useState<ReconRunResult[]>([]);
  const [selectedExportResultIds, setSelectedExportResultIds] = useState<string[]>([]);
  const [marketplaceStatusRules, setMarketplaceStatusRules] = useState<MarketplaceStatusRule[]>([]);
  const [savedMarketplaceStatusRules, setSavedMarketplaceStatusRules] = useState<MarketplaceStatusRule[]>([]);
  const [isSavingMarketplaceStatusRules, setIsSavingMarketplaceStatusRules] = useState(false);
  const [pendingNavigationPage, setPendingNavigationPage] = useState<string | null>(null);
  const [navigationSaveError, setNavigationSaveError] = useState("");
  const [newResultsPage, setNewResultsPage] = useState(1);
  const [specialResultsPage, setSpecialResultsPage] = useState(1);
  const [matchedResultsPage, setMatchedResultsPage] = useState(1);
  const [mismatchResultsPage, setMismatchResultsPage] = useState(1);
  const [odooOnlyResultsPage, setOdooOnlyResultsPage] = useState(1);
  const [nonComparableResultsPage, setNonComparableResultsPage] = useState(1);
  const [newSaleSearch, setNewSaleSearch] = useState("");
  const [specialSaleSearch, setSpecialSaleSearch] = useState("");
  const [matchedSaleSearch, setMatchedSaleSearch] = useState("");
  const [mismatchSaleSearch, setMismatchSaleSearch] = useState("");
  const [odooOnlySaleSearch, setOdooOnlySaleSearch] = useState("");
  const [nonComparableSaleSearch, setNonComparableSaleSearch] = useState("");
  const [pendingSaleSearch, setPendingSaleSearch] = useState("");

  const isAdmin = user ? userIsAdmin(user) : false;
  const canAccessCruce = user ? hasModulePermission(user, "cruce", "access") : false;
  const canReadCruce = user ? hasModulePermission(user, "cruce", "read") : false;
  const canReadAllCruceData = Boolean(
    isAdmin
    || user?.permissions.includes("module.cruce.read")
    || user?.permissions.includes("module.cruce.write")
  );
  const canUploadBatches = Boolean(
    isAdmin
    || user?.permissions.includes("module.cruce.write")
    || user?.permissions.includes("cargas.subir")
  );
  const canManageRuns = Boolean(
    isAdmin
    || user?.permissions.includes("module.cruce.write")
    || user?.permissions.includes("cruce.ver")
  );
  const canAccessReferences = user ? hasModulePermission(user, "referencias", "access") : false;
  const canAccessConfiguration = user ? hasModulePermission(user, "configuracion", "access") : false;
  const canReadConfiguration = user ? hasModulePermission(user, "configuracion", "read") : false;
  const canWriteConfiguration = user ? hasModulePermission(user, "configuracion", "write") : false;
  const newRunResults = runResults.filter((result) => result.category === "new");
  const selectedExportResultIdSet = new Set(selectedExportResultIds);
  const selectedNewRunResults = newRunResults.filter((result) => selectedExportResultIdSet.has(result.id));
  const allNewRunResultsSelected = newRunResults.length > 0
    && selectedNewRunResults.length === newRunResults.length;
  const matchedRunResults = runResults.filter((result) => result.category === "matched");
  const mismatchRunResults = runResults.filter((result) => result.category === "amount_mismatch");
  const odooOnlyRunResults = runResults.filter((result) => result.category === "odoo_only");
  const specialRunResults = runResults.filter((result) => result.category === "special");
  const nonComparableRunResults = runResults.filter((result) => result.category === "non_comparable");
  const selectedRun = runs.find((run) => run.id === selectedRunId);
  const pageSize = 10;
  const normalizedNewSaleSearch = newSaleSearch.trim();
  const normalizedMatchedSaleSearch = matchedSaleSearch.trim();
  const normalizedMismatchSaleSearch = mismatchSaleSearch.trim();
  const normalizedOdooOnlySaleSearch = odooOnlySaleSearch.trim();
  const normalizedSpecialSaleSearch = specialSaleSearch.trim();
  const normalizedNonComparableSaleSearch = nonComparableSaleSearch.trim();
  const normalizedPendingSaleSearch = pendingSaleSearch.trim();
  const filteredNewRunResults = newRunResults.filter((result) =>
    !normalizedNewSaleSearch || result.sale_number?.includes(normalizedNewSaleSearch)
  );
  const filteredSpecialRunResults = specialRunResults.filter((result) =>
    !normalizedSpecialSaleSearch || result.sale_number?.includes(normalizedSpecialSaleSearch)
  );
  const filteredMatchedRunResults = matchedRunResults.filter((result) =>
    !normalizedMatchedSaleSearch || result.sale_number?.includes(normalizedMatchedSaleSearch)
  );
  const filteredMismatchRunResults = mismatchRunResults.filter((result) =>
    !normalizedMismatchSaleSearch || result.sale_number?.includes(normalizedMismatchSaleSearch)
  );
  const filteredOdooOnlyRunResults = odooOnlyRunResults.filter((result) =>
    !normalizedOdooOnlySaleSearch || result.sale_number?.includes(normalizedOdooOnlySaleSearch)
  );
  const filteredNonComparableRunResults = nonComparableRunResults.filter((result) =>
    !normalizedNonComparableSaleSearch || result.sale_number?.includes(normalizedNonComparableSaleSearch)
  );
  const pendingRunResults = runResults.filter((result) => result.category === "pending");
  const filteredPendingRunResults = pendingRunResults.filter((result) =>
    !normalizedPendingSaleSearch || result.sale_number?.includes(normalizedPendingSaleSearch)
  );
  const hasUnsavedMarketplaceStatusRules = marketplaceStatusRulesChanged(
    marketplaceStatusRules,
    savedMarketplaceStatusRules,
  );
  const unconfiguredMarketplaceStatusCount = marketplaceStatusRules.filter(
    (rule) => rule.action === "unconfigured",
  ).length;
  const configuredMarketplaceStatusCount = marketplaceStatusRules.length - unconfiguredMarketplaceStatusCount;

  function updateRolePermissionDraft(
    roleId: string,
    module: PermissionModule,
    permissionId: string,
    checked: boolean,
  ) {
    setRolePermissionDrafts((current) => {
      const permissions = new Set(current[roleId] ?? []);
      const moduleId = module.id;
      const modulePrefix = `module.${moduleId}.`;
      const accessPermission = `${modulePrefix}access`;
      const readPermission = `${modulePrefix}read`;
      const writePermission = `${modulePrefix}write`;
      if (permissionId === accessPermission || permissionId === readPermission || permissionId === writePermission) {
        if (checked) {
          permissions.add(permissionId);
          if (permissionId === readPermission || permissionId === writePermission) {
            permissions.add(accessPermission);
          }
          if (permissionId === writePermission) permissions.add(readPermission);
        } else {
          permissions.delete(permissionId);
          if (permissionId === accessPermission) {
            permissions.delete(readPermission);
            permissions.delete(writePermission);
            module.specific_permissions.forEach(({ id }) => permissions.delete(id));
          }
          if (permissionId === readPermission) permissions.delete(writePermission);
        }
      } else if (checked) {
        permissions.add(permissionId);
      } else {
        permissions.delete(permissionId);
      }
      return { ...current, [roleId]: [...permissions].sort() };
    });
  }

  async function saveRolePermissions(role: Role) {
    const draft = rolePermissionDrafts[role.id];
    if (!draft || role.name.toLowerCase() === "administrador") return;
    setSavingRoleId(role.id);
    setMessage("");
    try {
      const updated = await api(`/api/v1/roles/${role.id}`, {
        method: "PATCH",
        body: JSON.stringify({ permissions: draft }),
      });
      setRoles((current) => current.map((item) => item.id === role.id ? updated : item));
      setRolePermissionDrafts((current) => ({ ...current, [role.id]: updated.permissions }));
      setMessage(`Permisos del rol ${role.name} guardados.`);
    } catch (err) {
      setMessage(`No se pudieron guardar los permisos: ${(err as Error).message}`);
    } finally {
      setSavingRoleId(null);
    }
  }

  function completeLogin(loggedInUser: User) {
    setPage("dashboard");
    setMessage("");
    setUser(loggedInUser);
  }

  function navigateToPage(nextPage: string) {
    if (nextPage === page) return;
    if (page === "configuracion" && hasUnsavedMarketplaceStatusRules) {
      setNavigationSaveError("");
      setPendingNavigationPage(nextPage);
      return;
    }
    setPage(nextPage);
  }

  function discardConfigurationAndNavigate() {
    if (!pendingNavigationPage) return;
    setMarketplaceStatusRules(savedMarketplaceStatusRules);
    setPendingNavigationPage(null);
    setNavigationSaveError("");
    setPage(pendingNavigationPage);
  }

  async function saveConfigurationAndNavigate() {
    if (!pendingNavigationPage) return;
    const error = await saveMarketplaceStatusRules();
    if (error) {
      setNavigationSaveError(error);
      return;
    }
    setPendingNavigationPage(null);
    setNavigationSaveError("");
    setPage(pendingNavigationPage);
  }

  async function load() {
    setMessage("");
    setSelectedExportResultIds([]);
    try {
      if (page === "cruce" && canReadCruce && user) {
        setBatches(
          canReadAllCruceData || user.permissions.includes("cargas.ver")
            ? await api("/api/v1/batches")
            : [],
        );
        setRuns(
          canReadAllCruceData || user.permissions.includes("cruce.ver")
            ? await api("/api/v1/runs")
            : [],
        );
        if (canReadConfiguration) {
          const rules = await api("/api/v1/configuration/marketplace-statuses");
          setMarketplaceStatusRules(rules);
          setSavedMarketplaceStatusRules(rules);
        }
      }
      if (page === "usuarios" && isAdmin) {
        setUsers(await api("/api/v1/users"));
        setRoles(await api("/api/v1/roles"));
      }
      if (page === "roles" && isAdmin) {
        const [nextRoles, modules] = await Promise.all([
          api("/api/v1/roles"),
          api("/api/v1/permissions/modules"),
        ]);
        setRoles(nextRoles);
        setPermissionModules(modules);
        setRolePermissionDrafts(Object.fromEntries(
          nextRoles.map((role: Role) => [role.id, role.permissions]),
        ));
      }
      if (page === "configuracion" && canReadConfiguration) {
        const rules = await api("/api/v1/configuration/marketplace-statuses");
        setMarketplaceStatusRules(rules);
        setSavedMarketplaceStatusRules(rules);
      }
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  useEffect(() => {
    const token = localStorage.getItem("laitled_token");
    if (token) api("/api/v1/auth/me").then(setUser).catch(() => localStorage.removeItem("laitled_token"));
  }, []);

  useEffect(() => {
    if (user) load();
  }, [page, user]);

  async function upload(source: "mercado_libre" | "odoo", file: File) {
    setMessage("");
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await api(`/api/v1/batches/upload?source=${source}`, { method: "POST", body: form });
      if (result.validation) {
        if (source === "odoo") {
          const validation = result.validation;
          setMessage(
            `Reporte de Odoo validado: ${result.row_count} filas útiles, ${validation.ml_sale_number_count} valores de Numero de Venta ML para comparar y ${validation.missing_ml_sale_number_count} filas sin ese dato.`
          );
        } else {
          setMessage(
            `Reporte de Mercado Libre validado: ${result.row_count} filas útiles, 67 columnas correctas y ${result.validation.status_variant_count} variantes de Estado detectadas.`
          );
        }
      } else {
        setMessage("Archivo cargado correctamente.");
      }
      await load();
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function deleteBatch(batch: Batch) {
    if (!window.confirm(`¿Eliminar la carga "${batch.filename}"?`)) return;
    setMessage("");
    try {
      await api(`/api/v1/batches/${batch.id}`, { method: "DELETE" });
      if (selectedMlBatch === batch.id) setSelectedMlBatch("");
      if (selectedOdooBatch === batch.id) setSelectedOdooBatch("");
      setMessage("Carga eliminada.");
      await load();
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function logout() {
    await api("/api/v1/auth/logout", { method: "POST" }).catch(() => undefined);
    localStorage.removeItem("laitled_token");
    setUser(null);
  }

  function openCreateUser() {
    setEditingUser(null);
    setFormUsername("");
    setFormFullName("");
    setFormEmail("");
    setFormRoleIds([]);
    setFormActive(true);
    setUserFormNotice("");
    setUserFormNoticeType("success");
    setUserFormOpen(true);
  }

  function openEditUser(item: User) {
    setEditingUser(item);
    setFormUsername(item.username);
    setFormFullName(item.full_name);
    setFormEmail(item.email || "");
    setFormRoleIds(item.roles.map((role) => role.id));
    setFormActive(item.active);
    setUserFormNotice("");
    setUserFormNoticeType("success");
    setUserFormOpen(true);
  }

  async function saveUser(event: React.FormEvent) {
    event.preventDefault();
    setMessage("");
    try {
      if (editingUser) {
        await api(`/api/v1/users/${editingUser.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            username: formUsername,
            full_name: formFullName,
            email: formEmail,
            role_ids: formRoleIds,
            active: formActive,
          }),
        });
      } else {
        await api("/api/v1/users", {
          method: "POST",
          body: JSON.stringify({
            username: formUsername,
            full_name: formFullName,
            email: formEmail,
            role_ids: formRoleIds,
            active: formActive,
          }),
        });
      }
      setUserFormOpen(false);
      await load();
      setMessage(editingUser
        ? "Usuario actualizado."
        : `Usuario creado. Se enviaron las credenciales temporales a ${formEmail}.`);
    } catch (err) {
      if (
        err instanceof ApiError
        && err.code === "email_delivery_failed"
        && err.details?.user_created === true
      ) {
        setUserFormOpen(false);
        await load();
        setMessage(err.message);
        return;
      }
      setMessage((err as Error).message);
    }
  }

  async function resetUserPassword() {
    if (!editingUser) return;
    if (formEmail.trim().toLowerCase() !== editingUser.email.toLowerCase()) {
      setUserFormNotice("Guarda el correo actualizado antes de generar una contraseña.");
      setUserFormNoticeType("error");
      return;
    }
    if (!window.confirm(`Se enviará una contraseña temporal a ${editingUser.email}. ¿Continuar?`)) return;

    setIsResettingUserPassword(true);
    setUserFormNotice("");
    setUserFormNoticeType("success");
    try {
      const result = await api(`/api/v1/users/${editingUser.id}/reset-password`, { method: "POST" });
      setUserFormNotice(result.message);
    } catch (err) {
      setUserFormNotice((err as Error).message);
      setUserFormNoticeType("error");
    } finally {
      setIsResettingUserPassword(false);
    }
  }

  async function deactivateUser(item: User) {
    if (!window.confirm(`¿Desactivar al usuario ${item.full_name}?`)) return;
    setMessage("");
    try {
      await api(`/api/v1/users/${item.id}`, { method: "DELETE" });
      setMessage("Usuario dado de baja.");
      await load();
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function configureRun() {
    setMessage("");
    setRunNotice("");
    const unconfiguredCount = marketplaceStatusRules.filter((rule) => rule.action === "unconfigured").length;
    if (unconfiguredCount > 0) {
      setMessage(`No se puede realizar el cruce: hay ${unconfiguredCount} variantes de Estado sin configurar.`);
      return;
    }
    if (isRunRunning) return;
    setIsRunRunning(true);
    try {
      const createdRun = await api("/api/v1/runs", {
        method: "POST",
        body: JSON.stringify({
          ml_batch_id: selectedMlBatch,
          odoo_batch_id: selectedOdooBatch,
        }),
      });
      const results = await api(`/api/v1/runs/${createdRun.id}/results`);
      setSelectedRunId(createdRun.id);
      setRunResults(results);
      setSelectedExportResultIds([]);
      setNewResultsPage(1);
      setSpecialResultsPage(1);
      setMatchedResultsPage(1);
      setMismatchResultsPage(1);
      setOdooOnlyResultsPage(1);
      setNonComparableResultsPage(1);
      setNewSaleSearch("");
      setSpecialSaleSearch("");
      setMatchedSaleSearch("");
      setMismatchSaleSearch("");
      setOdooOnlySaleSearch("");
      setNonComparableSaleSearch("");
      setPendingSaleSearch("");
      await load();
      setRunNotice(`Corrida terminada. Número: ${createdRun.id.slice(0, 8)}.`);
    } catch (err) {
      setMessage((err as Error).message);
    } finally {
      setIsRunRunning(false);
    }
  }

  async function toggleRunResults(runId: string) {
    if (selectedRunId === runId) {
      setSelectedRunId("");
      setRunResults([]);
      setSelectedExportResultIds([]);
      setNewSaleSearch("");
      setSpecialSaleSearch("");
      setMatchedSaleSearch("");
      setMismatchSaleSearch("");
      setOdooOnlySaleSearch("");
      setNonComparableSaleSearch("");
      setPendingSaleSearch("");
      return;
    }
    setMessage("");
    try {
      setRunResults(await api(`/api/v1/runs/${runId}/results`));
      setSelectedRunId(runId);
      setNewResultsPage(1);
      setSpecialResultsPage(1);
      setMatchedResultsPage(1);
      setMismatchResultsPage(1);
      setOdooOnlyResultsPage(1);
      setNonComparableResultsPage(1);
      setNewSaleSearch("");
      setSpecialSaleSearch("");
      setMatchedSaleSearch("");
      setMismatchSaleSearch("");
      setOdooOnlySaleSearch("");
      setNonComparableSaleSearch("");
      setPendingSaleSearch("");
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function deleteRun(run: ReconRun) {
    if (!window.confirm(`¿Eliminar la corrida ${run.id.slice(0, 8)} y sus resultados?`)) return;
    setMessage("");
    try {
      await api(`/api/v1/runs/${run.id}`, { method: "DELETE" });
      setRuns((currentRuns) => currentRuns.filter((item) => item.id !== run.id));
      if (selectedRunId === run.id) {
        setSelectedRunId("");
        setRunResults([]);
        setSelectedExportResultIds([]);
      }
      setMessage("Corrida y resultados eliminados.");
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  function toggleAllExportResults() {
    setSelectedExportResultIds(allNewRunResultsSelected ? [] : newRunResults.map((result) => result.id));
  }

  function toggleExportResult(resultId: string, selected: boolean) {
    setSelectedExportResultIds((current) => {
      if (selected) {
        return current.includes(resultId) ? current : [...current, resultId];
      }
      return current.filter((id) => id !== resultId);
    });
  }

  async function exportRun(runId: string, resultIds: string[]) {
    setMessage("");
    const token = localStorage.getItem("laitled_token");
    try {
      const response = await fetch(`${API}/api/v1/runs/${runId}/export`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ result_ids: resultIds }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || "No se pudo exportar la corrida");
      }
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") || "";
      const filenameMatch = disposition.match(/filename=\"([^\"]+)\"/);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filenameMatch?.[1] || `laitled-corrida-${runId.slice(0, 8)}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setMessage(`Se exportaron ${resultIds.length} ventas seleccionadas a Odoo.`);
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function saveMarketplaceStatusRules(): Promise<string | null> {
    setMessage("");
    setIsSavingMarketplaceStatusRules(true);
    try {
      await api("/api/v1/configuration/marketplace-statuses", {
        method: "PUT",
        body: JSON.stringify({ rules: marketplaceStatusRules.map(({ id, action }) => ({ id, action })) }),
      });
      setSavedMarketplaceStatusRules(marketplaceStatusRules);
    } catch (err) {
      const error = (err as Error).message;
      setMessage(error);
      setIsSavingMarketplaceStatusRules(false);
      return error;
    }
    try {
      const refreshedRules = await api("/api/v1/configuration/marketplace-statuses");
      setMarketplaceStatusRules(refreshedRules);
      setSavedMarketplaceStatusRules(refreshedRules);
      const unconfiguredCount = refreshedRules.filter((rule: MarketplaceStatusRule) => rule.action === "unconfigured").length;
      setMessage(
        unconfiguredCount > 0
          ? `Configuración guardada. Aún faltan ${unconfiguredCount} variantes de Estado por configurar.`
          : "Todos los estados de Mercado Libre están configurados.",
      );
      return null;
    } catch (err) {
      setMessage(`La configuración se guardó, pero no se pudo actualizar el resumen: ${(err as Error).message}`);
      return null;
    } finally {
      setIsSavingMarketplaceStatusRules(false);
    }
  }

  if (!user) return <Login onLogin={completeLogin} />;
  if (user.must_change_password) {
    return <TemporaryPasswordChange user={user} onComplete={setUser} />;
  }

  return (
    <div className="app">
      <aside>
        <img className="brand-logo sidebar-logo" src="/images/laitled-logo.png" alt="LAIT-LED, dedicados a iluminar el mundo" />
        <nav>
          <button className={page === "dashboard" ? "active" : ""} onClick={() => navigateToPage("dashboard")}>Dashboard</button>
          {canAccessCruce && <button className={page === "cruce" ? "active" : ""} onClick={() => navigateToPage("cruce")}>Cruce de ventas</button>}
          {canAccessReferences && <button className={page === "referencias" ? "active" : ""} onClick={() => navigateToPage("referencias")}>Referencias</button>}
          {isAdmin && <button className={page === "usuarios" ? "active" : ""} onClick={() => navigateToPage("usuarios")}>Usuarios</button>}
          {isAdmin && <button className={page === "roles" ? "active" : ""} onClick={() => navigateToPage("roles")}>Roles</button>}
          {canAccessConfiguration && <button className={page === "configuracion" ? "active" : ""} onClick={() => navigateToPage("configuracion")}>Configuración</button>}
        </nav>
        <button className="logout" onClick={logout}>Cerrar sesión</button>
      </aside>
      <main>
        <header>
          <img className="app-header-logo" src="/images/laitled-logo.png" alt="LAIT-LED" />
          <div className="header-user"><strong>{user.full_name}</strong><span>{user.roles.map((role) => role.name).join(", ")}</span></div>
        </header>
        {message && <div className="alert">{message}</div>}

        {page === "dashboard" && <section className="dashboard-placeholder" aria-label="Dashboard" />}
        {page === "referencias" && <References user={user} onMessage={setMessage} />}

        {page === "cruce" && (
          <section>
            <h1>Cruce de ventas</h1>
            {canReadCruce ? (
              <>
            {canUploadBatches && <div className="cards">
              <UploadCard title="1. Reporte de Odoo" onFile={(file) => upload("odoo", file)} />
              <UploadCard title="2. Reporte Mercado Libre" onFile={(file) => upload("mercado_libre", file)} />
            </div>}
            {canManageRuns && (
            <div className="run-config">
              <h2>Seleccionar archivos para la corrida</h2>
              <div className="run-fields">
                <label>
                  Odoo
                  <select value={selectedOdooBatch} onChange={(event) => setSelectedOdooBatch(event.target.value)}>
                    <option value="">Seleccione una carga</option>
                    {batches.filter((batch) => batch.source === "odoo" && batch.status === "validated").map((batch) => (
                      <option key={batch.id} value={batch.id}>{batch.filename}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Mercado Libre
                  <select value={selectedMlBatch} onChange={(event) => setSelectedMlBatch(event.target.value)}>
                    <option value="">Seleccione una carga</option>
                    {batches.filter((batch) => batch.source === "mercado_libre" && batch.status === "validated").map((batch) => (
                      <option key={batch.id} value={batch.id}>{batch.filename}</option>
                    ))}
                  </select>
                </label>
              </div>
              {canReadConfiguration && marketplaceStatusRules.filter((rule) => rule.action === "unconfigured").length > 0 && (
                <div className="alert">
                  Hay {marketplaceStatusRules.filter((rule) => rule.action === "unconfigured").length} variantes de Estado sin configurar.
                  {" "}
                  <button type="button" className="secondary" onClick={() => navigateToPage("configuracion")}>
                    Ir a Configuración
                  </button>
                </div>
              )}
              <button
                disabled={
                  !selectedMlBatch ||
                  !selectedOdooBatch ||
                  isRunRunning ||
                  (canReadConfiguration && marketplaceStatusRules.some((rule) => rule.action === "unconfigured"))
                }
                onClick={configureRun}
              >
                {isRunRunning ? "Procesando corrida..." : "Cruzar información"}
              </button>
              {isRunRunning && (
                <div className="run-progress" role="status" aria-live="polite">
                  <span className="clock-loader" aria-hidden="true" />
                  <span>La corrida está trabajando. Espera un momento...</span>
                </div>
              )}
            </div>
            )}
            {runNotice && <div className="run-notice" role="status" aria-live="polite">{runNotice}</div>}

            <h2>Cargas realizadas</h2>
            <table>
              <thead><tr><th>Origen</th><th>Archivo</th><th>Estado</th><th>Filas útiles</th><th>Periodo</th><th>Tamaño</th><th>Fecha</th><th>Acciones</th></tr></thead>
              <tbody>{batches.map((batch) => (
                <tr key={batch.id}>
                  <td>{batch.source === "mercado_libre" ? "Mercado Libre" : "Odoo"}</td>
                  <td>{batch.filename}</td>
                  <td><span className="status active">{batch.status}</span></td>
                  <td>{batch.row_count ?? "Pendiente"}</td>
                  <td>{batch.period_start && batch.period_end
                    ? `${new Date(batch.period_start).toLocaleDateString("es-MX")} – ${new Date(batch.period_end).toLocaleDateString("es-MX")}`
                    : "Pendiente"}</td>
                  <td>{Math.round(batch.file_size / 1024)} KB</td>
                  <td>{new Date(batch.created_at).toLocaleString("es-MX")}</td>
                  <td>{canUploadBatches && <button className="danger table-action" onClick={() => deleteBatch(batch)}>Eliminar</button>}</td>
                </tr>
              ))}</tbody>
            </table>

            <h2>Corridas</h2>
            {runs.length === 0 ? (
              <div className="empty-state">Todavía no hay corridas registradas.</div>
            ) : (
              <table>
                <thead><tr><th>Corrida</th><th>Estado</th><th>Fecha</th><th>Detalle</th><th>Acciones</th></tr></thead>
                <tbody>{runs.map((run) => (
                  <tr key={run.id}>
                    <td>{run.id.slice(0, 8)}</td>
                    <td>{run.status === "completed" ? "Terminada" : run.status}</td>
                    <td>{new Date(run.created_at).toLocaleString("es-MX")}</td>
                    <td><button className="secondary table-action" onClick={() => toggleRunResults(run.id)}>
                      {selectedRunId === run.id ? "Ocultar" : "Ver resultados"}
                    </button></td>
                    <td>{canManageRuns && <button className="danger table-action" onClick={() => deleteRun(run)}>Eliminar</button>}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
            {selectedRunId && (
              <div className="run-results">
                <h3>Resumen de la corrida</h3>
                <div className="run-summary-cards">
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.coincidencias ?? selectedRun?.summary.sin_cambios ?? matchedRunResults.length}</strong>
                    <span>Importes coincidentes</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.diferencias_importe ?? mismatchRunResults.length}</strong>
                    <span>Diferencias de importe</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.nuevas ?? newRunResults.length}</strong>
                    <span>Solo en Mercado Libre</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.odoo_sin_ml ?? odooOnlyRunResults.length}</strong>
                    <span>Solo en Odoo</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.casos_especiales ?? specialRunResults.length}</strong>
                    <span>Estados especiales</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.no_comparables ?? nonComparableRunResults.length}</strong>
                    <span>No comparables</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.pendientes_logisticos ?? pendingRunResults.length}</strong>
                    <span>Pendientes logísticos</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{selectedRun?.summary.odoo_sin_numero_ignorados ?? 0}</strong>
                    <span>Odoo sin clave ignoradas</span>
                  </article>
                </div>
                <div className="section-heading export-section-heading">
                  <h3>Registros nuevos</h3>
                  <div className="export-selection-controls">
                    <span>{selectedNewRunResults.length} seleccionadas</span>
                    <button
                      className="secondary"
                      onClick={toggleAllExportResults}
                      disabled={newRunResults.length === 0}
                    >
                      {allNewRunResultsSelected ? "Quitar todas" : "Seleccionar todas"}
                    </button>
                    <button
                      className="secondary"
                      onClick={() => setSelectedExportResultIds([])}
                      disabled={selectedNewRunResults.length === 0}
                    >
                      Limpiar selección
                    </button>
                    <button
                      onClick={() => exportRun(selectedRunId, selectedNewRunResults.map((result) => result.id))}
                      disabled={selectedNewRunResults.length === 0}
                    >
                      Exportar seleccionadas
                    </button>
                  </div>
                </div>
                {newRunResults.length === 0 ? (
                  <div className="empty-state">No se encontraron ventas nuevas.</div>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table>
                        <thead><tr>
                          <th>Exportar</th>
                          <th>
                            <div className="sale-search">
                              <span># de venta</span>
                              <input
                                type="search"
                                value={newSaleSearch}
                                onChange={(event) => { setNewSaleSearch(event.target.value); setNewResultsPage(1); }}
                                placeholder="Buscar venta"
                                aria-label="Buscar número de venta en registros nuevos"
                              />
                            </div>
                          </th>
                          <th>Total Mercado Libre</th>
                          <th>Filas agrupadas</th>
                        </tr></thead>
                        <tbody>{filteredNewRunResults.length === 0 ? (
                          <tr><td colSpan={4} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                        ) : filteredNewRunResults.slice((newResultsPage - 1) * pageSize, newResultsPage * pageSize).map((result) => (
                          <tr key={result.id}>
                            <td>
                              <input
                                className="export-row-checkbox"
                                type="checkbox"
                                checked={selectedExportResultIdSet.has(result.id)}
                                onChange={(event) => toggleExportResult(result.id, event.target.checked)}
                                aria-label={`Seleccionar venta ${result.sale_number ?? ""} para exportar`}
                              />
                            </td>
                            <td>{result.sale_number}<PackageProducts details={result.package_details} /></td>
                            <td>{result.ml_total}</td><td>{result.ml_row_count}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <Pagination
                      itemCount={filteredNewRunResults.length}
                      page={newResultsPage}
                      pageSize={pageSize}
                      onPageChange={setNewResultsPage}
                    />
                  </>
                )}
                <h3>Coincidencias exactas</h3>
                {matchedRunResults.length === 0 ? (
                  <div className="empty-state">
                    {selectedRun?.summary.sin_cambios
                      ? "Esta corrida anterior solo conserva el total de coincidencias; ejecuta una nueva para consultar su detalle."
                      : "No se encontraron ventas con el mismo importe en ambos reportes."}
                  </div>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table>
                        <thead><tr>
                          <th>
                            <div className="sale-search">
                              <span># de venta</span>
                              <input
                                type="search"
                                value={matchedSaleSearch}
                                onChange={(event) => { setMatchedSaleSearch(event.target.value); setMatchedResultsPage(1); }}
                                placeholder="Buscar venta"
                                aria-label="Buscar número de venta en coincidencias exactas"
                              />
                            </div>
                          </th>
                          <th>Total Mercado Libre</th>
                          <th>Total Odoo</th>
                          <th>Filas agrupadas</th>
                        </tr></thead>
                        <tbody>{filteredMatchedRunResults.length === 0 ? (
                          <tr><td colSpan={4} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                        ) : filteredMatchedRunResults.slice((matchedResultsPage - 1) * pageSize, matchedResultsPage * pageSize).map((result) => (
                          <tr key={result.id}>
                            <td>{result.sale_number}<PackageProducts details={result.package_details} /></td>
                            <td>{result.ml_total}</td>
                            <td>{result.odoo_total}</td>
                            <td>{result.ml_row_count}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <Pagination
                      itemCount={filteredMatchedRunResults.length}
                      page={matchedResultsPage}
                      pageSize={pageSize}
                      onPageChange={setMatchedResultsPage}
                    />
                  </>
                )}
                <h3>Diferencias de importe</h3>
                {mismatchRunResults.length === 0 ? (
                  <div className="empty-state">No se encontraron diferencias de importe.</div>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table>
                        <thead><tr>
                          <th>
                            <div className="sale-search">
                              <span># de venta</span>
                              <input
                                type="search"
                                value={mismatchSaleSearch}
                                onChange={(event) => { setMismatchSaleSearch(event.target.value); setMismatchResultsPage(1); }}
                                placeholder="Buscar venta"
                                aria-label="Buscar número de venta en diferencias de importe"
                              />
                            </div>
                          </th>
                          <th>Total Mercado Libre</th>
                          <th>Total Odoo</th>
                          <th>Diferencia (ML − Odoo)</th>
                          <th>Filas agrupadas</th>
                        </tr></thead>
                        <tbody>{filteredMismatchRunResults.length === 0 ? (
                          <tr><td colSpan={5} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                        ) : filteredMismatchRunResults.slice((mismatchResultsPage - 1) * pageSize, mismatchResultsPage * pageSize).map((result) => (
                          <tr key={result.id}>
                            <td>{result.sale_number}<PackageProducts details={result.package_details} /></td>
                            <td>{result.ml_total}</td>
                            <td>{result.odoo_total}</td>
                            <td>{result.amount_difference}</td>
                            <td>{result.ml_row_count}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <Pagination
                      itemCount={filteredMismatchRunResults.length}
                      page={mismatchResultsPage}
                      pageSize={pageSize}
                      onPageChange={setMismatchResultsPage}
                    />
                  </>
                )}
                <h3>Ventas solo en Odoo</h3>
                {odooOnlyRunResults.length === 0 ? (
                  <div className="empty-state">
                    {selectedRun?.summary.odoo_sin_ml === undefined
                      ? "Esta corrida anterior no guardó las ventas exclusivas de Odoo. Ejecuta una nueva corrida para consultar ese detalle."
                      : "No se encontraron ventas exclusivas del reporte de Odoo."}
                  </div>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table>
                        <thead><tr>
                          <th>
                            <div className="sale-search">
                              <span>Número de venta</span>
                              <input
                                type="search"
                                value={odooOnlySaleSearch}
                                onChange={(event) => { setOdooOnlySaleSearch(event.target.value); setOdooOnlyResultsPage(1); }}
                                placeholder="Buscar venta"
                                aria-label="Buscar número de venta solo en Odoo"
                              />
                            </div>
                          </th>
                          <th>Total Mercado Libre</th>
                          <th>Total Odoo</th>
                          <th>Detalle</th>
                        </tr></thead>
                        <tbody>{filteredOdooOnlyRunResults.length === 0 ? (
                          <tr><td colSpan={4} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                        ) : filteredOdooOnlyRunResults.slice((odooOnlyResultsPage - 1) * pageSize, odooOnlyResultsPage * pageSize).map((result) => (
                          <tr key={result.id}>
                            <td>{result.sale_number}</td>
                            <td>No encontrado</td>
                            <td>{result.odoo_total}</td>
                            <td>{result.reason}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <Pagination
                      itemCount={filteredOdooOnlyRunResults.length}
                      page={odooOnlyResultsPage}
                      pageSize={pageSize}
                      onPageChange={setOdooOnlyResultsPage}
                    />
                  </>
                )}
                <h3>Casos especiales</h3>
                {specialRunResults.length === 0 ? (
                  <div className="empty-state">No se encontraron casos especiales.</div>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table>
                        <thead><tr>
                          <th>
                            <div className="sale-search">
                              <span># de venta</span>
                              <input
                                type="search"
                                value={specialSaleSearch}
                                onChange={(event) => { setSpecialSaleSearch(event.target.value); setSpecialResultsPage(1); }}
                                placeholder="Buscar venta"
                                aria-label="Buscar número de venta en casos especiales"
                              />
                            </div>
                          </th>
                          <th>Total Mercado Libre</th>
                          <th>Total Odoo</th>
                          <th>Filas agrupadas</th>
                          <th>Motivo</th>
                        </tr></thead>
                        <tbody>{filteredSpecialRunResults.length === 0 ? (
                          <tr><td colSpan={5} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                        ) : filteredSpecialRunResults.slice((specialResultsPage - 1) * pageSize, specialResultsPage * pageSize).map((result) => (
                          <tr key={result.id}>
                            <td>{result.sale_number ?? "Sin número"}<PackageProducts details={result.package_details} /></td>
                            <td>{result.ml_total ?? "No disponible"}</td>
                            <td>{result.odoo_total ?? "No disponible"}</td>
                            <td>{result.ml_row_count}</td>
                            <td>{result.reason}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <Pagination
                      itemCount={filteredSpecialRunResults.length}
                      page={specialResultsPage}
                      pageSize={pageSize}
                      onPageChange={setSpecialResultsPage}
                    />
                  </>
                )}
                <h3>No comparables</h3>
                {nonComparableRunResults.length === 0 ? (
                  <div className="empty-state">No se encontraron registros que impidan una comparación válida.</div>
                ) : (
                  <>
                    <div className="table-scroll">
                      <table>
                        <thead><tr>
                          <th>
                            <div className="sale-search">
                              <span># de venta</span>
                              <input
                                type="search"
                                value={nonComparableSaleSearch}
                                onChange={(event) => { setNonComparableSaleSearch(event.target.value); setNonComparableResultsPage(1); }}
                                placeholder="Buscar venta"
                                aria-label="Buscar número de venta en registros no comparables"
                              />
                            </div>
                          </th>
                          <th>Total Mercado Libre</th>
                          <th>Total Odoo</th>
                          <th>Filas agrupadas</th>
                          <th>Motivo</th>
                        </tr></thead>
                        <tbody>{filteredNonComparableRunResults.length === 0 ? (
                          <tr><td colSpan={5} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                        ) : filteredNonComparableRunResults.slice((nonComparableResultsPage - 1) * pageSize, nonComparableResultsPage * pageSize).map((result) => (
                          <tr key={result.id}>
                            <td>{result.sale_number ?? "Sin número"}<PackageProducts details={result.package_details} /></td>
                            <td>{result.ml_total ?? "No disponible"}</td>
                            <td>{result.odoo_total ?? "No disponible"}</td>
                            <td>{result.ml_row_count}</td>
                            <td>{result.reason}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <Pagination
                      itemCount={filteredNonComparableRunResults.length}
                      page={nonComparableResultsPage}
                      pageSize={pageSize}
                      onPageChange={setNonComparableResultsPage}
                    />
                  </>
                )}
                <h3>Pendientes logísticos</h3>
                {pendingRunResults.length === 0 ? (
                  <div className="empty-state">No se encontraron pendientes logísticos.</div>
                ) : (
                  <div className="table-scroll">
                    <table>
                      <thead><tr>
                        <th>
                          <div className="sale-search">
                            <span># de venta</span>
                            <input
                              type="search"
                              value={pendingSaleSearch}
                              onChange={(event) => setPendingSaleSearch(event.target.value)}
                              placeholder="Buscar venta"
                              aria-label="Buscar número de venta en pendientes logísticos"
                            />
                          </div>
                        </th>
                        <th>Total Mercado Libre</th>
                        <th>Filas agrupadas</th>
                        <th>Motivo</th>
                      </tr></thead>
                      <tbody>{filteredPendingRunResults.length === 0 ? (
                        <tr><td colSpan={4} className="empty-state">No hay coincidencias con el número de venta capturado.</td></tr>
                      ) : filteredPendingRunResults.map((result) => (
                        <tr key={result.id}>
                          <td>{result.sale_number ?? "Sin número"}<PackageProducts details={result.package_details} /></td>
                          <td>{result.ml_total ?? "No disponible"}</td>
                          <td>{result.ml_row_count}</td>
                          <td>{result.reason}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
              </>
            ) : (
              <div className="empty-state">No tienes permiso para consultar este módulo.</div>
            )}
          </section>
        )}

        {page === "configuracion" && (
          <section>
            <div className="section-heading">
              <div>
                <h1>Configuración</h1>
                <p className="section-description">Define cómo se tratará cada variante detectada en la columna Estado de Mercado Libre.</p>
              </div>
              {canWriteConfiguration && (
                <button
                  onClick={() => { void saveMarketplaceStatusRules(); }}
                  disabled={marketplaceStatusRules.length === 0 || isSavingMarketplaceStatusRules}
                >
                  {isSavingMarketplaceStatusRules ? "Guardando..." : "Guardar configuración"}
                </button>
              )}
            </div>
            {!canReadConfiguration && <div className="empty-state">No tienes permiso para consultar este módulo.</div>}
            <div className="alert">
              Los estados nuevos quedan sin configurar y detienen el cruce hasta que se les asigne una acción.
              Se usa la columna 4 «Estado»; la columna 41 corresponde al estado del domicilio.
            </div>
            {marketplaceStatusRules.length === 0 ? (
              <div className="empty-state">No se han detectado variantes. Carga un reporte validado de Mercado Libre para descubrirlas.</div>
            ) : (
              <>
                <div className="run-summary-cards">
                  <article className="run-summary-card">
                    <strong>{marketplaceStatusRules.length}</strong>
                    <span>Variantes de Estado</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{configuredMarketplaceStatusCount}</strong>
                    <span>Configuradas</span>
                  </article>
                  <article className="run-summary-card">
                    <strong>{unconfiguredMarketplaceStatusCount}</strong>
                    <span>Por configurar</span>
                  </article>
                </div>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Estado de Mercado Libre</th><th>Filas encontradas</th><th>Acción en el cruce</th></tr></thead>
                    <tbody>{marketplaceStatusRules.map((rule) => (
                      <tr key={rule.id}>
                        <td>{rule.status_value || "(Estado vacío)"}</td>
                        <td>{rule.row_count}</td>
                        <td>
                          <select
                            className={rule.action === "unconfigured" ? "select-unconfigured" : ""}
                            value={rule.action}
                            disabled={!canWriteConfiguration}
                            onChange={(event) => {
                              const action = marketplaceStatusAction(event.target.value);
                              if (action) {
                                setMarketplaceStatusRules((current) => current.map((item) =>
                                  item.id === rule.id ? { ...item, action } : item
                                ));
                              }
                            }}
                          >
                            <option value="unconfigured">Sin configurar</option>
                            <option value="cross">Validar cruce</option>
                            <option value="special">Caso especial</option>
                            <option value="pending">Pendiente logístico</option>
                          </select>
                        </td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              </>
            )}
          </section>
        )}

        {page === "usuarios" && (
          <section>
            <div className="section-heading"><h1>Usuarios</h1><button onClick={openCreateUser}>Alta de usuario</button></div>
            <table><thead><tr><th>Nombre</th><th>Usuario</th><th>Correo electrónico</th><th>Roles</th><th>Activo</th><th>Acciones</th></tr></thead>
              <tbody>{users.map((item) => (
                <tr key={item.id}>
                  <td>{item.full_name}</td>
                  <td>{item.username}</td>
                  <td>{item.email || "Sin correo"}</td>
                  <td>{item.roles.map((role) => role.name).join(", ") || "Sin rol"}</td>
                  <td><span className={item.active ? "status active" : "status inactive"}>{item.active ? "Activo" : "Inactivo"}</span></td>
                  <td className="actions">
                    <button className="secondary" onClick={() => openEditUser(item)}>Editar</button>
                    {item.active && <button className="danger" onClick={() => deactivateUser(item)}>Dar de baja</button>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
            {userFormOpen && (
              <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setUserFormOpen(false)}>
                <form className="modal" onSubmit={saveUser}>
                  <h2>{editingUser ? "Modificar usuario" : "Alta de usuario"}</h2>
                  <label>Nombre completo<input value={formFullName} onChange={(event) => setFormFullName(event.target.value)} required /></label>
                  <label>Usuario<input value={formUsername} onChange={(event) => setFormUsername(event.target.value)} required /></label>
                  <label>Correo electrónico<input type="email" value={formEmail} onChange={(event) => setFormEmail(event.target.value)} required /></label>
                  {userFormNotice && (
                    <div className={`alert ${userFormNoticeType === "error" ? "error" : ""}`} role="status">
                      {userFormNotice}
                    </div>
                  )}
                  {editingUser && (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => { void resetUserPassword(); }}
                      disabled={isResettingUserPassword}
                    >
                      {isResettingUserPassword ? "Generando y enviando..." : "Generar nueva contraseña y enviar correo"}
                    </button>
                  )}
                  <fieldset>
                    <legend>Roles</legend>
                    {roles.map((role) => (
                      <label className="check" key={role.id}>
                        <input
                          type="checkbox"
                          checked={formRoleIds.includes(role.id)}
                          onChange={(event) => setFormRoleIds((current) => event.target.checked ? [...current, role.id] : current.filter((id) => id !== role.id))}
                        />
                        {role.name}
                      </label>
                    ))}
                  </fieldset>
                  <label className="check"><input type="checkbox" checked={formActive} onChange={(event) => setFormActive(event.target.checked)} />Usuario activo</label>
                  <div className="modal-actions">
                    <button type="button" className="secondary" onClick={() => setUserFormOpen(false)}>Cancelar</button>
                    <button type="submit">{editingUser ? "Guardar cambios" : "Dar de alta"}</button>
                  </div>
                </form>
              </div>
            )}
          </section>
        )}

        {page === "roles" && (
          <section>
            <div className="section-heading">
              <div>
                <h1>Roles</h1>
                <p className="section-description">Configura acceso, consulta y escritura generales por módulo. Escritura implica consulta y acceso; los permisos específicos conservan su alcance por acción.</p>
              </div>
            </div>
            {roles.map((role) => {
              const draft = rolePermissionDrafts[role.id] ?? role.permissions;
              const isAdministrativeRole = role.permissions.includes("admin")
                || ["admin", "administrador"].includes(role.name.toLowerCase());
              return (
                <article className="role-permission-card" key={role.id}>
                  <div className="section-heading">
                    <h2>{role.name}</h2>
                    {!isAdministrativeRole && (
                      <button
                        onClick={() => { void saveRolePermissions(role); }}
                        disabled={savingRoleId === role.id}
                      >
                        {savingRoleId === role.id ? "Guardando..." : "Guardar permisos"}
                      </button>
                    )}
                  </div>
                  {isAdministrativeRole ? (
                    <p className="section-description">Administrador conserva acceso completo a todos los módulos.</p>
                  ) : (
                    <div className="role-module-grid">
                      {permissionModules.map((module) => (
                        <fieldset className="role-module" key={module.id}>
                          <legend>{module.name}</legend>
                          {module.admin_only ? (
                            <p className="section-description">Acceso reservado a Administrador.</p>
                          ) : (
                            <>
                              <div className="role-module-actions">
                                {module.actions.map((action) => {
                                  const permissionId = `module.${module.id}.${action.id}`;
                                  return (
                                    <label className="check" key={permissionId}>
                                      <input
                                        type="checkbox"
                                        checked={draft.includes(permissionId)
                                          || (action.id === "access" && (
                                            draft.includes(`module.${module.id}.read`)
                                            || draft.includes(`module.${module.id}.write`)
                                          ))
                                          || (action.id === "read" && draft.includes(`module.${module.id}.write`))}
                                        disabled={savingRoleId === role.id}
                                        onChange={(event) => updateRolePermissionDraft(
                                          role.id,
                                          module,
                                          permissionId,
                                          event.target.checked,
                                        )}
                                      />
                                      {action.label}
                                    </label>
                                  );
                                })}
                              </div>
                              {module.specific_permissions.length > 0 && (
                                <details className="role-specific-permissions">
                                  <summary>Permisos específicos</summary>
                                  <div className="role-module-actions">
                                    {module.specific_permissions.map((permission) => (
                                      <label className="check" key={permission.id}>
                                        <input
                                          type="checkbox"
                                          checked={draft.includes(permission.id)}
                                          disabled={savingRoleId === role.id}
                                          onChange={(event) => updateRolePermissionDraft(
                                            role.id,
                                            module,
                                            permission.id,
                                            event.target.checked,
                                          )}
                                        />
                                        {permission.label}
                                      </label>
                                    ))}
                                  </div>
                                </details>
                              )}
                            </>
                          )}
                        </fieldset>
                      ))}
                    </div>
                  )}
                </article>
              );
            })}
          </section>
        )}
      </main>
      {pendingNavigationPage && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(event) => event.target === event.currentTarget && !isSavingMarketplaceStatusRules && setPendingNavigationPage(null)}
        >
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="unsaved-config-title">
            <h2 id="unsaved-config-title">Cambios sin guardar</h2>
            <p>La configuración de estados tiene cambios pendientes. ¿Deseas guardarlos antes de cambiar de módulo?</p>
            {navigationSaveError && <div className="alert error">{navigationSaveError}</div>}
            <div className="modal-actions">
              <button type="button" className="secondary" onClick={discardConfigurationAndNavigate} disabled={isSavingMarketplaceStatusRules}>Salir sin guardar</button>
              <button type="button" className="secondary" onClick={() => { setPendingNavigationPage(null); setNavigationSaveError(""); }} disabled={isSavingMarketplaceStatusRules}>Seguir editando</button>
              <button type="button" onClick={() => { void saveConfigurationAndNavigate(); }} disabled={isSavingMarketplaceStatusRules}>Guardar y salir</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function UploadCard({ title, onFile }: { title: string; onFile: (file: File) => void }) {
  return (
    <label className="upload-card">
      <strong>{title}</strong>
      <span>Seleccione un archivo .xlsx</span>
      <input type="file" accept=".xlsx" onChange={(event) => event.target.files?.[0] && onFile(event.target.files[0])} />
    </label>
  );
}

function Pagination({
  itemCount,
  page,
  pageSize,
  onPageChange,
}: {
  itemCount: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
}) {
  const pageCount = Math.ceil(itemCount / pageSize);
  if (pageCount <= 1) return null;

  const firstItem = (page - 1) * pageSize + 1;
  const lastItem = Math.min(page * pageSize, itemCount);
  return (
    <nav className="pagination" aria-label="Paginación de resultados">
      <span>Mostrando {firstItem}–{lastItem} de {itemCount}</span>
      <div>
        <button className="secondary" disabled={page === 1} onClick={() => onPageChange(page - 1)}>
          Anterior
        </button>
        <span>Página {page} de {pageCount}</span>
        <button className="secondary" disabled={page === pageCount} onClick={() => onPageChange(page + 1)}>
          Siguiente
        </button>
      </div>
    </nav>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>
);
