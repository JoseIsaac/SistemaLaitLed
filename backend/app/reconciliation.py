from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import unicodedata


CENT = Decimal("0.01")


class UnconfiguredStatusError(ValueError):
    pass


def normalize_sale_number(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip().removeprefix("#").strip()


def parse_money(value) -> Decimal | None:
    if value is None:
        return None
    raw = str(value).strip().replace("$", "").replace(",", "")
    if not raw:
        return None
    try:
        return Decimal(raw).quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def format_money(value: Decimal | None) -> str | None:
    return f"{value:.2f}" if value is not None else None


def is_return_status(status_value: str | None) -> bool:
    if not status_value:
        return False
    normalized = "".join(
        ch for ch in unicodedata.normalize("NFKD", str(status_value))
        if not unicodedata.combining(ch)
    ).lower()
    return "devolucion" in normalized


def mercado_libre_row_parts(row):
    if len(row) == 3:
        return row[0], row[1], row[2], 0, None, None
    if len(row) == 4:
        return row[0], row[1], row[2], row[3], None, None
    if len(row) == 5:
        return row[0], row[1], row[2], row[3], row[4], None
    if len(row) == 6:
        return row[0], row[1], row[2], row[3], row[4], row[5]
    raise ValueError("Cada fila de Mercado Libre debe tener tres valores y datos opcionales de producto.")


def ensure_statuses_configured(mercado_libre_rows, status_actions):
    unknown_statuses = sorted({
        status_value or ""
        for row in mercado_libre_rows
        for _, _, status_value, _, _, _ in [mercado_libre_row_parts(row)]
        if status_value not in status_actions or status_actions[status_value] == "unconfigured"
    })
    if unknown_statuses:
        raise UnconfiguredStatusError(unknown_statuses)


def reconcile_sales(odoo_rows, mercado_libre_rows, status_actions):
    ensure_statuses_configured(mercado_libre_rows, status_actions)

    odoo_by_sale = defaultdict(list)
    odoo_without_sale_number = 0
    for row in odoo_rows:
        sale_number, raw_total = row[:2]
        order_date = row[2] if len(row) > 2 else None
        key = normalize_sale_number(sale_number)
        if not key:
            odoo_without_sale_number += 1
            continue
        odoo_by_sale[key].append((parse_money(raw_total), order_date))

    mercado_libre_by_sale = defaultdict(list)
    pending_records = []
    special_records = []
    non_comparable_records = []
    returns_records = []
    for row in mercado_libre_rows:
        sale_number, raw_total, status_value, package_product_count, package_details, export_details = (
            mercado_libre_row_parts(row)
        )
        key = normalize_sale_number(sale_number)
        total = parse_money(raw_total)
        grouped_row_count = 1 + package_product_count
        if not key:
            row_export_details = dict(export_details) if isinstance(export_details, dict) else {}
            if status_value:
                row_export_details["ml_status"] = status_value
            if is_return_status(status_value):
                category = "returns"
                reason = f"Estado con devolución: {status_value}"
                target = returns_records
            else:
                action = status_actions[status_value]
                if action == "pending":
                    category = "pending"
                    reason = f"Estado configurado como Pendiente logístico: {status_value or '(Estado vacío)'}"
                    target = pending_records
                elif action == "special":
                    category = "special"
                    reason = f"Estado configurado como Caso especial: {status_value or '(Estado vacío)'}"
                    target = special_records
                else:
                    category = "non_comparable"
                    reason = "La fila de Mercado Libre no tiene # de venta para emparejar"
                    target = non_comparable_records
            target.append({
                "category": category,
                "sale_number": None,
                "ml_total": format_money(total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": reason,
                "package_details": package_details,
                "export_details": row_export_details or None,
            })
            continue
        mercado_libre_by_sale[key].append(
            (
                total,
                status_value,
                status_actions[status_value],
                package_product_count,
                package_details,
                export_details,
            )
        )

    new_records = []
    matched_records = []
    amount_mismatch_records = []
    for sale_number, sale_rows in mercado_libre_by_sale.items():
        row_totals = [row[0] for row in sale_rows]
        status_values = sorted({row[1] for row in sale_rows})
        actions = {row[2] for row in sale_rows}
        grouped_row_count = sum(1 + row[3] for row in sale_rows)
        package_details = [
            product
            for row in sale_rows
            for product in (row[4] or [])
        ] or None
        available_export_details = [row[5] for row in sale_rows if row[5]]
        export_details = None
        if available_export_details:
            export_details = {
                "order_date": next(
                    (item.get("order_date") for item in available_export_details if item.get("order_date")),
                    None,
                ),
                "shipment_id": next(
                    (item.get("shipment_id") for item in available_export_details if item.get("shipment_id")),
                    None,
                ),
                "reference_sku": next(
                    (item.get("reference_sku") for item in available_export_details if item.get("reference_sku")),
                    None,
                ),
                "buyer": next(
                    (item.get("buyer") for item in available_export_details if item.get("buyer")),
                    None,
                ),
                "order_lines": [
                    line
                    for item in available_export_details
                    for line in item.get("order_lines", [])
                ],
            }
        status_label = " / ".join(value or "(Estado vacío)" for value in status_values)
        if export_details is None:
            export_details = {"ml_status": status_label}
        else:
            export_details["ml_status"] = status_label
        distinct_totals = list(dict.fromkeys(total for total in row_totals if total is not None))
        grouped_total = (
            row_totals[0]
            if all(total is not None for total in row_totals)
            else None
        )
        if any(is_return_status(value) for value in status_values):
            returns_records.append({
                "category": "returns",
                "sale_number": sale_number,
                "ml_total": format_money(grouped_total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": f"Estado con devolución: {status_label}",
                "package_details": package_details,
                "export_details": export_details,
            })
            continue
        if len(distinct_totals) > 1:
            total_labels = ", ".join(f"${total:.2f}" for total in distinct_totals)
            non_comparable_records.append({
                "category": "non_comparable",
                "sale_number": sale_number,
                "ml_total": None,
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": (
                    "La venta contiene valores distintos en Total (MXN): "
                    f"{total_labels}. Requiere revisión."
                ),
                "package_details": package_details,
                "export_details": export_details,
            })
            continue

        grouped_total = (
            row_totals[0]
            if all(total is not None for total in row_totals)
            else None
        )
        if "special" in actions:
            special_records.append({
                "category": "special",
                "sale_number": sale_number,
                "ml_total": format_money(grouped_total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": f"Estado configurado como Caso especial: {status_label}",
                "package_details": package_details,
                "export_details": export_details,
            })
            continue
        if "pending" in actions:
            pending_records.append({
                "category": "pending",
                "sale_number": sale_number,
                "ml_total": format_money(grouped_total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": f"Estado configurado como Pendiente logístico: {status_label}",
                "package_details": package_details,
                "export_details": export_details,
            })
            continue
        if any(total is None for total in row_totals):
            non_comparable_records.append({
                "category": "non_comparable",
                "sale_number": sale_number,
                "ml_total": None,
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": f"Uno o más valores de Total (MXN) están vacíos o no son numéricos. Estado: {status_label}",
                "package_details": package_details,
                "export_details": export_details,
            })
            continue

        ml_total = grouped_total
        existing_records = odoo_by_sale.get(sale_number, [])
        if not existing_records:
            new_records.append({
                "category": "new",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": None,
                "package_details": package_details,
                "export_details": export_details,
            })
            continue

        if len(existing_records) > 1:
            non_comparable_records.append({
                "category": "non_comparable",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": "Numero de Venta ML está duplicado en el reporte de Odoo",
                "package_details": package_details,
                "export_details": export_details,
            })
            continue

        odoo_total = existing_records[0][0]
        if odoo_total is None:
            non_comparable_records.append({
                "category": "non_comparable",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": None,
                "ml_row_count": grouped_row_count,
                "reason": f"El Total de Odoo está vacío o no es numérico. Estado: {status_label}",
                "package_details": package_details,
                "export_details": export_details,
            })
        elif ml_total == odoo_total:
            matched_records.append({
                "category": "matched",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": format_money(odoo_total),
                "ml_row_count": grouped_row_count,
                "reason": None,
                "package_details": package_details,
                "export_details": export_details,
            })
        else:
            amount_mismatch_records.append({
                "category": "amount_mismatch",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": format_money(odoo_total),
                "ml_row_count": grouped_row_count,
                "reason": f"El Total de Mercado Libre no coincide con el Total de Odoo. Estado: {status_label}",
                "package_details": package_details,
                "export_details": export_details,
            })

    odoo_only_records = []
    for sale_number, existing_records in odoo_by_sale.items():
        if sale_number in mercado_libre_by_sale:
            continue
        odoo_order_date = next((record[1] for record in existing_records if record[1]), None)
        if len(existing_records) > 1:
            non_comparable_records.append({
                "category": "non_comparable",
                "sale_number": sale_number,
                "ml_total": None,
                "odoo_total": None,
                "ml_row_count": 0,
                "reason": "Numero de Venta ML está duplicado en el reporte de Odoo",
                "export_details": {"order_date": odoo_order_date},
            })
        elif existing_records[0][0] is None:
            non_comparable_records.append({
                "category": "non_comparable",
                "sale_number": sale_number,
                "ml_total": None,
                "odoo_total": None,
                "ml_row_count": 0,
                "reason": "El Total de Odoo está vacío o no es numérico",
                "export_details": {"order_date": odoo_order_date},
            })
        else:
            odoo_only_records.append({
                "category": "odoo_only",
                "sale_number": sale_number,
                "ml_total": None,
                "odoo_total": format_money(existing_records[0][0]),
                "ml_row_count": 0,
                "reason": "No se encontró # de venta en el reporte de Mercado Libre",
                "export_details": {"order_date": odoo_order_date},
            })

    summary = {
        "nuevas": len(new_records),
        "coincidencias": len(matched_records),
        "diferencias_importe": len(amount_mismatch_records),
        "odoo_sin_ml": len(odoo_only_records),
        "casos_especiales": len(special_records),
        "no_comparables": len(non_comparable_records),
        "pendientes_logisticos": len(pending_records),
        "devoluciones": len(returns_records),
        "sin_cambios": len(matched_records),
        "odoo_sin_numero_ignorados": odoo_without_sale_number,
    }
    return (
        new_records
        + matched_records
        + amount_mismatch_records
        + odoo_only_records
        + special_records
        + non_comparable_records
        + pending_records
        + returns_records,
        summary,
    )
