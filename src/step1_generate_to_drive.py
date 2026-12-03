
import io
import json
import os
import random
from datetime import datetime, timedelta
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
import numpy as np
import pandas as pd


def generate_raw_data():
  random.seed(42)
  np.random.seed(42)

  models = ["Loafers", "Derby", "Sneakers", "Slip-On", "Chelsea Boot"]
  leathers_clean = ["Kulit Pari", "Kulit Buaya", "Kulit Ular", "Sapi Pull-Up"]
  leathers_dirty = [
      "Kulit Pari",
      "kulit pari",
      "PARI",
      "Kulit Buaya",
      "buaya ",
      "Kulit Ular",
      "ular",
      "Sapi Pull-Up",
      "sapi pull up",
  ]
  sizes = [39, 40, 41, 42, 43, 44]

  products_rows = []
  for pid in range(1, 25):
    model = random.choice(models)
    leather_true = random.choice(leathers_clean)
    size = random.choice(sizes)

    if leather_true == "Kulit Buaya":
      base_price = random.randint(3200, 4800) * 1000
      cost_ratio = random.uniform(0.45, 0.58)
    elif leather_true == "Kulit Ular":
      base_price = random.randint(2200, 3500) * 1000
      cost_ratio = random.uniform(0.42, 0.55)
    elif leather_true == "Kulit Pari":
      base_price = random.randint(1500, 2600) * 1000
      cost_ratio = random.uniform(0.38, 0.52)
    else:
      base_price = random.randint(850, 1450) * 1000
      cost_ratio = random.uniform(0.35, 0.48)

    unit_cost = round(base_price * cost_ratio, -3)

    leather_val = (
        random.choice(leathers_dirty) if random.random() < 0.45 else leather_true
    )
    size_val = f" {size} " if random.random() < 0.2 else str(size)
    cost_val = np.nan if random.random() < 0.1 else unit_cost

    products_rows.append({
        "product_id": pid,
        "sku": f"EXL-{model[:3].upper()}-{size}-{pid:02d}",
        "model_name": model,
        "leather_type": leather_val,
        "size": size_val,
        "base_price": float(base_price),
        "unit_cost": cost_val,
    })

  raw_products = pd.DataFrame(products_rows)

  channels_dirty = [
      "Instagram",
      "instagram",
      "IG",
      "WhatsApp",
      "WA",
      "Marketplace",
      "marketplace",
      "Showroom",
  ]
  order_statuses = ["Completed", "Completed", "Completed", "Shipped", "Cancelled"]
  payment_statuses = ["Paid", "Paid", "Paid", "Unpaid", "Refunded"]
  cities = [
      "Jakarta",
      "Surabaya",
      "Bandung",
      "Bali",
      "Medan",
      "Makassar",
      "Yogyakarta",
  ]

  start_date = datetime.today() - timedelta(days=60)
  orders_rows = []

  for i in range(1, 181):
    oid = f"ORD-{1000 + i}"
    dt = start_date + timedelta(days=random.randint(0, 60))

    if random.random() < 0.35:
      date_str = dt.strftime("%d/%m/%Y")
    else:
      date_str = dt.strftime("%Y-%m-%d")

    o_status = random.choice(order_statuses)
    if o_status == "Cancelled":
      p_status = random.choice(["Unpaid", "Refunded"])
    else:
      p_status = random.choice(["Paid", "Paid", "Paid", "Unpaid"])

    orders_rows.append({
        "order_id": oid,
        "order_date": date_str,
        "channel": random.choice(channels_dirty),
        "order_status": o_status,
        "payment_status": p_status,
        "customer_city": random.choice(cities),
    })

  raw_orders = pd.DataFrame(orders_rows)
  dup_sample = raw_orders.sample(8, random_state=42)
  raw_orders = pd.concat([raw_orders, dup_sample], ignore_index=True)

  items_rows = []
  item_counter = 5001

  for _, order in raw_orders.drop_duplicates(subset=["order_id"]).iterrows():
    n_items = random.choice([1, 1, 1, 2])
    chosen_products = raw_products.sample(n_items, random_state=item_counter)

    for _, prod in chosen_products.iterrows():
      qty = random.choice([1, 1, 1, 2])
      sold_price = round(prod["base_price"] * random.uniform(0.92, 1.05), -3)
      discount = (
          random.choice([0, 0, 50000, 100000, 150000])
          if random.random() < 0.4
          else 0.0
      )

      r_dirty = random.random()
      if r_dirty < 0.04:
        qty = -1
      elif r_dirty < 0.07:
        qty = 0
      elif r_dirty < 0.10:
        discount = float(sold_price * qty + 50000)

      items_rows.append({
          "order_item_id": f"ITEM-{item_counter}",
          "order_id": order["order_id"],
          "product_id": int(prod["product_id"]),
          "qty": int(qty),
          "unit_price_sold": float(sold_price),
          "discount_amount": float(discount),
      })
      item_counter += 1

  raw_order_items = pd.DataFrame(items_rows)
  return raw_products, raw_orders, raw_order_items


def get_drive_service():
  sa_json_str = os.environ.get("GCP_SERVICE_ACCOUNT_JSON")
  if not sa_json_str:
    raise ValueError("Environment variable GCP_SERVICE_ACCOUNT_JSON belum di-set.")

  sa_info = json.loads(sa_json_str)
  scopes = ["https://www.googleapis.com/auth/drive"]
  creds = service_account.Credentials.from_service_account_info(
      sa_info, scopes=scopes
  )
  return build("drive", "v3", credentials=creds)


def upsert_csv_to_drive(drive_service, folder_id, filename, df):
  csv_bytes = df.to_csv(index=False).encode("utf-8")
  media = MediaIoBaseUpload(
      io.BytesIO(csv_bytes), mimetype="text/csv", resumable=False
  )

  query = (
      f"name = '{filename}' and '{folder_id}' in parents and trashed = false"
  )
  existing = (
      drive_service.files()
      .list(q=query, fields="files(id, name)", supportsAllDrives=True, includeItemsFromAllDrives=True)
      .execute()
  )
  files = existing.get("files", [])

  if files:
    file_id = files[0]["id"]
    updated = (
        drive_service.files()
        .update(fileId=file_id, media_body=media, supportsAllDrives=True)
        .execute()
    )
    print(f"Updated '{filename}' di Google Drive (file_id={updated['id']})")
  else:
    file_metadata = {"name": filename, "parents": [folder_id]}
    created = (
        drive_service.files()
        .create(
            body=file_metadata,
            media_body=media,
            fields="id",
            supportsAllDrives=True,
        )
        .execute()
    )
    print(f"Uploaded '{filename}' ke Google Drive (file_id={created['id']})")


def main():
  folder_id = os.environ.get("GDRIVE_FOLDER_ID")
  if not folder_id:
    raise ValueError("Environment variable GDRIVE_FOLDER_ID belum di-set.")

  raw_products, raw_orders, raw_order_items = generate_raw_data()
  drive_service = get_drive_service()

  upsert_csv_to_drive(drive_service, folder_id, "raw_products.csv", raw_products)
  upsert_csv_to_drive(drive_service, folder_id, "raw_orders.csv", raw_orders)
  upsert_csv_to_drive(
      drive_service, folder_id, "raw_order_items.csv", raw_order_items
  )
if __name__ == "__main__":
  main()
