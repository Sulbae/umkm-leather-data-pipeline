import os
from pathlib import Path
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text


def normalize_leather(val) -> str:
  if pd.isna(val):
    return "Lainnya"
  s = str(val).strip().lower()
  if "pari" in s:
    return "Kulit Pari"
  if "buaya" in s:
    return "Kulit Buaya"
  if "ular" in s:
    return "Kulit Ular"
  if "sapi" in s or "pull" in s:
    return "Sapi Pull-Up"
  return str(val).strip().title()


def normalize_channel(val) -> str:
  if pd.isna(val):
    return "Lainnya"
  s = str(val).strip().lower()
  if s in {"ig", "instagram"}:
    return "Instagram"
  if s in {"wa", "whatsapp"}:
    return "WhatsApp"
  if "market" in s:
    return "Marketplace"
  if "showroom" in s:
    return "Showroom"
  return str(val).strip().title()


def clean_products_df(df_products: pd.DataFrame) -> pd.DataFrame:
  prod = df_products.drop_duplicates(subset=["product_id"], keep="first").copy()
  prod["product_id"] = (
      pd.to_numeric(prod["product_id"], errors="coerce").fillna(0).astype(int)
  )
  prod["sku"] = prod["sku"].astype(str).str.strip()
  prod["model_name"] = prod["model_name"].astype(str).str.strip().str.title()
  prod["leather_type"] = prod["leather_type"].apply(normalize_leather)

  prod["size"] = (
      pd.to_numeric(prod["size"].astype(str).str.strip(), errors="coerce")
      .fillna(42)
      .astype(int)
  )
  prod["base_price"] = (
      pd.to_numeric(prod["base_price"], errors="coerce")
      .fillna(0.0)
      .clip(lower=0.0)
  )

  default_cost_ratio = {
      "Kulit Buaya": 0.51,
      "Kulit Ular": 0.48,
      "Kulit Pari": 0.45,
      "Sapi Pull-Up": 0.42,
      "Lainnya": 0.45,
  }
  prod["unit_cost"] = pd.to_numeric(prod["unit_cost"], errors="coerce")
  missing_cost_mask = prod["unit_cost"].isna() | (prod["unit_cost"] <= 0)
  prod.loc[missing_cost_mask, "unit_cost"] = (
      prod.loc[missing_cost_mask, "base_price"]
      * prod.loc[missing_cost_mask, "leather_type"].map(default_cost_ratio)
  ).round(-3)
  prod["unit_cost"] = prod["unit_cost"].clip(lower=0.0)

  return prod


def clean_transactions_df(df_transactions: pd.DataFrame) -> pd.DataFrame:
  trx = df_transactions.copy()

  if "transaction_id" in trx.columns:
    trx = trx.drop_duplicates(subset=["transaction_id"], keep="first")
  else:
    trx = trx.drop_duplicates()

  trx["order_date"] = pd.to_datetime(
      trx["order_date"], format="mixed", dayfirst=True, errors="coerce"
  ).dt.strftime("%Y-%m-%d")
  trx = trx.dropna(subset=["order_date"]).copy()

  trx["channel"] = trx["channel"].apply(normalize_channel)
  trx["order_status"] = (
      trx["order_status"].astype(str).str.strip().str.title()
  )
  trx["payment_status"] = (
      trx["payment_status"].astype(str).str.strip().str.title()
  )
  trx["customer_city"] = (
      trx["customer_city"].astype(str).str.strip().str.title()
  )

  trx["product_id"] = (
      pd.to_numeric(trx["product_id"], errors="coerce").fillna(0).astype(int)
  )
  trx["qty"] = (
      pd.to_numeric(trx["qty"], errors="coerce").fillna(0).astype(int)
  )
  trx["unit_price_sold"] = (
      pd.to_numeric(trx["unit_price_sold"], errors="coerce")
      .fillna(0.0)
      .clip(lower=0.0)
  )
  trx["discount_amount"] = (
      pd.to_numeric(trx["discount_amount"], errors="coerce")
      .fillna(0.0)
      .clip(lower=0.0)
  )

  trx["is_valid_qty"] = trx["qty"] > 0
  gross_sales = np.where(
      trx["is_valid_qty"], trx["qty"] * trx["unit_price_sold"], 0.0
  )
  trx["gross_sales"] = gross_sales
  trx["discount_amount"] = np.clip(trx["discount_amount"], 0.0, gross_sales)

  is_active_sale = (
      trx["is_valid_qty"]
      & (~trx["order_status"].isin(["Cancelled"]))
      & (~trx["payment_status"].isin(["Refunded"]))
  )
  trx["net_sales"] = np.where(
      is_active_sale, gross_sales - trx["discount_amount"], 0.0
  )

  return trx


def upsert_clean_products(conn, clean_prod: pd.DataFrame):
  if clean_prod.empty:
    return

  records = clean_prod.to_dict(orient="records")
  sql = text("""
        INSERT INTO clean_products (
            product_id, sku, model_name, leather_type, size, base_price, unit_cost
        )
        VALUES (
            :product_id, :sku, :model_name, :leather_type, :size, :base_price, :unit_cost
        )
        ON CONFLICT (product_id) DO UPDATE SET
            sku = EXCLUDED.sku,
            model_name = EXCLUDED.model_name,
            leather_type = EXCLUDED.leather_type,
            size = EXCLUDED.size,
            base_price = EXCLUDED.base_price,
            unit_cost = EXCLUDED.unit_cost;
    """)
  conn.execute(sql, records)


def upsert_clean_transactions(conn, clean_trx: pd.DataFrame):
  if clean_trx.empty:
    return

  records = clean_trx.to_dict(orient="records")
  sql = text("""
        INSERT INTO clean_transactions (
            transaction_id, order_id, order_date, product_id, qty,
            unit_price_sold, discount_amount, channel, order_status,
            payment_status, customer_city, source_week, source_file,
            is_valid_qty, gross_sales, net_sales
        )
        VALUES (
            :transaction_id, :order_id, :order_date, :product_id, :qty,
            :unit_price_sold, :discount_amount, :channel, :order_status,
            :payment_status, :customer_city, :source_week, :source_file,
            :is_valid_qty, :gross_sales, :net_sales
        )
        ON CONFLICT (transaction_id) DO UPDATE SET
            order_id = EXCLUDED.order_id,
            order_date = EXCLUDED.order_date,
            product_id = EXCLUDED.product_id,
            qty = EXCLUDED.qty,
            unit_price_sold = EXCLUDED.unit_price_sold,
            discount_amount = EXCLUDED.discount_amount,
            channel = EXCLUDED.channel,
            order_status = EXCLUDED.order_status,
            payment_status = EXCLUDED.payment_status,
            customer_city = EXCLUDED.customer_city,
            source_week = EXCLUDED.source_week,
            source_file = EXCLUDED.source_file,
            is_valid_qty = EXCLUDED.is_valid_qty,
            gross_sales = EXCLUDED.gross_sales,
            net_sales = EXCLUDED.net_sales;
    """)
  conn.execute(sql, records)


def load_to_supabase(clean_prod: pd.DataFrame, clean_trx: pd.DataFrame):
  db_url = os.environ.get("SUPABASE_DB_URL")
  if not db_url:
    raise ValueError("Environment variable SUPABASE_DB_URL belum di-set.")

  if db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

  engine = create_engine(db_url)
  with engine.begin() as conn:
    # Upsert master produk dulu agar FK di clean_transactions selalu terpenuhi
    upsert_clean_products(conn, clean_prod)
    upsert_clean_transactions(conn, clean_trx)

    counts = conn.execute(
        text("""
            SELECT
                (SELECT count(*) FROM clean_products) AS prod_rows,
                (SELECT count(*) FROM clean_transactions) AS trx_rows,
                (SELECT COALESCE(SUM(net_sales), 0) FROM clean_transactions) AS total_net_sales;
            """)
    ).fetchone()

    print(
        "Berhasil upsert ke Supabase -> "
        f"clean_products: {counts[0]} baris, "
        f"clean_transactions: {counts[1]} baris, "
        f"total net_sales: Rp {counts[2]:,.0f}"
    )


def main():
  staging_dir = Path("staging_raw")
  prod_path = staging_dir / "extracted_products.csv"
  trx_path = staging_dir / "extracted_transactions.csv"

  if not prod_path.exists() or not trx_path.exists():
    raise FileNotFoundError(
        "File di folder 'staging_raw/' belum lengkap. Pastikan Step 1 sudah"
        " dijalankan."
    )

  df_products = pd.read_csv(prod_path)
  df_transactions = pd.read_csv(trx_path)

  clean_prod = clean_products_df(df_products)
  clean_trx = clean_transactions_df(df_transactions)

  load_to_supabase(clean_prod, clean_trx)


if __name__ == "__main__":
  main()
