ALTER TABLE mis_tx ADD COLUMN rejected INTEGER NOT NULL DEFAULT 0 CHECK(rejected IN (0,1) AND NOT(rejected AND reconciled));
DROP INDEX IF EXISTS tx_identity;
CREATE UNIQUE INDEX tx_identity ON mis_tx(entity,account_id,source,ref) WHERE ref!='' AND rejected=0;
CREATE INDEX tx_overlap ON mis_tx(entity,account_id,day,debit,credit);
CREATE TRIGGER IF NOT EXISTS no_restore_rejected BEFORE UPDATE OF rejected ON mis_tx WHEN OLD.rejected=1
BEGIN SELECT RAISE(ABORT,'Rejected evidence is final'); END;
