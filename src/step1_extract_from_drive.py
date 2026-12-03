import io
import json
import os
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


def download_csv_from_drive(drive_service, folder_id, filename):
  query = (
      f"name = '{filename}' and '{folder_id}' in parents and trashed = false"
  )
  res = (
      drive_service.files()
      .list(
          q=query,
          fields="files(id, name)",
          supportsAllDrives=True,
          includeItemsFromAllDrives=True,
      )
      .execute()
  )
  files = res.get("files", [])
  if not files:
    raise FileNotFoundError(
        f"File '{filename}' tidak ditemukan di folder Drive '{folder_id}'."
    )

  file_id = files[0]["id"]
  request = drive_service.files().get_media(fileId=file_id)
  buffer = io.BytesIO()
  downloader = MediaIoBaseDownload(buffer, request)

  done = False
  while not done:
    _, done = downloader.next_chunk()

  buffer.seek(0)
  return pd.read_csv(buffer)


def main():
  folder_id = os.environ.get("GDRIVE_FOLDER_ID")
  if not folder_id:
    raise ValueError("Environment variable GDRIVE_FOLDER_ID belum di-set.")

  drive_service = get_drive_service()
  df_products = download_csv_from_drive(
      drive_service, folder_id, "raw_products.csv"
  )
  df_orders = download_csv_from_drive(drive_service, folder_id, "raw_orders.csv")
  df_items = download_csv_from_drive(
      drive_service, folder_id, "raw_order_items.csv"
  )

  print("Berhasil baca dari Drive:")
  print(" - raw_products:", df_products.shape)
  print(" - raw_orders:", df_orders.shape)
  print(" - raw_order_items:", df_items.shape)


if __name__ == "__main__":
  main()
