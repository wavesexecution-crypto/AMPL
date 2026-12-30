-- Each existing entity ID becomes an isolated Accounts workspace.
-- Different departments or verticals use different workspace IDs, even in one legal company.
CREATE TABLE accounts_wall(
 entity TEXT PRIMARY KEY REFERENCES entity(id),company TEXT NOT NULL,department TEXT NOT NULL,vertical TEXT NOT NULL,
 UNIQUE(company,department,vertical)
);
CREATE TABLE accounts_access(
 user TEXT NOT NULL REFERENCES staff(name), entity TEXT NOT NULL REFERENCES accounts_wall(entity),
 application TEXT NOT NULL CHECK(application='accounts'),
 PRIMARY KEY(user,entity,application)
);
INSERT INTO accounts_wall SELECT id,id,'Accounts','Local demo' FROM entity WHERE id IN ('Atlas Demo','Birch Demo');
INSERT INTO accounts_access SELECT a.user,a.entity,'accounts' FROM grants a JOIN accounts_wall w ON w.entity=a.entity
 WHERE a.module='0' AND a.action='read' AND a.user IN ('Aisha','Dev','Mira','Sam');
CREATE TRIGGER wall_identity BEFORE UPDATE ON accounts_wall BEGIN SELECT RAISE(ABORT,'Create a separate workspace instead'); END;
