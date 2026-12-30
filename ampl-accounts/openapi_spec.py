"""Generate a route-level OpenAPI inventory from the registered Accounts application."""

import json, re
from pathlib import Path
from app import app

schema = {
    "openapi": "3.0.3",
    "info": {
        "title": "AMPL Accounts · local provisional contract",
        "version": "1.0.0",
        "description": "Route inventory. See API.md, RULES.md, BANK.md and MODULES.md for field constraints and examples.",
    },
    "paths": {},
    "components": {
        "securitySchemes": {
            "session": {"type": "apiKey", "in": "cookie", "name": "session"}
        }
    },
    "security": [{"session": []}],
}
for route in app.url_map.iter_rules():
    if not route.rule.startswith("/api/"):
        continue
    path = re.sub(r"<(?:int:)?(\w+)>", r"{\1}", route.rule)
    for method in sorted(route.methods - {"OPTIONS", "HEAD"}):
        params = [
            {
                "name": k,
                "in": "path",
                "required": True,
                "schema": {
                    "type": "integer" if "<int:" + k + ">" in route.rule else "string"
                },
            }
            for k in sorted(route.arguments)
        ]
        if path != "/api/session":
            params.append(
                {
                    "name": "e",
                    "in": "query",
                    "required": True,
                    "schema": {"type": "string"},
                }
            )
        if method != "GET":
            params.append(
                {
                    "name": "X-CSRF-Token",
                    "in": "header",
                    "required": True,
                    "schema": {"type": "string"},
                }
            )
        op = {
            "summary": route.endpoint.replace("_", " "),
            "parameters": params,
            "responses": {
                "2XX": {"description": "Success, JSON or requested file"},
                "default": {"description": "Request refused or validation failed"},
            },
        }
        if method != "GET":
            media = ["application/json"]
            if path.endswith(("/imports/preview", "/attachments")):
                media = ["multipart/form-data"]
            if path.endswith("/rules/import"):
                media.append("multipart/form-data")
            op["requestBody"] = {
                "content": {m: {"schema": {"type": "object"}} for m in media}
            }
        schema["paths"].setdefault(path, {})[method.lower()] = op
if __name__ == "__main__":
    Path(__file__).with_name("openapi.json").write_text(
        json.dumps(schema, indent=2), encoding="utf8"
    )
    print(
        len(schema["paths"]),
        "paths",
        sum(map(len, schema["paths"].values())),
        "operations",
    )
