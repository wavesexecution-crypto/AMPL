CREATE TABLE mis_reference(
 id INTEGER PRIMARY KEY,entity TEXT NOT NULL REFERENCES entity(id),fy INTEGER NOT NULL,quarter INTEGER NOT NULL,
 evidence TEXT NOT NULL,payload TEXT NOT NULL,checker TEXT NOT NULL REFERENCES staff(name),created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX reference_scope ON mis_reference(entity,fy,quarter,id);
CREATE TRIGGER reference_immutable BEFORE UPDATE ON mis_reference BEGIN SELECT RAISE(ABORT,'Frozen reference'); END;
CREATE TRIGGER reference_retain BEFORE DELETE ON mis_reference BEGIN SELECT RAISE(ABORT,'Frozen reference'); END;
