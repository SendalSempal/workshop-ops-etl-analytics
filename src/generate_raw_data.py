import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 42
MONTHS_EN = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

PARTS_CATALOG = [
    {"sku": "OLI-001", "part_name": "Oli Mesin 0.8L MPX", "category": "Pelumas", "unit_cost_idr": 38000, "unit_price_idr": 55000, "lead_time_days": 2, "opening_stock": 60, "reorder_point": 25},
    {"sku": "OLI-002", "part_name": "Oli Mesin 1.0L Synthetic", "category": "Pelumas", "unit_cost_idr": 62000, "unit_price_idr": 88000, "lead_time_days": 3, "opening_stock": 40, "reorder_point": 18},
    {"sku": "BRK-001", "part_name": "Kampas Rem Depan", "category": "Pengereman", "unit_cost_idr": 28000, "unit_price_idr": 48000, "lead_time_days": 3, "opening_stock": 35, "reorder_point": 15},
    {"sku": "BRK-002", "part_name": "Kampas Rem Belakang", "category": "Pengereman", "unit_cost_idr": 24000, "unit_price_idr": 42000, "lead_time_days": 3, "opening_stock": 30, "reorder_point": 12},
    {"sku": "SPK-001", "part_name": "Busi Standar", "category": "Pengapian", "unit_cost_idr": 14000, "unit_price_idr": 25000, "lead_time_days": 2, "opening_stock": 55, "reorder_point": 20},
    {"sku": "FLT-001", "part_name": "Filter Udara", "category": "Mesin", "unit_cost_idr": 32000, "unit_price_idr": 52000, "lead_time_days": 4, "opening_stock": 22, "reorder_point": 10},
    {"sku": "CVT-001", "part_name": "V-Belt Matic", "category": "Transmisi", "unit_cost_idr": 85000, "unit_price_idr": 130000, "lead_time_days": 5, "opening_stock": 16, "reorder_point": 8},
    {"sku": "CVT-002", "part_name": "Roller Set CVT", "category": "Transmisi", "unit_cost_idr": 45000, "unit_price_idr": 75000, "lead_time_days": 5, "opening_stock": 18, "reorder_point": 8},
    {"sku": "TIR-001", "part_name": "Ban Tubeless 90/80-14", "category": "Ban", "unit_cost_idr": 165000, "unit_price_idr": 230000, "lead_time_days": 6, "opening_stock": 14, "reorder_point": 6},
    {"sku": "BAT-001", "part_name": "Aki Kering GTZ5S", "category": "Kelistrikan", "unit_cost_idr": 175000, "unit_price_idr": 245000, "lead_time_days": 4, "opening_stock": 12, "reorder_point": 5},
    {"sku": "LMP-001", "part_name": "Lampu LED Depan", "category": "Kelistrikan", "unit_cost_idr": 40000, "unit_price_idr": 70000, "lead_time_days": 4, "opening_stock": 20, "reorder_point": 8},
    {"sku": "BRG-001", "part_name": "Bearing Roda Depan", "category": "Kaki-Kaki", "unit_cost_idr": 22000, "unit_price_idr": 40000, "lead_time_days": 5, "opening_stock": 25, "reorder_point": 10},
]

MECHANICS = ["Budi", "Andi", "Raka", "Dedi"]
SERVICE_TYPES = {
    "Ganti Oli": (20000, 20),
    "Servis Ringan": (45000, 45),
    "Servis Besar": (95000, 95),
    "Pengereman & Kaki-Kaki": (35000, 40),
    "Kelistrikan": (40000, 35),
}
PAYMENTS = ["Tunai", "QRIS", "Transfer"]

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"


def format_dirty_date(d: date, rng: random.Random) -> str:
    if rng.random() < 0.5:
        return f"{d.day:02d}/{d.month:02d}/{d.year}"
    return f"{d.day} {MONTHS_EN[d.month]} {d.year}"


def format_dirty_price(price: int, rng: random.Random) -> str:
    choice = rng.choice(["rp", "comma", "float"])
    if choice == "rp":
        return "Rp " + f"{price:,}".replace(",", ".")
    if choice == "comma":
        return f"{price:,}"
    return f"{price}.0"


def generate_data(total_orders: int = 450):
    rng = random.Random(SEED)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    catalog_path = RAW_DIR / "parts_catalog.csv"
    catalog_fields = [
        "sku", "part_name", "category", "unit_cost_idr",
        "unit_price_idr", "lead_time_days", "opening_stock", "reorder_point",
    ]
    with catalog_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=catalog_fields)
        writer.writeheader()
        writer.writerows(PARTS_CATALOG)

    start_date = date(2026, 7, 1)
    end_date = date(2026, 12, 20)
    span_days = (end_date - start_date).days

    part_weights = [18, 12, 10, 9, 14, 7, 6, 5, 5, 4, 6, 4]
    service_names = list(SERVICE_TYPES.keys())
    service_weights = [30, 32, 12, 14, 12]

    rows = []
    for order_num in range(1, total_orders + 1):
        order_id = f"SRV-{order_num:04d}"
        service_dt = start_date + timedelta(days=rng.randint(0, span_days))
        mechanic = rng.choice(MECHANICS)
        service_type = rng.choices(service_names, weights=service_weights, k=1)[0]
        labor_fee, base_min = SERVICE_TYPES[service_type]
        duration_min = max(15, base_min + rng.randint(-10, 20))
        payment = rng.choices(PAYMENTS, weights=[45, 40, 15], k=1)[0]
        status = rng.choices(["Completed", "Cancelled", "Pending"], weights=[88, 7, 5], k=1)[0]

        num_items = 2 if rng.random() < 0.38 else 1
        chosen_skus = []
        while len(chosen_skus) < num_items:
            candidate = rng.choices(PARTS_CATALOG, weights=part_weights, k=1)[0]
            if candidate["sku"] not in {c["sku"] for c in chosen_skus}:
                chosen_skus.append(candidate)

        for idx_item, part in enumerate(chosen_skus):
            qty = rng.choices([1, 2], weights=[85, 15], k=1)[0]
            rows.append({
                "order_id": order_id,
                "service_date": service_dt.isoformat(),
                "mechanic": mechanic,
                "service_type": service_type,
                "part_sku": part["sku"],
                "qty": str(qty),
                "unit_price": str(part["unit_price_idr"]),
                "labor_fee": str(labor_fee if idx_item == 0 else 0),
                "payment_method": payment,
                "status": status,
                "duration_min": str(duration_min if idx_item == 0 else 0),
            })

    pool = list(range(len(rows)))
    rng.shuffle(pool)

    orphan_sku_idx = pool[0:10]
    missing_sku_idx = pool[10:18]
    invalid_qty_idx = pool[18:30]

    non_fatal = pool[30:]
    dirty_date_idx = non_fatal[0:45]
    dirty_text_idx = non_fatal[45:105]
    dirty_price_idx = non_fatal[105:145]
    dirty_payment_idx = non_fatal[145:175]

    for i in orphan_sku_idx:
        rows[i]["part_sku"] = rng.choice(["SKU-999", "OIL-XYZ", "PART-OLD"])

    for i in missing_sku_idx:
        rows[i]["part_sku"] = ""

    for i in invalid_qty_idx:
        rows[i]["qty"] = str(rng.choice([-2, -1, 0]))

    for i in dirty_date_idx:
        d = date.fromisoformat(rows[i]["service_date"])
        rows[i]["service_date"] = format_dirty_date(d, rng)

    status_map = {
        "Completed": ["selesai", "DONE", "Selesai ", "completed"],
        "Cancelled": ["batal", "CANCEL ", "dibatalkan"],
        "Pending": ["pending ", "PROSES", "Menunggu"],
    }
    for i in dirty_text_idx:
        m = rows[i]["mechanic"]
        rows[i]["mechanic"] = rng.choice([m.lower(), m.upper(), f" {m} ", f"  {m.lower()}"])
        rows[i]["status"] = rng.choice(status_map[rows[i]["status"]])

    for i in dirty_price_idx:
        rows[i]["unit_price"] = format_dirty_price(int(rows[i]["unit_price"]), rng)

    payment_map = {
        "Tunai": ["tunai", "CASH ", "Tunai "],
        "QRIS": ["qris", " QRIS", "Qris"],
        "Transfer": ["tf", "Transfer Bank", "TRANSFER"],
    }
    for i in dirty_payment_idx:
        rows[i]["payment_method"] = rng.choice(payment_map[rows[i]["payment_method"]])

    dup_indices = rng.sample(non_fatal, 18)
    for i in dup_indices:
        rows.append(dict(rows[i]))
    rng.shuffle(rows)

    log_path = RAW_DIR / "raw_service_logs.csv"
    log_fields = [
        "order_id", "service_date", "mechanic", "service_type", "part_sku",
        "qty", "unit_price", "labor_fee", "payment_method", "status", "duration_min",
    ]
    with log_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=log_fields)
        writer.writeheader()
        writer.writerows(rows)

    total_raw = len(rows)
    expected_deduped = total_raw - len(dup_indices)
    expected_quarantine = len(orphan_sku_idx) + len(missing_sku_idx) + len(invalid_qty_idx)
    expected_clean = expected_deduped - expected_quarantine

    print("=== DATA SIMULASI BENGKEL SELESAI ===")
    print(f"  Katalog suku cadang : {catalog_path} ({len(PARTS_CATALOG)} SKU)")
    print(f"  Log servis mentah   : {log_path} ({total_raw} baris)")
    print("  --- Ground Truth Anomali ---")
    print(f"  Duplikat persis     : {len(dup_indices)}")
    print(f"  SKU orphan (invalid): {len(orphan_sku_idx)}")
    print(f"  SKU kosong          : {len(missing_sku_idx)}")
    print(f"  Qty <= 0            : {len(invalid_qty_idx)}")
    print(f"  Format tanggal kotor: {len(dirty_date_idx)}")
    print(f"  Casing/spasi kotor  : {len(dirty_text_idx)}")
    print(f"  Format harga kotor  : {len(dirty_price_idx)}")
    print(f"  Label bayar kotor   : {len(dirty_payment_idx)}")
    print("  --- Target Rekonsiliasi ETL ---")
    print(f"  Target bersih (fact): {expected_clean} | Karantina: {expected_quarantine} | Duplikat: {len(dup_indices)}")


if __name__ == "__main__":
    generate_data()