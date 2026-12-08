import React, { useEffect, useMemo, useState } from "react";

const API = "";
const ORIGINS = ["Mercado Libre", "Amazon", "Tienda Digital", "TikTok"];
const LIST_PAGE_SIZE = 20;

type ReferencesUser = {
  id: string;
  full_name: string;
  permissions: string[];
  roles: { id: string; name: string }[];
};

type ReferenceStatus = "PENDIENTE" | "PAGADO" | "EN_PROCESO_EMBALAJE" | "ENVIADO" | "CANCELADO";
type ReferenceTab = ReferenceStatus | "HISTORICO" | "CONFIGURACION";

type ShippingReference = {
  id: string;
  reference_code: string;
  origin: string;
  sale_number: string;
  quote_number: string | null;
  amount: string | null;
  currency: string;
  postal_code: string | null;
  street: string | null;
  exterior_number: string | null;
  interior_number: string | null;
  neighborhood: string | null;
  municipality: string | null;
  state: string | null;
  address_references: string | null;
  customer_name: string | null;
  seller_id: string | null;
  seller_name: string | null;
  status: ReferenceStatus;
  paid_at: string | null;
  carrier: string | null;
  tracking_number: string | null;
  packed_at: string | null;
  shipped_at: string | null;
  cancellation_reason: string | null;
  created_at: string;
  updated_at: string;
  changes?: ReferenceChange[];
  proofs?: { id: string; original_name: string; created_at: string }[];
};

type ReferenceChange = {
  id: string;
  action: string;
  previous_status: string | null;
  new_status: string | null;
  detail: string;
  user_name: string;
  created_at: string;
};

type Catalog = {
  origins: string[];
  carriers: string[];
  cancellation_reasons: string[];
  bank_name: string;
  account_number: string;
  clabe: string;
  account_holder: string;
};

type Seller = { id: string; full_name: string; roles: { name: string }[]; active: boolean };
type ReferenceDraft = {
  origin: string;
  sale_number: string;
  quote_number: string;
  amount: string;
  postal_code: string;
  street: string;
  exterior_number: string;
  interior_number: string;
  neighborhood: string;
  municipality: string;
  state: string;
  address_references: string;
  customer_name: string;
  seller_id: string;
};

const emptyDraft = (): ReferenceDraft => ({
  origin: "Mercado Libre",
  sale_number: "",
  quote_number: "",
  amount: "",
  postal_code: "",
  street: "",
  exterior_number: "",
  interior_number: "",
  neighborhood: "",
  municipality: "",
  state: "",
  address_references: "",
  customer_name: "",
  seller_id: "",
});

async function request(path: string, options: RequestInit = {}) {
  const token = localStorage.getItem("laitled_token");
  const isForm = options.body instanceof FormData;
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: {
      ...(isForm ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || "Ocurrió un error");
  }
  if (response.status === 204) return null;
  return response.json();
}

function isAdmin(user: ReferencesUser) {
  return user.permissions.includes("admin") || user.roles.some((role) => ["admin", "administrador"].includes(role.name.toLowerCase()));
}

function formatDate(value: string | null) {
  return value ? new Date(value).toLocaleString("es-MX") : "—";
}

function formatMoney(value: string | null, currency: string) {
  return value === null
    ? "—"
    : new Intl.NumberFormat("es-MX", { style: "currency", currency }).format(Number(value));
}

function initialCatalog(): Catalog {
  return {
    origins: ORIGINS,
    carriers: ["DHL", "Estafeta", "FedEx", "Paquetexpress", "Otro"],
    cancellation_reasons: ["Cliente desistió", "Venta cancelada", "Error de captura", "Otro"],
    bank_name: "",
    account_number: "",
    clabe: "",
    account_holder: "",
  };
}

export default function References({
  user,
  onMessage,
  onError,
}: {
  user: ReferencesUser;
  onMessage: (message: string) => void;
  onError: (message: string) => void;
}) {
  const admin = isAdmin(user);
  const permissions = new Set(user.permissions);
  const canWriteModule = permissions.has("module.referencias.write");
  const canReadModule = permissions.has("module.referencias.read") || canWriteModule;
  const canCreate = admin || canWriteModule || permissions.has("referencias.crear");
  const canSeeAll = admin || canReadModule || permissions.has("referencias.ver_todas");
  const isWarehouse = permissions.has("referencias.ver_operacion") && !admin && !canReadModule;
  const mixedWarehouse = isWarehouse && (canSeeAll || permissions.has("referencias.ver_propias"));
  const canAccount = admin || permissions.has("referencias.confirmar_pago");
  const canOperateWarehouse = admin || permissions.has("referencias.iniciar_embalaje");
  const canShip = admin || permissions.has("referencias.confirmar_envio");
  const canPrint = admin || permissions.has("referencias.ticket_propio");
  const canManageProofs = admin || permissions.has("referencias.comprobantes");
  const canEditOwn = canWriteModule || permissions.has("referencias.editar_propia");
  const canCancelOwn = permissions.has("referencias.cancelar_propia");
  const canUseModule = canReadModule || canSeeAll
    || permissions.has("referencias.ver_propias")
    || permissions.has("referencias.ver_operacion")
    || permissions.has("referencias.historico");

  const [tab, setTab] = useState<ReferenceTab>("PENDIENTE");
  const [items, setItems] = useState<ShippingReference[]>([]);
  const [total, setTotal] = useState(0);
  const [catalog, setCatalog] = useState<Catalog>(initialCatalog);
  const [sellers, setSellers] = useState<Seller[]>([]);
  const [search, setSearch] = useState("");
  const [originFilter, setOriginFilter] = useState("");
  const [sellerFilter, setSellerFilter] = useState("");
  const [createdFrom, setCreatedFrom] = useState("");
  const [createdTo, setCreatedTo] = useState("");
  const [selected, setSelected] = useState<ShippingReference | null>(null);
  const [draft, setDraft] = useState<ReferenceDraft>(emptyDraft);
  const [editing, setEditing] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [packingOpen, setPackingOpen] = useState(false);
  const [carrier, setCarrier] = useState("");
  const [trackingNumber, setTrackingNumber] = useState("");
  const [cancellationReason, setCancellationReason] = useState("");
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionStatus, setCorrectionStatus] = useState<ReferenceStatus>("PENDIENTE");
  const [ticketOpen, setTicketOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [listPage, setListPage] = useState(1);
  const [configOrigins, setConfigOrigins] = useState(ORIGINS.join("\n"));
  const [configCarriers, setConfigCarriers] = useState("");
  const [configReasons, setConfigReasons] = useState("");
  const [configBank, setConfigBank] = useState({ bank_name: "", account_number: "", clabe: "", account_holder: "" });

  const tabTitle: Record<ReferenceTab, string> = {
    PENDIENTE: "Pendientes",
    PAGADO: "Pagados",
    EN_PROCESO_EMBALAJE: "Por embalar",
    ENVIADO: "Enviados",
    CANCELADO: "Cancelados",
    HISTORICO: "Histórico",
    CONFIGURACION: "Configuración",
  };
  const visibleTabs = useMemo(() => {
    const tabs: ReferenceTab[] = [];
    if (admin || permissions.has("referencias.ver_propias") || canSeeAll) tabs.push("PENDIENTE");
    if (admin || permissions.has("referencias.ver_propias") || canSeeAll || isWarehouse) tabs.push("PAGADO");
    if (admin || permissions.has("referencias.ver_propias") || canSeeAll || isWarehouse) tabs.push("EN_PROCESO_EMBALAJE");
    if (admin || canSeeAll || permissions.has("referencias.ver_propias") || permissions.has("referencias.historico") || isWarehouse) tabs.push("HISTORICO");
    if (admin) tabs.push("CONFIGURACION");
    return tabs;
  }, [admin, canSeeAll, isWarehouse, permissions]);

  function reportError(error: unknown) {
    onError(error instanceof Error ? error.message : "Ocurrió un error inesperado");
  }

  async function loadCatalog() {
    const data = await request("/api/v1/references/catalog") as Catalog;
    setCatalog(data);
    setConfigOrigins(data.origins.join("\n"));
    setConfigCarriers(data.carriers.join("\n"));
    setConfigReasons(data.cancellation_reasons.join("\n"));
    setConfigBank({
      bank_name: data.bank_name,
      account_number: data.account_number,
      clabe: data.clabe,
      account_holder: data.account_holder,
    });
  }

  async function loadList(page = listPage) {
    if (tab === "CONFIGURACION") return;
    setLoading(true);
    try {
      const base = new URLSearchParams();
      if (search.trim()) base.set("search", search.trim());
      if (originFilter) base.set("origin", originFilter);
      if (admin && sellerFilter) base.set("seller_id", sellerFilter);
      if (createdFrom) base.set("created_from", createdFrom);
      if (createdTo) base.set("created_to", createdTo);
      base.set("status", tab === "HISTORICO" ? "ENVIADO,CANCELADO" : tab);
      base.set("limit", String(LIST_PAGE_SIZE));
      base.set("offset", String((page - 1) * LIST_PAGE_SIZE));
      const result = await request(`/api/v1/references?${base}`) as { items: ShippingReference[]; total: number };
      setItems(result.items);
      setTotal(result.total);
    } catch (error) {
      reportError(error);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!canUseModule) return;
    loadCatalog().catch(reportError);
  }, [canUseModule]);

  useEffect(() => {
    if (admin && tab === "PENDIENTE") {
      request("/api/v1/users")
        .then((data: Seller[]) => setSellers(data.filter((item) => item.active && item.roles.some((role) => role.name.toLowerCase() === "vendedor"))))
        .catch(reportError);
    }
  }, [admin]);

  useEffect(() => {
    if (canUseModule) loadList();
  }, [tab, search, originFilter, sellerFilter, createdFrom, createdTo, canUseModule, listPage]);

  function openCreate() {
    setEditing(false);
    setDraft({ ...emptyDraft(), seller_id: sellers.find((seller) => seller.active)?.id || "" });
    setSelected(null);
    setFormOpen(true);
  }

  function openEdit(reference: ShippingReference) {
    setEditing(true);
    setSelected(reference);
    setDraft({
      origin: reference.origin,
      sale_number: reference.sale_number,
      quote_number: reference.quote_number || "",
      amount: reference.amount || "",
      postal_code: reference.postal_code || "",
      street: reference.street || "",
      exterior_number: reference.exterior_number || "",
      interior_number: reference.interior_number || "",
      neighborhood: reference.neighborhood || "",
      municipality: reference.municipality || "",
      state: reference.state || "",
      address_references: reference.address_references || "",
      customer_name: reference.customer_name || "",
      seller_id: reference.seller_id || "",
    });
    setFormOpen(true);
  }

  async function saveReference(event: React.FormEvent) {
    event.preventDefault();
    const optional = ["postal_code", "street", "exterior_number", "interior_number", "neighborhood", "municipality", "state", "address_references", "customer_name"] as const;
    const payload: Record<string, unknown> = {
      origin: draft.origin,
      sale_number: draft.sale_number.trim(),
      quote_number: draft.quote_number.trim(),
      amount: draft.amount,
    };
    optional.forEach((key) => { payload[key] = draft[key].trim() || null; });
    if (admin) payload.seller_id = draft.seller_id || null;
    onMessage("");
    try {
      const url = editing && selected
        ? `/api/v1/references/${selected.id}`
        : "/api/v1/references";
      const saved = await request(url, { method: editing ? "PATCH" : "POST", body: JSON.stringify(payload) }) as ShippingReference;
      setFormOpen(false);
      setSelected(null);
      onMessage(editing ? "Referencia actualizada." : "Referencia creada.");
      setListPage(1);
      await loadList(1);
      if (!editing) {
        setSelected(await request(`/api/v1/references/${saved.id}`) as ShippingReference);
        setTicketOpen(true);
      }
    } catch (error) {
      reportError(error);
    }
  }

  async function showDetails(reference: ShippingReference) {
    try {
      const detail = await request(`/api/v1/references/${reference.id}`) as ShippingReference;
      setSelected(detail);
      setCorrectionStatus(detail.status);
      setCancellationReason("");
      setCorrectionReason("");
    } catch (error) {
      reportError(error);
    }
  }

  async function transition(reference: ShippingReference, action: string, payload?: object) {
    onMessage("");
    try {
      await request(`/api/v1/references/${reference.id}/${action}`, {
        method: "POST",
        body: payload ? JSON.stringify(payload) : undefined,
      });
      setSelected(null);
      setPackingOpen(false);
      setCancellationReason("");
      setCorrectionReason("");
      onMessage("Estado de la referencia actualizado.");
      setListPage(1);
      await loadList(1);
    } catch (error) {
      reportError(error);
    }
  }

  async function downloadProof(proof: { id: string; original_name: string }) {
    const token = localStorage.getItem("laitled_token");
    try {
      const response = await fetch(`${API}/api/v1/references/${selected?.id}/proofs/${proof.id}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || "No se pudo descargar el comprobante");
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = proof.original_name;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      reportError(error);
    }
  }

  async function uploadProof(file: File) {
    if (!selected) return;
    const formData = new FormData();
    formData.append("file", file);
    try {
      await request(`/api/v1/references/${selected.id}/proofs`, { method: "POST", body: formData });
      onMessage("Comprobante adjuntado de forma privada.");
      await showDetails(selected);
    } catch (error) {
      reportError(error);
    }
  }

  function closeTicket() {
    setTicketOpen(false);
    setSelected(null);
  }

  async function saveCatalog(event: React.FormEvent) {
    event.preventDefault();
    try {
      const data = await request("/api/v1/references/catalog", {
        method: "PUT",
        body: JSON.stringify({
          origins: configOrigins.split("\n").map((value) => value.trim()).filter(Boolean),
          carriers: configCarriers.split("\n").map((value) => value.trim()).filter(Boolean),
          cancellation_reasons: configReasons.split("\n").map((value) => value.trim()).filter(Boolean),
          ...configBank,
        }),
      }) as Catalog;
      setCatalog(data);
      setConfigOrigins(data.origins.join("\n"));
      onMessage("Catálogos y datos bancarios guardados.");
    } catch (error) {
      reportError(error);
    }
  }

  if (!canUseModule) {
    return <section><h1>Referencias</h1><div className="empty-state">Tu usuario no tiene permisos para acceder al módulo Referencias.</div></section>;
  }

  const rows = items;
  const warehouseList = isWarehouse && !mixedWarehouse;
  const selectedCanCancel = selected
    ? (admin && !["ENVIADO", "CANCELADO"].includes(selected.status))
      || (selected.seller_id === user.id && canCancelOwn && selected.status === "PENDIENTE")
    : false;

  return (
    <section className="references-page">
      <div className="section-heading">
        <div>
          <h1>Referencias</h1>
          <p className="section-description">Control de pagos de envío, embalaje y seguimiento.</p>
        </div>
        {canCreate && tab !== "CONFIGURACION" && (
          <button onClick={openCreate}>Nueva referencia</button>
        )}
      </div>

      <nav className="reference-tabs" aria-label="Secciones de Referencias">
        {visibleTabs.map((item) => (
          <button key={item} className={tab === item ? "active" : ""} onClick={() => { setListPage(1); setTab(item); }}>
            {tabTitle[item]}
          </button>
        ))}
      </nav>

      {tab === "CONFIGURACION" ? (
        <form className="reference-panel reference-config" onSubmit={saveCatalog}>
          <h2>Catálogos y datos del ticket</h2>
          <p className="section-description">Las tiendas de origen del MVP son Mercado Libre, Amazon, Tienda Digital y TikTok.</p>
          <div className="reference-form-grid">
            <label>Orígenes activos (uno por renglón)<textarea rows={4} value={configOrigins} onChange={(event) => setConfigOrigins(event.target.value)} required /></label>
            <label>Paqueterías (una por renglón)<textarea rows={5} value={configCarriers} onChange={(event) => setConfigCarriers(event.target.value)} required /></label>
            <label>Motivos de cancelación (uno por renglón)<textarea rows={5} value={configReasons} onChange={(event) => setConfigReasons(event.target.value)} required /></label>
            <label>Banco destino<input value={configBank.bank_name} onChange={(event) => setConfigBank({ ...configBank, bank_name: event.target.value })} /></label>
            <label>Número de cuenta<input value={configBank.account_number} onChange={(event) => setConfigBank({ ...configBank, account_number: event.target.value })} /></label>
            <label>CLABE<input maxLength={18} value={configBank.clabe} onChange={(event) => setConfigBank({ ...configBank, clabe: event.target.value })} /></label>
            <label>Titular<input value={configBank.account_holder} onChange={(event) => setConfigBank({ ...configBank, account_holder: event.target.value })} /></label>
          </div>
          <button type="submit">Guardar configuración</button>
        </form>
      ) : (
        <>
          <div className="reference-filters">
            <label>Buscar<input value={search} onChange={(event) => { setListPage(1); setSearch(event.target.value); }} placeholder="Referencia, venta, cotización o vendedor" /></label>
            <label>Origen
              <select value={originFilter} onChange={(event) => { setListPage(1); setOriginFilter(event.target.value); }}>
                <option value="">Todos</option>
                {catalog.origins.map((origin) => <option key={origin}>{origin}</option>)}
              </select>
            </label>
            {admin && <label>Vendedor
              <select value={sellerFilter} onChange={(event) => { setListPage(1); setSellerFilter(event.target.value); }}>
                <option value="">Todos</option>
                {sellers.map((seller) => <option key={seller.id} value={seller.id}>{seller.full_name}</option>)}
              </select>
            </label>}
            <label>Desde<input type="date" value={createdFrom} onChange={(event) => { setListPage(1); setCreatedFrom(event.target.value); }} /></label>
            <label>Hasta<input type="date" value={createdTo} onChange={(event) => { setListPage(1); setCreatedTo(event.target.value); }} /></label>
          </div>

          {canCreate && tab === "PENDIENTE" && (
            <div className="reference-hint">Captura las referencias de envío. La dirección debe estar completa antes de que Contabilidad confirme el pago.</div>
          )}

          {loading ? <div className="empty-state">Cargando referencias…</div> : rows.length === 0 ? (
            <div className="empty-state">Sin referencias en esta lista con los filtros seleccionados.</div>
          ) : (
            <div className="table-scroll">
              <table className="reference-table">
                <thead><tr>
                  <th>Referencia</th><th>Origen</th><th>N.º venta</th>
                  {!warehouseList && <th>{tab === "PENDIENTE" ? "N.º cotización" : "Monto"}</th>}
                  {isWarehouse && <><th>Paquetería</th><th>N.º guía</th></>}
                  {!warehouseList && <th>Vendedor</th>}
                  <th>Fecha</th><th>Estado</th><th>Acciones</th>
                </tr></thead>
                <tbody>{rows.map((reference) => {
                  const sellerOwn = reference.seller_id === user.id;
                  const canEdit = reference.status === "PENDIENTE" && (admin || (sellerOwn && canEditOwn));
                  const canCancel = (admin && !["ENVIADO", "CANCELADO"].includes(reference.status))
                    || (sellerOwn && canCancelOwn && reference.status === "PENDIENTE");
                  return (
                    <tr key={reference.id}>
                      <td><strong>{reference.reference_code}</strong></td>
                      <td>{reference.origin}</td>
                      <td>{reference.sale_number}</td>
                      {!warehouseList && <td>{tab === "PENDIENTE" ? reference.quote_number : formatMoney(reference.amount, reference.currency)}</td>}
                      {isWarehouse && <><td>{reference.carrier || "—"}</td><td>{reference.tracking_number || "—"}</td></>}
                      {!warehouseList && <td>{reference.seller_name || "—"}</td>}
                      <td>{formatDate(reference.created_at)}</td>
                      <td><span className={`status reference-status ${reference.status.toLowerCase()}`}>{reference.status.replace(/_/g, " ")}</span></td>
                      <td>
                        <div className="actions reference-actions">
                          <button className="secondary table-action" onClick={() => showDetails(reference)}>Detalle</button>
                          {canPrint && (admin || sellerOwn) && <button className="secondary table-action" onClick={async () => { await showDetails(reference); setTicketOpen(true); }}>Ticket</button>}
                          {canEdit && <button className="secondary table-action" onClick={() => openEdit(reference)}>Editar</button>}
                          {canAccount && reference.status === "PENDIENTE" && <button className="table-action" onClick={() => {
                            if (window.confirm(`¿Confirmar el pago de ${reference.reference_code}?`)) transition(reference, "pay");
                          }}>Marcar pagado</button>}
                          {canOperateWarehouse && reference.status === "PAGADO" && <button className="table-action" onClick={() => { setSelected(reference); setPackingOpen(true); }}>Iniciar embalaje</button>}
                          {canShip && reference.status === "EN_PROCESO_EMBALAJE" && <button className="table-action" onClick={() => transition(reference, "ship")}>Confirmar envío</button>}
                          {canCancel && <button className="danger table-action" onClick={() => showDetails(reference)}>Cancelar</button>}
                        </div>
                      </td>
                    </tr>
                  );
                })}</tbody>
              </table>
            </div>
          )}
          {total > LIST_PAGE_SIZE && (
            <div className="pagination">
              <span>Mostrando {(listPage - 1) * LIST_PAGE_SIZE + 1}–{Math.min(listPage * LIST_PAGE_SIZE, total)} de {total}</span>
              <div>
                <button className="secondary" disabled={listPage === 1} onClick={() => setListPage((page) => page - 1)}>Anterior</button>
                <span>Página {listPage} de {Math.ceil(total / LIST_PAGE_SIZE)}</span>
                <button className="secondary" disabled={listPage >= Math.ceil(total / LIST_PAGE_SIZE)} onClick={() => setListPage((page) => page + 1)}>Siguiente</button>
              </div>
            </div>
          )}
        </>
      )}

      {formOpen && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setFormOpen(false)}>
          <form className="modal reference-modal" onSubmit={saveReference}>
            <h2>{editing ? "Editar referencia pendiente" : "Nueva referencia"}</h2>
            <div className="reference-form-grid">
              <label>Origen
                <select required value={draft.origin} onChange={(event) => setDraft({ ...draft, origin: event.target.value })}>
                  {catalog.origins.map((origin) => <option key={origin}>{origin}</option>)}
                </select>
              </label>
              <label>Número de venta<input maxLength={60} required value={draft.sale_number} onChange={(event) => setDraft({ ...draft, sale_number: event.target.value })} /></label>
              <label>Número de cotización<input maxLength={60} required value={draft.quote_number} onChange={(event) => setDraft({ ...draft, quote_number: event.target.value })} /></label>
              <label>Monto de envío (MXN)<input type="number" min="0.01" step="0.01" required value={draft.amount} onChange={(event) => setDraft({ ...draft, amount: event.target.value })} /></label>
              {admin && !editing && <label>Vendedor responsable
                <select required value={draft.seller_id} onChange={(event) => setDraft({ ...draft, seller_id: event.target.value })}>
                  <option value="">Seleccione un vendedor</option>
                  {sellers.filter((seller) => seller.active).map((seller) => <option key={seller.id} value={seller.id}>{seller.full_name}</option>)}
                </select>
              </label>}
              <label>Nombre del cliente<input maxLength={120} value={draft.customer_name} onChange={(event) => setDraft({ ...draft, customer_name: event.target.value })} /></label>
              <label>Código postal<input maxLength={10} value={draft.postal_code} onChange={(event) => setDraft({ ...draft, postal_code: event.target.value })} /></label>
              <label>Calle<input maxLength={160} value={draft.street} onChange={(event) => setDraft({ ...draft, street: event.target.value })} /></label>
              <label>Número exterior<input maxLength={40} value={draft.exterior_number} onChange={(event) => setDraft({ ...draft, exterior_number: event.target.value })} /></label>
              <label>Número interior<input maxLength={40} value={draft.interior_number} onChange={(event) => setDraft({ ...draft, interior_number: event.target.value })} /></label>
              <label>Colonia<input maxLength={120} value={draft.neighborhood} onChange={(event) => setDraft({ ...draft, neighborhood: event.target.value })} /></label>
              <label>Municipio / Alcaldía<input maxLength={120} value={draft.municipality} onChange={(event) => setDraft({ ...draft, municipality: event.target.value })} /></label>
              <label>Estado<input maxLength={120} value={draft.state} onChange={(event) => setDraft({ ...draft, state: event.target.value })} /></label>
              <label className="reference-wide">Referencias de ubicación<textarea rows={2} value={draft.address_references} onChange={(event) => setDraft({ ...draft, address_references: event.target.value })} /></label>
            </div>
            <div className="modal-actions">
              <button type="button" className="secondary" onClick={() => setFormOpen(false)}>Cancelar</button>
              <button type="submit">{editing ? "Guardar cambios" : "Crear referencia"}</button>
            </div>
          </form>
        </div>
      )}

      {packingOpen && selected && (
        <div className="modal-backdrop" role="presentation">
          <form className="modal" onSubmit={(event) => { event.preventDefault(); transition(selected, "packing", { carrier, tracking_number: trackingNumber }); }}>
            <h2>Iniciar embalaje</h2>
            <p>{selected.reference_code} · {selected.sale_number}</p>
            <label>Paquetería<select required value={carrier} onChange={(event) => setCarrier(event.target.value)}>
              <option value="">Seleccione una paquetería</option>
              {catalog.carriers.map((name) => <option key={name}>{name}</option>)}
            </select></label>
            <label>Número de guía<input required maxLength={60} value={trackingNumber} onChange={(event) => setTrackingNumber(event.target.value)} /></label>
            <div className="modal-actions">
              <button type="button" className="secondary" onClick={() => setPackingOpen(false)}>Cancelar</button>
              <button type="submit">Guardar e iniciar embalaje</button>
            </div>
          </form>
        </div>
      )}

      {selected && !formOpen && !packingOpen && !ticketOpen && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setSelected(null)}>
          <div className="modal reference-detail">
            <div className="section-heading"><h2>{selected.reference_code}</h2><button className="secondary" onClick={() => setSelected(null)}>Cerrar</button></div>
            <dl className="reference-details">
              <dt>Estado</dt><dd>{selected.status.replace(/_/g, " ")}</dd>
              <dt>Origen / venta</dt><dd>{selected.origin} · {selected.sale_number}</dd>
              {(!isWarehouse || selected.amount !== null || selected.quote_number !== null) && <><dt>Cotización / monto</dt><dd>{selected.quote_number || "—"} · {formatMoney(selected.amount, selected.currency)}</dd></>}
              <dt>Vendedor</dt><dd>{selected.seller_name || "—"}</dd>
              <dt>Cliente</dt><dd>{selected.customer_name || "—"}</dd>
              <dt>Dirección</dt><dd>{[selected.street, selected.exterior_number, selected.interior_number, selected.neighborhood, selected.municipality, selected.state, selected.postal_code].filter(Boolean).join(", ") || "Pendiente de captura"}</dd>
              {selected.address_references && <><dt>Referencias</dt><dd>{selected.address_references}</dd></>}
              {selected.carrier && <><dt>Paquetería / guía</dt><dd>{selected.carrier} · {selected.tracking_number}</dd></>}
              {selected.cancellation_reason && <><dt>Motivo de cancelación</dt><dd>{selected.cancellation_reason}</dd></>}
            </dl>
            {selected.changes && selected.changes.length > 0 && (
              <>
                <h3>Bitácora</h3>
                <ol className="reference-timeline">{selected.changes.map((change) => (
                  <li key={change.id}><strong>{change.action.replace(/_/g, " ")}</strong><span>{formatDate(change.created_at)}{change.user_name ? ` · ${change.user_name}` : ""}</span>{change.detail && <small>{change.detail}</small>}</li>
                ))}</ol>
              </>
            )}
            {canManageProofs && (
              <div className="reference-proofs">
                <h3>Comprobantes (acceso restringido)</h3>
                <label className="secondary file-button">Adjuntar PDF / JPG / PNG<input type="file" accept=".pdf,.jpg,.jpeg,.png" onChange={(event) => event.target.files?.[0] && uploadProof(event.target.files[0])} /></label>
                {selected.proofs?.map((proof) => (
                  <button className="secondary table-action" key={proof.id} onClick={() => downloadProof(proof)}>{proof.original_name} · Descargar</button>
                ))}
              </div>
            )}
            {admin && (
              <div className="reference-correction">
                <label>Corrección administrativa<select value={correctionStatus} onChange={(event) => setCorrectionStatus(event.target.value as ReferenceStatus)}>
                  {(["PENDIENTE", "PAGADO", "EN_PROCESO_EMBALAJE", "ENVIADO", "CANCELADO"] as ReferenceStatus[]).map((status) => <option key={status}>{status}</option>)}
                </select></label>
                <label>Motivo<input value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} /></label>
                <button className="danger" disabled={!correctionReason.trim() || correctionStatus === selected.status} onClick={() => transition(selected, "correction", { status: correctionStatus, reason: correctionReason })}>Guardar corrección</button>
              </div>
            )}
            {selectedCanCancel && selected.status !== "CANCELADO" && (
              <div className="reference-correction">
                <label>Motivo de cancelación<select value={cancellationReason} onChange={(event) => setCancellationReason(event.target.value)}>
                  <option value="">Seleccione un motivo</option>
                  {catalog.cancellation_reasons.map((value) => <option key={value}>{value}</option>)}
                </select></label>
                <button className="danger" disabled={!cancellationReason.trim()} onClick={() => transition(selected, "cancel", { reason: cancellationReason })}>Confirmar cancelación</button>
              </div>
            )}
          </div>
        </div>
      )}

      {ticketOpen && selected && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && closeTicket()}>
          <div className="modal reference-ticket-modal">
            <div className="reference-ticket-print">
              <div className="brand">LAITLED</div>
              <h2>Pago de envío</h2>
              <p className="ticket-code">{selected.reference_code}</p>
              <dl className="reference-details">
                <dt>Origen</dt><dd>{selected.origin}</dd>
                <dt>Número de venta</dt><dd>{selected.sale_number}</dd>
                <dt>Cotización</dt><dd>{selected.quote_number}</dd>
                <dt>Monto</dt><dd>{formatMoney(selected.amount, selected.currency)}</dd>
                <dt>Banco</dt><dd>{catalog.bank_name || "Configuración pendiente"}</dd>
                <dt>Titular</dt><dd>{catalog.account_holder || "Configuración pendiente"}</dd>
                <dt>Cuenta</dt><dd>{catalog.account_number || "Configuración pendiente"}</dd>
                <dt>CLABE</dt><dd>{catalog.clabe || "Configuración pendiente"}</dd>
                <dt>Concepto</dt><dd>Envío · {selected.sale_number}</dd>
              </dl>
              <p>Verifica la referencia antes de realizar el pago. El tiempo de reflejo puede ser de hasta 24 horas.</p>
            </div>
            <div className="modal-actions no-print">
              <button className="secondary" onClick={closeTicket}>Cerrar</button>
              <button onClick={() => window.print()}>Imprimir ticket</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
