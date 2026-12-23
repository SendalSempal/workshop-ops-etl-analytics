from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "processed" / "workshop_ops.db"
OUT_CSV_PATH = BASE_DIR / "data" / "processed" / "restock_priority.csv"
OUT_JSON_PATH = BASE_DIR / "data" / "processed" / "restock_sensitivity_report.json"

DEFAULT_WEIGHTS = {
    "demand": 0.35,
    "profit": 0.30,
    "lead_time": 0.20,
    "buffer_urgency": 0.15,
}

SCENARIOS = {
    "Baseline (Seimbang)": {
        "demand": 0.35,
        "profit": 0.30,
        "lead_time": 0.20,
        "buffer_urgency": 0.15,
    },
    "Fokus Perputaran": {
        "demand": 0.55,
        "profit": 0.20,
        "lead_time": 0.10,
        "buffer_urgency": 0.15,
    },
    "Fokus Margin/Laba": {
        "demand": 0.20,
        "profit": 0.55,
        "lead_time": 0.10,
        "buffer_urgency": 0.15,
    },
    "Konservatif (Anti-Stockout)": {
        "demand": 0.20,
        "profit": 0.15,
        "lead_time": 0.40,
        "buffer_urgency": 0.25,
    },
}


def normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    """Pastikan seluruh bobot bernilai non-negatif dan berjumlah tepat 1.0."""
    cleaned = {k: max(0.0, float(weights.get(k, 0.0))) for k in DEFAULT_WEIGHTS}
    total = sum(cleaned.values())
    if total <= 0:
        raise ValueError("Total bobot harus lebih besar dari 0.")
    return {k: v / total for k, v in cleaned.items()}


def load_sku_metrics(db_path: Path = DB_PATH) -> tuple[pd.DataFrame, int]:
    """Ambil agregasi penjualan Completed per SKU dan jumlah hari aktif di dim_date."""
    if not db_path.exists():
        raise FileNotFoundError(
            f"Database {db_path} belum ada. Jalankan src/etl_pipeline.py terlebih dahulu."
        )

    query = """
        SELECT
            p.sku,
            p.part_name,
            p.category,
            p.lead_time_days,
            p.opening_stock,
            p.reorder_point,
            COALESCE(SUM(f.qty), 0) AS qty_sold,
            COALESCE(SUM(f.part_revenue_idr), 0) AS part_revenue_idr,
            COALESCE(SUM(f.part_cost_idr), 0) AS part_cost_idr,
            COALESCE(SUM(f.part_gross_profit_idr), 0) AS part_gross_profit_idr,
            ROUND(
                COALESCE(SUM(f.part_gross_profit_idr), 0) * 100.0
                / NULLIF(COALESCE(SUM(f.part_revenue_idr), 0), 0),
                1
            ) AS gross_margin_pct
        FROM dim_parts p
        LEFT JOIN fact_service_items f
            ON p.sku = f.part_sku AND f.status = 'Completed'
        GROUP BY
            p.sku, p.part_name, p.category,
            p.lead_time_days, p.opening_stock, p.reorder_point
        ORDER BY p.sku
    """
    with closing(sqlite3.connect(db_path)) as conn:
        parts_df = pd.read_sql_query(query, conn)
        active_days = int(
            pd.read_sql_query("SELECT COUNT(*) AS n FROM dim_date", conn).iloc[0]["n"]
        )
    return parts_df, max(1, active_days)


def compute_saw_scores(
    parts_df: pd.DataFrame,
    active_days: int,
    weights: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Hitung skor prioritas restock menggunakan Simple Additive Weighting (0-100)."""
    if parts_df.empty:
        return pd.DataFrame()

    w = normalize_weights(weights or DEFAULT_WEIGHTS)
    days = max(1, int(active_days))
    df = parts_df.copy()

    # Pastikan kolom numerik bertipe float/int bersih
    for col in ("qty_sold", "part_gross_profit_idr", "lead_time_days", "reorder_point"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    df["daily_demand"] = df["qty_sold"] / days
    df["monthly_demand"] = (df["daily_demand"] * 30.0).round(2)
    df["lead_time_demand"] = (df["daily_demand"] * df["lead_time_days"]).round(2)

    # Lama hari yang dapat ditopang reorder_point pada laju jual saat ini
    df["buffer_days"] = df.apply(
        lambda r: (r["reorder_point"] / r["daily_demand"]) if r["daily_demand"] > 0 else float("inf"),
        axis=1,
    )
    df["suggested_order_qty"] = df.apply(
        lambda r: int(math.ceil(r["daily_demand"] * (30.0 + r["lead_time_days"]))),
        axis=1,
    )

    # Normalisasi rasio SAW (benefit: x / max, cost: min / x)
    max_demand = float(df["daily_demand"].max())
    max_profit = float(df["part_gross_profit_idr"].max())
    max_lead = float(df["lead_time_days"].max())

    df["norm_demand"] = (df["daily_demand"] / max_demand) if max_demand > 0 else 0.0
    df["norm_profit"] = (
        df["part_gross_profit_idr"].clip(lower=0.0) / max_profit if max_profit > 0 else 0.0
    )
    df["norm_lead_time"] = (df["lead_time_days"] / max_lead) if max_lead > 0 else 0.0

    finite_buffers = df.loc[
        df["buffer_days"].apply(lambda x: math.isfinite(x) and x > 0),
        "buffer_days",
    ]
    min_buffer = float(finite_buffers.min()) if not finite_buffers.empty else 0.0
    df["norm_buffer_urgency"] = df["buffer_days"].apply(
        lambda b: (min_buffer / b) if (min_buffer > 0 and math.isfinite(b) and b > 0) else 0.0
    )

    df["saw_score"] = (
        w["demand"] * df["norm_demand"]
        + w["profit"] * df["norm_profit"]
        + w["lead_time"] * df["norm_lead_time"]
        + w["buffer_urgency"] * df["norm_buffer_urgency"]
    ) * 100.0
    df["saw_score"] = df["saw_score"].round(2)

    df = df.sort_values(
        by=["saw_score", "part_gross_profit_idr", "sku"],
        ascending=[False, False, True],
    ).reset_index(drop=True)
    df["rank"] = df.index + 1

    n = len(df)
    high_cutoff = max(1, math.ceil(n / 3))
    mid_cutoff = max(high_cutoff, math.ceil(2 * n / 3))

    def assign_tier(rank: int) -> str:
        if rank <= high_cutoff:
            return "Tinggi"
        if rank <= mid_cutoff:
            return "Sedang"
        return "Rendah"

    df["priority_tier"] = df["rank"].map(assign_tier)
    df["buffer_days_display"] = df["buffer_days"].apply(
        lambda b: round(b, 1) if math.isfinite(b) else None
    )
    return df


def _spearman_corr(base_ranks: pd.Series, other_ranks: pd.Series) -> float:
    """Hitung korelasi peringkat Spearman murni via pandas tanpa ketergantungan scipy."""
    aligned = pd.concat([base_ranks, other_ranks], axis=1).dropna()
    if len(aligned) < 2:
        return 1.0
    corr = aligned.iloc[:, 0].rank().corr(aligned.iloc[:, 1].rank())
    return round(float(corr), 3) if pd.notna(corr) else 1.0


def run_sensitivity_analysis(
    parts_df: pd.DataFrame,
    active_days: int,
) -> tuple[pd.DataFrame, dict]:
    """Bandingkan ranking Baseline terhadap 3 skenario bisnis dan uji OAT ±10 poin persen."""
    scenario_results = {}
    rank_table = parts_df[["sku", "part_name", "category"]].copy()

    for name, weights in SCENARIOS.items():
        scored = compute_saw_scores(parts_df, active_days, weights)
        scenario_results[name] = scored
        rank_map = scored.set_index("sku")["rank"]
        score_map = scored.set_index("sku")["saw_score"]
        rank_table[f"Rank: {name}"] = rank_table["sku"].map(rank_map)
        if name == "Baseline (Seimbang)":
            rank_table["Skor Baseline"] = rank_table["sku"].map(score_map)

    rank_cols = [f"Rank: {name}" for name in SCENARIOS]
    base_col = "Rank: Baseline (Seimbang)"
    rank_table["Min Rank"] = rank_table[rank_cols].min(axis=1)
    rank_table["Max Rank"] = rank_table[rank_cols].max(axis=1)
    rank_table["Max Geser"] = rank_table["Max Rank"] - rank_table["Min Rank"]
    rank_table["Muncul Top 4"] = (rank_table[rank_cols] <= 4).sum(axis=1)
    rank_table = rank_table.sort_values(base_col).reset_index(drop=True)

    base_series = rank_table.set_index("sku")[base_col]
    spearman_vs_baseline = {
        name: _spearman_corr(base_series, rank_table.set_index("sku")[f"Rank: {name}"])
        for name in SCENARIOS
        if name != "Baseline (Seimbang)"
    }

    # Uji One-At-a-Time (OAT): geser tiap bobot +0.10 dan -0.10 lalu normalisasi ulang
    oat_runs = []
    base_top3 = set(scenario_results["Baseline (Seimbang)"].head(3)["sku"])
    for key in DEFAULT_WEIGHTS:
        for delta in (-0.10, 0.10):
            perturbed = dict(DEFAULT_WEIGHTS)
            perturbed[key] = max(0.0, round(perturbed[key] + delta, 2))
            scored = compute_saw_scores(parts_df, active_days, perturbed)
            top3 = set(scored.head(3)["sku"])
            oat_runs.append({
                "criterion": key,
                "delta": delta,
                "spearman": _spearman_corr(base_series, scored.set_index("sku")["rank"]),
                "top3_overlap": len(base_top3 & top3),
                "top3_skus": scored.head(3)["sku"].tolist(),
            })

    consistent_top4 = rank_table.loc[rank_table["Muncul Top 4"] == len(SCENARIOS), "sku"].tolist()
    summary = {
        "active_days": active_days,
        "default_weights": DEFAULT_WEIGHTS,
        "scenarios": SCENARIOS,
        "spearman_vs_baseline": spearman_vs_baseline,
        "baseline_top3": scenario_results["Baseline (Seimbang)"].head(3)["sku"].tolist(),
        "consistent_top4_all_scenarios": consistent_top4,
        "oat_min_spearman": min(r["spearman"] for r in oat_runs) if oat_runs else 1.0,
        "oat_avg_top3_overlap": round(
            sum(r["top3_overlap"] for r in oat_runs) / len(oat_runs), 2
        ) if oat_runs else 3.0,
        "oat_runs": oat_runs,
    }
    return rank_table, summary


def main() -> None:
    parts_df, active_days = load_sku_metrics(DB_PATH)
    baseline_df = compute_saw_scores(parts_df, active_days, DEFAULT_WEIGHTS)
    rank_table, summary = run_sensitivity_analysis(parts_df, active_days)

    OUT_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    export_cols = [
        "rank", "sku", "part_name", "category", "priority_tier", "saw_score",
        "qty_sold", "monthly_demand", "part_gross_profit_idr", "gross_margin_pct",
        "lead_time_days", "reorder_point", "buffer_days_display", "suggested_order_qty",
    ]
    baseline_df[export_cols].to_csv(OUT_CSV_PATH, index=False, encoding="utf-8")
    OUT_JSON_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("=== SKOR PRIORITAS RESTOCK (SAW) SELESAI ===")
    print(f"  Rentang observasi   : {active_days} hari (order Completed)")
    print(f"  Output CSV          : {OUT_CSV_PATH}")
    print(f"  Laporan sensitivitas: {OUT_JSON_PATH}")
    print("\n  --- Top 6 SKU Prioritas (Baseline) ---")
    for _, row in baseline_df.head(6).iterrows():
        print(
            f"  #{int(row['rank']):<2} {row['sku']:<8} {row['part_name']:<24} "
            f"skor={row['saw_score']:>5.2f} ({row['priority_tier']:<6}) | "
            f"laku={row['monthly_demand']:>5.1f}/bln | buffer={row['buffer_days_display']} hr | "
            f"rekom={int(row['suggested_order_qty'])} unit"
        )
    print("\n  --- Uji Sensitivitas (Spearman vs Baseline) ---")
    for name, rho in summary["spearman_vs_baseline"].items():
        print(f"  {name:<30}: rho = {rho:.3f}")
    print(f"  Konsisten Top 4 (4/4 skenario): {summary['consistent_top4_all_scenarios']}")
    print(
        f"  OAT ±10 poin persen           : min rho = {summary['oat_min_spearman']:.3f} | "
        f"rata-rata irisan Top 3 = {summary['oat_avg_top3_overlap']:.2f}/3"
    )


if __name__ == "__main__":
    main()