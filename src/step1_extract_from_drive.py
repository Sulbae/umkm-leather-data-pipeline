import io
import json
import os
from pathlib import Path
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
import pandas as pd


def get_drive_service():
  sa_json_str = os.environ.get("GCP_SERVICE_ACCOUNT_JSON")
  if not sa_json_str:
    raise ValueError("Environment variable GCP_SERVICE_ACCOUNT_JSON belum di-set.")

  sa_info = json.loads(sa_json_str)
  scopes = ["https://www.googleapis.com/auth/drive.readonly"]
  creds = service_account.Credentials.from_service_account_info(
      sa_info, scopes=scopes
  )
  return build("drive", "v3", credentials=creds)


def list_items_in_folder(drive_service, folder_id: str):
  query = f"'{folder_id}' in parents and trashed = false"
  res = (
      drive_service.files()
      .list(
          q=query,
          fields="files(id, name, mimeType)",
          supportsAllDrives=True,
          includeItemsFromAllDrives=True,
      )
      .execute()
  )
  return res.get("files", [])


def download_csv_by_id(drive_service, file_id: str) -> pd.DataFrame:
  request = drive_service.files().get_media(fileId=file_id)
  buffer = io.BytesIO()
  downloader = MediaIoBaseDownload(buffer, request)

  done = False
  while not done:
    _, done = downloader.next_chunk()

  buffer.seek(0)
  return pd.read_csv(buffer)


def extract_data_lake(drive_service, data_lake_folder_id: str):
  root_items = list_items_in_folder(drive_service, data_lake_folder_id)

  # 1. Ambil raw_products.csv di root folder data-lake
  products_file = next(
      (f for f in root_items if f["name"] == "raw_products.csv"), None
  )
  if not products_file:
    raise FileNotFoundError(
        "File 'raw_products.csv' tidak ditemukan di dalam folder data-lake."
    )

  df_products = download_csv_by_id(drive_service, products_file["id"])

  # 2. Ambil semua subfolder minggu (misal tr_week_1, tr_week_2, dst.)
  week_folders = [
      f
      for f in root_items
      if f["mimeType"] == "application/vnd.google-apps.folder"
  ]
  week_folders.sort(key=lambda x: x["name"])

  if not week_folders:
    raise FileNotFoundError(
        "Tidak ada subfolder transaksi (seperti tr_week_1) di dalam folder"
        " data-lake."
    )

  trx_dfs = []
  total_trx_files = 0

  for folder in week_folders:
    week_name = folder["name"]
    sub_items = list_items_in_folder(drive_service, folder["id"])
    trx_files = [
        f
        for f in sub_items
        if f["name"].startswith("transactions_") and f["name"].endswith(".csv")
    ]
    trx_files.sort(key=lambda x: x["name"])

    for f in trx_files:
      df_day = download_csv_by_id(drive_service, f["id"])
      df_day["source_week"] = week_name
      df_day["source_file"] = f["name"]
      trx_dfs.append(df_day)
      total_trx_files += 1

  if not trx_dfs:
    raise FileNotFoundError(
        "Tidak ada file 'transactions_*.csv' di subfolder manapun."
    )

  df_transactions = pd.concat(trx_dfs, ignore_index=True)

  print(
      f"Folder minggu terbaca: {[f['name'] for f in week_folders]} "
      f"({total_trx_files} file transaksi, {len(df_transactions)} baris)"
  )
  print(f"Master produk terbaca: {len(df_products)} baris")

  return df_products, df_transactions


def main():
  data_lake_folder_id = os.environ.get("GDRIVE_FOLDER_ID")
  if not data_lake_folder_id:
    raise ValueError("Environment variable GDRIVE_FOLDER_ID belum di-set.")

  drive_service = get_drive_service()
  df_products, df_transactions = extract_data_lake(
      drive_service, data_lake_folder_id
  )

  staging_dir = Path("staging_raw")
  staging_dir.mkdir(parents=True, exist_ok=True)
  df_products.to_csv(staging_dir / "extracted_products.csv", index=False)
  df_transactions.to_csv(
      staging_dir / "extracted_transactions.csv", index=False
  )
  print("Hasil ekstraksi tersimpan di folder 'staging_raw/'.")


if __name__ == "__main__":
  main()
