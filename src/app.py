from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pandas as pd
import plotly.express as px
import streamlit as st

from restock_scoring import (
    DEFAULT_WEIGHTS,
    SCENARIOS,
    compute_saw_scores,
    run_sensitivity_analysis,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "processed" / "workshop_ops.db"
DQ_REPORT_PATH = BASE_DIR / "data" / "processed" / "data_quality_report.json"

STATUS_COLORS = {
    "Completed": "#2E8B57",
    "Pending": "#F4A261",
    "Cancelled": "#E63946",
}


def format_idr(value: float | int | None) -> str:
    """Format angka integer ke Rupiah gaya Indonesia (Rp 1.250.000)."""
    if value is None or pd.isna(value):
        return "Rp 0"
    return "Rp " + f"{int(round(value)):,}".replace(",", ".")


def load_query(query: str, params: tuple | list = ()) -> pd.DataFrame:
    """Jalankan query SQLite read-only dengan context closing agar file handle selalu dilepas."""
    with closing(sqlite3.connect(DB_PATH)) as conn:
        return pd.read_sql_query(query, conn, params=params)


@st.cache_data
def get_filter_options(db_mtime: float) -> dict:
    """Ambil daftar pilihan filter dari database (cache ikut reset jika DB diperbarui)."""
    _ = db_mtime
    months = load_query("SELECT DISTINCT year_month FROM dim_date ORDER BY year_month")["year_month"].tolist()
    mechanics = load_query("SELECT mechanic_name FROM dim_mechanics ORDER BY mechanic_name")["mechanic_name"].tolist()
    services = load_query("SELECT DISTINCT service_type FROM fact_service_items ORDER BY service_type")["service_type"].tolist()
    return {"months": months, "mechanics": mechanics, "services": services}


@st.cache_data
def get_filtered_data(
    months: tuple[str, ...],
    mechanics: tuple[str, ...],
    services: tuple[str, ...],
    db_mtime: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ambil data level order (vw_order_summary) dan level item suku cadang sesuai filter."""
    _ = db_mtime
    ph_m = ", ".join("?" for _ in months)
    ph_mech = ", ".join("?" for _ in mechanics)
    ph_svc = ", ".join("?" for _ in services)
    params = [*months, *mechanics, *services]

    orders_sql = f"""
        SELECT *
        FROM vw_order_summary
        WHERE year_month IN ({ph_m})
          AND mechanic_name IN ({ph_mech})
          AND service_type IN ({ph_svc})
        ORDER BY date_key, order_id
    """

    parts_sql = f"""
        SELECT
            p.sku,
            p.part_name,
            p.category,
            p.lead_time_days,
            p.opening_stock,
            p.reorder_point,
            SUM(f.qty) AS qty_sold,
            SUM(f.part_revenue_idr) AS part_revenue_idr,
            SUM(f.part_cost_idr) AS part_cost_idr,
            SUM(f.part_gross_profit_idr) AS part_gross_profit_idr,
            ROUND(
                SUM(f.part_gross_profit_idr) * 100.0 / NULLIF(SUM(f.part_revenue_idr), 0),
                1
            ) AS gross_margin_pct
        FROM fact_service_items f
        JOIN dim_date d ON f.date_key = d.date_key
        JOIN dim_mechanics m ON f.mechanic_id = m.mechanic_id
        JOIN dim_parts p ON f.part_sku = p.sku
        WHERE f.status = 'Completed'
          AND d.year_month IN ({ph_m})
          AND m.mechanic_name IN ({ph_mech})
          AND f.service_type IN ({ph_svc})
        GROUP BY
            p.sku, p.part_name, p.category,
            p.lead_time_days, p.opening_stock, p.reorder_point
        ORDER BY part_gross_profit_idr DESC
    """
    return load_query(orders_sql, params), load_query(parts_sql, params)


@st.cache_data
def get_dq_data(db_mtime: float, report_mtime: float) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Ambil laporan kualitas data, riwayat run ETL, dan seluruh baris karantina."""
    _ = (db_mtime, report_mtime)
    report = json.loads(DQ_REPORT_PATH.read_text(encoding="utf-8")) if DQ_REPORT_PATH.exists() else {}
    quarantine_df = load_query("SELECT * FROM etl_quarantine_logs ORDER BY reject_reason, order_id")
    run_log_df = load_query("SELECT * FROM etl_run_log ORDER BY run_id DESC")
    return report, quarantine_df, run_log_df


def main() -> None:
    st.set_page_config(
        page_title="Workshop Ops Analytics",
        page_icon="🔧",
        layout="wide",
    )

    st.markdown(
        """
        <style>
        [data-testid="stMetricValue"] {
            font-size: 1.5rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if not DB_PATH.exists():
        st.error(
            f"Database `{DB_PATH}` belum ditemukan. "
            "Jalankan `src/generate_raw_data.py` lalu `src/etl_pipeline.py` terlebih dahulu."
        )
        st.stop()

    db_mtime = DB_PATH.stat().st_mtime
    report_mtime = DQ_REPORT_PATH.stat().st_mtime if DQ_REPORT_PATH.exists() else 0.0
    options = get_filter_options(db_mtime)
    dq_report, quarantine_df, run_log_df = get_dq_data(db_mtime, report_mtime)

    st.title("Workshop Operations ETL & Analytics")
    st.caption(
        "Simulasi operasional bengkel motor (100% data fiktif) · "
        "Sumber: SQLite Star Schema hasil pembersihan `src/etl_pipeline.py`."
    )

    # --- Sidebar Filter ---
    with st.sidebar:
        st.header("Filter Analisis")
        selected_months = st.multiselect(
            "Bulan",
            options["months"],
            default=options["months"],
        )
        selected_mechanics = st.multiselect(
            "Mekanik",
            options["mechanics"],
            default=options["mechanics"],
        )
        selected_services = st.multiselect(
            "Jenis Servis",
            options["services"],
            default=options["services"],
        )
        st.divider()
        st.caption(
            "Catatan: Filter berlaku pada Tab 1–4. "
            "Tab 5 menampilkan audit penuh seluruh run ETL."
        )

    if not selected_months or not selected_mechanics or not selected_services:
        st.warning("Pilih minimal satu nilai pada setiap filter (Bulan, Mekanik, dan Jenis Servis).")
        st.stop()

    orders_df, parts_df = get_filtered_data(
        tuple(selected_months),
        tuple(selected_mechanics),
        tuple(selected_services),
        db_mtime,
    )

    if orders_df.empty:
        st.info("Tidak ada transaksi yang cocok dengan kombinasi filter saat ini.")
        st.stop()

    completed_df = orders_df[orders_df["status"] == "Completed"]
    valid_dur_df = completed_df[completed_df["duration_min"] > 0]

    total_orders = len(orders_df)
    completed_orders = len(completed_df)
    cancelled_orders = int((orders_df["status"] == "Cancelled").sum())
    cancel_rate = (cancelled_orders / total_orders * 100) if total_orders else 0.0

    realized_rev = int(completed_df["order_total_idr"].sum())
    part_rev = int(completed_df["total_part_revenue_idr"].sum())
    labor_rev = int(completed_df["labor_fee_idr"].sum())
    part_profit = int(completed_df["total_part_gross_profit_idr"].sum())
    part_margin_pct = (part_profit / part_rev * 100) if part_rev else 0.0
    aov = (realized_rev / completed_orders) if completed_orders else 0.0
    avg_dur_text = f"{valid_dur_df['duration_min'].mean():.1f} mnt" if not valid_dur_df.empty else "-"


    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Pendapatan Terealisasi", format_idr(realized_rev))
    c2.metric("Laba Kotor Suku Cadang", format_idr(part_profit), f"Margin {part_margin_pct:.1f}%", delta_color="off")
    c3.metric("Total Order", f"{total_orders}", f"{completed_orders} Completed", delta_color="off")
    c4.metric("Rata-rata Order (AOV)", format_idr(aov))
    c5.metric("Tingkat Batal", f"{cancel_rate:.1f}%", f"Durasi avg {avg_dur_text}", delta_color="off")

    st.caption(
        f"Komposisi pendapatan Completed: Suku Cadang {format_idr(part_rev)} + "
        f"Jasa Servis {format_idr(labor_rev)}. Rata-rata durasi mengecualikan baris `duration_min = 0` "
        "(order parsial yang baris jasanya masuk karantina)."
    )

    tab_overview, tab_ops, tab_parts, tab_restock, tab_dq = st.tabs([
        "Ringkasan & Tren",
        "Mekanik & Jenis Servis",
        "Suku Cadang & Margin",
        "Prioritas Restock (DSS)",
        "Kualitas Data & Karantina",
    ])

    # --- Tab 1: Ringkasan & Tren ---
    with tab_overview:
        monthly_all = orders_df.groupby("year_month", as_index=False).agg(
            total_orders=("order_id", "count"),
            cancelled_orders=("status", lambda s: (s == "Cancelled").sum()),
        )
        monthly_rev = completed_df.groupby("year_month", as_index=False).agg(
            part_revenue_idr=("total_part_revenue_idr", "sum"),
            labor_revenue_idr=("labor_fee_idr", "sum"),
        )
        monthly_merged = monthly_all.merge(monthly_rev, on="year_month", how="left").fillna(0)

        col_a, col_b = st.columns([1.4, 1])
        st.caption(
            "Catatan periode: data simulasi Desember (`2026-12`) hanya mencakup **1–20 Desember 2026** (20 hari), "
            "sehingga penurunan pada batang/titik terakhir merupakan efek bulan parsial."
        )
        with col_a:
            rev_long = monthly_merged.melt(
                id_vars="year_month",
                value_vars=["part_revenue_idr", "labor_revenue_idr"],
                var_name="komponen",
                value_name="rupiah",
            )
            rev_long["komponen"] = rev_long["komponen"].map({
                "part_revenue_idr": "Suku Cadang",
                "labor_revenue_idr": "Jasa Servis",
            })
            fig_rev = px.bar(
                rev_long,
                x="year_month",
                y="rupiah",
                color="komponen",
                title="Pendapatan Bulanan (Order Completed)",
                labels={"year_month": "Bulan", "rupiah": "Pendapatan (IDR)", "komponen": "Sumber"},
                barmode="stack",
                color_discrete_map={"Suku Cadang": "#2A9D8F", "Jasa Servis": "#264653"},
            )
            fig_rev.update_layout(legend=dict(orientation="h", y=1.08, x=0))
            st.plotly_chart(fig_rev, use_container_width=True)

        with col_b:
            fig_ord = px.line(
                monthly_merged,
                x="year_month",
                y="total_orders",
                markers=True,
                title="Volume Order per Bulan (Semua Status)",
                labels={"year_month": "Bulan", "total_orders": "Jumlah Order"},
            )
            fig_ord.update_traces(line_color="#E76F51")
            fig_ord.update_yaxes(rangemode="tozero")
            st.plotly_chart(fig_ord, use_container_width=True)

        col_c, col_d = st.columns(2)
        with col_c:
            status_df = orders_df.groupby("status", as_index=False).agg(orders=("order_id", "count"))
            fig_status = px.pie(
                status_df,
                names="status",
                values="orders",
                hole=0.45,
                title="Distribusi Status Order",
                color="status",
                color_discrete_map=STATUS_COLORS,
            )
            st.plotly_chart(fig_status, use_container_width=True)

        with col_d:
            pay_df = completed_df.groupby("payment_method", as_index=False).agg(
                revenue_idr=("order_total_idr", "sum"),
                orders=("order_id", "count"),
            ).sort_values("revenue_idr", ascending=False)
            fig_pay = px.bar(
                pay_df,
                x="payment_method",
                y="revenue_idr",
                text="orders",
                title="Pendapatan per Metode Pembayaran (Completed)",
                labels={"payment_method": "Metode Bayar", "revenue_idr": "Pendapatan (IDR)"},
                color="payment_method",
            )
            fig_pay.update_traces(texttemplate="%{text} order", textposition="outside")
            fig_pay.update_layout(showlegend=False)
            st.plotly_chart(fig_pay, use_container_width=True)

    # --- Tab 2: Mekanik & Jenis Servis ---
    with tab_ops:
        mech_all = orders_df.groupby("mechanic_name", as_index=False).agg(
            total_orders=("order_id", "count"),
            completed_orders=("status", lambda s: (s == "Completed").sum()),
            cancelled_orders=("status", lambda s: (s == "Cancelled").sum()),
        )
        mech_rev = completed_df.groupby("mechanic_name", as_index=False).agg(
            revenue_idr=("order_total_idr", "sum"),
            part_profit_idr=("total_part_gross_profit_idr", "sum"),
        )
        mech_dur = valid_dur_df.groupby("mechanic_name", as_index=False).agg(
            avg_duration_min=("duration_min", "mean"),
        )
        mech_summary = (
            mech_all.merge(mech_rev, on="mechanic_name", how="left")
            .merge(mech_dur, on="mechanic_name", how="left")
            .fillna({"revenue_idr": 0, "part_profit_idr": 0})
            .sort_values("revenue_idr", ascending=False)
        )
        mech_summary["cancel_rate_pct"] = (
            mech_summary["cancelled_orders"] * 100.0 / mech_summary["total_orders"]
        ).round(1)
        mech_summary["avg_duration_min"] = mech_summary["avg_duration_min"].round(1)

        col_m1, col_m2 = st.columns(2)
        with col_m1:
            fig_mech = px.bar(
                mech_summary,
                x="mechanic_name",
                y="revenue_idr",
                text="completed_orders",
                title="Pendapatan Terealisasi per Mekanik",
                labels={"mechanic_name": "Mekanik", "revenue_idr": "Pendapatan (IDR)"},
                color="mechanic_name",
            )
            fig_mech.update_traces(texttemplate="%{text} selesai", textposition="outside")
            fig_mech.update_layout(showlegend=False)
            st.plotly_chart(fig_mech, use_container_width=True)

        with col_m2:
            svc_rev = completed_df.groupby("service_type", as_index=False).agg(
                revenue_idr=("order_total_idr", "sum"),
                completed_orders=("order_id", "count"),
            ).sort_values("revenue_idr", ascending=True)
            fig_svc = px.bar(
                svc_rev,
                x="revenue_idr",
                y="service_type",
                orientation="h",
                text="completed_orders",
                title="Pendapatan per Jenis Servis (Completed)",
                labels={"service_type": "Jenis Servis", "revenue_idr": "Pendapatan (IDR)"},
                color_discrete_sequence=["#2A9D8F"],
            )
            fig_svc.update_traces(texttemplate="%{text} order", textposition="outside")
            st.plotly_chart(fig_svc, use_container_width=True)

        st.subheader("Ringkasan Kinerja Mekanik")
        mech_display = mech_summary.copy()
        mech_display["revenue_idr"] = mech_display["revenue_idr"].map(format_idr)
        mech_display["part_profit_idr"] = mech_display["part_profit_idr"].map(format_idr)
        st.dataframe(
            mech_display.rename(columns={
                "mechanic_name": "Mekanik",
                "total_orders": "Total Order",
                "completed_orders": "Selesai",
                "cancelled_orders": "Batal",
                "cancel_rate_pct": "Batal (%)",
                "revenue_idr": "Pendapatan",
                "part_profit_idr": "Laba Suku Cadang",
                "avg_duration_min": "Durasi Avg (mnt)",
            }),
            hide_index=True,
            use_container_width=True,
        )

    # --- Tab 3: Suku Cadang & Margin ---
    with tab_parts:
        if parts_df.empty:
            st.info("Tidak ada suku cadang terjual (status Completed) pada filter ini.")
        else:
            col_p1, col_p2 = st.columns([1.2, 1])
            with col_p1:
                fig_parts = px.bar(
                    parts_df.sort_values("part_gross_profit_idr", ascending=True),
                    x="part_gross_profit_idr",
                    y="part_name",
                    orientation="h",
                    color="category",
                    title="Laba Kotor per Suku Cadang (Order Completed)",
                    labels={
                        "part_gross_profit_idr": "Laba Kotor (IDR)",
                        "part_name": "Suku Cadang",
                        "category": "Kategori",
                    },
                )
                st.plotly_chart(fig_parts, use_container_width=True)

            with col_p2:
                fig_scatter = px.scatter(
                    parts_df,
                    x="qty_sold",
                    y="gross_margin_pct",
                    size="part_revenue_idr",
                    color="category",
                    hover_name="part_name",
                    title="Volume Terjual vs Margin Kotor (%)",
                    labels={
                        "qty_sold": "Unit Terjual",
                        "gross_margin_pct": "Margin Kotor (%)",
                        "part_revenue_idr": "Omzet SKU",
                        "category": "Kategori",
                    },
                )
                st.plotly_chart(fig_scatter, use_container_width=True)

            st.subheader("Detail Penjualan & Referensi Lead Time SKU")
            st.caption(
                "Catatan: `opening_stock` adalah stok awal simulasi tanpa riwayat barang masuk (*restock*). "
                "Skor prioritas *restock* + uji sensitivitas bobot akan ditambahkan di Tahap 4."
            )
            parts_display = parts_df.copy()
            for col in ("part_revenue_idr", "part_cost_idr", "part_gross_profit_idr"):
                parts_display[col] = parts_display[col].map(format_idr)
            st.dataframe(
                parts_display.rename(columns={
                    "sku": "SKU",
                    "part_name": "Nama Suku Cadang",
                    "category": "Kategori",
                    "qty_sold": "Terjual",
                    "part_revenue_idr": "Omzet",
                    "part_cost_idr": "HPP",
                    "part_gross_profit_idr": "Laba Kotor",
                    "gross_margin_pct": "Margin (%)",
                    "lead_time_days": "Lead Time (hr)",
                    "opening_stock": "Stok Awal",
                    "reorder_point": "Reorder Point",
                }),
                hide_index=True,
                use_container_width=True,
            )

    # --- Tab 4 (Baru): Prioritas Restock (SAW + Sensitivitas) ---
    with tab_restock:
        st.subheader("Prioritas Restock Suku Cadang (Weighted Scoring / SAW)")
        st.caption(
            "Catatan metodologi: log simulasi tidak mencatat barang masuk (*inbound PO*), "
            "sehingga skor mengukur **urgensi pemantauan & restock** berbasis kecepatan laku, "
            "laba kotor, *lead time*, dan ketatnya *reorder point* (bukan sisa stok fisik aktual)."
        )

        if parts_df.empty:
            st.info("Tidak ada data suku cadang Completed pada kombinasi filter saat ini.")
        else:
            ph_m = ", ".join("?" for _ in selected_months)
            active_days = int(
                load_query(
                    f"SELECT COUNT(*) AS n FROM dim_date WHERE year_month IN ({ph_m})",
                    list(selected_months),
                ).iloc[0]["n"]
            )

            st.markdown("**Atur Bobot Kriteria (otomatis dinormalisasi ke 100%)**")
            w1, w2, w3, w4 = st.columns(4)
            raw_w = {
                "demand": w1.slider("Kecepatan Laku", 0, 100, int(DEFAULT_WEIGHTS["demand"] * 100), 5),
                "profit": w2.slider("Laba Kotor", 0, 100, int(DEFAULT_WEIGHTS["profit"] * 100), 5),
                "lead_time": w3.slider("Lead Time", 0, 100, int(DEFAULT_WEIGHTS["lead_time"] * 100), 5),
                "buffer_urgency": w4.slider("Ketatnya Buffer", 0, 100, int(DEFAULT_WEIGHTS["buffer_urgency"] * 100), 5),
            }
            total_w = sum(raw_w.values())
            if total_w == 0:
                st.warning("Minimal satu bobot kriteria harus lebih besar dari 0.")
            else:
                norm_w = {k: v / total_w for k, v in raw_w.items()}
                st.caption(
                    f"Bobot efektif ({active_days} hari observasi): "
                    f"Laku `{norm_w['demand']*100:.1f}%` · "
                    f"Laba `{norm_w['profit']*100:.1f}%` · "
                    f"Lead Time `{norm_w['lead_time']*100:.1f}%` · "
                    f"Buffer `{norm_w['buffer_urgency']*100:.1f}%`"
                )

                scored_df = compute_saw_scores(parts_df, active_days, norm_w)
                fig_saw = px.bar(
                    scored_df.sort_values("saw_score", ascending=True),
                    x="saw_score",
                    y="part_name",
                    orientation="h",
                    color="priority_tier",
                    text="saw_score",
                    title="Skor Prioritas Restock SKU (0–100)",
                    labels={
                        "saw_score": "Skor SAW",
                        "part_name": "Suku Cadang",
                        "priority_tier": "Prioritas",
                    },
                    color_discrete_map={"Tinggi": "#E63946", "Sedang": "#F4A261", "Rendah": "#2A9D8F"},
                )
                fig_saw.update_traces(texttemplate="%{text:.1f}", textposition="outside")
                fig_saw.update_xaxes(range=[0, 105])
                st.plotly_chart(fig_saw, use_container_width=True)

                disp_cols = [
                    "rank", "sku", "part_name", "priority_tier", "saw_score",
                    "monthly_demand", "lead_time_days", "buffer_days_display", "suggested_order_qty",
                ]
                st.dataframe(
                    scored_df[disp_cols].rename(columns={
                        "rank": "Rank",
                        "sku": "SKU",
                        "part_name": "Suku Cadang",
                        "priority_tier": "Tier",
                        "saw_score": "Skor SAW",
                        "monthly_demand": "Laku/bln",
                        "lead_time_days": "Lead Time (hr)",
                        "buffer_days_display": "Buffer (hr)",
                        "suggested_order_qty": "Rekom 30hr+LT",
                    }),
                    hide_index=True,
                    use_container_width=True,
                )
                st.download_button(
                    label="Unduh Hasil Skor Prioritas (.csv)",
                    data=scored_df[disp_cols].to_csv(index=False).encode("utf-8"),
                    file_name="restock_priority.csv",
                    mime="text/csv",
                )

                st.divider()
                st.subheader("Uji Sensitivitas Bobot (4 Skenario)")
                rank_table, sens_summary = run_sensitivity_analysis(parts_df, active_days)

                sc1, sc2, sc3, sc4 = st.columns(4)
                scen_items = list(sens_summary["spearman_vs_baseline"].items())
                for col_box, (scen_name, rho) in zip((sc1, sc2, sc3), scen_items):
                    col_box.metric(f"Spearman: {scen_name}", f"{rho:.3f}")
                sc4.metric(
                    "OAT ±10% Min Rho",
                    f"{sens_summary['oat_min_spearman']:.3f}",
                    f"Irisan Top 3: {sens_summary['oat_avg_top3_overlap']:.2f}/3",
                    delta_color="off",
                )

                st.dataframe(rank_table, hide_index=True, use_container_width=True)
                if sens_summary["consistent_top4_all_scenarios"]:
                    st.success(
                        "SKU yang konsisten berada di **Top 4 pada seluruh 4 skenario**: "
                        + ", ".join(f"`{s}`" for s in sens_summary["consistent_top4_all_scenarios"])
                    )


if __name__ == "__main__":
    main()