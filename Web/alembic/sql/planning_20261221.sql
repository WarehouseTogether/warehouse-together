CREATE TABLE wms.labour_teams (id text PRIMARY KEY, name text NOT NULL, active boolean NOT NULL DEFAULT true);
ALTER TABLE public."user" ADD team_id text REFERENCES wms.labour_teams, ADD contracted_weekly_hours numeric CHECK (contracted_weekly_hours BETWEEN 0 AND 168);
-- The preceding prototype revision already created the skill dictionary on upgraded sites.
CREATE TABLE IF NOT EXISTS wms.labour_skills (code text PRIMARY KEY, name text NOT NULL, requires_certification boolean NOT NULL DEFAULT false, sort_order integer NOT NULL DEFAULT 0);
ALTER TABLE wms.labour_skills ADD active boolean NOT NULL DEFAULT true;
CREATE TABLE wms.labour_skill_levels (level integer PRIMARY KEY CHECK(level > 0), label text NOT NULL, productivity_factor numeric NOT NULL CHECK(productivity_factor > 0));
INSERT INTO wms.labour_skill_levels VALUES (1,'Trainee',0.6),(2,'Competent',0.8),(3,'Experienced',0.9),(4,'Trainer',1);
CREATE TABLE wms.user_labour_skills (user_id integer REFERENCES public."user", skill_code text REFERENCES wms.labour_skills, level integer NOT NULL REFERENCES wms.labour_skill_levels, valid_until date, PRIMARY KEY(user_id,skill_code));
CREATE TABLE wms.order_types (code text PRIMARY KEY, name text NOT NULL, active boolean NOT NULL DEFAULT true);
INSERT INTO wms.order_types SELECT DISTINCT order_type,order_type,true FROM wms.orders WHERE btrim(order_type) <> '';
CREATE TABLE wms.labour_activities (code text PRIMARY KEY, name text NOT NULL, work_unit text NOT NULL, seconds_per_unit numeric CHECK(seconds_per_unit > 0), required_skill_code text REFERENCES wms.labour_skills, active boolean NOT NULL DEFAULT true);
-- Optional mapping from site-specific activities to WMS completion events.
ALTER TABLE wms.labour_activities ADD operation text CHECK(
 operation IS NULL OR (operation='PICK' AND work_unit='LINES') OR (operation='PACK' AND work_unit='CARTONS'));
INSERT INTO wms.labour_activities(code,name,work_unit,operation)
VALUES ('PICK','Picking','LINES','PICK'),('PACK','Packing','CARTONS','PACK');
CREATE TABLE wms.labour_workload_factors (order_type_code text REFERENCES wms.order_types, activity_code text REFERENCES wms.labour_activities, effective_from date NOT NULL, units_per_order numeric NOT NULL CHECK(units_per_order>=0), PRIMARY KEY(order_type_code,activity_code,effective_from));
CREATE TABLE wms.order_forecast (order_type_code text NOT NULL REFERENCES wms.order_types, planning_date date NOT NULL, hour_start_at timestamptz, expected_orders integer NOT NULL CHECK(expected_orders>=0));
CREATE UNIQUE INDEX order_forecast_day ON wms.order_forecast(order_type_code,planning_date) WHERE hour_start_at IS NULL;
CREATE UNIQUE INDEX order_forecast_hour ON wms.order_forecast(order_type_code,planning_date,hour_start_at) WHERE hour_start_at IS NOT NULL;
CREATE TABLE wms.labour_shifts (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, user_id integer NOT NULL REFERENCES public."user", starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
 status text NOT NULL CHECK(status IN ('PLANNED','CONFIRMED','CANCELLED')), CHECK(ends_at>starts_at),
 EXCLUDE USING gist (int8range(user_id,user_id,'[]') WITH &&,tstzrange(starts_at,ends_at) WITH &&) WHERE(status <> 'CANCELLED')
);
CREATE TABLE wms.labour_shift_blocks (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, shift_id bigint NOT NULL REFERENCES wms.labour_shifts, starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
 kind text NOT NULL CHECK(kind IN ('ACTIVITY','PAID_BREAK','UNPAID_BREAK')), activity_code text REFERENCES wms.labour_activities,
 CHECK((kind='ACTIVITY')=(activity_code IS NOT NULL)), CHECK(ends_at>starts_at),
 EXCLUDE USING gist (int8range(shift_id,shift_id,'[]') WITH &&,tstzrange(starts_at,ends_at) WITH &&)
);
CREATE FUNCTION wms.check_planning_block() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='labour_shift_blocks' THEN
  PERFORM 1 FROM wms.labour_shifts WHERE id=NEW.shift_id AND NEW.starts_at>=starts_at AND NEW.ends_at<=ends_at FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Assignment must fit inside its shift'; END IF;
 ELSIF EXISTS(SELECT FROM wms.labour_shift_blocks WHERE shift_id=NEW.id AND (starts_at<NEW.starts_at OR ends_at>NEW.ends_at)) THEN
  RAISE EXCEPTION 'Move the assignments inside the new shift times first';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER planning_block BEFORE INSERT OR UPDATE ON wms.labour_shift_blocks FOR EACH ROW EXECUTE FUNCTION wms.check_planning_block();
CREATE TRIGGER planning_shift BEFORE UPDATE ON wms.labour_shifts FOR EACH ROW EXECUTE FUNCTION wms.check_planning_block();
INSERT INTO wms.reason_code_types(code,description,active,updated_at) VALUES ('LABOUR_ABSENCE','Employee absence',true,now()) ON CONFLICT DO NOTHING;
INSERT INTO wms.reason_codes(code,description,active,updated_at) VALUES ('HOLIDAY','Holiday',true,now()),('SICKNESS','Sickness',true,now()),('OTHER_ABSENCE','Other absence',true,now()) ON CONFLICT DO NOTHING;
INSERT INTO wms.reason_code_type_links(reason_code,type_code,active,updated_at) SELECT code,'LABOUR_ABSENCE',true,now() FROM wms.reason_codes WHERE code IN ('HOLIDAY','SICKNESS','OTHER_ABSENCE') ON CONFLICT DO NOTHING;
CREATE TABLE wms.labour_absences (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,user_id integer NOT NULL REFERENCES public."user",starts_at timestamptz NOT NULL,ends_at timestamptz NOT NULL,
 reason_code text NOT NULL, type_code text GENERATED ALWAYS AS ('LABOUR_ABSENCE'::text) STORED,
 FOREIGN KEY(reason_code,type_code) REFERENCES wms.reason_code_type_links(reason_code,type_code),
 status text NOT NULL CHECK(status IN ('REQUESTED','APPROVED','CANCELLED')), CHECK(ends_at>starts_at)
);
CREATE TABLE wms.user_activity_log (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,occurred_at timestamptz NOT NULL DEFAULT now(),user_id integer REFERENCES public."user",
 activity_code text REFERENCES wms.labour_activities,event_type text NOT NULL,source_type text NOT NULL,source_id text NOT NULL,event_key text UNIQUE NOT NULL,
 quantity_delta numeric,standard_seconds_per_unit numeric,productivity_factor numeric,session_ref text,corrects_event_id bigint REFERENCES wms.user_activity_log
);
CREATE INDEX user_activity_log_time ON wms.user_activity_log(occurred_at,user_id);
CREATE FUNCTION wms.planning_factor(employee integer,skill text,day date) RETURNS numeric LANGUAGE sql STABLE AS $$
 SELECT CASE WHEN skill IS NULL THEN 1 ELSE (SELECT l.productivity_factor FROM wms.user_labour_skills u JOIN wms.labour_skill_levels l USING(level)
 WHERE u.user_id=employee AND u.skill_code=skill AND (u.valid_until IS NULL OR u.valid_until>=day)) END
$$;
CREATE FUNCTION wms.planning_credit(employee integer,activity text,event text,source text,ref text,qty numeric) RETURNS void LANGUAGE sql AS $$
 INSERT INTO wms.user_activity_log(user_id,activity_code,event_type,source_type,source_id,event_key,quantity_delta,standard_seconds_per_unit,productivity_factor)
 SELECT employee,code,event,source,ref,event||':'||ref,qty,seconds_per_unit,wms.planning_factor(employee,required_skill_code,current_date)
 FROM wms.labour_activities WHERE code=activity ON CONFLICT(event_key) DO NOTHING
$$;
CREATE FUNCTION wms.planning_actor() RETURNS integer LANGUAGE sql STABLE AS $$
 SELECT (nullif(current_setting('wms.audit_actor',true),'')::jsonb->>'user_id')::integer
$$;
CREATE FUNCTION wms.planning_performed_activity(employee integer,operation_code text) RETURNS text LANGUAGE sql STABLE AS $$
 WITH candidates AS (
 SELECT l.activity_code,1 priority FROM wms.user_activity_log l
 WHERE l.user_id=employee AND l.event_type='START' AND NOT EXISTS
 (SELECT FROM wms.user_activity_log stop WHERE stop.event_key='STOP:'||l.session_ref)
 UNION ALL
 SELECT b.activity_code,2 FROM wms.labour_shifts s JOIN wms.labour_shift_blocks b ON b.shift_id=s.id
 WHERE s.user_id=employee AND s.status<>'CANCELLED' AND b.starts_at<=now() AND b.ends_at>now()
 )
 SELECT coalesce((SELECT a.code FROM candidates c JOIN wms.labour_activities a ON a.code=c.activity_code
 WHERE a.operation=operation_code ORDER BY c.priority LIMIT 1),operation_code)
$$;
CREATE FUNCTION wms.planning_carton_closed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 PERFORM wms.planning_credit(wms.planning_actor(),wms.planning_performed_activity(wms.planning_actor(),'PACK'),'CARTON_CLOSED','container',NEW.id,1);
 RETURN NEW;
END $$;
CREATE TRIGGER planning_carton AFTER UPDATE OF packing_close ON wms.containers FOR EACH ROW
 WHEN ((OLD.packing_close IS NULL OR OLD.packing_close='null'::jsonb) AND NEW.packing_close->'request' IS NOT NULL)
 EXECUTE FUNCTION wms.planning_carton_closed();

CREATE FUNCTION wms.planning_pick_progress() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE employee integer; target numeric; picked numeric; contributors integer; credited_user integer;
BEGIN
 IF NOT EXISTS (SELECT FROM wms.task_header WHERE id=NEW.task_header_id AND upper(task_type)='PICK') THEN RETURN NEW; END IF;
 SELECT fulfilment_quantity INTO target FROM wms.orderlines WHERE id=NEW.orderline_id FOR UPDATE;
 employee := wms.planning_actor();
 INSERT INTO wms.user_activity_log(user_id,activity_code,event_type,source_type,source_id,event_key)
 VALUES(employee,'PICK','PICK_CONFIRMED','orderline',NEW.orderline_id,'PICK_STEP:'||NEW.id||':'||NEW.actual_quantity)
 ON CONFLICT DO NOTHING;
 SELECT sum(d.actual_quantity) INTO picked FROM wms.task_detail d JOIN wms.task_header h ON h.id=d.task_header_id WHERE d.orderline_id=NEW.orderline_id AND upper(h.task_type)='PICK';
 IF target>0 AND picked>=target THEN
  SELECT count(DISTINCT coalesce(user_id,-1)),min(user_id) INTO contributors,credited_user FROM wms.user_activity_log WHERE source_id=NEW.orderline_id AND event_type='PICK_CONFIRMED';
  IF contributors<>1 THEN credited_user:=NULL; END IF;
  PERFORM wms.planning_credit(credited_user,wms.planning_performed_activity(credited_user,'PICK'),'LINE_PICKED','orderline',NEW.orderline_id,1);
 END IF;
 RETURN NEW;
END $$;
CREATE INDEX planning_order_arrivals ON wms.orders(order_type,creation_date);
CREATE INDEX planning_log_source ON wms.user_activity_log(source_type,source_id);
CREATE TRIGGER planning_pick AFTER UPDATE OF actual_quantity ON wms.task_detail FOR EACH ROW
 WHEN(NEW.orderline_id IS NOT NULL AND NEW.actual_quantity>coalesce(OLD.actual_quantity,0)) EXECUTE FUNCTION wms.planning_pick_progress();

-- Use the database's warehouse timezone for all daily boundaries. Series of
-- instants span 23 or 25 actual hours when the local clock changes.
CREATE FUNCTION wms.planning_hours(day date) RETURNS SETOF timestamptz LANGUAGE sql STABLE AS $$
 SELECT generate_series(day::timestamptz,(day+1)::timestamptz-interval '1 hour',interval '1 hour')
$$;
-- Largest-remainder allocation preserves an integer daily total exactly.
-- Prefer the existing hourly mix, then the previous eight matching weekdays.
CREATE FUNCTION wms.planning_split(typ text,day date,total integer)
RETURNS TABLE(hour_at timestamptz,volume integer) LANGUAGE sql STABLE AS $$
 WITH profile AS (
 SELECT h,coalesce(f.expected_orders,0) saved,
 (SELECT count(*) FROM generate_series(1,8) w JOIN wms.orders o ON o.creation_date>=h-w*interval '7 days'
 AND o.creation_date<h-w*interval '7 days'+interval '1 hour' AND o.order_type=typ) historic
 FROM wms.planning_hours(day) h LEFT JOIN wms.order_forecast f ON f.order_type_code=typ AND f.planning_date=day AND f.hour_start_at=h
 ), weights AS (
 SELECT h,CASE WHEN sum(saved) OVER()>0 THEN saved WHEN sum(historic) OVER()>0 THEN historic ELSE 1 END w FROM profile
 ), shares AS (SELECT h,total*w::numeric/sum(w) OVER() n FROM weights)
 SELECT h,(floor(n)+CASE WHEN row_number() OVER(ORDER BY n-floor(n) DESC,h)<=total-sum(floor(n)) OVER() THEN 1 ELSE 0 END)::integer FROM shares ORDER BY h
$$;
CREATE FUNCTION wms.planning_save_forecast(typ text,day date,bucket timestamptz,volume integer) RETURNS void LANGUAGE plpgsql AS $$
DECLARE total integer;
BEGIN
 IF volume IS NULL OR volume<0 THEN RAISE EXCEPTION 'Expected orders must be zero or more'; END IF;
 PERFORM 1 FROM wms.order_types WHERE code=typ AND active FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Choose an active order type'; END IF;
 IF bucket IS NULL THEN
  IF EXISTS(SELECT FROM wms.order_forecast WHERE order_type_code=typ AND planning_date=day AND hour_start_at IS NOT NULL) THEN
   INSERT INTO wms.order_forecast SELECT typ,day,hour_at,n.volume FROM wms.planning_split(typ,day,volume) n
    ON CONFLICT(order_type_code,planning_date,hour_start_at) WHERE hour_start_at IS NOT NULL DO UPDATE SET expected_orders=excluded.expected_orders;
   RETURN;
  END IF;
  DELETE FROM wms.order_forecast WHERE order_type_code=typ AND planning_date=day;
  INSERT INTO wms.order_forecast VALUES(typ,day,NULL,volume);
 ELSE
  IF NOT EXISTS(SELECT FROM wms.planning_hours(day) h WHERE h=bucket) THEN RAISE EXCEPTION 'Invalid forecast hour'; END IF;
  DELETE FROM wms.order_forecast WHERE order_type_code=typ AND planning_date=day AND hour_start_at IS NULL RETURNING expected_orders INTO total;
  IF FOUND THEN
   INSERT INTO wms.order_forecast
   SELECT typ,day,hour_at,n.volume FROM wms.planning_split(typ,day,total) n;
  END IF;
  INSERT INTO wms.order_forecast VALUES(typ,day,bucket,volume)
   ON CONFLICT(order_type_code,planning_date,hour_start_at) WHERE hour_start_at IS NOT NULL DO UPDATE SET expected_orders=excluded.expected_orders;
 END IF;
END $$;
CREATE FUNCTION wms.planning_generate(day date) RETURNS void LANGUAGE plpgsql AS $$
DECLARE typ text;
BEGIN
 FOR typ IN SELECT code FROM wms.order_types WHERE active ORDER BY code FOR UPDATE LOOP
  IF EXISTS(SELECT FROM wms.order_forecast WHERE order_type_code=typ AND planning_date=day) THEN CONTINUE; END IF;
  IF NOT EXISTS(SELECT FROM wms.orders WHERE creation_date<day AND order_type=typ) THEN CONTINUE; END IF;
  INSERT INTO wms.order_forecast
  SELECT typ,day,hour_at,volume FROM wms.planning_split(typ,day,(
   SELECT round(count(o.id)::numeric/8)::integer FROM generate_series(1,8) week
   JOIN wms.orders o ON o.order_type=typ AND o.creation_date>=(day-week*7)::timestamptz
     AND o.creation_date<(day-week*7+1)::timestamptz
  ));
 END LOOP;
END $$;
CREATE FUNCTION wms.planning_available(day date) RETURNS TABLE(hour_at timestamptz,user_id integer,activity_code text,shift_status text,available_minutes numeric,standard_minutes numeric)
LANGUAGE sql STABLE AS $$
 WITH slots AS (
 SELECT h,s.user_id,s.id,s.status,tstzrange(s.starts_at,s.ends_at)*tstzrange(h,h+interval '1 hour') r
 FROM wms.planning_hours(day) h JOIN wms.labour_shifts s ON s.starts_at<h+interval '1 hour' AND s.ends_at>h AND s.status<>'CANCELLED'
 ), usable AS (
 SELECT s.*,tstzmultirange(r)-coalesce((SELECT range_agg(tstzrange(a.starts_at,a.ends_at)) FROM wms.labour_absences a WHERE a.user_id=s.user_id AND a.status='APPROVED' AND tstzrange(a.starts_at,a.ends_at)&&r),'{}') live FROM slots s
 ), pieces AS (
 SELECT s.h,s.user_id,s.status,b.activity_code,unnest(s.live*tstzmultirange(tstzrange(b.starts_at,b.ends_at))) r
 FROM usable s JOIN wms.labour_shift_blocks b ON b.shift_id=s.id AND b.kind='ACTIVITY'
 UNION ALL
 SELECT s.h,s.user_id,s.status,NULL,unnest(s.live-coalesce((SELECT range_agg(tstzrange(b.starts_at,b.ends_at)) FROM wms.labour_shift_blocks b WHERE b.shift_id=s.id),'{}')) FROM usable s
 )
 SELECT p.h,p.user_id,p.activity_code,p.status,sum(extract(epoch FROM upper(r)-lower(r))/60),
 CASE WHEN p.activity_code IS NOT NULL THEN sum(extract(epoch FROM upper(r)-lower(r))/60)*coalesce(wms.planning_factor(p.user_id,a.required_skill_code,day),0) END
 FROM pieces p LEFT JOIN wms.labour_activities a ON a.code=p.activity_code GROUP BY p.h,p.user_id,p.activity_code,p.status,a.required_skill_code
$$;
CREATE FUNCTION wms.planning_demand(day date) RETURNS TABLE(bucket timestamptz,order_type text,activity_code text,arrivals numeric,required_minutes numeric)
LANGUAGE sql STABLE AS $$
 SELECT f.hour_start_at,f.order_type_code,x.activity_code,v.volume,v.volume*x.units_per_order*a.seconds_per_unit/60
 FROM wms.order_forecast f
 CROSS JOIN LATERAL (SELECT greatest(0,f.expected_orders-(SELECT count(*) FROM wms.orders o WHERE o.order_type=f.order_type_code AND o.creation_date>=coalesce(f.hour_start_at,day::timestamptz) AND o.creation_date<coalesce(f.hour_start_at+interval '1 hour',(day+1)::timestamptz)))::numeric volume) v
 LEFT JOIN LATERAL (SELECT DISTINCT ON (w.activity_code) w.* FROM wms.labour_workload_factors w WHERE w.order_type_code=f.order_type_code AND w.effective_from<=day ORDER BY w.activity_code,w.effective_from DESC) x ON true
 LEFT JOIN wms.labour_activities a ON a.code=x.activity_code
 WHERE f.planning_date=day AND coalesce(f.hour_start_at+interval '1 hour',(day+1)::timestamptz)>now()
$$;
CREATE FUNCTION wms.planning_set_skill(employee integer,skill text,rank integer) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF rank IS NULL OR rank=0 THEN
  DELETE FROM wms.user_labour_skills WHERE user_id=employee AND skill_code=skill;
 ELSE
  INSERT INTO wms.user_labour_skills(user_id,skill_code,level) VALUES(employee,skill,rank)
   ON CONFLICT(user_id,skill_code) DO UPDATE SET level=excluded.level;
 END IF;
END $$;

CREATE FUNCTION wms.planning_clock(employee integer,activity text,action text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE last_event wms.user_activity_log; session_id text;
BEGIN
 PERFORM 1 FROM public."user" WHERE id=employee AND active FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Choose an active employee'; END IF;
 SELECT * INTO last_event FROM wms.user_activity_log WHERE user_id=employee AND event_type IN ('START','STOP') ORDER BY id DESC LIMIT 1;
 IF action='START' AND last_event.event_type IS DISTINCT FROM 'START' THEN session_id:=gen_random_uuid()::text;
 ELSIF action='STOP' AND last_event.event_type='START' AND last_event.activity_code=activity THEN session_id:=last_event.session_ref;
 ELSE RAISE EXCEPTION 'Start one activity at a time and stop the current activity before starting another'; END IF;
 INSERT INTO wms.user_activity_log(user_id,activity_code,event_type,source_type,source_id,event_key,session_ref,standard_seconds_per_unit,productivity_factor)
 SELECT employee,code,action,'session',session_id,action||':'||session_id,session_id,seconds_per_unit,wms.planning_factor(employee,required_skill_code,current_date)
 FROM wms.labour_activities WHERE code=activity;
 IF NOT FOUND THEN RAISE EXCEPTION 'Unknown activity'; END IF;
END $$;
CREATE FUNCTION wms.planning_productivity(day date) RETURNS TABLE(employee text,activity text,units numeric,earned_minutes numeric,measured_minutes numeric,units_per_hour numeric,standard_pct numeric,level_pct numeric)
LANGUAGE sql STABLE AS $$
 WITH spans AS (
 SELECT s.user_id,s.activity_code,greatest(s.occurred_at,day::timestamptz) lo,least(e.occurred_at,(day+1)::timestamptz) hi,s.productivity_factor
 FROM wms.user_activity_log s JOIN wms.user_activity_log e ON e.event_key='STOP:'||s.session_ref
 WHERE s.event_type='START' AND s.occurred_at<(day+1)::timestamptz AND e.occurred_at>day
 ), time_totals AS (
 SELECT user_id,activity_code,sum(extract(epoch FROM hi-lo)/60) mins,
 CASE WHEN bool_and(productivity_factor IS NOT NULL) THEN sum(extract(epoch FROM hi-lo)/60*productivity_factor) END weighted FROM spans GROUP BY 1,2
 ), records AS (
 SELECT l.*,EXISTS(SELECT FROM spans s WHERE s.user_id=l.user_id AND s.activity_code=l.activity_code AND l.occurred_at>=s.lo AND l.occurred_at<s.hi) measured
 FROM wms.user_activity_log l WHERE l.occurred_at>=day AND l.occurred_at<day+1 AND l.quantity_delta IS NOT NULL
 ), totals AS (
 SELECT user_id,activity_code,sum(quantity_delta) units,sum(quantity_delta) FILTER(WHERE measured) measured_units,
 CASE WHEN bool_and(standard_seconds_per_unit IS NOT NULL) THEN sum(quantity_delta*standard_seconds_per_unit/60) END earned,
 CASE WHEN bool_and(standard_seconds_per_unit IS NOT NULL OR NOT measured) THEN sum(quantity_delta*standard_seconds_per_unit/60) FILTER(WHERE measured) END measured_earned
 FROM records GROUP BY 1,2)
 SELECT coalesce(u.username,u.email,'Unattributed')::text,coalesce(t.activity_code,c.activity_code),coalesce(t.units,0),round(t.earned,2),round(c.mins,2),
 round(coalesce(t.measured_units,0)*60/nullif(c.mins,0),2),round(t.measured_earned*100/nullif(c.mins,0),2),round(t.measured_earned*100/nullif(c.weighted,0),2)
 FROM totals t FULL JOIN time_totals c USING(user_id,activity_code) LEFT JOIN public."user" u ON u.id=coalesce(t.user_id,c.user_id)
$$;
CREATE VIEW wms.planning_backlog AS
 WITH committed AS (
 SELECT a.orderline_id,sum(a.quantity) picked,sum(a.quantity) FILTER(WHERE c.packing_close->'request' IS NOT NULL) packed
 FROM wms.allocations a LEFT JOIN wms.inventory i ON i.id=a.inventory_id LEFT JOIN wms.containers c ON c.id=i.container_id
 WHERE a.status='COMMITTED' GROUP BY a.orderline_id
 ), remaining AS (
 SELECT d.order_id,count(*) FILTER(WHERE d.remaining_to_ship>coalesce(c.picked,0)) remaining_pick_lines,
 sum(greatest(0,d.remaining_to_ship-coalesce(c.packed,0))) remaining_pack_units,sum(d.fulfilment_quantity) ordered
 FROM wms.orders live JOIN wms.orderline_demand d ON live.id=d.order_id LEFT JOIN committed c ON c.orderline_id=d.id WHERE live.cancelled_at IS NULL GROUP BY d.order_id HAVING sum(d.remaining_to_ship)>0
 )
 SELECT o.id order_id,o.order_type,least(o.ship_by_date,j.planned_departure) deadline,j.planned_departure>o.ship_by_date promise_conflict,
 r.remaining_pick_lines,r.remaining_pack_units,CASE WHEN r.remaining_pick_lines=0 THEN 0 ELSE r.remaining_pick_lines*
 CASE WHEN f.has_pick THEN f.pick_rate ELSE p.seconds_per_unit END/60 END pick_minutes,
 CASE WHEN r.remaining_pack_units=0 THEN 0 ELSE r.remaining_pack_units::numeric/nullif(r.ordered,0)*f.pack_seconds/60 END pack_minutes
 FROM remaining r JOIN wms.orders o ON o.id=r.order_id LEFT JOIN wms.outbound_shipments s ON s.id=o.planned_outbound_shipment_id AND s.status <> 'CANCELLED'
 LEFT JOIN wms.journeys j ON j.id=s.journey_id AND j.cancelled_at IS NULL
 LEFT JOIN wms.labour_activities p ON p.code='PICK'
 LEFT JOIN LATERAL (
 SELECT bool_or(a.operation='PICK') has_pick,
 CASE WHEN bool_and(a.seconds_per_unit IS NOT NULL) FILTER(WHERE a.operation='PICK') THEN
 sum(w.units_per_order*a.seconds_per_unit) FILTER(WHERE a.operation='PICK')/
 nullif(sum(w.units_per_order) FILTER(WHERE a.operation='PICK'),0) END pick_rate,
 CASE WHEN bool_and(a.seconds_per_unit IS NOT NULL) FILTER(WHERE a.operation='PACK') THEN
 sum(w.units_per_order*a.seconds_per_unit) FILTER(WHERE a.operation='PACK') END pack_seconds
 FROM (SELECT DISTINCT ON (activity_code) activity_code,units_per_order FROM wms.labour_workload_factors
 WHERE order_type_code=o.order_type AND effective_from<=current_date ORDER BY activity_code,effective_from DESC) w
 JOIN wms.labour_activities a ON a.code=w.activity_code
 ) f ON true
 WHERE o.cancelled_at IS NULL;

CREATE FUNCTION wms.planning_check_reason() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' OR NEW.reason_code IS DISTINCT FROM OLD.reason_code THEN
  IF NOT EXISTS (SELECT FROM wms.reason_code_type_links l JOIN wms.reason_codes r ON r.code=l.reason_code JOIN wms.reason_code_types t ON t.code=l.type_code
  WHERE l.reason_code=NEW.reason_code AND l.type_code='LABOUR_ABSENCE' AND r.active AND l.active AND t.active) THEN RAISE EXCEPTION 'Choose an active absence reason'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER planning_absence_reason BEFORE INSERT OR UPDATE ON wms.labour_absences FOR EACH ROW EXECUTE FUNCTION wms.planning_check_reason();

CREATE FUNCTION wms.planning_immutable_log() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Activity records are append-only'; END $$;
CREATE TRIGGER planning_immutable_log BEFORE UPDATE OR DELETE ON wms.user_activity_log FOR EACH ROW EXECUTE FUNCTION wms.planning_immutable_log();
-- Given a real-time interval, return raw and skill-adjusted time after
-- intersecting shifts, assignments and approved absences.
CREATE FUNCTION wms.planning_interval_capacity(lo timestamptz,hi timestamptz)
RETURNS TABLE(activity text,minutes numeric) LANGUAGE sql STABLE AS $$
 WITH slices AS (
 SELECT b.activity_code,s.user_id,unnest(tstzmultirange(tstzrange(b.starts_at,b.ends_at)*tstzrange(lo,hi))-
 coalesce((SELECT range_agg(tstzrange(a.starts_at,a.ends_at)) FROM wms.labour_absences a WHERE a.user_id=s.user_id AND a.status='APPROVED' AND a.starts_at<hi AND a.ends_at>lo),'{}')) span
 FROM wms.labour_shifts s JOIN wms.labour_shift_blocks b ON b.shift_id=s.id
 WHERE b.starts_at<hi AND b.ends_at>lo AND b.kind='ACTIVITY' AND s.status<>'CANCELLED'
 )
 SELECT a.operation,sum(extract(epoch FROM upper(span)-lower(span))/60*coalesce(wms.planning_factor(x.user_id,a.required_skill_code,lo::date),0))
 FROM slices x JOIN wms.labour_activities a ON a.code=x.activity_code GROUP BY a.operation
$$;
-- Sweep shift boundaries and dispatch deadlines in chronological order.
-- Earlier deadline groups retain priority until their work clears.
CREATE FUNCTION wms.planning_deadlines(until_day date) RETURNS TABLE(dispatch_by timestamptz,orders bigint,pick_minutes_late numeric,pack_minutes_late numeric,missing_standards boolean)
LANGUAGE plpgsql STABLE AS $$
DECLARE
 deadlines timestamptz[]; counts bigint[]; picking numeric[]; packing numeric[]; ready numeric[]; incomplete boolean[];
 edge timestamptz; previous_edge timestamptz := now(); horizon timestamptz := (until_day+1)::timestamptz;
 i integer; pick_left numeric; pack_left numeric; done numeric; released numeric;
BEGIN
 SELECT array_agg(deadline ORDER BY deadline),array_agg(n ORDER BY deadline),array_agg(p ORDER BY deadline),array_agg(k ORDER BY deadline),array_agg(r ORDER BY deadline),array_agg(m ORDER BY deadline)
 INTO deadlines,counts,picking,packing,ready,incomplete FROM (
 SELECT deadline,count(*) n,coalesce(sum(pick_minutes),0) p,coalesce(sum(pack_minutes),0) k,
 coalesce(sum(pack_minutes) FILTER(WHERE remaining_pick_lines=0),0) r,
 bool_or(pick_minutes IS NULL OR pack_minutes IS NULL) m FROM wms.planning_backlog WHERE deadline<horizon GROUP BY deadline) demand;
 IF deadlines IS NULL THEN RETURN; END IF;
 FOR edge IN SELECT DISTINCT t FROM (
 SELECT unnest(deadlines) t UNION ALL SELECT generate_series(date_trunc('hour',now())+interval '1 hour',horizon,interval '1 hour')
 UNION ALL SELECT starts_at FROM wms.labour_shift_blocks WHERE starts_at BETWEEN now() AND horizon
 UNION ALL SELECT ends_at FROM wms.labour_shift_blocks WHERE ends_at BETWEEN now() AND horizon
 UNION ALL SELECT starts_at FROM wms.labour_absences WHERE starts_at BETWEEN now() AND horizon AND status='APPROVED'
 UNION ALL SELECT ends_at FROM wms.labour_absences WHERE ends_at BETWEEN now() AND horizon AND status='APPROVED') edges ORDER BY t
 LOOP
  IF edge>previous_edge THEN
   SELECT coalesce(sum(minutes) FILTER(WHERE activity='PICK'),0),coalesce(sum(minutes) FILTER(WHERE activity='PACK'),0)
   INTO pick_left,pack_left FROM wms.planning_interval_capacity(previous_edge,edge);
   FOR i IN 1..cardinality(deadlines) LOOP
    done:=least(pick_left,picking[i]);
    released:=CASE WHEN picking[i]>0 THEN (packing[i]-ready[i])*done/picking[i] ELSE 0 END;
    pick_left:=pick_left-done; picking[i]:=picking[i]-done; ready[i]:=ready[i]+released;
    done:=least(pack_left,ready[i]); pack_left:=pack_left-done; ready[i]:=ready[i]-done; packing[i]:=packing[i]-done;
   END LOOP;
   previous_edge:=edge;
  END IF;
  i:=array_position(deadlines,edge);
  IF i IS NOT NULL THEN
   dispatch_by:=edge; orders:=counts[i]; pick_minutes_late:=round(picking[i],2); pack_minutes_late:=round(packing[i],2); missing_standards:=incomplete[i];
   RETURN NEXT;
  END IF;
 END LOOP;
END $$;
CREATE FUNCTION wms.planning_reverse_credit(original_id bigint) RETURNS void LANGUAGE plpgsql AS $$
DECLARE credit wms.user_activity_log;
BEGIN
 SELECT * INTO STRICT credit FROM wms.user_activity_log WHERE id=original_id AND quantity_delta>0 AND corrects_event_id IS NULL;
 INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,source_id,event_key,quantity_delta,standard_seconds_per_unit,productivity_factor,corrects_event_id)
 VALUES (credit.occurred_at,credit.user_id,credit.activity_code,'CREDIT_REVERSED',credit.source_type,credit.source_id,'REVERSE:'||credit.id,-credit.quantity_delta,credit.standard_seconds_per_unit,credit.productivity_factor,credit.id)
 ON CONFLICT(event_key) DO NOTHING;
END $$;

CREATE FUNCTION wms.planning_log_outcome() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE employee integer := wms.planning_actor();
BEGIN
 IF employee IS NOT NULL THEN
  INSERT INTO wms.user_activity_log(user_id,occurred_at,event_type,source_type,source_id,event_key)
  VALUES(employee,NEW.occurred_at,NEW.event_type,NEW.resource,NEW.resource_id,'WAREHOUSE_EVENT:'||NEW.id);
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER planning_outcome AFTER INSERT ON engine.warehouse_events FOR EACH ROW EXECUTE FUNCTION wms.planning_log_outcome();

-- Enforce the forecast grain on page edits and data imports alike.
CREATE FUNCTION wms.planning_check_forecast() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM wms.order_types WHERE code=NEW.order_type_code FOR UPDATE;
 IF NEW.hour_start_at IS NOT NULL AND NOT EXISTS(
  SELECT FROM wms.planning_hours(NEW.planning_date) h WHERE h=NEW.hour_start_at
 ) THEN RAISE EXCEPTION 'Forecast hour must be an actual hour of the warehouse day'; END IF;
 IF EXISTS(SELECT FROM wms.order_forecast f WHERE f.order_type_code=NEW.order_type_code
  AND f.planning_date=NEW.planning_date AND (f.hour_start_at IS NULL)<>(NEW.hour_start_at IS NULL)) THEN
  RAISE EXCEPTION 'A day must contain either a daily forecast or hourly forecasts';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER planning_forecast_grain BEFORE INSERT OR UPDATE ON wms.order_forecast FOR EACH ROW EXECUTE FUNCTION wms.planning_check_forecast();
