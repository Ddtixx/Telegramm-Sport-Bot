import logging
import os
import re
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import psycopg2
from dotenv import load_dotenv
from pathlib import Path

try:
    from .mcp_client import VkusvillMCP
except ImportError:
    from mcp_client import VkusvillMCP

load_dotenv(os.getenv("ENV_FILE", str(Path(__file__).resolve().parent.parent / ".env")))

DATABASE_URL = os.getenv("DATABASE_URL")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

SEARCH_QUERIES = [
    "молоко", "хлеб", "мясо", "рыба", "овощи", "фрукты", "сыр", "яйца",
    "крупы", "масло", "творог", "йогурт", "кефир", "сметана", "колбаса",
    "курица", "говядина", "свинина", "индейка", "фарш", "картофель",
    "морковь", "лук", "помидоры", "огурцы", "капуста", "яблоки", "бананы",
]


def parse_nutrition(value: str) -> dict:
    result = {"protein": None, "fat": None, "carbs": None, "calories": None}
    if not value:
        return result

    match = re.search(r"белки\s+([\d.,]+)\s*г", value, re.IGNORECASE)
    if match:
        result["protein"] = float(match.group(1).replace(",", "."))

    match = re.search(r"жиры\s+([\d.,]+)\s*г", value, re.IGNORECASE)
    if match:
        result["fat"] = float(match.group(1).replace(",", "."))

    match = re.search(r"углеводы\s+([\d.,]+)\s*г", value, re.IGNORECASE)
    if match:
        result["carbs"] = float(match.group(1).replace(",", "."))

    match = re.search(r"([\d.,]+)\s*ккал", value, re.IGNORECASE)
    if match:
        result["calories"] = float(match.group(1).replace(",", "."))

    return result


def normalize_weight(weight_data: dict) -> float | None:
    if not weight_data:
        return None
    value = weight_data.get("value")
    unit = weight_data.get("unit")
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if unit == "кг":
        return value * 1000
    return value if value < 100 else value


def normalize_price(price_data) -> Decimal | None:
    if isinstance(price_data, dict):
        currency = price_data.get("currency")
        if currency and str(currency).upper() not in {"RUB", "RUR", "₽"}:
            return None
        price_data = price_data.get("current")
    if price_data is None or isinstance(price_data, bool):
        return None

    if isinstance(price_data, str):
        price_data = (
            price_data.replace("\u00a0", "")
            .replace("\u202f", "")
            .replace(" ", "")
            .replace("₽", "")
            .replace("руб.", "")
            .replace("руб", "")
            .replace(",", ".")
        )
    try:
        price = Decimal(str(price_data))
    except (InvalidOperation, ValueError, TypeError):
        return None

    if not price.is_finite() or price <= 0:
        return None
    try:
        return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


PRODUCT_UPSERT_SQL = """
    INSERT INTO products (
        retailer_id, external_id, name, brand, category_id,
        weight_g, unit, price,
        calories_per_100g, protein_per_100g, fat_per_100g, carbs_per_100g
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (retailer_id, external_id) DO UPDATE SET
        name = EXCLUDED.name,
        brand = EXCLUDED.brand,
        category_id = EXCLUDED.category_id,
        weight_g = EXCLUDED.weight_g,
        unit = EXCLUDED.unit,
        price = EXCLUDED.price,
        calories_per_100g = EXCLUDED.calories_per_100g,
        protein_per_100g = EXCLUDED.protein_per_100g,
        fat_per_100g = EXCLUDED.fat_per_100g,
        carbs_per_100g = EXCLUDED.carbs_per_100g,
        updated_at = now()
    WHERE (
        products.name, products.brand, products.category_id, products.weight_g,
        products.unit, products.price, products.calories_per_100g,
        products.protein_per_100g, products.fat_per_100g, products.carbs_per_100g
    ) IS DISTINCT FROM (
        EXCLUDED.name, EXCLUDED.brand, EXCLUDED.category_id, EXCLUDED.weight_g,
        EXCLUDED.unit, EXCLUDED.price, EXCLUDED.calories_per_100g,
        EXCLUDED.protein_per_100g, EXCLUDED.fat_per_100g, EXCLUDED.carbs_per_100g
    )
"""


def get_retailer_id(cursor) -> int:
    cursor.execute("SELECT id FROM retailers WHERE code = 'vkusvill'")
    row = cursor.fetchone()
    if not row:
        raise RuntimeError("Retailer 'vkusvill' не найден в базе")
    return row[0]


def save_category(cursor, retailer_id: int, category: dict) -> int | None:
    external_id = str(category.get("id"))
    name = category.get("name")
    if not external_id or not name:
        return None
    cursor.execute(
        """
        INSERT INTO categories (retailer_id, external_id, name)
        VALUES (%s, %s, %s)
        ON CONFLICT (retailer_id, external_id) DO UPDATE SET name = EXCLUDED.name
        RETURNING id
        """,
        (retailer_id, external_id, name),
    )
    return cursor.fetchone()[0]


def save_product(
    cursor,
    retailer_id: int,
    external_id: str,
    name: str,
    category_id: int | None,
    weight: float | None,
    unit: str,
    price: Decimal | None,
    nutrition: dict,
) -> None:
    cursor.execute(PRODUCT_UPSERT_SQL, (
        retailer_id,
        str(external_id),
        name,
        None,
        category_id,
        weight,
        unit,
        price,
        nutrition["calories"],
        nutrition["protein"],
        nutrition["fat"],
        nutrition["carbs"],
    ))


def collect_products(query: str, max_pages: int = 5):
    client = VkusvillMCP()
    conn = psycopg2.connect(DATABASE_URL)
    total_saved = 0
    total_skipped = 0

    try:
        cursor = conn.cursor()
        try:
            retailer_id = get_retailer_id(cursor)

            for page in range(1, max_pages + 1):
                logger.info("Запрос '%s', страница %d/%d", query, page, max_pages)

                try:
                    result = client.search_products(query, page=page, mode="full")
                except Exception as e:
                    logger.error("Ошибка поиска на странице %d: %s", page, e)
                    break

                if not result or not result.get("ok"):
                    logger.warning("Поиск вернул ошибку: %s", result)
                    break

                items = result.get("data", {}).get("items", [])
                if not items:
                    logger.info("Товары закончились на странице %d", page)
                    break

                for item in items:
                    item_id = item.get("id")
                    if not item_id:
                        total_skipped += 1
                        continue

                    name = item.get("name", "").replace("&nbsp;", " ").strip()
                    if not name:
                        total_skipped += 1
                        continue

                    weight_data = item.get("weight") or {}
                    weight = normalize_weight(weight_data)
                    price = normalize_price(item.get("price"))

                    unit = item.get("unit") or "шт"
                    category = item.get("category") or []
                    properties = item.get("properties") or []

                    nutrition = {
                        "protein": None,
                        "fat": None,
                        "carbs": None,
                        "calories": None,
                    }
                    for prop in properties:
                        if "Пищевая" in prop.get("name", ""):
                            nutrition = parse_nutrition(prop.get("value", ""))
                            break

                    category_id = None
                    if category:
                        cursor.execute("SAVEPOINT category_upsert")
                        try:
                            category_id = save_category(cursor, retailer_id, category[0])
                        except Exception as e:
                            cursor.execute("ROLLBACK TO SAVEPOINT category_upsert")
                            logger.warning("Не удалось сохранить категорию: %s", e)
                        finally:
                            cursor.execute("RELEASE SAVEPOINT category_upsert")

                    cursor.execute("SAVEPOINT product_upsert")
                    try:
                        save_product(
                            cursor=cursor,
                            retailer_id=retailer_id,
                            external_id=str(item_id),
                            name=name,
                            category_id=category_id,
                            weight=weight,
                            unit=unit,
                            price=price,
                            nutrition=nutrition,
                        )
                        total_saved += 1
                        logger.info(
                            "  + %s — %s ккал, %s ₽",
                            name[:50],
                            nutrition.get("calories"),
                            price,
                        )
                    except Exception as e:
                        cursor.execute("ROLLBACK TO SAVEPOINT product_upsert")
                        total_skipped += 1
                        logger.error("  x %s — %s", name[:50], e)
                    finally:
                        cursor.execute("RELEASE SAVEPOINT product_upsert")

                conn.commit()
                time.sleep(2)
        finally:
            cursor.close()
    finally:
        conn.close()

    logger.info("Запрос '%s' завершён: сохранено %d, пропущено %d", query, total_saved, total_skipped)


def main():
    for query in SEARCH_QUERIES:
        logger.info("=== %s ===", query)
        try:
            collect_products(query, max_pages=3)
        except Exception as e:
            logger.error("Критическая ошибка для '%s': %s", query, e)
        time.sleep(3)


if __name__ == "__main__":
    main()
