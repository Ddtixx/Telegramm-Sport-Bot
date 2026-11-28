import random
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
import math


NUTRIENTS = ("calories", "protein", "fat", "carbs")

DEFAULT_WEIGHTS = {
    "calories": 0.35,
    "protein": 0.30,
    "fat": 0.15,
    "carbs": 0.20,
}

GOAL_WEIGHTS = {
    "Сушка": {"calories": 0.25, "protein": 0.40, "fat": 0.20, "carbs": 0.15},
    "Набор массы": {"calories": 0.30, "protein": 0.25, "fat": 0.15, "carbs": 0.30},
    "Поддержание веса": DEFAULT_WEIGHTS,
    "Поддeржание веса": DEFAULT_WEIGHTS,
}

OVERSHOOT_PENALTY = 1.5
CENT = Decimal("0.01")


def _decimal(value, *, rounding=ROUND_HALF_UP):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            return None
        return result.quantize(CENT, rounding=rounding)
    except (InvalidOperation, ValueError, TypeError):
        return None


def _finite_nonnegative(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(result) or result < 0:
        return None
    return result


def _target_values(targets: Mapping) -> dict:
    if not isinstance(targets, Mapping):
        raise TypeError("targets must be a mapping")

    aliases = {"calories": "kcal", "protein": "protein", "fat": "fat", "carbs": "carbs"}
    normalized = {}
    for nutrient in NUTRIENTS:
        raw = targets.get(nutrient)
        if raw is None:
            raw = targets.get(aliases[nutrient])
        value = _finite_nonnegative(raw)
        if raw is not None and value is None:
            raise ValueError(f"invalid target for {nutrient}")
        normalized[nutrient] = value or 0.0

    if not any(value > 0 for value in normalized.values()):
        raise ValueError("at least one nutrient target must be greater than zero")
    return normalized


def _package_candidate(product: Mapping):
    if not isinstance(product, Mapping):
        return None

    name = product.get("name")
    if not isinstance(name, str) or not name.strip():
        return None

    price_raw = product.get("price")
    if isinstance(price_raw, Mapping):
        price_raw = price_raw.get("current")
    price = _decimal(price_raw)
    if price is None or price <= 0:
        return None

    weight = _finite_nonnegative(product.get("weight_g", product.get("weight")))
    if weight is None or weight <= 0:
        return None

    package_values = {}
    for nutrient in NUTRIENTS:
        per_100g = _finite_nonnegative(
            product.get(f"{nutrient}_per_100g", product.get(nutrient))
        )
        if per_100g is None:
            return None
        package_values[nutrient] = per_100g * weight / 100.0

    return {
        "id": product.get("id"),
        "name": name.strip(),
        "weight_g": weight,
        "unit": product.get("unit") or "г",
        "price": price,
        **package_values,
    }


def _menu_score(totals: dict, targets: dict, active_weights: dict) -> float:
    coverage = 0.0
    overshoot = 0.0
    for nutrient, weight in active_weights.items():
        ratio = totals[nutrient] / targets[nutrient]
        coverage += weight * min(ratio, 1.0)
        overshoot += weight * max(ratio - 1.0, 0.0)
    return coverage - OVERSHOOT_PENALTY * overshoot


def build_daily_menu(candidates, budget, targets: Mapping, goal: str | None = None, shuffle: bool = False) -> dict:
    target_values = _target_values(targets)
    budget_value = _decimal(budget, rounding=ROUND_DOWN)
    if budget_value is None or budget_value < 0:
        raise ValueError("budget must be a non-negative number")

    base_weights = GOAL_WEIGHTS.get(goal, DEFAULT_WEIGHTS) if goal else DEFAULT_WEIGHTS
    active_weights = {
        nutrient: base_weights[nutrient]
        for nutrient in NUTRIENTS
        if target_values[nutrient] > 0
    }
    weight_total = sum(active_weights.values())
    active_weights = {
        nutrient: weight / weight_total
        for nutrient, weight in active_weights.items()
    }

    prepared = []
    seen = set()
    for raw_product in candidates or []:
        product = _package_candidate(raw_product)
        if product is None:
            continue
        identity = (
            ("id", str(product["id"]))
            if product["id"] is not None
            else ("name", product["name"].casefold())
        )
        if identity in seen:
            continue
        seen.add(identity)
        prepared.append(product)

    prepared.sort(key=lambda item: (
        item["id"] is None,
        str(item["id"]) if item["id"] is not None else item["name"].casefold(),
        item["name"].casefold(),
    ))

    if shuffle:
        random.shuffle(prepared)

    totals = {nutrient: 0.0 for nutrient in NUTRIENTS}
    selected = []
    selected_ids = set()
    total_price = Decimal("0.00")
    affordable_candidates = [
        product for product in prepared
        if product["price"] <= budget_value
    ]

    while budget_value > total_price:
        current_score = _menu_score(totals, target_values, active_weights)
        best_product = None
        best_efficiency = 0.0

        for product in prepared:
            identity = (
                ("id", str(product["id"]))
                if product["id"] is not None
                else ("name", product["name"].casefold())
            )
            if identity in selected_ids or total_price + product["price"] > budget_value:
                continue

            new_totals = {
                nutrient: totals[nutrient] + product[nutrient]
                for nutrient in NUTRIENTS
            }
            improvement = _menu_score(new_totals, target_values, active_weights) - current_score
            if improvement <= 1e-12:
                continue

            efficiency = improvement / float(product["price"])
            if shuffle:
                efficiency *= random.uniform(0.7, 1.3)
            if efficiency > best_efficiency + 1e-12:
                best_product = product
                best_efficiency = efficiency

        if best_product is None:
            break

        selected.append(best_product)
        identity = (
            ("id", str(best_product["id"]))
            if best_product["id"] is not None
            else ("name", best_product["name"].casefold())
        )
        selected_ids.add(identity)
        total_price += best_product["price"]
        for nutrient in NUTRIENTS:
            totals[nutrient] += best_product[nutrient]

    if not prepared:
        selection_status = "no_candidates"
    elif not affordable_candidates:
        selection_status = "budget_too_low"
    elif not selected:
        selection_status = "no_positive_fit"
    else:
        selection_status = "selected"

    coverage = {
        nutrient: (
            totals[nutrient] / target_values[nutrient] * 100.0
            if target_values[nutrient] > 0
            else None
        )
        for nutrient in NUTRIENTS
    }
    target_met = {
        nutrient: (
            totals[nutrient] >= target_values[nutrient]
            if target_values[nutrient] > 0
            else None
        )
        for nutrient in NUTRIENTS
    }

    return {
        "products": selected,
        "selection_status": selection_status,
        "targets": target_values,
        "totals": totals,
        "coverage_percent": coverage,
        "target_met": target_met,
        "targets_met": all(
            target_met[nutrient]
            for nutrient in NUTRIENTS
            if target_met[nutrient] is not None
        ),
        "budget": budget_value,
        "total_price": total_price,
        "budget_remaining": budget_value - total_price,
        "total_calories": totals["calories"],
        "total_protein": totals["protein"],
        "total_fat": totals["fat"],
        "total_carbs": totals["carbs"],
    }


def build_daily_menu_from_db(budget, targets: Mapping, goal: str | None = None, shuffle: bool = False) -> dict:
    try:
        from .db import get_menu_candidates
    except ImportError:
        from db import get_menu_candidates

    return build_daily_menu(get_menu_candidates(), budget, targets, goal=goal, shuffle=shuffle)


def format_basket(basket_data: dict) -> str:
    products = basket_data.get("products", [])
    if not products:
        messages = {
            "no_candidates": "В базе нет продуктов с ценой, весом и полным КБЖУ.",
            "budget_too_low": "Не нашлось продуктов в рамках указанного бюджета.",
            "no_positive_fit": (
                "Не удалось подобрать набор целыми упаковками под эти нормы. "
                "Попробуйте изменить бюджет или целевые значения."
            ),
        }
        return messages.get(
            basket_data.get("selection_status"),
            "Не удалось сформировать список продуктов.",
        )

    text = "🛒 <b>Подбор продуктов на день:</b>\n\n"
    for index, item in enumerate(products, 1):
        text += (
            f"{index}. <b>{item['name']}</b>\n"
            f"   {item['weight_g']:.0f} г · {item['calories']:.0f} ккал/уп. · "
            f"{item['price']:.2f} ₽\n\n"
        )

    labels = {
        "calories": ("🔥 Калории", "ккал"),
        "protein": ("🥩 Белки", "г"),
        "fat": ("🧈 Жиры", "г"),
        "carbs": ("🍞 Углеводы", "г"),
    }
    text += "━━━━━━━━━━━━━━━━━━━━\n"
    for nutrient, (label, unit) in labels.items():
        target = basket_data["targets"][nutrient]
        actual = basket_data["totals"][nutrient]
        percent = basket_data["coverage_percent"][nutrient]
        if percent is None:
            text += f"{label}: <b>{actual:.1f}</b> {unit}\n"
        else:
            text += f"{label}: <b>{actual:.1f}/{target:.1f}</b> {unit} ({percent:.0f}%)\n"

    text += (
        f"💰 Цена: <b>{basket_data['total_price']:.2f}</b> ₽ "
        f"из {basket_data['budget']:.2f} ₽\n"
    )
    if not basket_data["targets_met"]:
        text += "\nНе все цели удалось закрыть в пределах бюджета и целых упаковок."
    return text
