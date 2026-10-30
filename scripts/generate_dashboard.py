import base64
import json
import os
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen


DASHBOARD_UID = "items-service"
DATASOURCE = {"type": "prometheus", "uid": "prometheus"}
REQUESTS = "http_server_requests_seconds_count"
BUCKETS = "http_server_requests_seconds_bucket"
RANGE = "[$__rate_interval]"


def request_json(request, service):
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        error.close()
        raise ValueError(f"{service} returned HTTP {error.code}") from error
    except OSError as error:
        raise ValueError(f"Could not reach {service}") from error
    except ValueError as error:
        raise ValueError(f"{service} returned invalid JSON") from error


def parse_handlers(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("/handlers must return a nonempty array")

    handlers = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("/handlers entries must be objects")
        method = row.get("method")
        path = row.get("path")
        if not isinstance(method, str) or not re.fullmatch(r"[A-Z]+", method):
            raise ValueError("/handlers contains an invalid method")
        if not isinstance(path, str) or not path.startswith("/") or re.search(r"[\x00-\x1f\x7f]", path):
            raise ValueError("/handlers contains an invalid path")
        handlers.add((method, path))

    if len(handlers) != len(rows):
        raise ValueError("/handlers contains duplicate method and path pairs")
    return sorted(handlers, key=lambda handler: (handler[1], handler[0]))


def variable(name, label):
    query = f'label_values({REQUESTS}{{job="items-service"}}, {name})'
    return {
        "name": name,
        "label": label,
        "type": "query",
        "datasource": DATASOURCE,
        "definition": query,
        "query": {"query": query, "refId": name},
        "refresh": 2,
        "multi": True,
        "includeAll": True,
        "allValue": ".*",
        "current": {"text": "All", "value": "$__all"},
    }


def panel(panel_id, row, column, title, unit, queries):
    return {
        "id": panel_id,
        "type": "timeseries",
        "title": title,
        "datasource": DATASOURCE,
        "gridPos": {"x": 8 * column, "y": 8 * row, "w": 8, "h": 8},
        "fieldConfig": {"defaults": {"unit": unit, "min": 0}, "overrides": []},
        "targets": [
            {"refId": ref, "expr": expression, "legendFormat": legend, "range": True, "instant": False}
            for ref, (expression, legend) in zip("ABC", queries)
        ],
    }


def handler_panels(method, path, row):
    selector = (
        f'job="items-service",method={json.dumps(method)},uri={json.dumps(path, ensure_ascii=False)},'
        'datacenter=~"$datacenter",pod_id=~"$pod_id"'
    )
    count = f"{REQUESTS}{{{selector}}}{RANGE}"
    buckets = f"{BUCKETS}{{{selector}}}{RANGE}"
    errors = f'{REQUESTS}{{{selector},status=~"[45].."}}{RANGE}'
    label = f"{method} {path}"
    return [
        panel(3 * row + 1, row, 0, f"{label} · Latency", "s", [
            (f"histogram_quantile({percentile / 100}, sum by (le) (rate({buckets})))", f"p{percentile}")
            for percentile in (50, 95, 99)
        ]),
        panel(3 * row + 2, row, 1, f"{label} · RPS", "reqps", [
            (f"sum(rate({count}))", "Requests/s"),
        ]),
        panel(3 * row + 3, row, 2, f"{label} · Errors per window", "none", [
            (f"sum by (status) (increase({errors}))", "{{status}}"),
        ]),
    ]


def build_dashboard(handlers):
    return {
        "uid": DASHBOARD_UID,
        "title": "Items Service",
        "editable": False,
        "schemaVersion": 41,
        "refresh": "5s",
        "time": {"from": "now-5m", "to": "now"},
        "templating": {"list": [variable("datacenter", "Datacenter"), variable("pod_id", "Pod")]},
        "panels": [
            chart
            for row, (method, path) in enumerate(handlers)
            for chart in handler_panels(method, path, row)
        ],
    }


def main():
    try:
        handlers_url = os.environ["HANDLERS_URL"]
        grafana_url = os.environ["GRAFANA_URL"].rstrip("/")
        username = os.environ["GRAFANA_ADMIN_USER"]
        password = os.environ["GRAFANA_ADMIN_PASSWORD"]
        if not username or not password:
            raise ValueError("Grafana credentials must be set")

        handlers = parse_handlers(request_json(Request(handlers_url), "/handlers"))
        credentials = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        payload = {"dashboard": build_dashboard(handlers), "overwrite": True}
        request = Request(
            f"{grafana_url}/api/dashboards/db",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Basic {credentials}"},
        )
        result = request_json(request, "Grafana")
        if not isinstance(result, dict) or result.get("status") != "success" or result.get("uid") != DASHBOARD_UID:
            raise ValueError("Grafana did not confirm the dashboard save")
    except KeyError as error:
        print(f"Missing environment variable {error.args[0]}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Dashboard generation failed: {error}", file=sys.stderr)
        return 1

    print(f"Saved dashboard {DASHBOARD_UID} for {len(handlers)} handlers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
