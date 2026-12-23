-- Existing templates continue to work in the weekday builder without a cycle.
ALTER TABLE wms.labour_shift_patterns
 ADD cycle_days integer, ADD anchor_date date, ADD working_days integer[],
 ADD CONSTRAINT planning_complete_cycle CHECK (
   (cycle_days IS NULL AND anchor_date IS NULL AND working_days IS NULL) OR
   (cycle_days IS NOT NULL AND cycle_days>0 AND anchor_date IS NOT NULL
    AND working_days IS NOT NULL AND cardinality(working_days)>0
    AND array_position(working_days,NULL) IS NULL
    AND 1<=ALL(working_days) AND cycle_days>=ALL(working_days)));

CREATE TABLE wms.user_shift_patterns (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 user_id integer NOT NULL REFERENCES public."user",
 pattern_code text NOT NULL REFERENCES wms.labour_shift_patterns,
 effective_from date NOT NULL, effective_until date,
 CHECK (effective_until IS NULL OR effective_until>=effective_from),
 CONSTRAINT planning_one_rotation_per_employee EXCLUDE USING gist (int8range(user_id,user_id,'[]') WITH &&, daterange(effective_from,effective_until,'[]') WITH &&)
);
ALTER TABLE wms.labour_shifts
 ADD pattern_assignment_id bigint REFERENCES wms.user_shift_patterns,
 ADD pattern_work_date date,
 ADD CHECK ((pattern_assignment_id IS NULL)=(pattern_work_date IS NULL)),
 ADD UNIQUE(pattern_assignment_id,pattern_work_date);

CREATE FUNCTION wms.planning_pattern_slots(first_day date,last_day date,employee integer,team text)
RETURNS TABLE(assignment_id bigint,employee_id integer,pattern_code text,work_date date,lo timestamptz,hi timestamptz)
LANGUAGE sql STABLE AS $$
 SELECT a.id,a.user_id,p.code,d.day,(d.day+p.start_time)::timestamptz,
        (d.day+(p.end_time<p.start_time)::integer+p.end_time)::timestamptz
 FROM wms.user_shift_patterns a JOIN wms.labour_shift_patterns p ON p.code=a.pattern_code
 JOIN public."user" u ON u.id=a.user_id
 CROSS JOIN LATERAL generate_series(0,least(last_day,coalesce(a.effective_until,last_day))-greatest(first_day,a.effective_from)) n
 CROSS JOIN LATERAL (SELECT greatest(first_day,a.effective_from)+n AS day) d
 WHERE u.active AND p.active AND p.cycle_days IS NOT NULL AND (employee IS NULL OR a.user_id=employee)
 AND (team IS NULL OR u.team_id=team)
 AND 1+mod(mod(d.day-p.anchor_date,p.cycle_days)+p.cycle_days,p.cycle_days)=ANY(p.working_days)
$$;

CREATE FUNCTION wms.planning_generate_shifts(first_day date,last_day date,employee integer,team text)
RETURNS text LANGUAGE plpgsql AS $$
DECLARE slot record; shift bigint; rest record; break_start timestamptz; span tstzrange;
        breaks tstzmultirange; added integer:=0; existing integer:=0; skipped integer:=0; notes text[]:='{}';
BEGIN
 IF first_day IS NULL OR last_day IS NULL OR last_day<first_day OR last_day-first_day>92 THEN
   RAISE EXCEPTION 'Choose a date range of up to 93 days'; END IF;
 FOR slot IN SELECT s.*,p.*,a.required_skill_code FROM wms.planning_pattern_slots(first_day,last_day,employee,team) s
   JOIN wms.labour_shift_patterns p ON p.code=s.pattern_code
   LEFT JOIN wms.labour_activities a ON a.code=p.activity_code ORDER BY s.employee_id,s.work_date LOOP
   IF slot.hi<=slot.lo OR slot.hi-slot.lo>interval '16 hours' THEN
     skipped:=skipped+1; notes:=array_append(notes,format('%s %s: check shift duration',wms.planning_name(slot.employee_id),slot.work_date)); CONTINUE;
   END IF;
   INSERT INTO wms.labour_shifts(user_id,starts_at,ends_at,status,pattern_assignment_id,pattern_work_date)
    VALUES(slot.employee_id,slot.lo,slot.hi,'PLANNED',slot.assignment_id,slot.work_date)
    ON CONFLICT DO NOTHING RETURNING id INTO shift;
   IF shift IS NULL THEN
     IF EXISTS(SELECT FROM wms.labour_shifts WHERE pattern_assignment_id=slot.assignment_id AND pattern_work_date=slot.work_date) THEN
       existing:=existing+1;
     ELSE
       skipped:=skipped+1; notes:=array_append(notes,format('%s %s: already rostered',wms.planning_name(slot.employee_id),slot.work_date));
     END IF;
     CONTINUE;
   END IF;
   breaks:='{}';
   FOR rest IN SELECT * FROM (VALUES ('PAID_BREAK',slot.paid_break_start,slot.paid_break_minutes),
       ('UNPAID_BREAK',slot.unpaid_break_start,slot.unpaid_break_minutes)) b(kind,at_time,minutes) WHERE minutes IS NOT NULL LOOP
     break_start:=slot.work_date+(rest.at_time<slot.start_time)::integer+rest.at_time;
     span:=tstzrange(break_start,break_start+make_interval(mins=>rest.minutes))*tstzrange(slot.lo,slot.hi);
     IF NOT isempty(span) THEN
       FOR span IN SELECT unnest(tstzmultirange(span)-breaks) LOOP
         INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind) VALUES(shift,lower(span),upper(span),rest.kind);
         breaks:=breaks+tstzmultirange(span);
       END LOOP;
     END IF;
   END LOOP;
   IF slot.activity_code IS NOT NULL THEN
     IF wms.planning_factor(slot.employee_id,slot.required_skill_code,slot.work_date) IS NOT NULL THEN
       INSERT INTO wms.labour_shift_blocks(shift_id,starts_at,ends_at,kind,activity_code)
       SELECT shift,lower(r),upper(r),'ACTIVITY',slot.activity_code FROM unnest(tstzmultirange(tstzrange(slot.lo,slot.hi))-breaks) r;
     ELSE
       notes:=array_append(notes,format('%s (not qualified, left unassigned)',wms.planning_name(slot.employee_id)));
     END IF;
   END IF;
   added:=added+1;
 END LOOP;
 RETURN format('Added: %s. Previously generated: %s. Conflicts: %s. %s',added,existing,skipped,wms.planning_notes(notes));
END $$;

CREATE FUNCTION wms.planning_check_rotation_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT FROM wms.labour_shift_patterns WHERE code=NEW.pattern_code AND active AND cycle_days IS NOT NULL FOR SHARE) THEN
   RAISE EXCEPTION 'Choose an active shift pattern with a cycle and working days';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER planning_rotation_assignment BEFORE INSERT OR UPDATE OF pattern_code ON wms.user_shift_patterns
 FOR EACH ROW EXECUTE FUNCTION wms.planning_check_rotation_assignment();

COMMENT ON CONSTRAINT planning_one_rotation_per_employee ON wms.user_shift_patterns IS 'This employee already has a shift pattern on those dates. End the previous assignment first.';
COMMENT ON CONSTRAINT planning_complete_cycle ON wms.labour_shift_patterns IS 'Enter the anchor date, cycle length and working days together. Each working day must be within the cycle.';

-- A generated baseline remains visible during leave. Manual changes and
-- confirmation still use the existing absence checks.
DROP TRIGGER planning_shift ON wms.labour_shifts;
CREATE TRIGGER planning_shift BEFORE UPDATE ON wms.labour_shifts
 FOR EACH ROW EXECUTE FUNCTION wms.check_planning_block();
CREATE TRIGGER planning_manual_shift BEFORE INSERT ON wms.labour_shifts
 FOR EACH ROW WHEN (NEW.pattern_assignment_id IS NULL OR NEW.status<>'PLANNED')
 EXECUTE FUNCTION wms.check_planning_block();
