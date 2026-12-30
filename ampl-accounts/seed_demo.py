"""Create a new isolated disposable demo database. Never opens the normal Accounts DB."""

from pathlib import Path
import argparse
import tempfile
import app


def seed(target):
    if target.exists():
        raise ValueError("Choose an unused directory")
    target.mkdir(parents=True)
    app.folder = target
    app.init()
    db = app.connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        for i, entity in enumerate(
            ["Atlas Demo", "Birch Demo", "Cedar Demo", "Dune Demo"]
        ):
            db.execute("insert or ignore into entity values(?)", (entity,))
            if i >= 2:
                db.execute(
                    """insert into grants(user,entity,module,action)
                select user,?,module,action from grants where entity='Birch Demo'""",
                    (entity,),
                )
                db.execute(
                    "insert into accounts_wall values(?,?,'Accounts','Local demo')",
                    (entity, entity),
                )
                db.execute(
                    "insert into accounts_access select user,?,'accounts' from accounts_access where entity='Birch Demo'",
                    (entity,),
                )
            for n in range(3):
                db.execute(
                    """insert into mis_account(entity,provider,suffix,name,ledger,maker,approved_by,active)
                values(?,?,?,?,?,'Aisha','Dev',1)""",
                    (
                        entity,
                        "Synthetic provider",
                        str(100 * i + n + 1).zfill(4),
                        f"Demo wallet {n+1}",
                        f"Demo ledger {n+1}",
                    ),
                )
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "sandbox"
        seed(target)
        db = app.connect()
        print(
            "Synthetic entities and wallets",
            tuple(
                db.execute(
                    "select count(distinct entity),count(*) from mis_account"
                ).fetchone()
            ),
        )
        db.close()
        if args.serve:
            print(
                "Disposable demo on port 5190. Local profiles in",
                target / "demo-login.txt",
            )
            app.app.run(host="127.0.0.1", port=5190, debug=False, use_reloader=False)
