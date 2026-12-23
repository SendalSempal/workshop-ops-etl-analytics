-- =============================================================================
-- Workshop Operations Analytics - Standalone SQLite Queries
-- Sumber: data/processed/workshop_ops.db (hasil dari src/etl_pipeline.py)
-- =============================================================================

SELECT
    COUNT(*) AS total_orders,
    SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_orders,
    SUM(CASE WHEN status = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled_orders,
    SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending_orders,
    ROUND(
        SUM(CASE WHEN status = 'Cancelled' THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0),
        1
    ) AS cancellation_rate_pct,
    SUM(CASE WHEN status = 'Completed' THEN order_total_idr ELSE 0 END) AS realized_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN total_part_revenue_idr ELSE 0 END) AS part_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN labor_fee_idr ELSE 0 END) AS labor_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN total_part_gross_profit_idr ELSE 0 END) AS part_gross_profit_idr,
    ROUND(
        SUM(CASE WHEN status = 'Completed' THEN order_total_idr ELSE 0 END) * 1.0
        / NULLIF(SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END), 0),
        0
    ) AS avg_order_value_idr,
    ROUND(
        AVG(CASE WHEN status = 'Completed' AND duration_min > 0 THEN duration_min END),
        1
    ) AS avg_duration_min_excl_partial
FROM vw_order_summary;


SELECT
    year_month,
    COUNT(*) AS total_orders,
    SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_orders,
    SUM(CASE WHEN status = 'Completed' THEN total_part_revenue_idr ELSE 0 END) AS part_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN labor_fee_idr ELSE 0 END) AS labor_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN order_total_idr ELSE 0 END) AS total_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN total_part_gross_profit_idr ELSE 0 END) AS part_gross_profit_idr
FROM vw_order_summary
GROUP BY year_month
ORDER BY year_month;


WITH mechanic_stats AS (
    SELECT
        mechanic_name,
        COUNT(*) AS total_orders,
        SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_orders,
        SUM(CASE WHEN status = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled_orders,
        SUM(CASE WHEN status = 'Completed' THEN order_total_idr ELSE 0 END) AS revenue_idr,
        SUM(CASE WHEN status = 'Completed' THEN total_part_gross_profit_idr ELSE 0 END) AS part_profit_idr,
        ROUND(
            AVG(CASE WHEN status = 'Completed' AND duration_min > 0 THEN duration_min END),
            1
        ) AS avg_duration_min
    FROM vw_order_summary
    GROUP BY mechanic_name
)
SELECT
    mechanic_name,
    total_orders,
    completed_orders,
    cancelled_orders,
    ROUND(cancelled_orders * 100.0 / NULLIF(total_orders, 0), 1) AS cancel_rate_pct,
    revenue_idr,
    part_profit_idr,
    ROUND(revenue_idr * 100.0 / NULLIF(SUM(revenue_idr) OVER (), 0), 1) AS revenue_share_pct,
    avg_duration_min
FROM mechanic_stats
ORDER BY revenue_idr DESC;


SELECT
    service_type,
    COUNT(*) AS total_orders,
    SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_orders,
    SUM(CASE WHEN status = 'Completed' THEN labor_fee_idr ELSE 0 END) AS labor_revenue_idr,
    SUM(CASE WHEN status = 'Completed' THEN order_total_idr ELSE 0 END) AS total_revenue_idr,
    ROUND(
        AVG(CASE WHEN status = 'Completed' AND duration_min > 0 THEN duration_min END),
        1
    ) AS avg_duration_min
FROM vw_order_summary
GROUP BY service_type
ORDER BY total_revenue_idr DESC;


SELECT
    p.sku,
    p.part_name,
    p.category,
    SUM(f.qty) AS qty_sold,
    SUM(f.part_revenue_idr) AS part_revenue_idr,
    SUM(f.part_cost_idr) AS part_cost_idr,
    SUM(f.part_gross_profit_idr) AS part_gross_profit_idr,
    ROUND(
        SUM(f.part_gross_profit_idr) * 100.0 / NULLIF(SUM(f.part_revenue_idr), 0),
        1
    ) AS gross_margin_pct,
    p.lead_time_days,
    p.opening_stock,
    p.reorder_point
FROM fact_service_items f
JOIN dim_parts p ON f.part_sku = p.sku
WHERE f.status = 'Completed'
GROUP BY
    p.sku, p.part_name, p.category,
    p.lead_time_days, p.opening_stock, p.reorder_point
ORDER BY part_gross_profit_idr DESC;



SELECT
    reject_reason,
    COUNT(*) AS rejected_rows
FROM etl_quarantine_logs
GROUP BY reject_reason
ORDER BY rejected_rows DESC;