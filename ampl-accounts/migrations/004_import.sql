CREATE TABLE IF NOT EXISTS mis_batch(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL,account_id INTEGER NOT NULL,
 maker TEXT NOT NULL REFERENCES staff(name), source TEXT NOT NULL CHECK(source IN ('bank','zoho')),
 digest TEXT NOT NULL, original BLOB NOT NULL, filename TEXT NOT NULL, payload TEXT NOT NULL,
 opening INTEGER NOT NULL,closing INTEGER,computed INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('draft','committed','verified','cancelled')),
 verifier TEXT REFERENCES staff(name),evidence TEXT,verified_opening INTEGER,verified_closing INTEGER,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,verified_at TEXT,checkpoint TEXT,
 UNIQUE(entity,id),UNIQUE(entity,id,account_id),
 FOREIGN KEY(entity,account_id) REFERENCES mis_account(entity,id),
 CHECK(verifier IS NULL OR verifier <> maker)
);
CREATE UNIQUE INDEX IF NOT EXISTS batch_identity ON mis_batch(entity,account_id,source,digest) WHERE status!='cancelled';
CREATE TABLE IF NOT EXISTS mis_tx(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL, account_id INTEGER NOT NULL,
 batch_id INTEGER NOT NULL, source_row INTEGER NOT NULL,
 day TEXT NOT NULL, fy INTEGER NOT NULL, month TEXT NOT NULL, quarter INTEGER CHECK(quarter BETWEEN 1 AND 4),
 narration TEXT NOT NULL,ref TEXT NOT NULL, currency TEXT NOT NULL, ledger TEXT NOT NULL,
 debit INTEGER NOT NULL CHECK(typeof(debit)='integer' AND debit>=0),
 credit INTEGER NOT NULL CHECK(typeof(credit)='integer' AND credit>=0),
 balance INTEGER NOT NULL CHECK(typeof(balance)='integer'),
 maker TEXT NOT NULL REFERENCES staff(name),reconciled INTEGER NOT NULL DEFAULT 0 CHECK(reconciled IN (0,1)),
 status TEXT NOT NULL DEFAULT 'review' CHECK(status IN ('review','classified')),
 category TEXT,subcategory TEXT,purpose TEXT,cleaned TEXT,reason TEXT,rule_id INTEGER,
 raw TEXT NOT NULL,fingerprint TEXT NOT NULL,source TEXT NOT NULL,
 CHECK((debit>0)!=(credit>0)),UNIQUE(entity,id),UNIQUE(batch_id,source_row),
 FOREIGN KEY(entity,batch_id,account_id) REFERENCES mis_batch(entity,id,account_id),
 FOREIGN KEY(entity,account_id) REFERENCES mis_account(entity,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS tx_identity ON mis_tx(entity,account_id,source,ref) WHERE ref!='';
CREATE INDEX IF NOT EXISTS tx_duplicate ON mis_tx(entity,account_id,fingerprint);
CREATE INDEX IF NOT EXISTS tx_period ON mis_tx(entity,day,account_id,status);
CREATE TABLE IF NOT EXISTS mis_sync(
 entity TEXT NOT NULL, account_id INTEGER NOT NULL, checkpoint TEXT NOT NULL, batch_id INTEGER NOT NULL,
 PRIMARY KEY(entity,account_id),FOREIGN KEY(entity,batch_id,account_id) REFERENCES mis_batch(entity,id,account_id)
);
CREATE TRIGGER IF NOT EXISTS batch_no_edit BEFORE UPDATE OF original,filename,payload,opening,closing,computed,source,digest,entity,account_id,maker,checkpoint ON mis_batch
BEGIN SELECT RAISE(ABORT,'Immutable statement'); END;
CREATE TRIGGER IF NOT EXISTS batch_no_delete BEFORE DELETE ON mis_batch
BEGIN SELECT RAISE(ABORT,'Immutable statement'); END;
CREATE TRIGGER IF NOT EXISTS tx_no_edit BEFORE UPDATE OF entity,account_id,batch_id,source_row,day,fy,month,quarter,narration,ref,currency,ledger,debit,credit,balance,maker,raw,fingerprint,source ON mis_tx
BEGIN SELECT RAISE(ABORT,'Immutable transaction'); END;
CREATE TRIGGER IF NOT EXISTS tx_no_delete BEFORE DELETE ON mis_tx
BEGIN SELECT RAISE(ABORT,'Immutable transaction'); END;
