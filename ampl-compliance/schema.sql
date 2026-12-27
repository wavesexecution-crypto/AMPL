CREATE TABLE IF NOT EXISTS ampl_compliance.hosted_keys(name text PRIMARY KEY,value text NOT NULL);
CREATE TABLE IF NOT EXISTS ampl_compliance.hosted_sessions(digest text PRIMARY KEY,name text NOT NULL,label text NOT NULL,expires timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS ampl_compliance.hosted_employees(id text PRIMARY KEY,email text UNIQUE NOT NULL,label text NOT NULL,approved boolean NOT NULL DEFAULT false);
CREATE TABLE IF NOT EXISTS ampl_compliance.hosted_auth(id int PRIMARY KEY CHECK(id=1),password text,setup text,until_ts timestamptz,attempts int DEFAULT 0,blocked timestamptz);
CREATE TABLE IF NOT EXISTS ampl_compliance.hosted_otp(ticket text PRIMARY KEY,email text UNIQUE NOT NULL,label text NOT NULL,digest text NOT NULL,expires timestamptz,attempts int DEFAULT 0);
