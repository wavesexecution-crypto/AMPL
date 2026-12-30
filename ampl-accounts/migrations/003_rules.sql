CREATE TABLE IF NOT EXISTS mis_account(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL REFERENCES entity(id), provider TEXT NOT NULL COLLATE NOCASE,
 suffix TEXT NOT NULL CHECK(typeof(suffix)='text' AND suffix GLOB '[0-9][0-9][0-9][0-9]'),
 name TEXT NOT NULL COLLATE NOCASE, legacy TEXT COLLATE NOCASE, ledger TEXT NOT NULL,
 currency TEXT NOT NULL DEFAULT 'INR' CHECK(currency='INR'),active INTEGER NOT NULL DEFAULT 0 CHECK(active IN(0,1)),
 maker TEXT NOT NULL REFERENCES staff(name), approved_by TEXT REFERENCES staff(name),
 CHECK(approved_by!=maker), CHECK(active=0 OR approved_by IS NOT NULL),
 UNIQUE(entity,provider,suffix), UNIQUE(entity,name), UNIQUE(entity,id), UNIQUE(entity,legacy)
);
CREATE TABLE IF NOT EXISTS mis_rule(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL REFERENCES entity(id), account_id INTEGER,
 pattern TEXT NOT NULL, match TEXT NOT NULL CHECK(match IN('exact','prefix','contains')),
 direction TEXT NOT NULL CHECK(direction IN('debit','credit')), priority INTEGER NOT NULL DEFAULT 0,
 cleaned TEXT NOT NULL, category TEXT NOT NULL CHECK(category IN('expense','income','loan','other','void','transfer')),
 subcategory TEXT NOT NULL,purpose TEXT NOT NULL,employee TEXT,
 version INTEGER NOT NULL DEFAULT 1, previous INTEGER,
 state TEXT NOT NULL DEFAULT 'draft' CHECK(state IN('draft','active','inactive','superseded')),
 maker TEXT NOT NULL REFERENCES staff(name), approved_by TEXT REFERENCES staff(name),
 CHECK(approved_by!=maker),CHECK(state='draft' OR approved_by IS NOT NULL),
 UNIQUE(entity,id),UNIQUE(entity,previous),
 FOREIGN KEY(entity,previous) REFERENCES mis_rule(entity,id),
 FOREIGN KEY(entity,account_id) REFERENCES mis_account(entity,id)
);
CREATE INDEX IF NOT EXISTS rule_lookup ON mis_rule(entity,state,direction,account_id,priority);
CREATE TABLE IF NOT EXISTS mis_payroll(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL REFERENCES entity(id),employee TEXT NOT NULL,
 month TEXT NOT NULL,expected INTEGER NOT NULL CHECK(typeof(expected)='integer' AND expected>0),
 evidence TEXT NOT NULL,maker TEXT NOT NULL REFERENCES staff(name),approved_by TEXT REFERENCES staff(name),
 version INTEGER NOT NULL,active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1)),
 CHECK(approved_by!=maker), CHECK(active=0 OR approved_by IS NOT NULL),
 UNIQUE(entity,employee,month,version),UNIQUE(entity,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS payroll_lookup ON mis_payroll(entity,employee,month) WHERE active=1;
CREATE TABLE IF NOT EXISTS mis_review(
 entity TEXT NOT NULL, tx_id INTEGER NOT NULL, employee TEXT, payroll_id INTEGER,
 reason TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN('pending','submitted','resolved','automatic')),
 proposed TEXT, maker TEXT REFERENCES staff(name), approved_by TEXT REFERENCES staff(name), version INTEGER NOT NULL DEFAULT 1,
 CHECK(maker!=approved_by),
 PRIMARY KEY(entity,tx_id), FOREIGN KEY(entity,tx_id) REFERENCES mis_tx(entity,id),
 FOREIGN KEY(entity,payroll_id) REFERENCES mis_payroll(entity,id)
);
CREATE INDEX IF NOT EXISTS review_employee ON mis_review(entity,employee,state);
CREATE TABLE IF NOT EXISTS mis_decision(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL,tx_id INTEGER NOT NULL,actor TEXT NOT NULL REFERENCES staff(name),
 stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, action TEXT NOT NULL, payload TEXT NOT NULL,
 FOREIGN KEY(entity,tx_id) REFERENCES mis_tx(entity,id)
);
CREATE INDEX IF NOT EXISTS decisions_tx ON mis_decision(entity,tx_id,id);
CREATE TRIGGER IF NOT EXISTS mis_decision_immutable BEFORE UPDATE ON mis_decision BEGIN SELECT RAISE(ABORT,'Immutable decision'); END;
CREATE TRIGGER IF NOT EXISTS mis_decision_retain BEFORE DELETE ON mis_decision BEGIN SELECT RAISE(ABORT,'Immutable decision'); END;
