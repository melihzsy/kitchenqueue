import json
import sys

PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
_id = 0


def nid():
    global _id
    _id += 1
    return _id


def target(expr, legend="", ds=PROM, ref="A", **kw):
    t = {"datasource": ds, "expr": expr, "refId": ref, "legendFormat": legend}
    t.update(kw)
    return t


def stat(title, expr, x, y, unit="short", decimals=None, thresholds=None, desc=""):
    p = {
        "id": nid(), "type": "stat", "title": title, "description": desc, "datasource": PROM,
        "gridPos": {"x": x, "y": y, "w": 6, "h": 4},
        "targets": [target(expr, instant=True)],
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                    "colorMode": "background", "graphMode": "area", "textMode": "value"},
        "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": thresholds or [
            {"color": "green", "value": None}]}}, "overrides": []},
    }
    if decimals is not None:
        p["fieldConfig"]["defaults"]["decimals"] = decimals
    return p


def ts(title, targets, x, y, w=12, h=8, unit="short", stack=False, desc="", ds=PROM, draw="line"):
    return {
        "id": nid(), "type": "timeseries", "title": title, "description": desc, "datasource": ds,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                    "tooltip": {"mode": "multi", "sort": "desc"}},
        "fieldConfig": {"defaults": {"unit": unit, "custom": {
            "drawStyle": draw, "lineWidth": 2, "fillOpacity": 25 if stack else 10, "showPoints": "never",
            "stacking": {"mode": "normal" if stack else "none", "group": "A"}}}, "overrides": []},
    }


title = sys.argv[1] if len(sys.argv) > 1 else "KitchenQueue - Melih Özsoy (20222022377)"

panels = [
    stat("Orders created (last 15 min)", "sum(increase(orders_created_total[15m]))", 0, 0, decimals=0,
         desc="Orders accepted by the kitchen in the last 15 minutes."),
    stat("Orders waiting in kitchen", 'sum(orders_current{status=~"received|preparing"})', 6, 0, decimals=0,
         thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 6}, {"color": "red", "value": 10}],
         desc="received + preparing. Alert KitchenBacklogHigh fires above 10."),
    stat("Avg preparation time (5 min)", "sum(rate(order_prep_seconds_sum[5m])) / sum(rate(order_prep_seconds_count[5m]))",
         12, 0, unit="s", decimals=1, desc="Average time from 'received' to 'ready'."),
    stat("5xx error ratio (5 min)",
         'sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))', 18, 0,
         unit="percentunit", decimals=1,
         thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 0.05}, {"color": "red", "value": 0.1}]),

    ts("Request rate by endpoint",
       [target('sum by (method, path) (rate(http_requests_total{path!~"/metrics|/health"}[1m]))', "{{method}} {{path}}")],
       0, 4, unit="reqps", desc="Requests per second for each API route."),
    ts("Response time p50 / p95 by endpoint",
       [target('histogram_quantile(0.95, sum by (le, path) (rate(http_request_duration_seconds_bucket{path!~"/metrics|/health"}[1m])))', "p95 {{path}}"),
        target('histogram_quantile(0.50, sum by (le, path) (rate(http_request_duration_seconds_bucket{path!~"/metrics|/health"}[1m])))', "p50 {{path}}", ref="B")],
       12, 4, unit="s", desc="POST /orders gets slow when lamb_tandir triggers the supplier stock check."),

    ts("Orders by status", [target("sum by (status) (orders_current)", "{{status}}")], 0, 12, unit="short", stack=True),
    ts("Error responses by status code",
       [target('sum by (status, path) (rate(http_requests_total{status=~"4..|5.."}[1m]))', "{{status}} {{path}}")],
       12, 12, unit="reqps", desc="404 order not found, 409 invalid transition, 422 unknown item, 503 kitchen printer failure."),

    {
        "id": nid(), "type": "bargauge", "title": "Most ordered items (last 15 min)", "datasource": PROM,
        "gridPos": {"x": 0, "y": 20, "w": 8, "h": 8},
        "targets": [target("sort_desc(sum by (item) (increase(order_items_total[15m])))", "{{item}}", instant=True)],
        "options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                    "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}},
        "fieldConfig": {"defaults": {"unit": "short", "decimals": 0, "min": 0,
                                     "color": {"mode": "fixed", "fixedColor": "blue"}}, "overrides": []},
    },
    ts("Log lines by level (Loki)",
       [target('sum by (level) (count_over_time({service="kitchenqueue"} [1m]))', "{{level}}", ds=LOKI)],
       8, 20, w=16, ds=LOKI, stack=True, draw="bars",
       desc="Counted from the logs stored in Loki, not from Prometheus."),

    {
        "id": nid(), "type": "logs", "title": "Application logs (filter with the Level and Search variables above)",
        "datasource": LOKI, "gridPos": {"x": 0, "y": 28, "w": 24, "h": 12},
        "targets": [target('{service="kitchenqueue", level=~"$level"} |~ "(?i)$search"', ds=LOKI)],
        "options": {"showTime": True, "wrapLogMessage": True, "prettifyLogMessage": False,
                    "enableLogDetails": True, "sortOrder": "Descending", "dedupStrategy": "none"},
    },
]

dashboard = {
    "uid": "kitchenqueue",
    "title": title,
    "tags": ["kitchenqueue", "esof401"],
    "timezone": "browser",
    "editable": True,
    "refresh": "5s",
    "time": {"from": "now-15m", "to": "now"},
    "schemaVersion": 39,
    "templating": {"list": [
        {"name": "level", "label": "Level", "type": "custom", "query": "INFO,WARNING,ERROR",
         "multi": True, "includeAll": True, "allValue": ".*",
         "current": {"selected": True, "text": ["All"], "value": ["$__all"]},
         "options": []},
        {"name": "search", "label": "Search", "type": "textbox", "query": "",
         "current": {"text": "", "value": ""}},
    ]},
    "annotations": {"list": []},
    "panels": panels,
}

print(json.dumps(dashboard, indent=2))
