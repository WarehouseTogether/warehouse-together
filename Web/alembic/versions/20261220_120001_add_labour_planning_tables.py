"""Add labour planning tables for the forecast and skills matrix pages.

Creates the first ``wms.labour_*`` tables from
docs/features/labour-planning-proposal.md: departments, workers, skills and
worker skills (the skills matrix), and streams, forecast versions, forecast
lines and hour profiles (forecast entry). Shifts, standards and the other
proposal tables come with the timeline labour schedule.

Two functions back the forecast matrix page:

- ``wms.labour_forecast_grid(version, buckets, day)`` returns one row per
  cell in the matrix page contract: an "All order types" total row, one row
  per stream, and read-only reference rows (the latest other system forecast,
  orders received, and orders the same week last year).
- ``wms.labour_save_forecast_cell(version, buckets, day, stream, col, value)``
  saves one stream cell. A day total rescales that day's hour lines; an hour
  edit first spreads the day across hours by the hour profile, then sets the
  hour and recomputes the day. Only DRAFT versions can change.

No existing table changes. Locks and duration: new tables and functions only;
quick. Interrupted run: one transaction; retry. Recovery: ``downgrade()``
drops everything this created.
"""

from alembic import op


revision = "20261220_120001"
down_revision = "20261218_120001"
branch_labels = None
depends_on = None


TABLES = """
CREATE TABLE wms.labour_departments (
    id text PRIMARY KEY,
    name text NOT NULL,
    sort_order integer NOT NULL DEFAULT 0
);

CREATE TABLE wms.labour_workers (
    id text PRIMARY KEY,
    display_name text NOT NULL,
    user_id integer REFERENCES public."user"(id),
    department_id text REFERENCES wms.labour_departments(id),
    employment_type text NOT NULL DEFAULT 'PERMANENT'
        CHECK (employment_type IN ('PERMANENT', 'AGENCY')),
    contracted_hours numeric(5, 2),
    active boolean NOT NULL DEFAULT true
);
CREATE INDEX ix_wms_labour_workers_department_id ON wms.labour_workers (department_id);

CREATE TABLE wms.labour_skills (
    code text PRIMARY KEY,
    name text NOT NULL,
    requires_certification boolean NOT NULL DEFAULT false,
    sort_order integer NOT NULL DEFAULT 0
);

CREATE TABLE wms.labour_worker_skills (
    worker_id text NOT NULL REFERENCES wms.labour_workers(id) ON DELETE CASCADE,
    skill_code text NOT NULL REFERENCES wms.labour_skills(code) ON DELETE CASCADE,
    level smallint NOT NULL CHECK (level BETWEEN 1 AND 4),
    performance_pct numeric(5, 2),
    certified_until date,
    PRIMARY KEY (worker_id, skill_code)
);

-- What is forecast: order types, or inbound streams such as pallets.
CREATE TABLE wms.labour_streams (
    code text PRIMARY KEY,
    name text NOT NULL,
    unit text NOT NULL DEFAULT 'ORDERS' CHECK (unit IN ('ORDERS', 'PALLETS')),
    sort_order integer NOT NULL DEFAULT 0,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE wms.labour_forecast_versions (
    id text PRIMARY KEY,
    name text NOT NULL,
    source text NOT NULL DEFAULT 'MANUAL' CHECK (source IN ('MANUAL', 'SYSTEM')),
    status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
    date_from date NOT NULL,
    date_to date NOT NULL,
    based_on_version_id text REFERENCES wms.labour_forecast_versions(id),
    generated_params jsonb,
    created_by integer REFERENCES public."user"(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (date_to >= date_from AND date_to - date_from <= 62)
);

-- hour NULL is the whole day. Hour lines exist only once a day is split by hand.
CREATE TABLE wms.labour_forecast_lines (
    version_id text NOT NULL REFERENCES wms.labour_forecast_versions(id) ON DELETE CASCADE,
    forecast_date date NOT NULL,
    hour smallint CHECK (hour BETWEEN 0 AND 23),
    stream text NOT NULL REFERENCES wms.labour_streams(code),
    volume numeric(12, 2) NOT NULL CHECK (volume >= 0)
);
CREATE UNIQUE INDEX ux_wms_labour_forecast_lines
    ON wms.labour_forecast_lines (version_id, forecast_date, stream, (COALESCE(hour, -1)));

-- Intraday curve. stream '*' applies to streams without their own curve.
CREATE TABLE wms.labour_hour_profiles (
    stream text NOT NULL,
    day_of_week smallint NOT NULL CHECK (day_of_week BETWEEN 1 AND 7),
    hour smallint NOT NULL CHECK (hour BETWEEN 0 AND 23),
    share_pct numeric(6, 3) NOT NULL CHECK (share_pct >= 0),
    PRIMARY KEY (stream, day_of_week, hour)
);
"""

FUNCTIONS = r"""
-- Normalised share of a day's volume in each hour, for one stream and day.
CREATE FUNCTION wms.labour_hour_shares(p_stream text, p_day date)
RETURNS TABLE (hour smallint, share numeric)
LANGUAGE sql STABLE AS $$
    WITH curve AS (
        SELECT p.hour, p.share_pct
        FROM wms.labour_hour_profiles p
        WHERE p.day_of_week = EXTRACT(ISODOW FROM p_day)
          AND p.stream = CASE WHEN EXISTS (
                SELECT 1 FROM wms.labour_hour_profiles x
                WHERE x.stream = p_stream AND x.day_of_week = EXTRACT(ISODOW FROM p_day)
              ) THEN p_stream ELSE '*' END
    )
    SELECT c.hour, c.share_pct / NULLIF(SUM(c.share_pct) OVER (), 0)
    FROM curve c
    WHERE c.share_pct > 0
$$;

-- A day's volume split into whole units per hour that add up to the day
-- (largest remainder), so hourly figures never show fractions of an order.
CREATE FUNCTION wms.labour_split_day(p_stream text, p_day date, p_total numeric)
RETURNS TABLE (hour smallint, volume numeric)
LANGUAGE sql STABLE AS $$
    WITH exact AS (
        SELECT s.hour, ROUND(COALESCE(p_total, 0)) * s.share AS amount
        FROM wms.labour_hour_shares(p_stream, p_day) s
    ),
    floored AS (
        SELECT e.hour, FLOOR(e.amount) AS whole, e.amount - FLOOR(e.amount) AS fraction FROM exact e
    )
    SELECT f.hour,
           f.whole + CASE WHEN ROW_NUMBER() OVER (ORDER BY f.fraction DESC, f.hour)
                               <= ROUND(COALESCE(p_total, 0)) - SUM(f.whole) OVER () THEN 1 ELSE 0 END
    FROM floored f
$$;

CREATE FUNCTION wms.labour_forecast_grid(p_version_id text, p_buckets text, p_day text)
RETURNS TABLE (
    row_key text, row_title text, parent_key text, col_key text, col_title text,
    value numeric, editable boolean, row_order integer, col_order integer
)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v wms.labour_forecast_versions%ROWTYPE;
    sys wms.labour_forecast_versions%ROWTYPE;
    v_day date;
    v_hourly boolean := p_buckets = 'hour';
    v_lo timestamp;
    v_hi timestamp;
BEGIN
    SELECT * INTO v FROM wms.labour_forecast_versions WHERE id = p_version_id;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    v_day := COALESCE(NULLIF(p_day, '')::date, v.date_from);
    IF v_hourly AND v_day NOT BETWEEN v.date_from AND v.date_to THEN
        RAISE EXCEPTION 'Choose a day from % to % for this version', v.date_from, v.date_to;
    END IF;
    v_lo := CASE WHEN v_hourly THEN v_day ELSE v.date_from END;
    v_hi := CASE WHEN v_hourly THEN v_day + 1 ELSE v.date_to + 1 END;
    IF v.source <> 'SYSTEM' THEN
        SELECT * INTO sys FROM wms.labour_forecast_versions s
        WHERE s.source = 'SYSTEM' AND s.id <> v.id AND s.status <> 'ARCHIVED'
          AND s.date_from <= v.date_to AND s.date_to >= v.date_from
        ORDER BY s.created_at DESC LIMIT 1;
    END IF;

    RETURN QUERY
    WITH cols AS (
        SELECT d::date AS day, NULL::smallint AS hour, d::date::text AS key,
               to_char(d, 'Dy DD Mon') AS title, (d::date - v.date_from) AS ord
        FROM generate_series(v.date_from, v.date_to, interval '1 day') d
        WHERE NOT v_hourly
        UNION ALL
        SELECT v_day, h::smallint, lpad(h::text, 2, '0'), to_char(make_time(h, 0, 0), 'HH24:MI'), h
        FROM generate_series(0, 23) h
        WHERE v_hourly AND (
            EXISTS (SELECT 1 FROM wms.labour_hour_profiles p
                    WHERE p.day_of_week = EXTRACT(ISODOW FROM v_day) AND p.hour = h AND p.share_pct > 0)
            OR EXISTS (SELECT 1 FROM wms.labour_forecast_lines l
                       WHERE l.version_id = v.id AND l.forecast_date = v_day AND l.hour = h)
        )
    ),
    streams AS (
        SELECT s.code, s.name, s.sort_order FROM wms.labour_streams s WHERE s.active
    ),
    -- Stream value per column for a version: hour lines win; otherwise the
    -- day line, split by the hour profile when showing hours.
    vals AS (
        SELECT ver.id AS version_id, st.code AS stream, c.key,
               CASE WHEN c.hour IS NULL THEN
                   COALESCE(
                       (SELECT l.volume FROM wms.labour_forecast_lines l
                        WHERE l.version_id = ver.id AND l.stream = st.code
                          AND l.forecast_date = c.day AND l.hour IS NULL),
                       (SELECT SUM(l.volume) FROM wms.labour_forecast_lines l
                        WHERE l.version_id = ver.id AND l.stream = st.code
                          AND l.forecast_date = c.day AND l.hour IS NOT NULL),
                       0)
               ELSE
                   COALESCE(
                       (SELECT l.volume FROM wms.labour_forecast_lines l
                        WHERE l.version_id = ver.id AND l.stream = st.code
                          AND l.forecast_date = c.day AND l.hour = c.hour),
                       CASE WHEN EXISTS (SELECT 1 FROM wms.labour_forecast_lines l
                                         WHERE l.version_id = ver.id AND l.stream = st.code
                                           AND l.forecast_date = c.day AND l.hour IS NOT NULL)
                            THEN 0
                            ELSE COALESCE((
                                SELECT sp.volume FROM wms.labour_split_day(st.code, c.day, (
                                    SELECT l.volume FROM wms.labour_forecast_lines l
                                    WHERE l.version_id = ver.id AND l.stream = st.code
                                      AND l.forecast_date = c.day AND l.hour IS NULL)) sp
                                WHERE sp.hour = c.hour), 0)
                       END)
               END AS value
        FROM (SELECT v.id UNION ALL SELECT sys.id WHERE sys.id IS NOT NULL) AS ver(id)
        CROSS JOIN streams st
        CROSS JOIN cols c
    ),
    -- One pass over orders for both periods; buckets are counted from this small set.
    ord AS MATERIALIZED (
        SELECT o.creation_date AS t FROM wms.orders o
        WHERE (o.creation_date >= v_lo AND o.creation_date < v_hi)
           OR (o.creation_date >= v_lo - interval '364 days' AND o.creation_date < v_hi - interval '364 days')
    ),
    received AS (
        SELECT c.key,
               (SELECT COUNT(*) FROM ord
                WHERE ord.t >= c.day + COALESCE(c.hour, 0) * interval '1 hour' - shift.back
                  AND ord.t < c.day + COALESCE(c.hour + 1, 24) * interval '1 hour' - shift.back
               )::numeric AS value,
               shift.key AS which
        FROM cols c
        CROSS JOIN (VALUES ('RECEIVED', interval '0 days'), ('LAST_YEAR', interval '364 days')) AS shift(key, back)
    )
    SELECT 'ALL', 'All order types', NULL::text, c.key, c.title, NULL::numeric, v.status = 'DRAFT', 0, c.ord
    FROM cols c
    UNION ALL
    SELECT st.code, st.name, 'ALL', c.key, c.title, x.value, v.status = 'DRAFT', 1 + st.sort_order, c.ord
    FROM streams st CROSS JOIN cols c
    JOIN vals x ON x.version_id = v.id AND x.stream = st.code AND x.key = c.key
    UNION ALL
    SELECT 'SYSTEM', 'System forecast: ' || sys.name, NULL, c.key, c.title,
           (SELECT SUM(x.value) FROM vals x WHERE x.version_id = sys.id AND x.key = c.key), false, 100000, c.ord
    FROM cols c WHERE sys.id IS NOT NULL
    UNION ALL
    SELECT r.which, CASE r.which WHEN 'RECEIVED' THEN 'Orders received' ELSE 'Orders same week last year' END,
           NULL, c.key, c.title, r.value, false,
           CASE r.which WHEN 'RECEIVED' THEN 100001 ELSE 100002 END, c.ord
    FROM cols c JOIN received r ON r.key = c.key;
END
$$;

CREATE FUNCTION wms.labour_save_forecast_cell(
    p_version_id text, p_buckets text, p_day text, p_stream text, p_col_key text, p_value numeric
)
RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v wms.labour_forecast_versions%ROWTYPE;
    v_day date;
    v_hour smallint;
    v_old numeric;
    v_day_volume numeric;
BEGIN
    SELECT * INTO v FROM wms.labour_forecast_versions WHERE id = p_version_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Forecast version % was not found', p_version_id;
    END IF;
    IF v.status <> 'DRAFT' THEN
        RAISE EXCEPTION '% is %: copy it to a new draft to change it', v.name, lower(v.status);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM wms.labour_streams WHERE code = p_stream) THEN
        RAISE EXCEPTION 'Only order type rows can be saved, not %', p_stream;
    END IF;
    IF p_value IS NULL OR p_value < 0 THEN
        RAISE EXCEPTION 'Forecast volumes must be zero or more';
    END IF;

    IF p_buckets = 'hour' THEN
        v_day := COALESCE(NULLIF(p_day, '')::date, v.date_from);
        v_hour := p_col_key::smallint;
    ELSE
        v_day := p_col_key::date;
    END IF;
    IF v_day NOT BETWEEN v.date_from AND v.date_to THEN
        RAISE EXCEPTION '% is outside % (% to %)', v_day, v.name, v.date_from, v.date_to;
    END IF;

    IF v_hour IS NULL THEN
        -- A new day total rescales any hand-split hours to match it.
        SELECT SUM(volume) INTO v_old FROM wms.labour_forecast_lines
        WHERE version_id = v.id AND forecast_date = v_day AND stream = p_stream AND hour IS NOT NULL;
        IF v_old > 0 THEN
            UPDATE wms.labour_forecast_lines SET volume = ROUND(volume * p_value / v_old, 2)
            WHERE version_id = v.id AND forecast_date = v_day AND stream = p_stream AND hour IS NOT NULL;
        ELSE
            DELETE FROM wms.labour_forecast_lines
            WHERE version_id = v.id AND forecast_date = v_day AND stream = p_stream AND hour IS NOT NULL;
        END IF;
        INSERT INTO wms.labour_forecast_lines (version_id, forecast_date, hour, stream, volume)
        VALUES (v.id, v_day, NULL, p_stream, p_value)
        ON CONFLICT (version_id, forecast_date, stream, (COALESCE(hour, -1)))
        DO UPDATE SET volume = EXCLUDED.volume;
        RETURN;
    END IF;

    -- First hour edit of a day: write out the profile split so the other hours keep their values.
    IF NOT EXISTS (SELECT 1 FROM wms.labour_forecast_lines
                   WHERE version_id = v.id AND forecast_date = v_day AND stream = p_stream AND hour IS NOT NULL) THEN
        SELECT volume INTO v_day_volume FROM wms.labour_forecast_lines
        WHERE version_id = v.id AND forecast_date = v_day AND stream = p_stream AND hour IS NULL;
        INSERT INTO wms.labour_forecast_lines (version_id, forecast_date, hour, stream, volume)
        SELECT v.id, v_day, s.hour, p_stream, s.volume
        FROM wms.labour_split_day(p_stream, v_day, v_day_volume) s;
    END IF;
    INSERT INTO wms.labour_forecast_lines (version_id, forecast_date, hour, stream, volume)
    VALUES (v.id, v_day, v_hour, p_stream, p_value)
    ON CONFLICT (version_id, forecast_date, stream, (COALESCE(hour, -1)))
    DO UPDATE SET volume = EXCLUDED.volume;
    INSERT INTO wms.labour_forecast_lines (version_id, forecast_date, hour, stream, volume)
    SELECT v.id, v_day, NULL, p_stream, SUM(volume)
    FROM wms.labour_forecast_lines
    WHERE version_id = v.id AND forecast_date = v_day AND stream = p_stream AND hour IS NOT NULL
    ON CONFLICT (version_id, forecast_date, stream, (COALESCE(hour, -1)))
    DO UPDATE SET volume = EXCLUDED.volume;
END
$$;
"""


def upgrade() -> None:
    op.execute(TABLES)
    op.execute(FUNCTIONS)


def downgrade() -> None:
    op.execute(
        """
        DROP FUNCTION IF EXISTS wms.labour_save_forecast_cell(text, text, text, text, text, numeric);
        DROP FUNCTION IF EXISTS wms.labour_forecast_grid(text, text, text);
        DROP FUNCTION IF EXISTS wms.labour_split_day(text, date, numeric);
        DROP FUNCTION IF EXISTS wms.labour_hour_shares(text, date);
        DROP TABLE IF EXISTS wms.labour_hour_profiles;
        DROP TABLE IF EXISTS wms.labour_forecast_lines;
        DROP TABLE IF EXISTS wms.labour_forecast_versions;
        DROP TABLE IF EXISTS wms.labour_streams;
        DROP TABLE IF EXISTS wms.labour_worker_skills;
        DROP TABLE IF EXISTS wms.labour_skills;
        DROP TABLE IF EXISTS wms.labour_workers;
        DROP TABLE IF EXISTS wms.labour_departments;
        """
    )
