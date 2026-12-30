CREATE TABLE mis_snapshot(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL REFERENCES entity(id),fy INTEGER NOT NULL,quarter INTEGER NOT NULL CHECK(quarter BETWEEN 1 AND 4),
 version INTEGER NOT NULL, payload TEXT NOT NULL,maker TEXT NOT NULL REFERENCES staff(name),
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(entity,fy,quarter,version)
);
CREATE INDEX mis_report_filter ON mis_tx(entity,day,account_id,status);
CREATE TRIGGER snapshot_no_update BEFORE UPDATE ON mis_snapshot BEGIN SELECT RAISE(ABORT,'Frozen report'); END;
CREATE TRIGGER snapshot_no_delete BEFORE DELETE ON mis_snapshot BEGIN SELECT RAISE(ABORT,'Frozen report'); END;
CREATE TRIGGER event_no_update BEFORE UPDATE ON event BEGIN SELECT RAISE(ABORT,'Frozen history'); END;
CREATE TRIGGER event_no_delete BEFORE DELETE ON event BEGIN SELECT RAISE(ABORT,'Frozen history'); END;
INSERT OR IGNORE INTO grants(user,entity,module,action)
 SELECT a.user,a.entity,'1','summary' FROM grants a JOIN staff s ON a.user=s.name WHERE a.module='0' AND a.action='consolidate' AND s.role='Management';
