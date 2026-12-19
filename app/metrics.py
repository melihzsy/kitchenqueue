"""Prometheus metrics exposed on /metrics.

Two groups:
  * generic HTTP metrics (request count and latency per endpoint), filled by a middleware;
  * business metrics that describe the kitchen (orders, statuses, preparation time).
"""

from prometheus_client import Counter, Gauge, Histogram

# --- HTTP metrics -----------------------------------------------------------
HTTP_REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests handled, by method, route template and status code.",
    ["method", "path", "status"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Time spent handling an HTTP request.",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5),
)

# --- Business metrics -------------------------------------------------------
ORDERS_CREATED = Counter("orders_created_total", "Orders accepted by the kitchen.")
ORDER_ITEMS = Counter("order_items_total", "Menu items ordered.", ["item"])
ORDERS_CURRENT = Gauge("orders_current", "Orders currently in each status.", ["status"])
ORDER_STATUS_TRANSITIONS = Counter(
    "order_status_transitions_total", "Successful status changes.", ["from_status", "to_status"]
)
ORDER_INVALID_TRANSITIONS = Counter(
    "order_invalid_transitions_total", "Rejected status changes (e.g. served -> preparing)."
)
ORDER_PREP_SECONDS = Histogram(
    "order_prep_seconds",
    "Time from 'received' to 'ready' for an order.",
    buckets=(5, 10, 20, 30, 45, 60, 90, 120, 300),
)
ORDERS_FAILED = Counter("orders_failed_total", "Orders rejected because of a kitchen system failure.")
