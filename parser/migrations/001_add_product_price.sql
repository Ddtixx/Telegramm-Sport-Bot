ALTER TABLE products
    ADD COLUMN IF NOT EXISTS price NUMERIC(12, 2);

CREATE INDEX IF NOT EXISTS idx_products_menu_candidates ON products (price)
    WHERE price IS NOT NULL
      AND price > 0
      AND weight_g > 0
      AND calories_per_100g IS NOT NULL
      AND protein_per_100g IS NOT NULL
      AND fat_per_100g IS NOT NULL
      AND carbs_per_100g IS NOT NULL;
