from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from bot import db
from bot.services.llm import PRODUCT_BALCONIES, PRODUCT_SMOKE_PASSAGES

LEGACY_PRODUCT_NAMES = {
    "Балконы / ограждения": PRODUCT_BALCONIES,
    "Незадымляемые переходы": PRODUCT_SMOKE_PASSAGES,
}


def parse_relative_date(offset: str, base: date) -> date:
    return base + timedelta(days=int(offset[1:]))


def parse_date_str(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError:
        return None


async def generate_report(date_from: date, date_to: date) -> str:
    requests = await db.get_requests_for_report(date_from, date_to)
    failures = await db.get_unrecovered_failures(datetime.combine(date_from, datetime.min.time()))

    total = len(requests)
    completed = sum(1 for item in requests if item["status"] == "completed")
    cancelled_manual = sum(1 for item in requests if item["status"] == "cancelled_manual")
    cancelled_timeout = sum(1 for item in requests if item["status"] == "cancelled_timeout")
    errors = sum(1 for item in requests if item["status"] == "error")

    product_counts = Counter(_display_product_name(item["product_type"]) for item in requests)
    user_counts = Counter(str(item["user_id"]) for item in requests)
    failure_counts = Counter(item["error_type"] for item in failures if date_from <= _parse_iso_date(item["notified_at"]) <= date_to)

    lines = [
        f"📋 Отчёт {date_from.strftime('%d.%m.%Y')} – {date_to.strftime('%d.%m.%Y')}",
        "",
        f"👥 Всего заявок: {total}",
        f"  ✅ Выполнено: {completed}",
        f"  ❌ Отменено: {cancelled_manual + cancelled_timeout} (вручную: {cancelled_manual} | таймаут: {cancelled_timeout})",
        f"  ⚠️ Ошибки: {errors}",
        "",
        "📦 По продуктам:",
    ]

    if product_counts:
        lines.extend(f"  → {product}: {count}" for product, count in sorted(product_counts.items()))
    else:
        lines.append("  → Нет данных: 0")

    lines.extend(["", "👤 По сотрудникам:"])
    if user_counts:
        lines.extend(f"  → {user_id}: {count} заявок" for user_id, count in sorted(user_counts.items()))
    else:
        lines.append("  → Нет данных: 0 заявок")

    lines.extend(
        [
            "",
            f"⚠️ Сбои Excel: {failure_counts.get('excel', 0)} | Sheets: {failure_counts.get('sheets', 0)} | YouGile: {failure_counts.get('yougile', 0)}",
        ]
    )
    return "\n".join(lines)


async def generate_stats(days: int = 7) -> str:
    date_to = date.today()
    date_from = date_to - timedelta(days=max(days - 1, 0))
    requests = await db.get_requests_for_report(date_from, date_to)

    total = len(requests)
    completed = [item for item in requests if item["status"] == "completed"]
    errors = [item for item in requests if item["status"] == "error"]
    cancelled = [
        item for item in requests
        if item["status"] in {"cancelled_manual", "cancelled_timeout"}
    ]

    product_counts = Counter(
        _display_product_name(item["product_type"])
        for item in completed
    )
    user_counts = Counter(str(item["user_id"]) for item in completed)
    error_counts = Counter(item["error_type"] or "unknown" for item in errors)

    lines = [
        f"Статистика за {days} дн. ({date_from.strftime('%d.%m.%Y')}–{date_to.strftime('%d.%m.%Y')})",
        "",
        f"Заявок всего: {total}",
        f"КП создано: {len(completed)}",
        f"Ошибки: {len(errors)}",
        f"Отменено: {len(cancelled)}",
        "Конверсия КП → Счёт+Договор: нет данных из Sheets",
        "",
        "Топ продуктов:",
    ]
    lines.extend(_top_lines(product_counts))
    lines.extend(["", "Топ менеджеров:"])
    lines.extend(_top_lines(user_counts))
    lines.extend(["", "Ошибки:"])
    lines.extend(_top_lines(error_counts))
    return "\n".join(lines)


def _parse_iso_date(value: str) -> date:
    return datetime.fromisoformat(value).date()


def _display_product_name(product_type: str | None) -> str:
    if not product_type:
        return "Нестандартный запрос"
    return LEGACY_PRODUCT_NAMES.get(product_type, product_type)


def _top_lines(counter: Counter[str], limit: int = 5) -> list[str]:
    if not counter:
        return ["- РЅРµС‚ РґР°РЅРЅС‹С…"]
    return [f"- {name}: {count}" for name, count in counter.most_common(limit)]
