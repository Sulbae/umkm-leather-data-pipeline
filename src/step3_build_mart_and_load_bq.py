import json
import os
from google.cloud import bigquery
from google.oauth2 import service_account
import numpy as np
import pandas as pd
from sqlalchemy import create_engine


def get_supabase_engine():
  db_url = os.environ.get("SUPABASE_DB_URL")
  if not db_url:
    raise ValueError("Environment variable SUPABASE_DB_URL belum di-set.")
  if db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg2://", 1)
  return create_engine(db_url)


def get_bq_client():
  project_id = os.environ.get("GCP_PROJECT_ID")
  sa_json_str = os.environ.get("GCP_SERVICE_ACCOUNT_JSON")
  if not project_id:
    raise ValueError("Environment variable GCP_PROJECT_ID belum di-set.")
  if not sa_json_str:
    raise ValueError("Environment variable GCP_SERVICE_ACCOUNT_JSON belum di-set.")

  sa_info = json.loads(sa_json_str)
  scopes = ["https://www.googleapis.com/auth/bigquery"]
  creds = service_account.Credentials.from_service_account_info(
      sa_info, scopes=scopes
  )
  return bigquery.Client(project=project_id, credentials=creds)


def build_sales_mart(df_prod: pd.DataFrame, df_trx: pd.DataFrame) -> pd.DataFrame:
  mart = df_trx.merge(
      df_prod[[
          "product_id",
          "sku",
          "model_name",
          "leather_type",
          "size",
          "base_price",
          "unit_cost",
      ]],
      on="product_id",
      how="left",
  )

  mart["order_date"] = pd.to_datetime(mart["order_date"], errors="coerce").dt.date
  mart["qty"] = pd.to_numeric(mart["qty"], errors="coerce").fillna(0).astype(int)
  mart["unit_price_sold"] = (
      pd.to_numeric(mart["unit_price_sold"], errors="coerce").fillna(0.0)
  )
  mart["discount_amount"] = (
      pd.to_numeric(mart["discount_amount"], errors="coerce").fillna(0.0)
  )
  mart["unit_cost"] = (
      pd.to_numeric(mart["unit_cost"], errors="coerce").fillna(0.0)
  )

  is_valid_qty = mart["qty"] > 0
  is_active_sale = (
      is_valid_qty
      & (~mart["order_status"].isin(["Cancelled"]))
      & (~mart["payment_status"].isin(["Refunded"]))
  )

  mart["gross_sales"] = np.where(
      is_valid_qty, mart["qty"] * mart["unit_price_sold"], 0.0
  )
  mart["net_sales"] = np.where(
      is_active_sale,
      np.maximum(0.0, mart["gross_sales"] - mart["discount_amount"]),
      0.0,
  )
  mart["cogs"] = np.where(is_active_sale, mart["qty"] * mart["unit_cost"], 0.0)
  mart["gross_profit"] = mart["net_sales"] - mart["cogs"]
  mart["gross_margin_pct"] = np.where(
      mart["net_sales"] > 0,
      np.round((mart["gross_profit"] / mart["net_sales"]) * 100, 2),
      0.0,
  )

  cols = [
      "transaction_id",
      "order_id",
      "order_date",
      "source_week",
      "source_file",
      "channel",
      "customer_city",
      "order_status",
      "payment_status",
      "product_id",
      "sku",
      "model_name",
      "leather_type",
      "size",
      "qty",
      "unit_price_sold",
      "base_price",
      "unit_cost",
      "gross_sales",
      "discount_amount",
      "net_sales",
      "cogs",
      "gross_profit",
      "gross_margin_pct",
      "is_valid_qty",
  ]
  existing_cols = [c for c in cols if c in mart.columns]
  return mart[existing_cols].copy()


def load_mart_to_bigquery(mart_df: pd.DataFrame):
  client = get_bq_client()
  dataset_id = os.environ.get("GCP_BQ_DATASET")
  if not dataset_id:
    raise ValueError("Environment variable GCP_BQ_DATASET belum di-set.")

  table_id = f"{client.project}.{dataset_id}.mart_exotic_leather_sales"

  dataset_ref = bigquery.Dataset(f"{client.project}.{dataset_id}")
  client.create_dataset(dataset_ref, exists_ok=True)

  job_config = bigquery.LoadJobConfig(
      write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
      autodetect=True,
  )

  load_job = client.load_table_from_dataframe(
      mart_df, table_id, job_config=job_config
  )
  load_job.result()

  dest_table = client.get_table(table_id)
  print(
      f"Berhasil load ke BigQuery -> {table_id}: {dest_table.num_rows} baris,"
      f" total net_sales: Rp {mart_df['net_sales'].sum():,.0f}"
  )


def main():
  engine = get_supabase_engine()
  with engine.connect() as conn:
    df_prod = pd.read_sql("SELECT * FROM clean_products", conn)
    df_trx = pd.read_sql("SELECT * FROM clean_transactions", conn)

  mart_df = build_sales_mart(df_prod, df_trx)
  load_mart_to_bigquery(mart_df)


if __name__ == "__main__":
  main()
