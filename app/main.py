"""KitchenQueue - a small restaurant kitchen order-tracking API.

A waiter creates an order for a table, the kitchen moves it through
received -> preparing -> ready -> served (or cancels it), and the service
records how long each order took. Built for the ESOF401 "Deploy and Observe"
assignment: the interesting parts are the logs, metrics and the deployment
around it, so the business logic is intentionally small and kept in memory.
"""

import asyncio
import os
import random
import time
from datetime import datetime, timezone
from enum import Enum
from itertools import count

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from app import metrics
from app.logging_config import setup_logging

log = setup_logging()

# Simulated problems, configurable so tests can switch them off.
FAILURE_RATE = float(os.getenv("FAILURE_RATE", "0.05"))  # chance that the kitchen printer "fails"
SLOW_MIN_SECONDS = float(os.getenv("SLOW_MIN_SECONDS", "0.8"))  # supplier stock check duration
SLOW_MAX_SECONDS = float(os.getenv("SLOW_MAX_SECONDS", "1.8"))
APP_VERSION = os.getenv("APP_VERSION", "dev")


class OrderStatus(str, Enum):
    RECEIVED = "received"
    PREPARING = "preparing"
    READY = "ready"
    SERVED = "served"
    CANCELLED = "cancelled"


# Which status may follow which. Anything else is rejected with 409.
ALLOWED_TRANSITIONS = {
    OrderStatus.RECEIVED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.READY, OrderStatus.CANCELLED},
    OrderStatus.READY: {OrderStatus.SERVED},
    OrderStatus.SERVED: set(),
    OrderStatus.CANCELLED: set(),
}

# "needs_stock_check" items ask an (imaginary) supplier system before the order
# is accepted. That call is slow, which gives us realistic slow requests.
MENU = {
    "lentil_soup": {"price": 90, "needs_stock_check": False},
    "adana_kebab": {"price": 340, "needs_stock_check": False},
    "chicken_wrap": {"price": 210, "needs_stock_check": False},
    "lamb_tandir": {"price": 520, "needs_stock_check": True},
    "baklava": {"price": 160, "needs_stock_check": False},
    "ayran": {"price": 45, "needs_stock_check": False},
}


class OrderCreate(BaseModel):
    table: int = Field(ge=1, le=50, description="Table number")
    items: list[str] = Field(min_length=1, max_length=20, description="Menu item keys")


class StatusUpdate(BaseModel):
    status: OrderStatus


app = FastAPI(title="KitchenQueue", version=APP_VERSION, description="Restaurant kitchen order queue")

orders: dict[int, dict] = {}
_order_ids = count(1)
_started_at = time.time()

for _status in OrderStatus:
    metrics.ORDERS_CURRENT.labels(status=_status.value).set(0)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    """Measure every request: count, latency and one structured access log line."""
    start = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start

    # Use the route template (/orders/{order_id}/status), not the real URL,
    # so that every order id does not become a separate time series.
    route = request.scope.get("route")
    path = route.path if route is not None else "unmatched"

    metrics.HTTP_REQUESTS.labels(request.method, path, str(response.status_code)).inc()
    metrics.HTTP_LATENCY.labels(request.method, path).observe(duration)

    if path not in ("/metrics", "/health"):  # keep scrape/health noise out of the logs
        log.info(
            "request handled",
            extra={
                "fields": {
                    "event": "http_request",
                    "method": request.method,
                    "path": path,
                    "status": response.status_code,
                    "duration_ms": round(duration * 1000, 1),
                }
            },
        )
    return response


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "kitchenqueue",
        "version": APP_VERSION,
        "uptime_seconds": round(time.time() - _started_at, 1),
        "orders_in_memory": len(orders),
    }


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/orders", status_code=201)
async def create_order(body: OrderCreate):
    unknown = [item for item in body.items if item not in MENU]
    if unknown:
        log.warning(
            "order rejected: unknown menu item",
            extra={"fields": {"event": "unknown_menu_item", "table": body.table, "items": unknown}},
        )
        raise HTTPException(status_code=422, detail={"unknown_items": unknown, "menu": sorted(MENU)})

    if any(MENU[item]["needs_stock_check"] for item in body.items):
        delay = random.uniform(SLOW_MIN_SECONDS, SLOW_MAX_SECONDS)
        log.info(
            "checking stock with supplier",
            extra={"fields": {"event": "supplier_stock_check", "table": body.table, "delay_s": round(delay, 2)}},
        )
        await asyncio.sleep(delay)

    if random.random() < FAILURE_RATE:
        metrics.ORDERS_FAILED.inc()
        log.error(
            "kitchen printer did not respond, order could not be sent to the kitchen",
            extra={"fields": {"event": "kitchen_printer_error", "table": body.table, "items": body.items}},
        )
        raise HTTPException(status_code=503, detail="Kitchen printer unavailable, please retry")

    order_id = next(_order_ids)
    order = {
        "id": order_id,
        "table": body.table,
        "items": body.items,
        "total_price": sum(MENU[item]["price"] for item in body.items),
        "status": OrderStatus.RECEIVED.value,
        "created_at": _now(),
        "updated_at": _now(),
        "prep_seconds": None,
        "_received_monotonic": time.monotonic(),
    }
    orders[order_id] = order

    metrics.ORDERS_CREATED.inc()
    metrics.ORDERS_CURRENT.labels(status=OrderStatus.RECEIVED.value).inc()
    for item in body.items:
        metrics.ORDER_ITEMS.labels(item=item).inc()

    log.info(
        "order created",
        extra={
            "fields": {
                "event": "order_created",
                "order_id": order_id,
                "table": body.table,
                "item_count": len(body.items),
                "total_price": order["total_price"],
            }
        },
    )
    return _public(order)


@app.get("/orders")
def list_orders(status: OrderStatus | None = None):
    result = [_public(o) for o in orders.values() if status is None or o["status"] == status.value]
    return {"count": len(result), "orders": result}


@app.patch("/orders/{order_id}/status")
def update_status(order_id: int, body: StatusUpdate):
    order = orders.get(order_id)
    if order is None:
        log.error(
            "status update for an order that does not exist",
            extra={"fields": {"event": "order_not_found", "order_id": order_id}},
        )
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")

    current = OrderStatus(order["status"])
    new = body.status
    if new not in ALLOWED_TRANSITIONS[current]:
        metrics.ORDER_INVALID_TRANSITIONS.inc()
        log.warning(
            "invalid status transition rejected",
            extra={
                "fields": {
                    "event": "invalid_transition",
                    "order_id": order_id,
                    "from": current.value,
                    "to": new.value,
                }
            },
        )
        raise HTTPException(
            status_code=409,
            detail=f"Cannot change status from '{current.value}' to '{new.value}'",
        )

    order["status"] = new.value
    order["updated_at"] = _now()
    metrics.ORDERS_CURRENT.labels(status=current.value).dec()
    metrics.ORDERS_CURRENT.labels(status=new.value).inc()
    metrics.ORDER_STATUS_TRANSITIONS.labels(current.value, new.value).inc()

    fields = {"event": "status_changed", "order_id": order_id, "from": current.value, "to": new.value}
    if new == OrderStatus.READY:
        prep = time.monotonic() - order["_received_monotonic"]
        order["prep_seconds"] = round(prep, 1)
        metrics.ORDER_PREP_SECONDS.observe(prep)
        fields["prep_seconds"] = order["prep_seconds"]
    log.info("order status changed", extra={"fields": fields})

    return _public(order)


def _public(order: dict) -> dict:
    """Hide internal fields (those starting with '_') from API responses."""
    return {k: v for k, v in order.items() if not k.startswith("_")}
