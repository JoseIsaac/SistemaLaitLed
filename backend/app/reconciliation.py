from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENT = Decimal("0.01")


class UnconfiguredStatusError(ValueError):
    pass


def normalize_sale_number(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    normalized = str(value).strip()
    if normalized.endswith(".0") and normalized[:-2].isdigit():
        return normalized[:-2]
    return normalized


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


def ensure_statuses_configured(mercado_libre_rows, status_actions):
    unknown_statuses = sorted({
        status_value or ""
        for _, _, status_value in mercado_libre_rows
        if status_value not in status_actions or status_actions[status_value] == "unconfigured"
    })
    if unknown_statuses:
        raise UnconfiguredStatusError(unknown_statuses)


def reconcile_sales(odoo_rows, mercado_libre_rows, status_actions):
    ensure_statuses_configured(mercado_libre_rows, status_actions)

    odoo_by_sale = defaultdict(list)
    odoo_without_sale_number = 0
    for sale_number, raw_total in odoo_rows:
        key = normalize_sale_number(sale_number)
        if not key:
            odoo_without_sale_number += 1
            continue
        odoo_by_sale[key].append(parse_money(raw_total))

    mercado_libre_by_sale = defaultdict(list)
    pending_records = []
    special_records = []
    for sale_number, raw_total, status_value in mercado_libre_rows:
        key = normalize_sale_number(sale_number)
        total = parse_money(raw_total)
        if not key:
            action = status_actions[status_value]
            category = "pending" if action == "pending" else "special"
            target = pending_records if category == "pending" else special_records
            reason = (
                f"Estado configurado como Pendiente logístico: {status_value or '(Estado vacío)'}"
                if action == "pending"
                else f"Estado configurado como Caso especial: {status_value or '(Estado vacío)'}"
                if action == "special"
                else "La fila de Mercado Libre no tiene # de venta para emparejar"
            )
            target.append({
                "category": category,
                "sale_number": None,
                "ml_total": format_money(total),
                "odoo_total": None,
                "ml_row_count": 1,
                "reason": reason,
            })
            continue
        mercado_libre_by_sale[key].append((total, status_value, status_actions[status_value]))

    new_records = []
    unchanged_count = 0
    for sale_number, sale_rows in mercado_libre_by_sale.items():
        row_totals = [row[0] for row in sale_rows]
        status_values = sorted({row[1] for row in sale_rows})
        actions = {row[2] for row in sale_rows}
        status_label = " / ".join(value or "(Estado vacío)" for value in status_values)
        grouped_total = (
            sum(row_totals, Decimal("0.00")).quantize(CENT)
            if all(total is not None for total in row_totals)
            else None
        )
        if "special" in actions:
            special_records.append({
                "category": "special",
                "sale_number": sale_number,
                "ml_total": format_money(grouped_total),
                "odoo_total": None,
                "ml_row_count": len(row_totals),
                "reason": f"Estado configurado como Caso especial: {status_label}",
            })
            continue
        if "pending" in actions:
            pending_records.append({
                "category": "pending",
                "sale_number": sale_number,
                "ml_total": format_money(grouped_total),
                "odoo_total": None,
                "ml_row_count": len(row_totals),
                "reason": f"Estado configurado como Pendiente logístico: {status_label}",
            })
            continue
        if any(total is None for total in row_totals):
            special_records.append({
                "category": "special",
                "sale_number": sale_number,
                "ml_total": None,
                "odoo_total": None,
                "ml_row_count": len(row_totals),
                "reason": f"Uno o más valores de Total (MXN) están vacíos o no son numéricos. Estado: {status_label}",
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
                "ml_row_count": len(row_totals),
                "reason": None,
            })
            continue

        if len(existing_records) > 1:
            special_records.append({
                "category": "special",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": None,
                "ml_row_count": len(row_totals),
                "reason": "Numero de Venta ML está duplicado en el reporte de Odoo",
            })
            continue

        odoo_total = existing_records[0]
        if odoo_total is None:
            special_records.append({
                "category": "special",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": None,
                "ml_row_count": len(row_totals),
                "reason": f"El Total de Odoo está vacío o no es numérico. Estado: {status_label}",
            })
        elif ml_total == odoo_total:
            unchanged_count += 1
        else:
            special_records.append({
                "category": "special",
                "sale_number": sale_number,
                "ml_total": format_money(ml_total),
                "odoo_total": format_money(odoo_total),
                "ml_row_count": len(row_totals),
                "reason": f"El Total de Mercado Libre no coincide con el Total de Odoo. Estado: {status_label}",
            })

    summary = {
        "nuevas": len(new_records),
        "casos_especiales": len(special_records),
        "pendientes_logisticos": len(pending_records),
        "sin_cambios": unchanged_count,
        "odoo_sin_numero_ignorados": odoo_without_sale_number,
    }
    return new_records + special_records + pending_records, summary
