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
    odoo_sin_numero_ignorados?: number;
    por_revisar?: number;
  };
  error_message?: string;
  created_at: string;
};

type ReconRunResult = {
  id: string;
  category: "new" | "special" | "pending";
  sale_number: string | null;
  ml_total: string | null;
  odoo_total: string | null;
  ml_row_count: number;
  reason: string | null;
};

type MarketplaceStatusAction = "unconfigured" | "cross" | "special" | "pending";

type MarketplaceStatusRule = {
  id: string;
  status_value: string;
  action: MarketplaceStatusAction;
  row_count: number;
};

type DemoRecord = {
  order: string;
  date: string;
  sku: string;
  description: string;
  total: string;
  reason?: string;
};

const demoNewRecords: DemoRecord[] = [
  { order: "2000001001", date: "16/11/2026", sku: "LAMP-LED-9W", description: "Foco LED 9W luz blanca", total: "$249.00" },
  { order: "2000001002", date: "16/11/2026", sku: "PANEL-18W", description: "Panel LED 18W", total: "$389.00" },
  { order: "2000001003", date: "17/11/2026", sku: "TIRA-LED-5M", description: "Tira LED 5 metros", total: "$520.00" },
];

const demoProblemRecords: DemoRecord[] = [
  { order: "2000001004", date: "16/11/2026", sku: "SKU-NUEVO-01", description: "Lámpara decorativa", total: "$799.00", reason: "SKU sin equivalencia en el catálogo" },
  { order: "2000001005", date: "17/11/2026", sku: "PANEL-18W", description: "Panel LED 18W", total: "$389.00", reason: "La orden aparece duplicada en el reporte" },
  { order: "2000001006", date: "17/11/2026", sku: "FOCO-12W", description: "Foco LED 12W", total: "$299.00", reason: "No se encontró la orden en el reporte de Odoo" },
];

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

function App() {
  const [user, setUser] = useState<User | null>(null);
  const [page, setPage] = useState("cruce");
  const [batches, setBatches] = useState<Batch[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<{ id: string; name: string; permissions: string[] }[]>([]);
  const [message, setMessage] = useState("");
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
  const [showDemo, setShowDemo] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState("");
  const [runResults, setRunResults] = useState<ReconRunResult[]>([]);
  const [marketplaceStatusRules, setMarketplaceStatusRules] = useState<MarketplaceStatusRule[]>([]);

  const isAdmin = user?.permissions.includes("admin");

  async function load() {
    setMessage("");
    try {
      if (page === "cruce") {
        setBatches(await api("/api/v1/batches"));
        setRuns(await api("/api/v1/runs"));
      }
      if (page === "usuarios" && isAdmin) {
        setUsers(await api("/api/v1/users"));
        setRoles(await api("/api/v1/roles"));
      }
      if (page === "roles" && isAdmin) setRoles(await api("/api/v1/roles"));
      if (page === "configuracion" && isAdmin) {
        setMarketplaceStatusRules(await api("/api/v1/configuration/marketplace-statuses"));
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
      await load();
      setMessage("Cruce terminado. Consulta los registros nuevos y los casos especiales en el detalle de la corrida.");
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function toggleRunResults(runId: string) {
    if (selectedRunId === runId) {
      setSelectedRunId("");
      setRunResults([]);
      return;
    }
    setMessage("");
    try {
      setRunResults(await api(`/api/v1/runs/${runId}/results`));
      setSelectedRunId(runId);
    } catch (err) {
      setMessage((err as Error).message);
    }
  }

  async function saveMarketplaceStatusRules() {
    setMessage("");
    try {
      await api("/api/v1/configuration/marketplace-statuses", {
        method: "PUT",
        body: JSON.stringify({ rules: marketplaceStatusRules.map(({ id, action }) => ({ id, action })) }),
      });
      setMessage("Configuración de estados guardada.");
    } catch (err) {
      setMessage((err as Error).message);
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
              <button disabled={!selectedMlBatch || !selectedOdooBatch} onClick={configureRun}>Cruzar información</button>
              <button className="secondary demo-button" onClick={() => setShowDemo((visible) => !visible)}>
                {showDemo ? "Ocultar escenario ficticio" : "Ver escenario ficticio"}
              </button>
            </div>

            {showDemo && (
              <div className="demo-panel">
                <div className="demo-heading">
                  <div>
                    <span className="demo-badge">DEMOSTRACIÓN · DATOS FICTICIOS</span>
                    <h2>Resultado de ejemplo</h2>
                    <p>Este escenario ilustra la presentación de resultados con datos inventados; no procesa las cargas seleccionadas ni guarda una corrida.</p>
                  </div>
                </div>
                <div className="demo-summary">
                  <div><strong>{demoNewRecords.length}</strong><span>Registros nuevos</span></div>
                  <div><strong>{demoProblemRecords.length}</strong><span>Registros con problemas</span></div>
                </div>
                <h3>Registros nuevos</h3>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Orden ML</th><th>Fecha</th><th>SKU</th><th>Descripción</th><th>Total</th><th>Resultado</th></tr></thead>
                    <tbody>{demoNewRecords.map((record) => (
                      <tr key={record.order}>
                        <td>{record.order}</td><td>{record.date}</td><td>{record.sku}</td><td>{record.description}</td><td>{record.total}</td>
                        <td><span className="status active">Nueva</span></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
                <h3>Registros con problemas</h3>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Orden ML</th><th>Fecha</th><th>SKU</th><th>Descripción</th><th>Total</th><th>Problema detectado</th></tr></thead>
                    <tbody>{demoProblemRecords.map((record) => (
                      <tr key={record.order}>
                        <td>{record.order}</td><td>{record.date}</td><td>{record.sku}</td><td>{record.description}</td><td>{record.total}</td>
                        <td><span className="status inactive">{record.reason}</span></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              </div>
            )}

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
                <thead><tr><th>Corrida</th><th>Estado</th><th>Resumen</th><th>Fecha</th><th>Detalle</th></tr></thead>
                <tbody>{runs.map((run) => (
                  <tr key={run.id}>
                    <td>{run.id.slice(0, 8)}</td>
                    <td>{run.status === "completed" ? "Terminada" : run.status}</td>
                    <td>
                      Nuevas: {run.summary.nuevas ?? 0}
                      {" · "}Casos especiales: {run.summary.casos_especiales ?? run.summary.por_revisar ?? 0}
                      {" · "}Pendientes logísticos: {run.summary.pendientes_logisticos ?? 0}
                      {" · "}Sin cambios: {run.summary.sin_cambios ?? 0}
                      {" · "}Odoo sin clave ignoradas: {run.summary.odoo_sin_numero_ignorados ?? 0}
                    </td>
                    <td>{new Date(run.created_at).toLocaleString("es-MX")}</td>
                    <td><button className="secondary table-action" onClick={() => toggleRunResults(run.id)}>
                      {selectedRunId === run.id ? "Ocultar" : "Ver resultados"}
                    </button></td>
                  </tr>
                ))}</tbody>
              </table>
            )}
            {selectedRunId && (
              <div className="run-results">
                <h3>Registros nuevos</h3>
                {runResults.filter((result) => result.category === "new").length === 0 ? (
                  <div className="empty-state">No se encontraron ventas nuevas.</div>
                ) : (
                  <div className="table-scroll">
                    <table>
                      <thead><tr><th># de venta</th><th>Total Mercado Libre</th><th>Filas agrupadas</th></tr></thead>
                      <tbody>{runResults.filter((result) => result.category === "new").map((result) => (
                        <tr key={result.id}>
                          <td>{result.sale_number}</td><td>{result.ml_total}</td><td>{result.ml_row_count}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                )}
                <h3>Casos especiales</h3>
                {runResults.filter((result) => result.category === "special").length === 0 ? (
                  <div className="empty-state">No se encontraron casos especiales.</div>
                ) : (
                  <div className="table-scroll">
                    <table>
                      <thead><tr><th># de venta</th><th>Total Mercado Libre</th><th>Total Odoo</th><th>Filas agrupadas</th><th>Motivo</th></tr></thead>
                      <tbody>{runResults.filter((result) => result.category === "special").map((result) => (
                        <tr key={result.id}>
                          <td>{result.sale_number ?? "Sin número"}</td>
                          <td>{result.ml_total ?? "No disponible"}</td>
                          <td>{result.odoo_total ?? "No disponible"}</td>
                          <td>{result.ml_row_count}</td>
                          <td>{result.reason}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                )}
                <h3>Pendientes logísticos</h3>
                {runResults.filter((result) => result.category === "pending").length === 0 ? (
                  <div className="empty-state">No se encontraron pendientes logísticos.</div>
                ) : (
                  <div className="table-scroll">
                    <table>
                      <thead><tr><th># de venta</th><th>Total Mercado Libre</th><th>Filas agrupadas</th><th>Motivo</th></tr></thead>
                      <tbody>{runResults.filter((result) => result.category === "pending").map((result) => (
                        <tr key={result.id}>
                          <td>{result.sale_number ?? "Sin número"}</td>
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
              <button onClick={saveMarketplaceStatusRules} disabled={marketplaceStatusRules.length === 0}>Guardar configuración</button>
            </div>
            <div className="alert">
              Los estados nuevos quedan sin configurar y detienen el cruce hasta que se les asigne una acción.
              Se usa la columna 4 «Estado»; la columna 41 corresponde al estado del domicilio.
            </div>
            {marketplaceStatusRules.length === 0 ? (
              <div className="empty-state">No se han detectado variantes. Carga un reporte validado de Mercado Libre para descubrirlas.</div>
            ) : (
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

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>
);
