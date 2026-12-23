from collections import Counter
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import sqlite3

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"

CATALOG_PATH = RAW_DIR / "parts_catalog.csv"
RAW_LOGS_PATH = RAW_DIR / "raw_service_logs.csv"

DB_PATH = PROCESSED_DIR / "workshop_ops.db"
QUARANTINE_CSV_PATH = PROCESSED_DIR / "quarantine_service_logs.csv"
DQ_REPORT_PATH = PROCESSED_DIR / "data_quality_report.json"

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y")
MONTH_NAMES = (
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)

PAYMENT_MAP = {
    "tunai": "Tunai",
    "cash": "Tunai",
    "qris": "QRIS",
    "tf": "Transfer",
    "transfer": "Transfer",
    "transfer bank": "Transfer",
}

STATUS_MAP = {
    "completed": "Completed",
    "selesai": "Completed",
    "done": "Completed",
    "cancelled": "Cancelled",
    "batal": "Cancelled",
    "cancel": "Cancelled",
    "dibatalkan": "Cancelled",
    "pending": "Pending",
    "proses": "Pending",
    "menunggu": "Pending",
}


def parse_date_iso(raw_value: str) -> str | None:
    """Normalisasi format tanggal campuran menjadi ISO YYYY-MM-DD."""
    text = str(raw_value).strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_idr_amount(raw_value: str) -> int | None:
    """Ubah string harga ('Rp 55.000', '55,000', '55000.0') menjadi integer IDR."""
    text = str(raw_value).strip()
    if not text:
        return None

    # Buang awalan mata uang jika ada
    cleaned = re.sub(r"(?i)^(rp\.?|idr)\s*", "", text).strip()

    # Format pemisah ribuan Indonesia (55.000 / 1.250.000) atau Inggris (55,000)
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", cleaned):
        return int(cleaned.replace(".", ""))
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+", cleaned):
        return int(cleaned.replace(",", ""))
    # Format float berekor .0 (mis. 55000.0)
    if re.fullmatch(r"-?\d+\.0+", cleaned):
        return int(cleaned.split(".", 1)[0])
    # Angka bulat bersih
    if re.fullmatch(r"-?\d+", cleaned):
        return int(cleaned)

    # Fallback jika ada kombinasi pemisah ribuan & desimal
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            normalized = cleaned.replace(".", "").replace(",", ".")
        else:
            normalized = cleaned.replace(",", "")
        try:
            return int(round(float(normalized)))
        except ValueError:
            return None

    return None


def parse_int_strict(raw_value: str) -> int | None:
    """Parse bilangan bulat murni secara ketat."""
    text = str(raw_value).strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return None


def normalize_label(raw_value: str, mapping: dict[str, str]) -> str | None:
    """Standarisasi label teks lewat kamus mapping (abaikan spasi & kapitalisasi)."""
    key = " ".join(str(raw_value).strip().split()).lower()
    return mapping.get(key)


def build_dim_date_rows(min_iso: str, max_iso: str) -> list[tuple]:
    """Bangun rentang kalender penuh agar grafik tren tidak punya tanggal bolong."""
    cur = date.fromisoformat(min_iso)
    end = date.fromisoformat(max_iso)
    rows = []
    while cur <= end:
        rows.append((
            cur.isoformat(),
            cur.year,
            cur.month,
            MONTH_NAMES[cur.month],
            cur.strftime("%Y-%m"),
            cur.day,
            cur.strftime("%A"),
            1 if cur.weekday() >= 5 else 0,
        ))
        cur += timedelta(days=1)
    return rows


def init_database(conn: sqlite3.Connection) -> None:
    """Buat ulang skema Star Schema SQLite secara idempoten."""
    conn.executescript("""
        PRAGMA foreign_keys = OFF;
        DROP VIEW IF EXISTS vw_order_summary;
        DROP TABLE IF EXISTS fact_service_items;
        DROP TABLE IF EXISTS dim_date;
        DROP TABLE IF EXISTS dim_mechanics;
        DROP TABLE IF EXISTS dim_parts;
        DROP TABLE IF EXISTS etl_quarantine_logs;
        DROP TABLE IF EXISTS etl_run_log;
        PRAGMA foreign_keys = ON;

        CREATE TABLE dim_parts (
            sku TEXT PRIMARY KEY,
            part_name TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_cost_idr INTEGER NOT NULL,
            unit_price_idr INTEGER NOT NULL,
            lead_time_days INTEGER NOT NULL,
            opening_stock INTEGER NOT NULL,
            reorder_point INTEGER NOT NULL
        );

        CREATE TABLE dim_mechanics (
            mechanic_id INTEGER PRIMARY KEY AUTOINCREMENT,
            mechanic_name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE dim_date (
            date_key TEXT PRIMARY KEY,
            year INTEGER NOT NULL,
            month INTEGER NOT NULL,
            month_name TEXT NOT NULL,
            year_month TEXT NOT NULL,
            day INTEGER NOT NULL,
            day_of_week TEXT NOT NULL,
            is_weekend INTEGER NOT NULL
        );

        CREATE TABLE fact_service_items (
            item_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT NOT NULL,
            date_key TEXT NOT NULL,
            mechanic_id INTEGER NOT NULL,
            part_sku TEXT NOT NULL,
            service_type TEXT NOT NULL,
            qty INTEGER NOT NULL CHECK (qty > 0),
            unit_price_idr INTEGER NOT NULL,
            unit_cost_idr INTEGER NOT NULL,
            part_revenue_idr INTEGER NOT NULL,
            part_cost_idr INTEGER NOT NULL,
            part_gross_profit_idr INTEGER NOT NULL,
            labor_fee_idr INTEGER NOT NULL,
            duration_min INTEGER NOT NULL,
            line_total_idr INTEGER NOT NULL,
            payment_method TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (date_key) REFERENCES dim_date(date_key),
            FOREIGN KEY (mechanic_id) REFERENCES dim_mechanics(mechanic_id),
            FOREIGN KEY (part_sku) REFERENCES dim_parts(sku)
        );

        CREATE TABLE etl_quarantine_logs (
            quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT,
            service_date TEXT,
            mechanic TEXT,
            service_type TEXT,
            part_sku TEXT,
            qty TEXT,
            unit_price TEXT,
            labor_fee TEXT,
            payment_method TEXT,
            status TEXT,
            duration_min TEXT,
            reject_reason TEXT NOT NULL
        );

        CREATE TABLE etl_run_log (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_timestamp TEXT NOT NULL,
            total_raw_rows INTEGER NOT NULL,
            duplicates_removed INTEGER NOT NULL,
            quarantined_rows INTEGER NOT NULL,
            clean_rows_loaded INTEGER NOT NULL,
            reconciliation_ok INTEGER NOT NULL
        );

        CREATE VIEW vw_order_summary AS
        SELECT
            f.order_id,
            f.date_key,
            d.year_month,
            m.mechanic_name,
            f.service_type,
            f.payment_method,
            f.status,
            COUNT(*) AS item_count,
            SUM(f.qty) AS total_qty,
            SUM(f.part_revenue_idr) AS total_part_revenue_idr,
            SUM(f.part_cost_idr) AS total_part_cost_idr,
            SUM(f.part_gross_profit_idr) AS total_part_gross_profit_idr,
            SUM(f.labor_fee_idr) AS labor_fee_idr,
            SUM(f.duration_min) AS duration_min,
            SUM(f.line_total_idr) AS order_total_idr
        FROM fact_service_items f
        JOIN dim_date d ON f.date_key = d.date_key
        JOIN dim_mechanics m ON f.mechanic_id = m.mechanic_id
        GROUP BY
            f.order_id,
            f.date_key,
            d.year_month,
            m.mechanic_name,
            f.service_type,
            f.payment_method,
            f.status;
    """)


def run_etl() -> dict:
    if not CATALOG_PATH.exists() or not RAW_LOGS_PATH.exists():
        raise FileNotFoundError(
            "File data mentah tidak ditemukan. Jalankan src/generate_raw_data.py terlebih dahulu."
        )

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    # 1. EXTRACT (baca CSV log sebagai string murni agar '' tidak berubah jadi NaN)
    df_catalog = pd.read_csv(CATALOG_PATH, dtype=str, keep_default_na=False)
    df_raw = pd.read_csv(RAW_LOGS_PATH, dtype=str, keep_default_na=False)

    total_raw_rows = len(df_raw)

    catalog_rows = []
    catalog_map = {}
    for _, row in df_catalog.iterrows():
        sku = row["sku"].strip().upper()
        item = {
            "sku": sku,
            "part_name": row["part_name"].strip(),
            "category": row["category"].strip(),
            "unit_cost_idr": int(row["unit_cost_idr"]),
            "unit_price_idr": int(row["unit_price_idr"]),
            "lead_time_days": int(row["lead_time_days"]),
            "opening_stock": int(row["opening_stock"]),
            "reorder_point": int(row["reorder_point"]),
        }
        catalog_map[sku] = item
        catalog_rows.append(tuple(item.values()))

    # 2. DEDUPLIKASI baris persis (double-input admin)
    df_dedup = df_raw.drop_duplicates(keep="first").reset_index(drop=True)
    duplicates_removed = total_raw_rows - len(df_dedup)

    # 3. VALIDASI, KARANTINA & TRANSFORMASI
    clean_records = []
    quarantine_records = []
    format_corrections = Counter()
    reject_reasons = Counter()

    for _, row in df_dedup.iterrows():
        raw_dict = row.to_dict()
        raw_sku = raw_dict["part_sku"]
        sku = raw_sku.strip().upper()

        reject_reason = None
        if not sku:
            reject_reason = "missing_sku"
        elif sku not in catalog_map:
            reject_reason = "orphan_sku_not_in_catalog"

        qty = parse_int_strict(raw_dict["qty"])
        if reject_reason is None and (qty is None or qty <= 0):
            reject_reason = "invalid_qty_non_positive"

        service_date = parse_date_iso(raw_dict["service_date"])
        if reject_reason is None and service_date is None:
            reject_reason = "invalid_date_format"

        unit_price = parse_idr_amount(raw_dict["unit_price"])
        if reject_reason is None and (unit_price is None or unit_price < 0):
            reject_reason = "invalid_unit_price"

        labor_fee = parse_idr_amount(raw_dict["labor_fee"])
        if reject_reason is None and (labor_fee is None or labor_fee < 0):
            reject_reason = "invalid_labor_fee"

        duration_min = parse_int_strict(raw_dict["duration_min"])
        if reject_reason is None and (duration_min is None or duration_min < 0):
            reject_reason = "invalid_duration_min"

        mechanic = " ".join(raw_dict["mechanic"].strip().split()).title()
        if reject_reason is None and not mechanic:
            reject_reason = "missing_mechanic"

        payment_method = normalize_label(raw_dict["payment_method"], PAYMENT_MAP)
        if reject_reason is None and payment_method is None:
            reject_reason = "invalid_payment_method"

        status = normalize_label(raw_dict["status"], STATUS_MAP)
        if reject_reason is None and status is None:
            reject_reason = "invalid_status"

        if reject_reason is not None:
            raw_dict["reject_reason"] = reject_reason
            quarantine_records.append(raw_dict)
            reject_reasons[reject_reason] += 1
            continue

        # Catat koreksi format non-fatal yang berhasil dibersihkan
        if raw_dict["service_date"].strip() != service_date:
            format_corrections["date_standardized"] += 1
        if raw_dict["unit_price"].strip() != str(unit_price):
            format_corrections["price_standardized"] += 1
        if raw_dict["mechanic"] != mechanic:
            format_corrections["mechanic_standardized"] += 1
        if raw_dict["status"] != status:
            format_corrections["status_standardized"] += 1
        if raw_dict["payment_method"] != payment_method:
            format_corrections["payment_standardized"] += 1

        unit_cost = catalog_map[sku]["unit_cost_idr"]
        part_revenue = qty * unit_price
        part_cost = qty * unit_cost
        part_profit = part_revenue - part_cost
        line_total = part_revenue + labor_fee

        clean_records.append({
            "order_id": raw_dict["order_id"].strip().upper(),
            "date_key": service_date,
            "mechanic": mechanic,
            "part_sku": sku,
            "service_type": " ".join(raw_dict["service_type"].strip().split()),
            "qty": qty,
            "unit_price_idr": unit_price,
            "unit_cost_idr": unit_cost,
            "part_revenue_idr": part_revenue,
            "part_cost_idr": part_cost,
            "part_gross_profit_idr": part_profit,
            "labor_fee_idr": labor_fee,
            "duration_min": duration_min,
            "line_total_idr": line_total,
            "payment_method": payment_method,
            "status": status,
        })

    clean_count = len(clean_records)
    quarantine_count = len(quarantine_records)
    reconciliation_ok = total_raw_rows == (clean_count + quarantine_count + duplicates_removed)

    if not reconciliation_ok:
        raise ValueError(
            f"Rekonsiliasi gagal! raw={total_raw_rows}, clean={clean_count}, "
            f"quarantine={quarantine_count}, dup={duplicates_removed}"
        )

    # Deteksi order yang kehilangan baris biaya jasa karena baris tsb masuk karantina
    quarantine_orders = {r["order_id"].strip().upper() for r in quarantine_records}
    labor_by_order = Counter()
    for r in clean_records:
        labor_by_order[r["order_id"]] += r["labor_fee_idr"]
    partial_orders_missing_labor = sorted(
        oid for oid, total_labor in labor_by_order.items()
        if total_labor == 0 and oid in quarantine_orders
    )

    # 4. LOAD ke SQLite Star Schema
    df_clean = pd.DataFrame(clean_records)
    min_date = df_clean["date_key"].min()
    max_date = df_clean["date_key"].max()
    date_rows = build_dim_date_rows(min_date, max_date)
    mechanics_sorted = sorted(df_clean["mechanic"].unique())

    run_timestamp = datetime.now().isoformat(timespec="seconds")

    with sqlite3.connect(DB_PATH) as conn:
        init_database(conn)
        conn.execute("PRAGMA foreign_keys = ON;")

        conn.executemany(
            """
            INSERT INTO dim_parts (
                sku, part_name, category, unit_cost_idr, unit_price_idr,
                lead_time_days, opening_stock, reorder_point
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            catalog_rows,
        )

        conn.executemany(
            "INSERT INTO dim_mechanics (mechanic_name) VALUES (?)",
            [(name,) for name in mechanics_sorted],
        )
        mechanic_id_map = {
            name: mid for mid, name in conn.execute("SELECT mechanic_id, mechanic_name FROM dim_mechanics")
        }

        conn.executemany(
            """
            INSERT INTO dim_date (
                date_key, year, month, month_name, year_month, day, day_of_week, is_weekend
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            date_rows,
        )

        fact_rows = [
            (
                r["order_id"],
                r["date_key"],
                mechanic_id_map[r["mechanic"]],
                r["part_sku"],
                r["service_type"],
                r["qty"],
                r["unit_price_idr"],
                r["unit_cost_idr"],
                r["part_revenue_idr"],
                r["part_cost_idr"],
                r["part_gross_profit_idr"],
                r["labor_fee_idr"],
                r["duration_min"],
                r["line_total_idr"],
                r["payment_method"],
                r["status"],
            )
            for r in clean_records
        ]
        conn.executemany(
            """
            INSERT INTO fact_service_items (
                order_id, date_key, mechanic_id, part_sku, service_type, qty,
                unit_price_idr, unit_cost_idr, part_revenue_idr, part_cost_idr,
                part_gross_profit_idr, labor_fee_idr, duration_min, line_total_idr,
                payment_method, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            fact_rows,
        )

        quarantine_tuples = [
            (
                q["order_id"], q["service_date"], q["mechanic"], q["service_type"],
                q["part_sku"], q["qty"], q["unit_price"], q["labor_fee"],
                q["payment_method"], q["status"], q["duration_min"], q["reject_reason"],
            )
            for q in quarantine_records
        ]
        conn.executemany(
            """
            INSERT INTO etl_quarantine_logs (
                order_id, service_date, mechanic, service_type, part_sku, qty,
                unit_price, labor_fee, payment_method, status, duration_min, reject_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            quarantine_tuples,
        )

        conn.execute(
            """
            INSERT INTO etl_run_log (
                run_timestamp, total_raw_rows, duplicates_removed,
                quarantined_rows, clean_rows_loaded, reconciliation_ok
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (run_timestamp, total_raw_rows, duplicates_removed, quarantine_count, clean_count, 1),
        )

    # Simpan CSV karantina & laporan JSON kualitas data
    pd.DataFrame(quarantine_records).to_csv(QUARANTINE_CSV_PATH, index=False, encoding="utf-8")

    report = {
        "run_timestamp": run_timestamp,
        "database_path": str(DB_PATH.relative_to(BASE_DIR)),
        "total_raw_rows": total_raw_rows,
        "duplicates_removed": duplicates_removed,
        "quarantined_rows": quarantine_count,
        "clean_rows_loaded": clean_count,
        "reconciliation_ok": reconciliation_ok,
        "date_range": {"min": min_date, "max": max_date, "dim_date_days": len(date_rows)},
        "quarantine_breakdown": dict(sorted(reject_reasons.items())),
        "format_corrections": dict(sorted(format_corrections.items())),
        "partial_orders_missing_labor": partial_orders_missing_labor,
    }
    DQ_REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("=== ETL PIPELINE SELESAI ===")
    print(f"  Database SQLite     : {DB_PATH}")
    print(f"  Total raw           : {total_raw_rows}")
    print(f"  Duplikat dihapus    : {duplicates_removed}")
    print(f"  Karantina (fatal)   : {quarantine_count} -> {dict(sorted(reject_reasons.items()))}")
    print(f"  Bersih (fact table) : {clean_count}")
    print(f"  Rekonsiliasi        : {'OK' if reconciliation_ok else 'GAGAL'} ({clean_count} + {quarantine_count} + {duplicates_removed} = {total_raw_rows})")
    print(f"  Koreksi format      : {dict(sorted(format_corrections.items()))}")
    print(f"  Order jasa terpisah : {len(partial_orders_missing_labor)} order (baris jasa ada di karantina)")
    print(f"  Laporan kualitas    : {DQ_REPORT_PATH}")
    return report


if __name__ == "__main__":
    run_etl()