import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def _fetch(query: str, params=None, *, many: bool = False):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        try:
            cursor.execute(query, params)
            return cursor.fetchall() if many else cursor.fetchone()
        finally:
            cursor.close()
    finally:
        conn.close()


def get_menu_candidates():
    return _fetch("""
        SELECT id, name, price, weight_g, unit,
               calories_per_100g, protein_per_100g,
               fat_per_100g, carbs_per_100g
        FROM products
        WHERE price IS NOT NULL
          AND price > 0
          AND weight_g IS NOT NULL
          AND weight_g > 0
          AND calories_per_100g IS NOT NULL
          AND calories_per_100g >= 0
          AND protein_per_100g IS NOT NULL
          AND protein_per_100g >= 0
          AND fat_per_100g IS NOT NULL
          AND fat_per_100g >= 0
          AND carbs_per_100g IS NOT NULL
          AND carbs_per_100g >= 0
        ORDER BY price ASC, id ASC
    """, many=True)


def get_random_product_by_category(category_keyword: str, max_calories: float = None):
    query = """
        SELECT p.id, p.name, p.calories_per_100g, p.protein_per_100g,
               p.fat_per_100g, p.carbs_per_100g, p.weight_g, p.unit,
               c.name as category_name
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        WHERE LOWER(p.name) LIKE LOWER(%s)
    """
    params = [f'%{category_keyword}%']

    if max_calories is not None:
        query += " AND p.calories_per_100g <= %s"
        params.append(max_calories)

    query += " ORDER BY RANDOM() LIMIT 1"

    return _fetch(query, params)


def get_random_product(category_ids: list = None):
    if category_ids:
        query = """
            SELECT id, name, calories_per_100g, protein_per_100g,
                   fat_per_100g, carbs_per_100g, weight_g, unit
            FROM products
            WHERE category_id = ANY(%s)
              AND calories_per_100g IS NOT NULL
            ORDER BY RANDOM()
            LIMIT 1
        """
        params = (category_ids,)
    else:
        query = """
            SELECT id, name, calories_per_100g, protein_per_100g,
                   fat_per_100g, carbs_per_100g, weight_g, unit
            FROM products
            WHERE calories_per_100g IS NOT NULL
            ORDER BY RANDOM()
            LIMIT 1
        """
        params = None

    return _fetch(query, params)


def get_products_by_category(category_ids: list, limit: int = 20):
    return _fetch("""
        SELECT id, name, calories_per_100g, protein_per_100g,
               fat_per_100g, carbs_per_100g, weight_g, unit
        FROM products
        WHERE category_id = ANY(%s)
          AND calories_per_100g IS NOT NULL
        ORDER BY RANDOM()
        LIMIT %s
    """, (category_ids, limit), many=True)
