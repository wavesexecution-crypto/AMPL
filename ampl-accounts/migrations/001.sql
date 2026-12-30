BEGIN;
CREATE TABLE entity(id TEXT PRIMARY KEY);
CREATE TABLE staff(name TEXT PRIMARY KEY,role TEXT,password TEXT);
CREATE TABLE grants(user TEXT REFERENCES staff,entity TEXT REFERENCES entity,module TEXT,action TEXT,PRIMARY KEY(user,entity,module,action));
CREATE TABLE locks(entity TEXT REFERENCES entity,month TEXT,PRIMARY KEY(entity,month));
CREATE TABLE item(id INTEGER PRIMARY KEY,entity TEXT REFERENCES entity,kind INTEGER,ref TEXT,title TEXT,day TEXT,due TEXT,owner TEXT REFERENCES staff,maker TEXT REFERENCES staff,state TEXT,amount INTEGER CHECK(typeof(amount)='integer'),details TEXT,version INTEGER DEFAULT 1,parent INTEGER,UNIQUE(entity,kind,ref),UNIQUE(entity,id),FOREIGN KEY(entity,parent) REFERENCES item(entity,id));
CREATE INDEX period ON item(entity,day,kind);
CREATE TABLE settlement(entity TEXT,id INTEGER,reference TEXT,value INTEGER CHECK(value>0),day TEXT,PRIMARY KEY(entity,reference),FOREIGN KEY(entity,id) REFERENCES item(entity,id));
CREATE TABLE attachment(entity TEXT,id INTEGER,v INTEGER,name TEXT,body BLOB,PRIMARY KEY(entity,id,v),FOREIGN KEY(entity,id) REFERENCES item(entity,id));
CREATE TABLE event(seq INTEGER PRIMARY KEY,stamp TEXT DEFAULT CURRENT_TIMESTAMP,user TEXT,entity TEXT,id INTEGER,action TEXT,snapshot TEXT,FOREIGN KEY(entity,id) REFERENCES item(entity,id));
CREATE INDEX history ON event(entity,id,seq);
PRAGMA user_version=1;
COMMIT;

