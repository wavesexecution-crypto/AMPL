CREATE SCHEMA ampl_compliance;
CREATE TABLE ampl_compliance.templates (
  template_id int PRIMARY KEY,
  source jsonb NOT NULL,
  base_due date
);
CREATE TABLE ampl_compliance.cycles (
  cycle int PRIMARY KEY CHECK (cycle>=2026),
  tasks jsonb NOT NULL CHECK(jsonb_typeof(tasks)='array'),
  revision bigint NOT NULL DEFAULT 1,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE FUNCTION ampl_compliance.fresh_tasks(y int) RETURNS jsonb LANGUAGE sql STABLE AS $$
 SELECT jsonb_agg(source || jsonb_build_object(
   'id', 'ampl-fy'||right(y::text,2)||'-'||right((y+1)::text,2)||'-'||template_id,
   'taken',false,'done',false,
   'due',coalesce(to_char(base_due + make_interval(years=>y-2026),'YYYY-MM-DD'),''),
   'period',CASE WHEN source->>'period' LIKE 'FY %' THEN 'FY '||y||'-'||right((y+1)::text,2)
     ELSE replace(replace(source->>'period','2027',(y+1)::text),'2026',y::text) END,
   'trigger',replace(replace(source->>'trigger','2027',(y+1)::text),'2026',y::text)
 ) ORDER BY template_id) FROM ampl_compliance.templates
$$;
CREATE VIEW ampl_compliance.current_calendar AS
 WITH clock AS (SELECT extract(year FROM now() AT TIME ZONE 'Asia/Kolkata')::int AS y)
 SELECT y AS cycle,coalesce(c.tasks,ampl_compliance.fresh_tasks(y)) AS tasks,
 coalesce(c.revision,0) AS revision FROM clock LEFT JOIN ampl_compliance.cycles c ON c.cycle=y;
