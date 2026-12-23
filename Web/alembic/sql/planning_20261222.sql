-- Planning for daily use: reusable shift patterns, copied weeks, dispatch
-- coverage that includes orders still to arrive, and simpler time recording.

-- 1. Settings ---------------------------------------------------------------

-- When an order of this type normally leaves. Without a dispatch time the
-- forecast for the type cannot be tied to a collection.
ALTER TABLE wms.order_types
 ADD order_cutoff time,
 ADD dispatch_time time,
 ADD weekend_dispatch boolean NOT NULL DEFAULT true,
 ADD CONSTRAINT order_types_cutoff_needs_dispatch CHECK(order_cutoff IS NULL OR dispatch_time IS NOT NULL);

CREATE TABLE wms.labour_shift_patterns (
 code text PRIMARY KEY, name text NOT NULL, start_time time NOT NULL, end_time time NOT NULL,
 activity_code text REFERENCES wms.labour_activities,
 unpaid_break_start time, unpaid_break_minutes integer, paid_break_start time, paid_break_minutes integer,
 active boolean NOT NULL DEFAULT true,
 CONSTRAINT labour_shift_patterns_length CHECK(start_time<>end_time),
 CONSTRAINT labour_shift_patterns_unpaid CHECK((unpaid_break_start IS NULL)=(unpaid_break_minutes IS NULL) AND coalesce(unpaid_break_minutes,1) BETWEEN 1 AND 240),
 CONSTRAINT labour_shift_patterns_paid CHECK((paid_break_start IS NULL)=(paid_break_minutes IS NULL) AND coalesce(paid_break_minutes,1) BETWEEN 1 AND 240)
);

-- Who entered a time record or correction, as distinct from who did the work.
ALTER TABLE wms.user_activity_log ADD recorded_by integer REFERENCES public."user";
-- When each entry was made, which can be later than the time it is for.
ALTER TABLE wms.user_activity_log ADD COLUMN recorded_at timestamptz;
ALTER TABLE wms.user_activity_log ALTER COLUMN recorded_at SET DEFAULT now();

-- Catches a wrong date in a shift.
ALTER TABLE wms.labour_shifts ADD CONSTRAINT labour_shifts_length CHECK(ends_at-starts_at<=interval '16 hours');

CREATE INDEX user_activity_log_sessions ON wms.user_activity_log(user_id,id) WHERE event_type IN ('START','STOP');
CREATE INDEX labour_shifts_time ON wms.labour_shifts(starts_at,ends_at);
CREATE INDEX labour_shifts_person ON wms.labour_shifts(user_id,starts_at);
CREATE INDEX labour_shift_blocks_shift ON wms.labour_shift_blocks(shift_id);
CREATE INDEX labour_shift_blocks_time ON wms.labour_shift_blocks(starts_at,ends_at);
CREATE INDEX labour_absences_person ON wms.labour_absences(user_id,starts_at);
CREATE INDEX planning_open_orders ON wms.orders(id) WHERE cancelled_at IS NULL AND status NOT IN ('SHIPPED','CANCELLED');

-- The page system shows a constraint's comment when a save breaks it.
DO $$
DECLARE rule record;
BEGIN
 FOR rule IN SELECT c.conname,c.conrelid::regclass tbl,CASE
   WHEN c.conrelid='wms.labour_shifts'::regclass AND c.contype='x' THEN 'This employee already has a shift at that time'
   WHEN c.conrelid='wms.labour_shift_blocks'::regclass AND c.contype='x' THEN 'This time is already assigned'
   WHEN c.conname='labour_shifts_length' THEN 'A shift can be up to 16 hours. Check the dates'
   WHEN pg_get_constraintdef(c.oid) LIKE '%ends_at > starts_at%' THEN 'The end must be after the start'
   WHEN pg_get_constraintdef(c.oid) LIKE '%activity_code IS NOT NULL%' THEN 'Choose an activity for an assignment, and leave it blank for a break'
   WHEN pg_get_constraintdef(c.oid) LIKE '%contracted_weekly_hours%' THEN 'Weekly hours must be between 0 and 168'
   WHEN pg_get_constraintdef(c.oid) LIKE '%seconds_per_unit > %' THEN 'Seconds per unit must be more than zero'
   WHEN pg_get_constraintdef(c.oid) LIKE '%units_per_order >= %' THEN 'Units per order must be zero or more'
   WHEN pg_get_constraintdef(c.oid) LIKE '%productivity_factor > %' THEN 'The productivity factor must be more than zero'
   WHEN pg_get_constraintdef(c.oid) LIKE '%operation%' THEN 'Picking is measured in lines and packing in cartons'
   WHEN c.conname='order_types_cutoff_needs_dispatch' THEN 'Enter the normal collection time as well as the order cut-off'
   WHEN c.conname='labour_shift_patterns_length' THEN 'The shift must have different start and end times'
   WHEN c.conname IN ('labour_shift_patterns_unpaid','labour_shift_patterns_paid') THEN 'Enter both a start time and 1 to 240 minutes for the break, or leave both blank'
  END message
  FROM pg_constraint c WHERE c.contype IN ('c','x') AND c.conrelid IN (
   'wms.labour_shifts'::regclass,'wms.labour_shift_blocks'::regclass,'wms.labour_absences'::regclass,'public."user"'::regclass,
   'wms.labour_activities'::regclass,'wms.labour_workload_factors'::regclass,'wms.labour_skill_levels'::regclass,
   'wms.order_types'::regclass,'wms.labour_shift_patterns'::regclass)
 LOOP
  IF rule.message IS NOT NULL THEN
   EXECUTE format('COMMENT ON CONSTRAINT %I ON %s IS %L',rule.conname,rule.tbl,rule.message);
  END IF;
 END LOOP;
END $$;

CREATE FUNCTION wms.planning_name(employee integer) RETURNS text LANGUAGE sql STABLE AS $$
 SELECT coalesce(nullif(username,''),email,'Employee '||id)::text FROM public."user" WHERE id=employee
$$;

-- 2. Rota -------------------------------------------------------------------

CREATE OR REPLACE FUNCTION wms.check_planning_block() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE employee integer; needed text; activity_name text; leave record;
BEGIN
 IF TG_TABLE_NAME='labour_shift_blocks' THEN
  SELECT user_id INTO employee FROM wms.labour_shifts WHERE id=NEW.shift_id AND NEW.starts_at>=starts_at AND NEW.ends_at<=ends_at FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Assignment must fit inside its shift'; END IF;
  IF NEW.kind='ACTIVITY' THEN
   SELECT required_skill_code,name INTO needed,activity_name FROM wms.labour_activities WHERE code=NEW.activity_code;
   IF needed IS NOT NULL AND wms.planning_factor(employee,needed,NEW.starts_at::date) IS NULL THEN
    RAISE EXCEPTION '% is not qualified for % on %',wms.planning_name(employee),activity_name,to_char(NEW.starts_at,'DD Mon YYYY');
   END IF;
  END IF;
 ELSIF NEW.status<>'CANCELLED' AND (TG_OP='INSERT' OR OLD.status='CANCELLED' OR NEW.status='CONFIRMED' AND OLD.status<>'CONFIRMED'
   OR (NEW.user_id,NEW.starts_at,NEW.ends_at) IS DISTINCT FROM (OLD.user_id,OLD.starts_at,OLD.ends_at)) THEN
  SELECT starts_at,ends_at INTO leave FROM wms.labour_absences WHERE user_id=NEW.user_id AND status='APPROVED'
   AND starts_at<NEW.ends_at AND ends_at>NEW.starts_at ORDER BY starts_at LIMIT 1;
  IF FOUND THEN
   RAISE EXCEPTION '% is off from % to %',wms.planning_name(NEW.user_id),to_char(leave.starts_at,'DD Mon HH24:MI'),to_char(leave.ends_at,'DD Mon HH24:MI');
  END IF;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER planning_shift ON wms.labour_shifts;
CREATE TRIGGER planning_shift BEFORE INSERT OR UPDATE ON wms.labour_shifts FOR EACH ROW EXECUTE FUNCTION wms.check_planning_block();

-- Assignments and breaks follow their shift. They move with it when its length
-- is unchanged. Otherwise they keep their times, are trimmed where the shift is
-- shorter, and the work at either end grows where it is longer.
CREATE FUNCTION wms.planning_shift_moved() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE blocks wms.labour_shift_blocks[]; moved interval:=NEW.starts_at-OLD.starts_at;
 whole boolean:=NEW.ends_at-NEW.starts_at=OLD.ends_at-OLD.starts_at OR NEW.starts_at>=OLD.ends_at OR NEW.ends_at<=OLD.starts_at;
BEGIN
 SELECT array_agg(b ORDER BY b.starts_at) INTO blocks FROM wms.labour_shift_blocks b WHERE shift_id=NEW.id;
 IF blocks IS NULL THEN RETURN NULL; END IF;
 IF NOT whole THEN moved:=interval '0'; END IF;
 DELETE FROM wms.labour_shift_blocks WHERE shift_id=NEW.id;
 INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code)
 SELECT NEW.id,greatest(b.starts_at+moved,NEW.starts_at),least(b.ends_at+moved,NEW.ends_at),b.kind,b.activity_code
 FROM (SELECT x.kind,x.activity_code,
  CASE WHEN NOT whole AND x.kind='ACTIVITY' AND x.starts_at=OLD.starts_at THEN least(x.starts_at,NEW.starts_at) ELSE x.starts_at END starts_at,
  CASE WHEN NOT whole AND x.kind='ACTIVITY' AND x.ends_at=OLD.ends_at THEN greatest(x.ends_at,NEW.ends_at) ELSE x.ends_at END ends_at FROM unnest(blocks) x) b
 WHERE b.starts_at+moved<NEW.ends_at AND b.ends_at+moved>NEW.starts_at;
 RETURN NULL;
END $$;
CREATE TRIGGER planning_shift_moved AFTER UPDATE ON wms.labour_shifts FOR EACH ROW
 WHEN ((NEW.user_id,NEW.starts_at,NEW.ends_at) IS DISTINCT FROM (OLD.user_id,OLD.starts_at,OLD.ends_at))
 EXECUTE FUNCTION wms.planning_shift_moved();

-- Change a shift from a screen. "seen" is the version the screen showed, so an
-- older screen cannot undo what someone else has changed since.
CREATE FUNCTION wms.planning_change_shift(shift bigint,seen text,employee integer,lo timestamptz,hi timestamptz,new_status text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
DECLARE now_stored text;
BEGIN
 SELECT xmin::text INTO now_stored FROM wms.labour_shifts WHERE id=shift FOR UPDATE;
 IF now_stored IS DISTINCT FROM seen THEN RAISE EXCEPTION 'Someone else has changed this shift. Refresh the page and try again'; END IF;
 UPDATE wms.labour_shifts SET user_id=employee,starts_at=lo,ends_at=hi,status=coalesce(new_status,status) WHERE id=shift;
END $$;

-- Put an employee on an activity or break for part of a shift, replacing
-- whatever was there. An activity goes around existing breaks. CLEAR leaves
-- the time unassigned.
CREATE FUNCTION wms.planning_assign(employee integer,lo timestamptz,hi timestamptz,what text,activity text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE shift bigint; old wms.labour_shift_blocks[]; target tstzmultirange; leave wms.labour_absences;
BEGIN
 IF lo IS NULL OR hi IS NULL OR hi<=lo THEN RAISE EXCEPTION 'The end must be after the start'; END IF;
 IF what='ACTIVITY' AND nullif(activity,'') IS NULL THEN RAISE EXCEPTION 'Choose an activity'; END IF;
 SELECT id INTO shift FROM wms.labour_shifts WHERE user_id=employee AND status<>'CANCELLED' AND starts_at<=lo AND ends_at>=hi FOR UPDATE;
 IF NOT FOUND THEN
  RAISE EXCEPTION '% has no shift covering % to %',wms.planning_name(employee),to_char(lo,'DD Mon HH24:MI'),to_char(hi,'DD Mon HH24:MI');
 END IF;
 SELECT * INTO leave FROM wms.labour_absences WHERE user_id=employee AND status='APPROVED' AND starts_at<=lo AND ends_at>=hi LIMIT 1;
 IF FOUND AND what='ACTIVITY' THEN
  RAISE EXCEPTION '% is off from % to %',wms.planning_name(employee),to_char(leave.starts_at,'DD Mon HH24:MI'),to_char(leave.ends_at,'DD Mon HH24:MI');
 END IF;
 SELECT array_agg(b) INTO old FROM wms.labour_shift_blocks b WHERE shift_id=shift AND starts_at<hi AND ends_at>lo AND (what<>'ACTIVITY' OR kind='ACTIVITY');
 target:=tstzmultirange(tstzrange(lo,hi));
 IF what='ACTIVITY' THEN
  target:=target-coalesce((SELECT range_agg(tstzrange(starts_at,ends_at)) FROM wms.labour_shift_blocks WHERE shift_id=shift AND kind<>'ACTIVITY'),'{}');
 END IF;
 DELETE FROM wms.labour_shift_blocks WHERE id IN (SELECT id FROM unnest(old));
 INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code)
 SELECT shift,lower(r),upper(r),b.kind,b.activity_code
 FROM unnest(old) b CROSS JOIN LATERAL unnest(tstzmultirange(tstzrange(b.starts_at,b.ends_at))-tstzmultirange(tstzrange(lo,hi))) r;
 IF what<>'CLEAR' THEN
  INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code)
  SELECT shift,lower(r),upper(r),what,CASE WHEN what='ACTIVITY' THEN activity END FROM unnest(target) r;
 END IF;
END $$;

-- Why a shift cannot be added, or NULL when it can.
CREATE FUNCTION wms.planning_shift_conflict(employee integer,lo timestamptz,hi timestamptz) RETURNS text LANGUAGE sql STABLE AS $$
 SELECT CASE
  WHEN NOT coalesce((SELECT active FROM public."user" WHERE id=employee),false) THEN 'no longer active'
  WHEN EXISTS(SELECT FROM wms.labour_absences WHERE user_id=employee AND status='APPROVED' AND starts_at<hi AND ends_at>lo) THEN 'off'
  WHEN EXISTS(SELECT FROM wms.labour_shifts WHERE user_id=employee AND status<>'CANCELLED' AND starts_at<hi AND ends_at>lo) THEN 'already rostered'
 END
$$;

-- "Amy (off), Dan (already rostered)" for the message after a bulk action.
CREATE FUNCTION wms.planning_notes(notes text[]) RETURNS text LANGUAGE sql IMMUTABLE AS $$
 SELECT coalesce(string_agg(n,', ' ORDER BY n) FILTER(WHERE i<=8)||CASE WHEN count(*)>8 THEN ' and '||count(*)-8||' more' ELSE '' END,'')
 FROM (SELECT n,row_number() OVER(ORDER BY n) i FROM (SELECT DISTINCT unnest(notes) n) d) x
$$;

-- Create shifts from a pattern for one employee or a whole team, on the
-- chosen weekdays (1 = Monday) between two dates.
CREATE FUNCTION wms.planning_build_rota(pattern text,employee integer,team text,first_day date,last_day date,weekdays integer[],
 OUT created integer,OUT skipped integer,OUT notes text) LANGUAGE plpgsql AS $$
DECLARE p wms.labour_shift_patterns; person integer; day date; lo timestamptz; hi timestamptz; reason text; shift bigint;
 needed text; seen text[]:='{}'; break_lo timestamptz; b record;
BEGIN
 created:=0; skipped:=0;
 SELECT * INTO p FROM wms.labour_shift_patterns WHERE code=pattern AND active;
 IF NOT FOUND THEN RAISE EXCEPTION 'Choose an active shift pattern'; END IF;
 IF employee IS NULL AND nullif(team,'') IS NULL THEN RAISE EXCEPTION 'Choose an employee or a team'; END IF;
 IF first_day IS NULL OR last_day IS NULL OR last_day<first_day THEN RAISE EXCEPTION 'The last day must be on or after the first day'; END IF;
 IF last_day-first_day>92 THEN RAISE EXCEPTION 'Build up to three months at a time'; END IF;
 IF coalesce(cardinality(weekdays),0)=0 THEN RAISE EXCEPTION 'Choose at least one weekday'; END IF;
 SELECT required_skill_code INTO needed FROM wms.labour_activities WHERE code=p.activity_code;
 FOR person IN SELECT id FROM public."user" u WHERE u.active AND CASE WHEN employee IS NOT NULL THEN u.id=employee ELSE u.team_id=team END ORDER BY id LOOP
  FOR day IN SELECT d::date FROM generate_series(first_day::timestamp,last_day::timestamp,interval '1 day') d WHERE extract(isodow FROM d)=ANY(weekdays) LOOP
   lo:=day+p.start_time; hi:=day+(p.end_time<p.start_time)::integer+p.end_time;
   reason:=wms.planning_shift_conflict(person,lo,hi);
   IF reason IS NOT NULL THEN
    skipped:=skipped+1; seen:=seen||format('%s (%s)',wms.planning_name(person),reason); CONTINUE;
   END IF;
   INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(person,lo,hi,'PLANNED') RETURNING id INTO shift;
   created:=created+1;
   FOR b IN SELECT * FROM (VALUES('UNPAID_BREAK',p.unpaid_break_start,p.unpaid_break_minutes),('PAID_BREAK',p.paid_break_start,p.paid_break_minutes)) x(kind,start_time,minutes) WHERE x.minutes IS NOT NULL LOOP
    break_lo:=day+(b.start_time<p.start_time)::integer+b.start_time;
    PERFORM wms.planning_assign(person,break_lo,break_lo+make_interval(mins=>b.minutes),b.kind,NULL);
   END LOOP;
   IF p.activity_code IS NOT NULL THEN
    IF needed IS NOT NULL AND wms.planning_factor(person,needed,day) IS NULL THEN
     seen:=seen||format('%s (not qualified, left unassigned)',wms.planning_name(person));
    ELSE
     PERFORM wms.planning_assign(person,lo,hi,'ACTIVITY',p.activity_code);
    END IF;
   END IF;
  END LOOP;
 END LOOP;
 notes:=wms.planning_notes(seen);
END $$;

-- A break outside its shift would stop every rota built from the pattern.
CREATE FUNCTION wms.planning_check_pattern() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE day date:='2001-01-01'; lo timestamp:=day+NEW.start_time; hi timestamp:=day+(NEW.end_time<NEW.start_time)::integer+NEW.end_time; b record; at timestamp;
BEGIN
 FOR b IN SELECT * FROM (VALUES(NEW.unpaid_break_start,NEW.unpaid_break_minutes),(NEW.paid_break_start,NEW.paid_break_minutes)) x(start_time,minutes) WHERE x.start_time IS NOT NULL AND x.minutes IS NOT NULL LOOP
  at:=day+(b.start_time<NEW.start_time)::integer+b.start_time;
  IF at<lo OR at+make_interval(mins=>b.minutes)>hi THEN RAISE EXCEPTION 'Breaks must fall inside the shift'; END IF;
 END LOOP;
 IF NEW.unpaid_break_start IS NOT NULL AND NEW.paid_break_start IS NOT NULL AND int4range(extract(epoch FROM NEW.unpaid_break_start)::integer/60,extract(epoch FROM NEW.unpaid_break_start)::integer/60+NEW.unpaid_break_minutes)
  && int4range(extract(epoch FROM NEW.paid_break_start)::integer/60,extract(epoch FROM NEW.paid_break_start)::integer/60+NEW.paid_break_minutes) THEN
  RAISE EXCEPTION 'The paid and unpaid breaks overlap';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER planning_pattern BEFORE INSERT OR UPDATE ON wms.labour_shift_patterns FOR EACH ROW EXECUTE FUNCTION wms.planning_check_pattern();

-- Copy one week's shifts, assignments and breaks to following weeks. Clock
-- times are kept when the clocks change.
CREATE FUNCTION wms.planning_copy_week(from_day date,to_day date,weeks integer,team text,OUT created integer,OUT skipped integer,OUT notes text) LANGUAGE plpgsql AS $$
DECLARE source date:=date_trunc('week',from_day::timestamp)::date; target date:=date_trunc('week',to_day::timestamp)::date;
 s record; days integer; lo timestamptz; hi timestamptz; reason text; shift bigint; seen text[]:='{}'; b record; needed text;
BEGIN
 created:=0; skipped:=0;
 IF from_day IS NULL OR to_day IS NULL THEN RAISE EXCEPTION 'Choose both weeks'; END IF;
 IF target=source THEN RAISE EXCEPTION 'Choose a different week to copy to'; END IF;
 IF coalesce(weeks,0) NOT BETWEEN 1 AND 13 THEN RAISE EXCEPTION 'Copy to between 1 and 13 weeks'; END IF;
 IF source BETWEEN target AND target+(weeks-1)*7 THEN RAISE EXCEPTION 'The weeks to fill cannot include the week being copied'; END IF;
 FOR s IN SELECT x.*,w FROM wms.labour_shifts x JOIN public."user" u ON u.id=x.user_id CROSS JOIN generate_series(0,weeks-1) w
  WHERE x.status<>'CANCELLED' AND x.starts_at>=source::timestamptz AND x.starts_at<(source+7)::timestamptz
  AND (nullif(planning_copy_week.team,'') IS NULL OR u.team_id=planning_copy_week.team) ORDER BY w,x.starts_at,x.id LOOP
  days:=target-source+s.w*7;
  lo:=s.starts_at::timestamp+days*interval '1 day'; hi:=s.ends_at::timestamp+days*interval '1 day';
  reason:=wms.planning_shift_conflict(s.user_id,lo,hi);
  IF reason IS NOT NULL THEN
   skipped:=skipped+1; seen:=seen||format('%s (%s)',wms.planning_name(s.user_id),reason); CONTINUE;
  END IF;
  INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status) VALUES(s.user_id,lo,hi,'PLANNED') RETURNING id INTO shift;
  created:=created+1;
  FOR b IN SELECT * FROM wms.labour_shift_blocks WHERE shift_id=s.id ORDER BY starts_at LOOP
   SELECT required_skill_code INTO needed FROM wms.labour_activities WHERE code=b.activity_code;
   IF b.kind='ACTIVITY' AND needed IS NOT NULL AND wms.planning_factor(s.user_id,needed,(b.starts_at::timestamp+days*interval '1 day')::date) IS NULL THEN
    seen:=seen||format('%s (not qualified, left unassigned)',wms.planning_name(s.user_id)); CONTINUE;
   END IF;
   INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code)
   VALUES(shift,b.starts_at::timestamp+days*interval '1 day',b.ends_at::timestamp+days*interval '1 day',b.kind,b.activity_code);
  END LOOP;
 END LOOP;
 IF created+skipped=0 THEN RAISE EXCEPTION 'There are no shifts to copy in that week'; END IF;
 notes:=wms.planning_notes(seen);
END $$;

-- Things a planner should look at before publishing a rota. The limits are the
-- UK working-time rules: 11 hours between shifts, 48 hours a week and a break
-- in shifts longer than six hours.
CREATE FUNCTION wms.planning_rota_checks(first_day date,last_day date) RETURNS TABLE(user_id integer,employee text,day date,issue text,detail text,severity text)
LANGUAGE sql STABLE AS $$
 WITH shifts AS (
  SELECT s.*,s.starts_at::date AS day,lag(s.ends_at) OVER(PARTITION BY s.user_id ORDER BY s.starts_at) previous_end,lag(s.starts_at) OVER(PARTITION BY s.user_id ORDER BY s.starts_at) previous_start
  FROM wms.labour_shifts s WHERE s.status<>'CANCELLED' AND s.starts_at>=(first_day-7)::timestamptz AND s.starts_at<(last_day+8)::timestamptz
 ), live AS (SELECT * FROM shifts WHERE shifts.day BETWEEN first_day AND last_day),
 found AS (
  SELECT l.user_id,l.day,'Rostered while off' issue,initcap(r.description)||' '||to_char(a.starts_at,'DD Mon HH24:MI')||' to '||to_char(a.ends_at,'DD Mon HH24:MI') detail,'danger' severity
  FROM live l JOIN wms.labour_absences a ON a.user_id=l.user_id AND a.status='APPROVED' AND a.starts_at<l.ends_at AND a.ends_at>l.starts_at
  JOIN wms.reason_codes r ON r.code=a.reason_code
  UNION ALL
  SELECT l.user_id,l.day,'No longer active','Cancel the shift or give it to someone else','danger' FROM live l JOIN public."user" u ON u.id=l.user_id WHERE NOT u.active
  UNION ALL
  SELECT DISTINCT l.user_id,l.day,'Not qualified',a.name||coalesce(', expired '||to_char(k.valid_until,'DD Mon YYYY'),''),'danger' FROM live l JOIN wms.labour_shift_blocks b ON b.shift_id=l.id JOIN wms.labour_activities a ON a.code=b.activity_code
  LEFT JOIN wms.user_labour_skills k ON k.user_id=l.user_id AND k.skill_code=a.required_skill_code
  WHERE a.required_skill_code IS NOT NULL AND wms.planning_factor(l.user_id,a.required_skill_code,b.starts_at::date) IS NULL
  UNION ALL
  SELECT l.user_id,l.day,'Less than 11 hours rest',round(extract(epoch FROM l.starts_at-l.previous_end)/3600,1)||' hours since the previous shift','warning'
  FROM live l WHERE l.starts_at-l.previous_end<interval '11 hours' AND l.starts_at-l.previous_end>interval '4 hours'
  UNION ALL
  SELECT l.user_id,l.day,'More than 13 hours in a day',to_char(l.previous_start,'HH24:MI')||' to '||to_char(l.ends_at,'HH24:MI')||' over two shifts','warning'
  FROM live l WHERE l.starts_at-l.previous_end<=interval '4 hours' AND l.ends_at-l.previous_start>interval '13 hours'
  UNION ALL
  SELECT w.user_id,w.week,CASE WHEN w.hours>48 THEN 'More than 48 hours' ELSE 'Over contracted hours' END,
   round(w.hours,1)||' hours this week'||coalesce(', contracted '||trim_scale(u.contracted_weekly_hours),''),CASE WHEN w.hours>48 THEN 'warning' ELSE 'info' END
  FROM (SELECT s.user_id,date_trunc('week',s.day::timestamp)::date week,sum(extract(epoch FROM s.ends_at-s.starts_at)/3600-coalesce(b.unpaid,0)) hours
   FROM shifts s LEFT JOIN LATERAL (SELECT sum(extract(epoch FROM ends_at-starts_at)/3600) unpaid FROM wms.labour_shift_blocks WHERE shift_id=s.id AND kind='UNPAID_BREAK') b ON true GROUP BY 1,2) w
  JOIN public."user" u ON u.id=w.user_id WHERE w.week<=last_day AND w.week+6>=first_day AND w.week>=date_trunc('week',first_day::timestamp)::date
  AND (w.hours>48 OR w.hours>u.contracted_weekly_hours)
  UNION ALL
  SELECT l.user_id,l.day,'No break in a shift over six hours',to_char(l.starts_at,'HH24:MI')||' to '||to_char(l.ends_at,'HH24:MI'),'warning'
  FROM live l WHERE l.ends_at-l.starts_at>interval '6 hours' AND NOT EXISTS(SELECT FROM wms.labour_shift_blocks WHERE shift_id=l.id AND kind<>'ACTIVITY')
  UNION ALL
  SELECT l.user_id,l.day,'Nothing assigned',to_char(l.starts_at,'HH24:MI')||' to '||to_char(l.ends_at,'HH24:MI')||' does not count towards cover','info'
  FROM live l WHERE NOT EXISTS(SELECT FROM wms.labour_shift_blocks WHERE shift_id=l.id AND kind='ACTIVITY')
  UNION ALL
  SELECT a.user_id,greatest(a.starts_at::date,first_day),'Leave to approve',initcap(r.description)||' '||to_char(a.starts_at,'DD Mon HH24:MI')||' to '||to_char(a.ends_at,'DD Mon HH24:MI'),'warning'
  FROM wms.labour_absences a JOIN wms.reason_codes r ON r.code=a.reason_code WHERE a.status='REQUESTED' AND a.starts_at<(last_day+1)::timestamptz AND a.ends_at>first_day::timestamptz
 )
 SELECT f.user_id,wms.planning_name(f.user_id),f.day,f.issue,f.detail,f.severity FROM found f
$$;

-- Everyone qualified for an activity, most available first.
CREATE FUNCTION wms.planning_cover(activity text,lo timestamptz,hi timestamptz) RETURNS TABLE(user_id integer,employee text,team text,level text,availability text,priority integer,week_hours numeric,contracted_hours numeric)
LANGUAGE sql STABLE AS $$
 SELECT u.id,wms.planning_name(u.id),t.name,l.label,
 CASE WHEN off.found THEN 'Off' WHEN s.id IS NULL THEN CASE WHEN part.found THEN 'On shift for part of this time' ELSE 'Not rostered'||CASE WHEN EXISTS(SELECT FROM wms.labour_shifts x WHERE x.user_id=u.id AND x.status<>'CANCELLED' AND (x.ends_at>lo-interval '11 hours' AND x.ends_at<=lo OR x.starts_at>=hi AND x.starts_at<hi+interval '11 hours')) THEN ', under 11 hours rest' ELSE '' END END
  WHEN doing.names IS NULL THEN 'On shift, nothing assigned' WHEN doing.same THEN 'Already assigned' ELSE 'On shift: '||doing.names END,
 CASE WHEN off.found THEN 6 WHEN s.id IS NULL THEN CASE WHEN part.found THEN 3 ELSE 4 END WHEN doing.names IS NULL THEN 1 WHEN doing.same THEN 5 ELSE 2 END,
 round(coalesce(w.hours,0),1),u.contracted_weekly_hours
 FROM wms.labour_activities a JOIN public."user" u ON u.active
 LEFT JOIN wms.user_labour_skills k ON k.user_id=u.id AND k.skill_code=a.required_skill_code AND (k.valid_until IS NULL OR k.valid_until>=lo::date)
 LEFT JOIN wms.labour_skill_levels l ON l.level=k.level
 LEFT JOIN wms.labour_teams t ON t.id=u.team_id
 LEFT JOIN wms.labour_shifts s ON s.user_id=u.id AND s.status<>'CANCELLED' AND s.starts_at<=lo AND s.ends_at>=hi
 CROSS JOIN LATERAL (SELECT EXISTS(SELECT FROM wms.labour_absences x WHERE x.user_id=u.id AND x.status='APPROVED' AND x.starts_at<hi AND x.ends_at>lo) found) off
 CROSS JOIN LATERAL (SELECT EXISTS(SELECT FROM wms.labour_shifts x WHERE x.user_id=u.id AND x.status<>'CANCELLED' AND x.starts_at<hi AND x.ends_at>lo) found) part
 LEFT JOIN LATERAL (SELECT string_agg(DISTINCT n.name,', ') names,bool_and(b.activity_code=a.code) same
  FROM wms.labour_shift_blocks b JOIN wms.labour_activities n ON n.code=b.activity_code WHERE b.shift_id=s.id AND b.starts_at<hi AND b.ends_at>lo) doing ON true
 LEFT JOIN LATERAL (SELECT sum(extract(epoch FROM x.ends_at-x.starts_at)/3600-coalesce((SELECT sum(extract(epoch FROM b.ends_at-b.starts_at)/3600) FROM wms.labour_shift_blocks b WHERE b.shift_id=x.id AND b.kind='UNPAID_BREAK'),0)) hours FROM wms.labour_shifts x WHERE x.user_id=u.id AND x.status<>'CANCELLED'
  AND x.starts_at>=date_trunc('week',lo) AND x.starts_at<date_trunc('week',lo)+interval '7 days') w ON true
 WHERE a.code=activity AND CASE WHEN a.required_skill_code IS NULL THEN u.team_id IS NOT NULL ELSE k.user_id IS NOT NULL END
$$;

-- 3. Forecast ---------------------------------------------------------------

-- The eight most recent complete days with the same weekday. A forecast for
-- any future week uses the same recent history.
CREATE FUNCTION wms.planning_history(day date) RETURNS SETOF date LANGUAGE sql STABLE AS $$
 SELECT day-7*(greatest(0,(day-current_date)/7)+i) FROM generate_series(1,8) i
$$;
CREATE OR REPLACE FUNCTION wms.planning_split(typ text,day date,total integer)
RETURNS TABLE(hour_at timestamptz,volume integer) LANGUAGE sql STABLE AS $$
 WITH past AS (
 -- OFFSET 0 reads the eight days one at a time instead of the type's whole history.
 SELECT x.hr,count(*) n FROM wms.planning_history(day) d CROSS JOIN LATERAL (SELECT extract(hour FROM o.creation_date) hr FROM wms.orders o
 WHERE o.order_type=typ AND o.cancelled_at IS NULL AND o.creation_date>=d::timestamptz AND o.creation_date<(d+1)::timestamptz OFFSET 0) x GROUP BY 1
 ), profile AS (
 SELECT h,coalesce(f.expected_orders,0) saved,coalesce(p.n,0) historic
 FROM wms.planning_hours(day) h LEFT JOIN past p ON p.hr=extract(hour FROM h)
 LEFT JOIN wms.order_forecast f ON f.order_type_code=typ AND f.planning_date=day AND f.hour_start_at=h
 ), weights AS (
 SELECT h,CASE WHEN sum(saved) OVER()>0 THEN saved WHEN sum(historic) OVER()>0 THEN historic ELSE 1 END w FROM profile
 ), shares AS (SELECT h,total*w::numeric/sum(w) OVER() n FROM weights)
 SELECT h,(floor(n)+CASE WHEN row_number() OVER(ORDER BY n-floor(n) DESC,h)<=total-sum(floor(n)) OVER() THEN 1 ELSE 0 END)::integer FROM shares ORDER BY h
$$;
CREATE OR REPLACE FUNCTION wms.planning_check_forecast() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM wms.order_types WHERE code=NEW.order_type_code FOR NO KEY UPDATE;
 IF NEW.hour_start_at IS NOT NULL AND NOT EXISTS(
  SELECT FROM wms.planning_hours(NEW.planning_date) h WHERE h=NEW.hour_start_at
 ) THEN RAISE EXCEPTION 'Forecast hour must be an actual hour of the warehouse day'; END IF;
 IF EXISTS(SELECT FROM wms.order_forecast f WHERE f.order_type_code=NEW.order_type_code
  AND f.planning_date=NEW.planning_date AND (f.hour_start_at IS NULL)<>(NEW.hour_start_at IS NULL)) THEN
  RAISE EXCEPTION 'A day must contain either a daily forecast or hourly forecasts';
 END IF;
 RETURN NEW;
END $$;
-- Average the recent weeks each order type has actually been trading, then
-- apply the planner's uplift. Existing figures are kept unless overwritten.
DROP FUNCTION wms.planning_generate(date);
CREATE FUNCTION wms.planning_generate(first_day date,days integer,uplift numeric,overwrite boolean,OUT created integer,OUT kept integer,OUT no_history text) LANGUAGE plpgsql AS $$
DECLARE typ record; day date; average numeric; silent text[]:='{}';
BEGIN
 created:=0; kept:=0;
 IF first_day IS NULL THEN RAISE EXCEPTION 'Choose the first day'; END IF;
 IF coalesce(days,0) NOT BETWEEN 1 AND 91 THEN RAISE EXCEPTION 'Forecast between 1 and 91 days at a time'; END IF;
 IF coalesce(uplift,0) NOT BETWEEN -100 AND 1000 THEN RAISE EXCEPTION 'The increase must be between -100 and 1000 percent'; END IF;
 FOR typ IN SELECT t.code,t.name,(SELECT min(o.creation_date)::date FROM wms.orders o WHERE o.order_type=t.code AND o.creation_date>=(current_date-63)::timestamptz AND o.cancelled_at IS NULL) recent,
   (SELECT min(o.creation_date)::date FROM wms.orders o WHERE o.order_type=t.code) first_order
   FROM wms.order_types t WHERE t.active ORDER BY t.code LOOP
  IF typ.recent IS NULL THEN silent:=silent||typ.name; CONTINUE; END IF;
  FOR day IN SELECT first_day+i FROM generate_series(0,days-1) i LOOP
   IF EXISTS(SELECT FROM wms.order_forecast WHERE order_type_code=typ.code AND planning_date=day) THEN
    IF NOT coalesce(overwrite,false) THEN kept:=kept+1; CONTINUE; END IF;
    DELETE FROM wms.order_forecast WHERE order_type_code=typ.code AND planning_date=day;
   END IF;
   SELECT avg((SELECT count(*) FROM wms.orders o WHERE o.order_type=typ.code AND o.cancelled_at IS NULL AND o.creation_date>=d::timestamptz AND o.creation_date<(d+1)::timestamptz))
   INTO average FROM wms.planning_history(day) d WHERE d>=typ.first_order;
   -- No matching weekday since the type's first order: nothing to average yet.
   CONTINUE WHEN average IS NULL;
   INSERT INTO wms.order_forecast SELECT typ.code,day,hour_at,volume FROM wms.planning_split(typ.code,day,round(average*(1+coalesce(uplift,0)/100))::integer);
   created:=created+1;
  END LOOP;
 END LOOP;
 no_history:=coalesce(array_to_string(silent,', '),'');
END $$;

-- 4. Work and cover ---------------------------------------------------------

-- The site is closed on a day when every order type is forecast at zero.
CREATE FUNCTION wms.planning_closed(day date) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT coalesce(bool_and(expected_orders=0),false) FROM wms.order_forecast WHERE planning_date=day
$$;
CREATE INDEX order_forecast_date ON wms.order_forecast(planning_date);
-- Stop a page action with a message, undoing anything it changed.
CREATE FUNCTION wms.planning_refuse(message text) RETURNS text LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '%',message; END $$;
-- A typed time such as 08:00 or 0800.
CREATE FUNCTION wms.planning_time_of(typed text,otherwise time) RETURNS time LANGUAGE plpgsql STABLE AS $$
BEGIN
 RETURN coalesce(nullif(btrim(typed),'')::time,otherwise);
EXCEPTION WHEN data_exception THEN RAISE EXCEPTION '% is not a time. Use 24-hour time, such as 08:00',typed;
END $$;
-- Cancel shifts that have not started, for one employee, a team or everyone.
CREATE FUNCTION wms.planning_cancel_shifts(employee integer,team text,first_day date,last_day date) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
 IF first_day IS NULL OR last_day IS NULL OR last_day<first_day THEN RAISE EXCEPTION 'The last day must be on or after the first day'; END IF;
 UPDATE wms.labour_shifts s SET status='CANCELLED' FROM public."user" u WHERE u.id=s.user_id AND s.status<>'CANCELLED' AND s.starts_at>now()
  AND s.starts_at>=first_day::timestamptz AND s.starts_at<(last_day+1)::timestamptz
  AND CASE WHEN employee IS NOT NULL THEN u.id=employee ELSE nullif(team,'') IS NULL OR u.team_id=team END;
 GET DIAGNOSTICS n=ROW_COUNT; RETURN n;
END $$;
-- When an order arriving at this time normally leaves: the first collection
-- after its cut-off on a day the site runs. A cut-off later in the day than the
-- collection belongs to the next day's collection.
CREATE FUNCTION wms.planning_dispatch(arrival timestamptz,cutoff time,dispatch time,weekends boolean) RETURNS timestamptz LANGUAGE plpgsql STABLE AS $$
DECLARE d date:=arrival::date+(arrival::time>=coalesce(cutoff,dispatch))::integer+(coalesce(cutoff,dispatch)>dispatch)::integer;
BEGIN
 IF dispatch IS NULL OR arrival IS NULL THEN RETURN NULL; END IF;
 FOR i IN 0..14 LOOP
  IF (weekends OR extract(isodow FROM d)<6) AND NOT wms.planning_closed(d) THEN RETURN (d+dispatch)::timestamptz; END IF;
  d:=d+1;
 END LOOP;
 RETURN NULL;
END $$;

DROP VIEW wms.planning_backlog;
CREATE VIEW wms.planning_backlog AS
 WITH lines AS MATERIALIZED (
 SELECT l.id,l.order_id,l.fulfilment_quantity FROM wms.orders o JOIN wms.orderlines l ON l.order_id=o.id
 WHERE o.cancelled_at IS NULL AND o.status NOT IN ('SHIPPED','CANCELLED')
 ), shipped AS (
 SELECT s.orderline_id,sum(s.quantity) quantity FROM lines l JOIN wms.outbound_shipment_lines s ON s.orderline_id=l.id AND s.status='SHIPPED' GROUP BY 1
 ), stock AS (
 SELECT a.orderline_id,sum(a.quantity) FILTER(WHERE a.status='ALLOCATED') allocated,sum(a.quantity) FILTER(WHERE a.status='COMMITTED') picked,
 sum(a.quantity) FILTER(WHERE a.status='COMMITTED' AND c.packing_close->'request' IS NOT NULL) packed
 FROM lines l JOIN wms.allocations a ON a.orderline_id=l.id AND a.status IN ('ALLOCATED','COMMITTED')
 LEFT JOIN wms.inventory i ON i.id=a.inventory_id LEFT JOIN wms.containers c ON c.id=i.container_id GROUP BY 1
 ), waiting AS (
 SELECT DISTINCT q.orderline_id FROM lines l JOIN wms.allocation_queue q ON q.orderline_id=l.id AND q.status='FAILED'
 ), remaining AS (
 SELECT l.order_id,
 count(*) FILTER(WHERE left_to_ship>coalesce(s.picked,0) AND NOT short) remaining_pick_lines,
 count(*) FILTER(WHERE left_to_ship>coalesce(s.picked,0) AND short) waiting_lines,
 sum(greatest(0,left_to_ship-coalesce(s.packed,0))) FILTER(WHERE NOT short) remaining_pack_units,sum(l.fulfilment_quantity) ordered
 FROM lines l LEFT JOIN shipped x ON x.orderline_id=l.id LEFT JOIN stock s ON s.orderline_id=l.id LEFT JOIN waiting w ON w.orderline_id=l.id
 CROSS JOIN LATERAL (SELECT greatest(0,l.fulfilment_quantity-coalesce(x.quantity,0)) left_to_ship,w.orderline_id IS NOT NULL AND coalesce(s.allocated,0)=0 short) n
 GROUP BY l.order_id HAVING sum(left_to_ship)>0
 ), rates AS (
 SELECT t.code,bool_or(a.operation='PICK') has_pick,
 CASE WHEN bool_and(a.seconds_per_unit IS NOT NULL) FILTER(WHERE a.operation='PICK') THEN
 sum(w.units_per_order*a.seconds_per_unit) FILTER(WHERE a.operation='PICK')/nullif(sum(w.units_per_order) FILTER(WHERE a.operation='PICK'),0) END pick_rate,
 CASE WHEN bool_and(a.seconds_per_unit IS NOT NULL) FILTER(WHERE a.operation='PACK') THEN
 sum(w.units_per_order*a.seconds_per_unit) FILTER(WHERE a.operation='PACK') END pack_seconds
 FROM wms.order_types t CROSS JOIN LATERAL (SELECT DISTINCT ON (activity_code) activity_code,units_per_order FROM wms.labour_workload_factors
 WHERE order_type_code=t.code AND effective_from<=current_date ORDER BY activity_code,effective_from DESC) w
 JOIN wms.labour_activities a ON a.code=w.activity_code GROUP BY t.code
 ), due AS MATERIALIZED (
 SELECT o.id,o.customer,o.order_type,o.status,j.planned_departure,least(CASE
  WHEN o.ship_by_date IS NULL THEN wms.planning_dispatch(o.creation_date,t.order_cutoff,t.dispatch_time,t.weekend_dispatch)
  -- A promise with no time of day means that day's normal collection.
  WHEN o.ship_by_date::time='00:00' AND t.dispatch_time IS NOT NULL THEN (o.ship_by_date::date+t.dispatch_time)::timestamptz
  ELSE o.ship_by_date END,j.planned_departure) deadline,
 j.planned_departure>o.ship_by_date promise_conflict
 FROM remaining r JOIN wms.orders o ON o.id=r.order_id LEFT JOIN wms.order_types t ON t.code=o.order_type
 LEFT JOIN wms.outbound_shipments s ON s.id=o.planned_outbound_shipment_id AND s.status<>'CANCELLED'
 LEFT JOIN wms.journeys j ON j.id=s.journey_id AND j.cancelled_at IS NULL
 )
 SELECT d.id order_id,d.customer,d.order_type,d.status,d.deadline,d.promise_conflict,
 -- Orders more than a week late are listed but no longer hold staff time.
 CASE WHEN d.deadline IS NULL THEN 'NO_DATE' WHEN d.deadline<now()-interval '7 days' THEN 'OLD' WHEN d.deadline<now() THEN 'OVERDUE' ELSE 'DUE' END timing,
 r.remaining_pick_lines,r.waiting_lines,coalesce(r.remaining_pack_units,0) remaining_pack_units,
 CASE WHEN r.remaining_pick_lines=0 THEN 0 ELSE r.remaining_pick_lines*CASE WHEN f.has_pick THEN f.pick_rate ELSE p.seconds_per_unit END/60 END pick_minutes,
 CASE WHEN coalesce(r.remaining_pack_units,0)=0 THEN 0 ELSE r.remaining_pack_units::numeric/nullif(r.ordered,0)*f.pack_seconds/60 END pack_minutes
 FROM due d JOIN remaining r ON r.order_id=d.id LEFT JOIN rates f ON f.code=d.order_type LEFT JOIN wms.labour_activities p ON p.code='PICK';

-- Forecast orders that have not arrived yet, with the collection they are
-- expected to catch. A daily figure is spread over the usual arrival hours.
CREATE FUNCTION wms.planning_expected(first_day date,last_day date) RETURNS TABLE(order_type text,arrives timestamptz,due timestamptz,orders numeric) LANGUAGE sql STABLE AS $$
 WITH hours AS (
 SELECT f.order_type_code,f.hour_start_at h,f.expected_orders n FROM wms.order_forecast f WHERE f.planning_date BETWEEN first_day AND last_day AND f.hour_start_at IS NOT NULL
 UNION ALL
 SELECT f.order_type_code,s.hour_at,s.volume FROM wms.order_forecast f CROSS JOIN LATERAL wms.planning_split(f.order_type_code,f.planning_date,f.expected_orders) s
 WHERE f.planning_date BETWEEN first_day AND last_day AND f.hour_start_at IS NULL
 )
 SELECT t.code,h.h,wms.planning_dispatch(h.h,t.order_cutoff,t.dispatch_time,t.weekend_dispatch),v.n
 FROM hours h JOIN wms.order_types t ON t.code=h.order_type_code AND t.active
 CROSS JOIN LATERAL (SELECT greatest(0,h.n-CASE WHEN h.h>now() THEN 0 ELSE (SELECT count(*) FROM wms.orders o WHERE o.order_type=t.code AND o.creation_date>=h.h AND o.creation_date<h.h+interval '1 hour') END)::numeric n) v
 WHERE h.h+interval '1 hour'>now() AND v.n>0
$$;
-- Minutes of each activity one order of a type needs on a day.
CREATE FUNCTION wms.planning_order_minutes(typ text,day date) RETURNS TABLE(activity_code text,operation text,minutes numeric) LANGUAGE sql STABLE AS $$
 SELECT a.code,a.operation,w.units_per_order*a.seconds_per_unit/60 FROM (SELECT DISTINCT ON (activity_code) activity_code,units_per_order FROM wms.labour_workload_factors
 WHERE order_type_code=typ AND effective_from<=day ORDER BY activity_code,effective_from DESC) w JOIN wms.labour_activities a ON a.code=w.activity_code
$$;
DROP FUNCTION wms.planning_demand(date);

CREATE OR REPLACE FUNCTION wms.planning_available(day date) RETURNS TABLE(hour_at timestamptz,user_id integer,activity_code text,shift_status text,available_minutes numeric,standard_minutes numeric)
LANGUAGE sql STABLE AS $$
 WITH slots AS (
 SELECT h,s.user_id,s.id,s.status,tstzrange(s.starts_at,s.ends_at)*tstzrange(h,h+interval '1 hour') r
 FROM wms.planning_hours(day) h JOIN wms.labour_shifts s ON s.starts_at<h+interval '1 hour' AND s.ends_at>h AND s.status<>'CANCELLED'
 JOIN public."user" u ON u.id=s.user_id AND u.active WHERE s.starts_at<(day+1)::timestamptz AND s.ends_at>day::timestamptz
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

DROP FUNCTION wms.planning_interval_capacity(timestamptz,timestamptz);
CREATE FUNCTION wms.planning_interval_capacity(lo timestamptz,hi timestamptz)
RETURNS TABLE(activity_code text,operation text,minutes numeric,people integer) LANGUAGE sql STABLE AS $$
 WITH slices AS (
 SELECT b.activity_code,s.user_id,b.starts_at::date AS day,unnest(tstzmultirange(tstzrange(b.starts_at,b.ends_at)*tstzrange(lo,hi))-
 coalesce((SELECT range_agg(tstzrange(a.starts_at,a.ends_at)) FROM wms.labour_absences a WHERE a.user_id=s.user_id AND a.status='APPROVED' AND a.starts_at<hi AND a.ends_at>lo),'{}')) span
 FROM wms.labour_shift_blocks b JOIN wms.labour_shifts s ON s.id=b.shift_id JOIN public."user" u ON u.id=s.user_id AND u.active
 WHERE b.starts_at<hi AND b.ends_at>lo AND b.kind='ACTIVITY' AND s.status<>'CANCELLED'
 ), rated AS (
 SELECT x.activity_code,a.operation,x.user_id,sum(extract(epoch FROM upper(span)-lower(span))/60)*coalesce(wms.planning_factor(x.user_id,a.required_skill_code,x.day),0) minutes
 FROM slices x JOIN wms.labour_activities a ON a.code=x.activity_code GROUP BY 1,2,3,x.day,a.required_skill_code
 )
 SELECT r.activity_code,r.operation,sum(r.minutes),count(DISTINCT r.user_id) FILTER(WHERE r.minutes>0)::integer FROM rated r GROUP BY 1,2
$$;

-- The fewest extra people at the standard rate, working the eight hours before
-- a collection, who would finish everything due by it. Work can only be picked
-- once it has arrived and packed once it has been picked. The first arrays hold
-- the work in priority order with the interval it arrives in, the last the
-- minutes already covered in each interval up to the collection. Returns
-- nothing when no number of people would be enough.
CREATE FUNCTION wms.planning_extra_people(due timestamptz,arrives integer[],picking numeric[],packing numeric[],ready numeric[],lo timestamptz[],hi timestamptz[],pick_cover numeric[],pack_cover numeric[])
RETURNS TABLE(pickers integer,packers integer,since timestamptz) LANGUAGE plpgsql STABLE AS $$
DECLARE
 m integer:=cardinality(lo); n integer:=cardinality(picking); helper numeric[]; pick_in numeric[]; pack_in numeric[]; ready_in numeric[]; left_to_pick numeric[];
 needed integer:=0; tried integer; k integer; a numeric:=0; h numeric:=0; room numeric; done numeric; i integer; j integer; first_open integer;
BEGIN
 since:=greatest(lo[1],due-interval '8 hours');
 SELECT array_agg(greatest(0,extract(epoch FROM t.hi-greatest(t.lo,since))/60) ORDER BY t.n) INTO helper FROM unnest(lo,hi) WITH ORDINALITY t(lo,hi,n);
 pick_in:=array_fill(0::numeric,ARRAY[m]); ready_in:=pick_in;
 FOR i IN 1..n LOOP
  pick_in[arrives[i]]:=pick_in[arrives[i]]+picking[i]; ready_in[arrives[i]]:=ready_in[arrives[i]]+ready[i];
 END LOOP;
 -- Whatever arrives after any moment must fit in the time after it.
 FOR j IN REVERSE m..1 LOOP
  a:=a+pick_in[j]-pick_cover[j]; h:=h+helper[j];
  IF a>0.4 THEN
   IF h<=0 THEN RETURN; END IF;
   needed:=greatest(needed,ceil((a-0.4)/h)::integer);
  END IF;
 END LOOP;
 tried:=needed;
 LOOP
  -- What becomes ready to pack in each interval with this many pickers.
  left_to_pick:=picking; pack_in:=ready_in; first_open:=1;
  FOR j IN 1..m LOOP
   room:=pick_cover[j]+tried*helper[j];
   WHILE first_open<=n AND left_to_pick[first_open]<=0 LOOP first_open:=first_open+1; END LOOP;
   FOR i IN first_open..n LOOP
    EXIT WHEN room<=0;
    CONTINUE WHEN arrives[i]>j OR left_to_pick[i]<=0;
    done:=least(room,left_to_pick[i]); room:=room-done; left_to_pick[i]:=left_to_pick[i]-done;
    pack_in[j]:=pack_in[j]+(packing[i]-ready[i])*done/picking[i];
   END LOOP;
  END LOOP;
  k:=0; a:=0; h:=0;
  FOR j IN REVERSE m..1 LOOP
   a:=a+pack_in[j]-pack_cover[j]; h:=h+helper[j];
   IF a>0.4 THEN
    IF h<=0 THEN k:=NULL; EXIT; END IF;
    k:=greatest(k,ceil((a-0.4)/h)::integer);
   END IF;
  END LOOP;
  IF pickers IS NULL OR tried+k<pickers+packers THEN pickers:=tried; packers:=k; END IF;
  tried:=tried+1;
  EXIT WHEN tried>=pickers+packers OR tried>needed+12;
 END LOOP;
 IF packers IS NOT NULL THEN RETURN NEXT; END IF;
END $$;

-- Work through every known and expected collection in time order. Earlier
-- collections keep priority until their work clears, and forecast work can
-- only start once the hour it arrives in has passed.
DROP FUNCTION wms.planning_deadlines(date);
CREATE FUNCTION wms.planning_deadlines(until_day date) RETURNS TABLE(dispatch_by timestamptz,timing text,orders bigint,expected_orders bigint,waiting_orders bigint,
 pick_minutes numeric,pack_minutes numeric,pick_minutes_late numeric,pack_minutes_late numeric,extra_pickers integer,extra_packers integer,helped_from timestamptz,
 cleared_by timestamptz,missing_standards boolean)
LANGUAGE plpgsql STABLE AS $$
DECLARE
 started timestamptz:=now(); horizon timestamptz:=(until_day+1)::timestamptz; stop_at timestamptz; previous_edge timestamptz:=started; edge timestamptz;
 due timestamptz[]; opens timestamptz[]; known bigint[]; expected numeric[]; waiting bigint[]; incomplete boolean[];
 picking numeric[]; packing numeric[]; ready numeric[]; pick_total numeric[]; pack_total numeric[]; ready_total numeric[]; pick_late numeric[]; pack_late numeric[];
 lo timestamptz[]:='{}'; hi timestamptz[]:='{}'; pick_cover numeric[]:='{}'; pack_cover numeric[]:='{}'; arrives integer[];
 i integer; n integer:=0; m integer; rows integer; next_row integer:=1; pick_left numeric; pack_left numeric; done numeric; cleared timestamptz; possible boolean;
BEGIN
 SELECT array_agg(w.due ORDER BY w.due,w.opens),array_agg(w.opens ORDER BY w.due,w.opens),array_agg(w.n ORDER BY w.due,w.opens),array_agg(e ORDER BY w.due,w.opens),
 array_agg(q ORDER BY w.due,w.opens),array_agg(w.m ORDER BY w.due,w.opens),array_agg(p ORDER BY w.due,w.opens),array_agg(k ORDER BY w.due,w.opens),array_agg(r ORDER BY w.due,w.opens)
 INTO due,opens,known,expected,waiting,incomplete,picking,packing,ready FROM (
  SELECT CASE WHEN b.timing='OVERDUE' THEN started ELSE b.deadline END due,started opens,count(*) n,0::numeric e,count(*) FILTER(WHERE b.waiting_lines>0) q,
  bool_or(b.pick_minutes IS NULL OR b.pack_minutes IS NULL) m,coalesce(sum(b.pick_minutes),0) p,coalesce(sum(b.pack_minutes),0) k,
  coalesce(sum(b.pack_minutes) FILTER(WHERE b.remaining_pick_lines=0),0) r
  FROM wms.planning_backlog b WHERE b.timing='OVERDUE' OR b.timing='DUE' AND b.deadline<horizon GROUP BY 1
  UNION ALL
  SELECT x.due,greatest(started,x.arrives+interval '1 hour'),0,sum(x.orders),0,bool_or(y.missing),coalesce(sum(x.orders*y.pick),0),coalesce(sum(x.orders*y.pack),0),
  coalesce(sum(x.orders*y.pack) FILTER(WHERE coalesce(y.pick,0)=0),0)
  FROM wms.planning_expected(current_date,until_day) x CROSS JOIN LATERAL (
   SELECT sum(minutes) FILTER(WHERE operation='PICK') pick,sum(minutes) FILTER(WHERE operation='PACK') pack,
   coalesce(bool_or(minutes IS NULL AND operation IS NOT NULL),false) OR count(*) FILTER(WHERE operation IS NOT NULL)=0 missing FROM wms.planning_order_minutes(x.order_type,x.arrives::date)) y
  WHERE x.due<horizon AND x.due>started GROUP BY 1,2) w;
 rows:=coalesce(cardinality(due),0);
 pick_total:=picking; pack_total:=packing; ready_total:=ready; pick_late:=picking; pack_late:=packing; arrives:=array_fill(NULL::integer,ARRAY[greatest(rows,1)]);
 IF rows>0 THEN
  -- Overdue work is followed to the end of the last day to say when it clears.
  stop_at:=CASE WHEN due[1]=started THEN horizon ELSE due[rows] END;
  FOR edge IN SELECT DISTINCT t FROM (
   SELECT unnest(due) t UNION ALL SELECT generate_series(date_trunc('hour',started)+interval '1 hour',horizon,interval '1 hour')
   UNION ALL SELECT starts_at FROM wms.labour_shift_blocks WHERE starts_at BETWEEN started AND horizon
   UNION ALL SELECT ends_at FROM wms.labour_shift_blocks WHERE ends_at BETWEEN started AND horizon
   UNION ALL SELECT starts_at FROM wms.labour_absences WHERE starts_at BETWEEN started AND horizon AND status='APPROVED'
   UNION ALL SELECT ends_at FROM wms.labour_absences WHERE ends_at BETWEEN started AND horizon AND status='APPROVED') edges WHERE t>started AND t<=stop_at ORDER BY t
  LOOP
   EXIT WHEN previous_edge>=due[rows] AND cleared IS NOT NULL;
   SELECT coalesce(sum(minutes) FILTER(WHERE operation='PICK'),0),coalesce(sum(minutes) FILTER(WHERE operation='PACK'),0)
   INTO pick_left,pack_left FROM wms.planning_interval_capacity(previous_edge,edge);
   n:=n+1; lo[n]:=previous_edge; hi[n]:=edge; pick_cover[n]:=pick_left; pack_cover[n]:=pack_left;
   FOR i IN 1..rows LOOP
    CONTINUE WHEN opens[i]>previous_edge;
    CONTINUE WHEN picking[i]<=0 AND packing[i]<=0;
    EXIT WHEN pick_left<=0 AND pack_left<=0;
    done:=least(pick_left,picking[i]);
    ready[i]:=ready[i]+CASE WHEN picking[i]>0 THEN (packing[i]-ready[i])*done/picking[i] ELSE 0 END;
    pick_left:=pick_left-done; picking[i]:=picking[i]-done;
    done:=least(pack_left,ready[i]); pack_left:=pack_left-done; ready[i]:=ready[i]-done; packing[i]:=packing[i]-done;
   END LOOP;
   IF cleared IS NULL AND (due[1]>started OR picking[1]+packing[1]<0.5) THEN cleared:=edge; END IF;
   FOR i IN 1..rows LOOP
    IF arrives[i] IS NULL AND opens[i]<=lo[n] THEN arrives[i]:=n; END IF;
    IF due[i]=edge THEN pick_late[i]:=picking[i]; pack_late[i]:=packing[i]; END IF;
   END LOOP;
   previous_edge:=edge;
  END LOOP;
   WHILE next_row<=rows LOOP
   edge:=due[next_row]; dispatch_by:=CASE WHEN edge>started THEN edge END; timing:=CASE WHEN edge>started THEN 'DUE' ELSE 'OVERDUE' END;
   orders:=0; expected_orders:=0; waiting_orders:=0; pick_minutes:=0; pack_minutes:=0; pick_minutes_late:=0; pack_minutes_late:=0; missing_standards:=false;
   extra_pickers:=0; extra_packers:=0; helped_from:=NULL; cleared_by:=NULL;
   WHILE next_row<=rows AND due[next_row]=edge LOOP
    orders:=orders+known[next_row]; expected_orders:=expected_orders+expected[next_row]; waiting_orders:=waiting_orders+waiting[next_row];
    pick_minutes:=pick_minutes+pick_total[next_row]; pack_minutes:=pack_minutes+pack_total[next_row];
    pick_minutes_late:=pick_minutes_late+pick_late[next_row]; pack_minutes_late:=pack_minutes_late+pack_late[next_row];
    missing_standards:=missing_standards OR incomplete[next_row]; next_row:=next_row+1;
   END LOOP;
   IF edge=started THEN
    extra_pickers:=NULL; extra_packers:=NULL; IF pick_minutes+pack_minutes>=0.5 THEN cleared_by:=cleared; END IF;
   ELSIF pick_minutes_late+pack_minutes_late>=0.5 THEN
    SELECT count(*) INTO m FROM unnest(hi) h WHERE h<=edge;
    -- Forecast orders arriving too close to the collection cannot make it.
    SELECT coalesce(sum(p+k),0)<0.5 INTO possible FROM unnest(arrives,pick_total,pack_total,due) u(a,p,k,d) WHERE d=edge AND (a IS NULL OR a>m);
    extra_pickers:=NULL; extra_packers:=NULL;
    IF possible THEN
     SELECT x.pickers,x.packers,x.since INTO extra_pickers,extra_packers,helped_from FROM (
      SELECT array_agg(a ORDER BY o) a,array_agg(p ORDER BY o) p,array_agg(k ORDER BY o) k,array_agg(q ORDER BY o) q
      FROM unnest(arrives[1:next_row-1],pick_total[1:next_row-1],pack_total[1:next_row-1],ready_total[1:next_row-1]) WITH ORDINALITY u(a,p,k,q,o) WHERE a<=m) u
     CROSS JOIN LATERAL wms.planning_extra_people(edge,u.a,u.p,u.k,u.q,lo[1:m],hi[1:m],pick_cover[1:m],pack_cover[1:m]) x;
    END IF;
   END IF;
   pick_minutes:=round(pick_minutes,2); pack_minutes:=round(pack_minutes,2); pick_minutes_late:=round(pick_minutes_late,2); pack_minutes_late:=round(pack_minutes_late,2);
   RETURN NEXT;
  END LOOP;
 END IF;
 -- Work that cannot be tied to a collection stays visible underneath.
 RETURN QUERY SELECT NULL::timestamptz,x.kind,sum(x.n)::bigint,sum(x.e)::bigint,sum(x.w)::bigint,round(sum(x.p),2),round(sum(x.k),2),NULL::numeric,NULL::numeric,
 NULL::integer,NULL::integer,NULL::timestamptz,NULL::timestamptz,bool_or(x.m) FROM (
  SELECT b.timing kind,count(*) n,0::numeric e,count(*) FILTER(WHERE b.waiting_lines>0) w,coalesce(sum(b.pick_minutes),0) p,coalesce(sum(b.pack_minutes),0) k,bool_or(b.pick_minutes IS NULL OR b.pack_minutes IS NULL) m
  FROM wms.planning_backlog b WHERE b.timing IN ('NO_DATE','OLD') GROUP BY 1
  UNION ALL SELECT 'NO_DATE',0,sum(e.orders),0,0,0,false FROM wms.planning_expected(current_date,until_day) e WHERE e.due IS NULL HAVING sum(e.orders)>0) x GROUP BY x.kind;
END $$;
-- Extra people in words: "3 pickers and 1 packer from 14:00".
CREATE FUNCTION wms.planning_help_text(pickers integer,packers integer,since timestamptz) RETURNS text LANGUAGE sql STABLE AS $$
 SELECT string_agg(n||' '||who||CASE WHEN n=1 THEN '' ELSE 's' END,' and ' ORDER BY who DESC)||CASE WHEN since<=now()+interval '5 minutes' THEN ' now' ELSE ' from '||to_char(since,CASE WHEN since::date=current_date THEN 'HH24:MI' ELSE 'Dy HH24:MI' END) END
 FROM (VALUES('picker',pickers),('packer',packers)) v(who,n) WHERE n>0
$$;

-- Hours and people needed each day against the people assigned. Work counts on
-- the day it must leave, or the day it arrives when that is unknown. Today
-- shows what is still to do against the time still to come.
CREATE FUNCTION wms.planning_staffing(first_day date,days integer,hours_per_person numeric) RETURNS TABLE(day date,activity_code text,activity text,open_hours numeric,forecast_hours numeric,
 needed_hours numeric,assigned_hours numeric,assigned_people integer,short_hours numeric,people_needed integer,people_short integer,missing_standards boolean)
LANGUAGE sql STABLE AS $$
 WITH calendar AS (SELECT d::date d FROM generate_series(greatest(first_day,current_date)::timestamp,(first_day+least(days,31)-1)::timestamp,interval '1 day') d),
 known AS (
  SELECT CASE WHEN b.timing='OVERDUE' THEN current_date ELSE b.deadline::date END d,b.* FROM wms.planning_backlog b WHERE b.timing IN ('OVERDUE','DUE')
 ), work AS (
  SELECT k.d,v.code,sum(v.minutes) open,0::numeric forecast,bool_or(v.minutes IS NULL) missing FROM known k CROSS JOIN LATERAL (
   VALUES('PICK',k.pick_minutes),('PACK',k.pack_minutes)) v(code,minutes) GROUP BY 1,2
  UNION ALL
  SELECT k.d,m.activity_code,sum(k.n*m.minutes),0,bool_or(m.minutes IS NULL) FROM (SELECT d,order_type,count(*) n FROM known GROUP BY 1,2) k
  CROSS JOIN LATERAL wms.planning_order_minutes(k.order_type,k.d) m WHERE m.operation IS NULL GROUP BY 1,2
  UNION ALL
  SELECT coalesce(e.due,e.arrives)::date,coalesce(m.operation,m.activity_code,'PICK'),0,sum(e.orders*m.minutes),bool_or(m.minutes IS NULL)
  FROM wms.planning_expected(current_date,first_day+least(days,31)-1) e LEFT JOIN LATERAL wms.planning_order_minutes(e.order_type,e.arrives::date) m ON true GROUP BY 1,2
 ), need AS (
  SELECT d,code,coalesce(sum(open),0)/60 open,coalesce(sum(forecast),0)/60 forecast,bool_or(missing) missing FROM work GROUP BY 1,2
 ), cover AS (
  SELECT c.d,coalesce(x.operation,x.activity_code) code,sum(x.minutes)/60 hours,sum(x.people)::integer people
  FROM calendar c CROSS JOIN LATERAL wms.planning_interval_capacity(greatest(now(),c.d::timestamptz),(c.d+1)::timestamptz) x GROUP BY 1,2
 )
 SELECT c.d,k.code,coalesce(a.name,initcap(k.code)),round(coalesce(n.open,0),1),round(coalesce(n.forecast,0),1),round(t.needed,1),round(t.assigned,1),coalesce(v.people,0),
 round(greatest(0,t.needed-t.assigned),1),ceil(round(t.needed,2)/h.each)::integer,ceil(round(greatest(0,t.needed-t.assigned),2)/h.each)::integer,coalesce(n.missing,false)
 FROM calendar c CROSS JOIN (SELECT code FROM need UNION SELECT code FROM cover UNION VALUES('PICK'),('PACK')) k
 LEFT JOIN need n ON n.d=c.d AND n.code=k.code LEFT JOIN cover v ON v.d=c.d AND v.code=k.code LEFT JOIN wms.labour_activities a ON a.code=k.code
 CROSS JOIN LATERAL (SELECT coalesce(n.open,0)+coalesce(n.forecast,0) needed,coalesce(v.hours,0) assigned) t
  -- Nobody can give a full day to today's work once the day is under way.
 CROSS JOIN LATERAL (SELECT CASE WHEN c.d>current_date THEN hours_per_person ELSE least(hours_per_person,greatest(0.5,extract(epoch FROM coalesce(
  (SELECT least(max(ends_at),(c.d+1)::timestamptz) FROM wms.labour_shifts WHERE status<>'CANCELLED' AND starts_at<(c.d+1)::timestamptz AND ends_at>now()),(c.d+1)::timestamptz)-now())/3600)) END each) h
 WHERE hours_per_person>0 AND (n.code IS NOT NULL OR v.code IS NOT NULL OR k.code IN ('PICK','PACK'))
$$;

-- 5. Time and productivity --------------------------------------------------

-- When recorded time ends if nobody stops it: at the end of the rostered
-- shift, or twelve hours after it started when there is no shift.
CREATE FUNCTION wms.planning_time_limit(employee integer,started timestamptz) RETURNS timestamptz LANGUAGE sql STABLE AS $$
 SELECT coalesce((SELECT max(ends_at) FROM wms.labour_shifts WHERE user_id=employee AND status<>'CANCELLED'
 AND starts_at<=started+interval '1 hour' AND ends_at>started),started+interval '12 hours')
$$;
-- Recorded work periods. Time still open four hours after its limit was
-- forgotten: it no longer counts as running and the next start closes it.
CREATE VIEW wms.planning_sessions AS
 SELECT s.session_ref,s.user_id,s.activity_code,s.occurred_at started_at,e.occurred_at stopped_at,
 CASE WHEN e.id IS NULL THEN least(now(),wms.planning_time_limit(s.user_id,s.occurred_at)) ELSE e.occurred_at END counted_to,
 CASE WHEN e.id IS NULL THEN now()<=wms.planning_time_limit(s.user_id,s.occurred_at)+interval '4 hours' ELSE false END running,
 s.productivity_factor,s.recorded_by
 FROM wms.user_activity_log s LEFT JOIN wms.user_activity_log e ON e.event_key='STOP:'||s.session_ref
 WHERE s.event_type='START' AND NOT EXISTS(SELECT FROM wms.user_activity_log v WHERE v.event_key='VOID:'||s.session_ref);

CREATE OR REPLACE FUNCTION wms.planning_performed_activity(employee integer,operation_code text) RETURNS text LANGUAGE sql STABLE AS $$
 WITH running AS (
 SELECT s.activity_code,s.occurred_at FROM wms.user_activity_log s WHERE s.user_id=employee AND s.event_type='START' AND s.occurred_at>now()-interval '1 day'
 AND NOT EXISTS(SELECT FROM wms.user_activity_log e WHERE e.event_key IN ('STOP:'||s.session_ref,'VOID:'||s.session_ref)) ORDER BY s.id DESC LIMIT 1
 ), candidates AS (
 SELECT activity_code,1 priority FROM running WHERE now()<=wms.planning_time_limit(employee,occurred_at)+interval '4 hours'
 UNION ALL
 SELECT b.activity_code,2 FROM wms.labour_shifts s JOIN wms.labour_shift_blocks b ON b.shift_id=s.id
 WHERE s.user_id=employee AND s.status<>'CANCELLED' AND s.starts_at<=now() AND s.ends_at>now() AND b.starts_at<=now() AND b.ends_at>now()
 )
 SELECT coalesce((SELECT a.code FROM candidates c JOIN wms.labour_activities a ON a.code=c.activity_code
 WHERE a.operation=operation_code ORDER BY c.priority LIMIT 1),operation_code)
$$;

-- Each confirmed pick earns the picker their share of the order line, so
-- shared and partly picked lines credit everyone for what they did.
CREATE OR REPLACE FUNCTION wms.planning_pick_progress() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE employee integer:=wms.planning_actor(); target numeric;
BEGIN
 IF NOT EXISTS (SELECT FROM wms.task_header WHERE id=NEW.task_header_id AND upper(task_type) IN ('PICK','MULTI_PICK')) THEN RETURN NEW; END IF;
 SELECT CASE WHEN fulfilment_quantity>0 THEN fulfilment_quantity ELSE ordered_quantity END INTO target FROM wms.orderlines WHERE id=NEW.orderline_id;
 IF target>0 THEN
  PERFORM wms.planning_credit(employee,wms.planning_performed_activity(employee,'PICK'),'LINE_PICKED','orderline',NEW.orderline_id||':'||NEW.id||':'||trim_scale(NEW.actual_quantity)||':'||pg_current_xact_id(),
   round((NEW.actual_quantity-coalesce(OLD.actual_quantity,0))/target,6));
 END IF;
 RETURN NEW;
END $$;

-- A carton earns its packer credit once. Moving packed goods on into another
-- carton does not earn it again.
CREATE OR REPLACE FUNCTION wms.planning_carton_closed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM wms.containers WHERE id=NEW.packing_close->'request'->>'source_container_id' AND packing_close->'request' IS NOT NULL) THEN
  PERFORM wms.planning_credit(wms.planning_actor(),wms.planning_performed_activity(wms.planning_actor(),'PACK'),'CARTON_CLOSED','container',NEW.id,1);
 END IF;
 RETURN NEW;
END $$;

-- Start, switch or stop recorded time. Starting something new ends whatever
-- the employee was doing; "at" allows a missed change to be entered late.
DROP FUNCTION wms.planning_clock(integer,text,text);
CREATE FUNCTION wms.planning_clock(employee integer,activity text,action text,at timestamptz DEFAULT NULL,recorder integer DEFAULT NULL) RETURNS text LANGUAGE plpgsql AS $$
DECLARE moment timestamptz:=coalesce(at,now()); current wms.planning_sessions; latest timestamptz; next_start timestamptz; ended timestamptz; session_id text; label text;
 person text:=wms.planning_name(employee);
BEGIN
 PERFORM 1 FROM public."user" WHERE id=employee AND (active OR action='STOP') FOR NO KEY UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Choose an active employee'; END IF;
 IF moment>now()+interval '1 minute' THEN RAISE EXCEPTION 'The time cannot be in the future'; END IF;
 SELECT * INTO current FROM wms.planning_sessions WHERE user_id=employee AND stopped_at IS NULL ORDER BY started_at DESC LIMIT 1;
 SELECT max(coalesce(stopped_at,started_at)) INTO latest FROM wms.planning_sessions WHERE user_id=employee;
 -- Two taps at once: the second waited here, so it happened after the first.
 IF at IS NULL THEN moment:=greatest(moment,latest); END IF;
 IF current.session_ref IS NOT NULL THEN
  SELECT min(started_at) INTO next_start FROM wms.planning_sessions WHERE user_id=employee AND started_at>current.started_at;
  ended:=wms.planning_time_limit(employee,current.started_at);
  -- A time entered for a stop is kept as entered. Otherwise time left running is closed where it should have ended.
  IF moment<=ended+interval '4 hours' OR (action='STOP' AND at IS NOT NULL) THEN ended:=moment; END IF;
  IF at IS NULL OR action='START' THEN ended:=least(ended,next_start); END IF;
 END IF;
 IF action='START' THEN
  SELECT name INTO label FROM wms.labour_activities WHERE code=activity AND active;
  IF NOT FOUND THEN RAISE EXCEPTION 'Choose an active activity'; END IF;
  IF moment<latest THEN RAISE EXCEPTION '% already has time recorded up to %',person,to_char(latest,'DD Mon HH24:MI'); END IF;
  IF current.activity_code=activity AND ended=moment THEN RAISE EXCEPTION '% is already on %',person,label; END IF;
 ELSIF action<>'STOP' THEN RAISE EXCEPTION 'Choose start or stop';
 ELSIF current.session_ref IS NULL THEN RAISE EXCEPTION '% has no activity to stop',person;
 ELSIF ended<current.started_at THEN RAISE EXCEPTION '% started at %. The stop must be later',person,to_char(current.started_at,'DD Mon HH24:MI');
 ELSIF ended>next_start THEN RAISE EXCEPTION '% has other time recorded from %. Stop this one by then',person,to_char(next_start,'DD Mon HH24:MI');
 ELSIF ended-current.started_at>interval '16 hours' THEN RAISE EXCEPTION '% started at %. A period can be up to 16 hours',person,to_char(current.started_at,'DD Mon HH24:MI');
 END IF;
 IF current.session_ref IS NOT NULL THEN
  INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,source_id,event_key,session_ref,recorded_by)
  VALUES(ended,employee,current.activity_code,'STOP','session',current.session_ref,'STOP:'||current.session_ref,current.session_ref,coalesce(recorder,wms.planning_actor(),employee));
 END IF;
 IF action='START' THEN
  session_id:=gen_random_uuid()::text;
  INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,source_id,event_key,session_ref,standard_seconds_per_unit,productivity_factor,recorded_by)
  SELECT moment,employee,code,'START','session',session_id,'START:'||session_id,session_id,seconds_per_unit,wms.planning_factor(employee,required_skill_code,moment::date),coalesce(recorder,wms.planning_actor(),employee)
  FROM wms.labour_activities WHERE code=activity;
  RETURN person||' started '||label;
 END IF;
 RETURN person||' stopped '||(SELECT name FROM wms.labour_activities WHERE code=current.activity_code)||CASE WHEN ended<now()-interval '5 minutes' THEN ' at '||to_char(ended,CASE WHEN ended::date=current_date THEN 'HH24:MI' ELSE 'DD Mon HH24:MI' END) ELSE '' END;
END $$;
-- Record a period that was missed, anywhere nothing else is recorded.
CREATE FUNCTION wms.planning_add_time(employee integer,activity text,lo timestamptz,hi timestamptz,recorder integer DEFAULT NULL) RETURNS text LANGUAGE plpgsql AS $$
DECLARE clash record; ref text:=gen_random_uuid()::text; label text;
BEGIN
 PERFORM 1 FROM public."user" WHERE id=employee FOR NO KEY UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Choose an employee'; END IF;
 IF lo IS NULL OR hi IS NULL OR hi<=lo THEN RAISE EXCEPTION 'The end must be after the start'; END IF;
 IF hi>now()+interval '1 minute' THEN RAISE EXCEPTION 'The time cannot be in the future'; END IF;
 IF hi-lo>interval '16 hours' THEN RAISE EXCEPTION 'A period can be up to 16 hours. Check the dates'; END IF;
 SELECT name INTO label FROM wms.labour_activities WHERE code=activity;
 IF NOT FOUND THEN RAISE EXCEPTION 'Choose an activity'; END IF;
 SELECT a.name,s.started_at,s.counted_to INTO clash FROM wms.planning_sessions s JOIN wms.labour_activities a ON a.code=s.activity_code
 WHERE s.user_id=employee AND s.started_at<hi AND s.counted_to>lo ORDER BY s.started_at LIMIT 1;
 IF FOUND THEN
  RAISE EXCEPTION '% already has % recorded from % to %',wms.planning_name(employee),clash.name,to_char(clash.started_at,'DD Mon HH24:MI'),to_char(clash.counted_to,'DD Mon HH24:MI');
 END IF;
 INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,source_id,event_key,session_ref,standard_seconds_per_unit,productivity_factor,recorded_by)
 SELECT x.at,employee,a.code,x.kind,'session',ref,x.kind||':'||ref,ref,a.seconds_per_unit,wms.planning_factor(employee,a.required_skill_code,lo::date),coalesce(recorder,wms.planning_actor())
 FROM wms.labour_activities a CROSS JOIN (VALUES(1,'START',lo),(2,'STOP',hi)) x(n,kind,at) WHERE a.code=activity ORDER BY x.n;
 RETURN label||' added for '||wms.planning_name(employee);
END $$;
-- Remove a wrongly recorded period. The original entries stay in the log.
CREATE FUNCTION wms.planning_void_session(ref text,recorder integer DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO wms.user_activity_log(user_id,activity_code,event_type,source_type,source_id,event_key,session_ref,recorded_by)
 SELECT user_id,activity_code,'VOID','session',session_ref,'VOID:'||session_ref,session_ref,coalesce(recorder,wms.planning_actor()) FROM wms.planning_sessions WHERE session_ref=ref;
 IF NOT FOUND THEN RAISE EXCEPTION 'This time record has already been removed'; END IF;
END $$;

DROP FUNCTION wms.planning_reverse_credit(bigint);
CREATE FUNCTION wms.planning_reverse_credit(original_id bigint,recorder integer DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT FROM wms.user_activity_log WHERE event_key='REVERSE:'||original_id) THEN RAISE EXCEPTION 'This output has already been reversed'; END IF;
 INSERT INTO wms.user_activity_log(occurred_at,user_id,activity_code,event_type,source_type,source_id,event_key,quantity_delta,standard_seconds_per_unit,productivity_factor,corrects_event_id,recorded_by)
 SELECT occurred_at,user_id,activity_code,'CREDIT_REVERSED',source_type,source_id,'REVERSE:'||id,-quantity_delta,standard_seconds_per_unit,productivity_factor,id,coalesce(recorder,wms.planning_actor())
 FROM wms.user_activity_log WHERE id=original_id AND quantity_delta>0 AND corrects_event_id IS NULL;
 IF NOT FOUND THEN RAISE EXCEPTION 'Only completed output can be reversed'; END IF;
END $$;

-- Output and recorded time by employee and activity. Every column adds up, so
-- a page can total by employee, team or activity. Rostered breaks are not
-- counted as working time.
DROP FUNCTION wms.planning_productivity(date);
CREATE FUNCTION wms.planning_productivity(first_day date,last_day date) RETURNS TABLE(user_id integer,activity_code text,units numeric,earned_minutes numeric,
 worked_minutes numeric,timed_units numeric,timed_earned_minutes numeric,expected_minutes numeric)
LANGUAGE sql STABLE AS $$
 WITH spans AS (
 SELECT s.user_id,s.activity_code,s.productivity_factor,greatest(s.started_at,first_day::timestamptz) lo,least(s.counted_to,(last_day+1)::timestamptz) hi
 FROM wms.planning_sessions s WHERE s.started_at>=(first_day-2)::timestamptz AND s.started_at<(last_day+1)::timestamptz AND s.counted_to>first_day::timestamptz
 ), worked AS (
 SELECT x.user_id,x.activity_code,sum(m.minutes) minutes,CASE WHEN bool_and(x.productivity_factor IS NOT NULL) THEN sum(m.minutes*x.productivity_factor) END weighted FROM spans x CROSS JOIN LATERAL (
  SELECT coalesce(sum(extract(epoch FROM upper(r)-lower(r))/60),0) minutes FROM unnest(tstzmultirange(tstzrange(x.lo,x.hi))-coalesce((
  SELECT range_agg(tstzrange(b.starts_at,b.ends_at)) FROM wms.labour_shifts s JOIN wms.labour_shift_blocks b ON b.shift_id=s.id AND b.kind<>'ACTIVITY'
  WHERE s.user_id=x.user_id AND s.status<>'CANCELLED' AND s.starts_at<x.hi AND s.ends_at>x.lo),'{}')) r) m WHERE x.hi>x.lo GROUP BY 1,2
 ), output AS (
 SELECT l.user_id,l.activity_code,sum(l.quantity_delta) units,CASE WHEN bool_and(l.standard_seconds_per_unit IS NOT NULL) THEN sum(l.quantity_delta*l.standard_seconds_per_unit/60) END earned,
 coalesce(sum(l.quantity_delta) FILTER(WHERE l.occurred_at<@t.recorded),0) timed_units,
 CASE WHEN bool_and(l.standard_seconds_per_unit IS NOT NULL OR (l.occurred_at<@t.recorded) IS NOT TRUE) THEN coalesce(sum(l.quantity_delta*l.standard_seconds_per_unit/60) FILTER(WHERE l.occurred_at<@t.recorded),0) END timed_earned
 FROM wms.user_activity_log l LEFT JOIN (SELECT user_id,activity_code,range_agg(tstzrange(lo,hi,'[]')) recorded FROM spans GROUP BY 1,2) t ON t.user_id=l.user_id AND t.activity_code=l.activity_code
 WHERE l.occurred_at>=first_day::timestamptz AND l.occurred_at<(last_day+1)::timestamptz AND l.quantity_delta IS NOT NULL GROUP BY 1,2
 )
 SELECT coalesce(o.user_id,w.user_id),coalesce(o.activity_code,w.activity_code),coalesce(o.units,0),o.earned,coalesce(w.minutes,0),coalesce(o.timed_units,0),o.timed_earned,w.weighted
 FROM output o FULL JOIN worked w ON w.user_id=o.user_id AND w.activity_code=o.activity_code
$$;

-- Rostered breaks and shift ends decide how much time counts, so changing a
-- shift after it has finished leaves an entry in the log.
CREATE FUNCTION wms.planning_past_rota_changed() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE shift wms.labour_shifts; what text;
BEGIN
 IF TG_TABLE_NAME='labour_shifts' THEN
  IF NEW IS NOT DISTINCT FROM OLD THEN RETURN NULL; END IF;
  shift:=OLD;
  what:=CASE WHEN NEW.status='CANCELLED' AND OLD.status<>'CANCELLED' THEN 'cancelled' ELSE 'now '||to_char(NEW.starts_at,'DD Mon HH24:MI')||' to '||to_char(NEW.ends_at,'HH24:MI') END;
 ELSE
  SELECT * INTO shift FROM wms.labour_shifts WHERE id=coalesce(NEW.shift_id,OLD.shift_id);
  what:='assignments changed';
 END IF;
 IF shift.ends_at<now() THEN
  INSERT INTO wms.user_activity_log(user_id,event_type,source_type,source_id,event_key,recorded_by)
  VALUES(shift.user_id,'ROTA_CHANGED','rota',to_char(shift.starts_at,'DD Mon HH24:MI')||' to '||to_char(shift.ends_at,'HH24:MI')||', '||what,'ROTA:'||shift.id||':'||pg_current_xact_id()||':'||what,wms.planning_actor())
  ON CONFLICT(event_key) DO NOTHING;
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER planning_past_rota AFTER UPDATE ON wms.labour_shifts FOR EACH ROW EXECUTE FUNCTION wms.planning_past_rota_changed();
CREATE TRIGGER planning_past_rota AFTER INSERT OR UPDATE OR DELETE ON wms.labour_shift_blocks FOR EACH ROW EXECUTE FUNCTION wms.planning_past_rota_changed();
