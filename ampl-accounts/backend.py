"""HTTP boundary and schema management for the local Accounts application."""

import sqlite3
from flask import g, request, session, abort
from werkzeug.exceptions import HTTPException, Conflict


def migrate(db, root):
    db.execute(
        "CREATE TABLE IF NOT EXISTS accounts_migrations (name TEXT PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
    )
    for path in sorted((root / "migrations").glob("*.sql")):
        if path.name[:3] in ("001", "002"):
            continue
        if db.execute(
            "SELECT 1 FROM accounts_migrations WHERE name=?", (path.name,)
        ).fetchone():
            continue
        sql = ""
        for char in path.read_text(encoding="utf-8-sig"):
            sql += char
            if char == ";" and sqlite3.complete_statement(sql):
                db.execute(sql)
                sql = ""
        if sql.strip() and any(
            not line.strip().startswith("--")
            for line in sql.splitlines()
            if line.strip()
        ):
            raise RuntimeError("Incomplete migration " + path.name)
        db.execute("INSERT INTO accounts_migrations(name) VALUES (?)", (path.name,))


def install(api):
    import mis_reports, mis_rules, mis_import, modules_api

    for module in (mis_reports, mis_rules, mis_import, modules_api):
        api.app.register_blueprint(module.bp)

    @api.app.get("/bank-mis")
    def bank_page():
        g.e = request.args.get("e", "")
        g.scope = [g.e]
        api.require(0)
        return mis_reports.page(api)

    @api.app.get("/api/session")
    def identity():
        rows = g.q(
            "SELECT entity,module,action FROM grants WHERE user=? order by entity,module,action",
            (g.u,),
        )
        return dict(user=g.u, csrf=session["token"], grants=[dict(r) for r in rows])

    @api.app.errorhandler(HTTPException)
    def http_error(err):
        if request.path.startswith("/api/"):
            return {
                "error": err.name,
                "message": err.description,
                "status": err.code,
            }, err.code
        return err

    @api.app.errorhandler(sqlite3.IntegrityError)
    def conflict(err):
        return http_error(Conflict("Duplicate or invalid linked record."))

    @api.app.errorhandler(ValueError)
    @api.app.errorhandler(OverflowError)
    def invalid(err):
        from werkzeug.exceptions import BadRequest

        return http_error(BadRequest("Invalid date, number or field value."))


def authorize(api):
    if not g.u:
        abort(401)
    if any(len(request.args.getlist(k)) != 1 for k in request.args):
        abort(400)
    if request.endpoint == "identity":
        return
    g.e = request.args.get("e", "")
    if not g.e:
        abort(400, "Supply an entity in ?e=")
    if g.e == "All":
        if request.endpoint not in ("mis_reports.summary", "mis_reports.transactions"):
            abort(403)
        g.scope = [
            r[0]
            for r in g.q(
                "SELECT entity FROM grants WHERE user=? and module=0 and action='consolidate' ORDER BY entity",
                (g.u,),
            )
        ]
        if not g.scope:
            abort(403)
        api.require(0, "consolidate")
    else:
        g.scope = [g.e]
    api.require(0)
    if request.blueprint in ("mis_import", "mis_rules", "mis_reports"):
        allowed = {"e"}
        if request.method in ("GET", "HEAD"):
            if request.blueprint == "mis_rules":
                allowed.update(("limit", "offset", "state"))
            if request.endpoint == "mis_import.batches":
                allowed.add("page")
            if request.endpoint in (
                "mis_reports.summary",
                "mis_reports.transactions",
                "mis_reports.export",
            ):
                allowed.update(
                    (
                        "entity",
                        "fy",
                        "month",
                        "quarter",
                        "account_id",
                        "category",
                        "subcategory",
                        "purpose",
                    )
                )
            if request.endpoint == "mis_reports.transactions":
                allowed.update(("page", "limit", "state"))
        if set(request.args) - allowed:
            abort(400, "Unexpected query")
    if request.is_json and not isinstance(request.get_json(), dict):
        abort(400)
