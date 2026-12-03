import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";

const API = "http://localhost:8000";

type User = {
  id: string;
  username: string;
  full_name: string;
  active: boolean;
  roles: { id: string; name: string }[];
  permissions: string[];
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
  if (!response.ok) throw new Error(body.detail || "Ocurrió un error");
  return body;
}

function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("admin123");
  const [error, setError] = useState("");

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
        <div className="brand">LAITLED</div>
        <h1>Iniciar sesión</h1>
        {error && <div className="alert error">{error}</div>}
        <label>Usuario<input value={username} onChange={(event) => setUsername(event.target.value)} required /></label>
        <label>Contraseña<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>
        <button type="submit">Entrar</button>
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
  const [page, setPage] = useState("cruce");
  const [batches, setBatches] = useState<Batch[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<{ id: string; name: string; permissions: string[] }[]>([]);
  const [message, setMessage] = useState("");
  const [runNotice, setRunNotice] = useState("");
  const [isRunRunning, setIsRunRunning] = useState(false);
  const [userFormOpen, setUserFormOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<User | null>(null);
  const [formUsername, setFormUsername] = useState("");
  const [formFullName, setFormFullName] = useState("");
  const [formPassword, setFormPassword] = useState("");
  const [formRoleIds, setFormRoleIds] = useState<string[]>([]);
  const [formActive, setFormActive] = useState(true);
  const [runs, setRuns] = useState<ReconRun[]>([]);
  const [selectedMlBatch, setSelectedMlBatch] = useState("");
  const [selectedOdooBatch, setSelectedOdooBatch] = useState("");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [runResults, setRunResults] = useState<ReconRunResult[]>([]);
  const [selectedExportResultIds, setSelectedExportResultIds] = useState<string[]>([]);
  const [marketplaceStatusRules, setMarketplaceStatusRules] = useState<MarketplaceStatusRule[]>([]);
  const [savedMarketplaceStatusRules, setSavedMarketplaceStatusRules] = useState<MarketplaceStatusRule[]>([]);
  const [isSavingMarketplaceStatusRules, setIsSavingMarketplaceStatusRules] = useState(false);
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

  const isAdmin = user?.permissions.includes("admin");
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

    if (nextPage === page) return;
    if (page === "configuracion" && hasUnsavedMarketplaceStatusRules) {
      setNavigationSaveError("");
      setPendingNavigationPage(nextPage);
      return;
    }
    setPage(nextPage);
  }

    setMarketplaceStatusRules(savedMarketplaceStatusRules);
    setPendingNavigationPage(null);
    setNavigationSaveError("");
  }

    const error = await saveMarketplaceStatusRules();
    if (error) {
      setNavigationSaveError(error);
      return;
    }
    setPendingNavigationPage(null);
    setNavigationSaveError("");
  }

  async function load() {
    setMessage("");
    setSelectedExportResultIds([]);
    try {
      if (page === "cruce") {
        setBatches(await api("/api/v1/batches"));
        setRuns(await api("/api/v1/runs"));
        if (isAdmin) {
          const rules = await api("/api/v1/configuration/marketplace-statuses");
          setMarketplaceStatusRules(rules);
          setSavedMarketplaceStatusRules(rules);
        }
      }
      if (page === "usuarios" && isAdmin) {
        setUsers(await api("/api/v1/users"));
        setRoles(await api("/api/v1/roles"));
      }
      if (page === "roles" && isAdmin) setRoles(await api("/api/v1/roles"));
      if (page === "configuracion" && isAdmin) {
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
    setFormPassword("");
    setFormRoleIds([]);
    setFormActive(true);
    setUserFormOpen(true);
  }

  function openEditUser(item: User) {
    setEditingUser(item);
    setFormUsername(item.username);
    setFormFullName(item.full_name);
    setFormPassword("");
    setFormRoleIds(item.roles.map((role) => role.id));
    setFormActive(item.active);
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
            password: formPassword || null,
            role_ids: formRoleIds,
            active: formActive,
          }),
        });
        setMessage("Usuario actualizado.");
      } else {
        await api("/api/v1/users", {
          method: "POST",
          body: JSON.stringify({
            username: formUsername,
            full_name: formFullName,
            password: formPassword,
            role_ids: formRoleIds,
            active: formActive,
          }),
        });
        setMessage("Usuario creado.");
      }
      setUserFormOpen(false);
      await load();
    } catch (err) {
      setMessage((err as Error).message);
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

  if (!user) return <Login onLogin={setUser} />;

  return (
    <div className="app">
      <aside>
        <div className="brand">LAITLED</div>
        <nav>
          <button className={page === "cruce" ? "active" : ""} onClick={() => setPage("cruce")}>Cruce de ventas</button>
          {isAdmin && <button className={page === "usuarios" ? "active" : ""} onClick={() => setPage("usuarios")}>Usuarios</button>}
          {isAdmin && <button className={page === "roles" ? "active" : ""} onClick={() => setPage("roles")}>Roles</button>}
          {isAdmin && <button className={page === "configuracion" ? "active" : ""} onClick={() => setPage("configuracion")}>Configuración</button>}
        </nav>
        <button className="logout" onClick={logout}>Cerrar sesión</button>
      </aside>
      <main>
        <header><div><strong>{user.full_name}</strong><span>{user.roles.map((role) => role.name).join(", ")}</span></div></header>
        {message && <div className="alert">{message}</div>}

        {page === "cruce" && (
          <section>
            <h1>Cruce de ventas</h1>
            <div className="cards">
              <UploadCard title="1. Reporte de Odoo" onFile={(file) => upload("odoo", file)} />
              <UploadCard title="2. Reporte Mercado Libre" onFile={(file) => upload("mercado_libre", file)} />
            </div>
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
              {isAdmin && marketplaceStatusRules.filter((rule) => rule.action === "unconfigured").length > 0 && (
                <div className="alert">
                  Hay {marketplaceStatusRules.filter((rule) => rule.action === "unconfigured").length} variantes de Estado sin configurar.
                  {" "}
                  <button type="button" className="secondary" onClick={() => setPage("configuracion")}>
                    Ir a Configuración
                  </button>
                </div>
              )}
              <button
                disabled={
                  !selectedMlBatch ||
                  !selectedOdooBatch ||
                  isRunRunning ||
                  (isAdmin && marketplaceStatusRules.some((rule) => rule.action === "unconfigured"))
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
                  <td><button className="danger table-action" onClick={() => deleteBatch(batch)}>Eliminar</button></td>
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
                    <td><button className="danger table-action" onClick={() => deleteRun(run)}>Eliminar</button></td>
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
          </section>
        )}

        {page === "configuracion" && (
          <section>
            <div className="section-heading">
              <div>
                <h1>Configuración</h1>
                <p className="section-description">Define cómo se tratará cada variante detectada en la columna Estado de Mercado Libre.</p>
              </div>
              <button
                onClick={() => { void saveMarketplaceStatusRules(); }}
                disabled={marketplaceStatusRules.length === 0 || isSavingMarketplaceStatusRules}
              >
                {isSavingMarketplaceStatusRules ? "Guardando..." : "Guardar configuración"}
              </button>
            </div>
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
            <table><thead><tr><th>Nombre</th><th>Usuario</th><th>Roles</th><th>Activo</th><th>Acciones</th></tr></thead>
              <tbody>{users.map((item) => (
                <tr key={item.id}>
                  <td>{item.full_name}</td>
                  <td>{item.username}</td>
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
                  <label>{editingUser ? "Nueva contraseña (opcional)" : "Contraseña"}<input type="password" value={formPassword} onChange={(event) => setFormPassword(event.target.value)} required={!editingUser} /></label>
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
            <h1>Roles</h1>
            <table><thead><tr><th>Nombre</th><th>Permisos</th></tr></thead>
              <tbody>{roles.map((role) => <tr key={role.id}><td>{role.name}</td><td>{role.permissions.join(", ")}</td></tr>)}</tbody>
            </table>
          </section>
        )}
      </main>
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(event) => event.target === event.currentTarget && !isSavingMarketplaceStatusRules && setPendingNavigationPage(null)}
        >
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="unsaved-config-title">
            <h2 id="unsaved-config-title">Cambios sin guardar</h2>
            <p>La configuración de estados tiene cambios pendientes. ¿Deseas guardarlos antes de cambiar de módulo?</p>
            <div className="modal-actions">
              <button type="button" className="secondary" onClick={() => { setPendingNavigationPage(null); setNavigationSaveError(""); }} disabled={isSavingMarketplaceStatusRules}>Seguir editando</button>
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
