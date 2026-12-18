-- Sanad: one Postgres database, no state on the web service's disk.
-- Every claim the product makes is a row here, so a restart cannot take it away.

CREATE TABLE IF NOT EXISTS students (
  id          text PRIMARY KEY,
  email       text UNIQUE NOT NULL,
  name        text NOT NULL,
  pass_hash   text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessions (
  token       text PRIMARY KEY,
  student_id  text NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  created_at  timestamptz NOT NULL DEFAULT now(),
  last_seen   timestamptz NOT NULL DEFAULT now()
);

-- A book is its content: the same textbook uploaded by two students is one row.
CREATE TABLE IF NOT EXISTS books (
  sha         text PRIMARY KEY,
  title       text NOT NULL,
  subject     text NOT NULL DEFAULT '',
  pages       int  NOT NULL,
  pdf         bytea,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS student_books (
  student_id  text REFERENCES students(id) ON DELETE CASCADE,
  sha         text REFERENCES books(sha) ON DELETE CASCADE,
  added_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (student_id, sha)
);

CREATE TABLE IF NOT EXISTS pages (
  sha         text REFERENCES books(sha) ON DELETE CASCADE,
  page        int NOT NULL,
  text        text NOT NULL DEFAULT '',
  blocks      jsonb NOT NULL DEFAULT '[]'::jsonb,
  PRIMARY KEY (sha, page)
);

-- The explanation. "Explained" is this row and nothing else: there is no flag
-- anywhere that can say a page is explained when the content is not here.
CREATE TABLE IF NOT EXISTS explanations (
  sha         text NOT NULL,
  page        int  NOT NULL,
  prompt_ver  text NOT NULL,
  payload     jsonb NOT NULL,
  provider    text NOT NULL,
  model       text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  hits        int NOT NULL DEFAULT 0,
  PRIMARY KEY (sha, page, prompt_ver)
);

-- The queue. Claimed with FOR UPDATE SKIP LOCKED so a burst waits in order.
CREATE TABLE IF NOT EXISTS jobs (
  id          bigserial PRIMARY KEY,
  kind        text NOT NULL,
  sha         text NOT NULL,
  page        int  NOT NULL,
  prompt_ver  text NOT NULL,
  state       text NOT NULL DEFAULT 'queued',
  attempts    int  NOT NULL DEFAULT 0,
  not_before  timestamptz NOT NULL DEFAULT now(),
  claimed_at  timestamptz,
  error       text,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_live ON jobs (sha, page, prompt_ver)
  WHERE state IN ('queued','running');

CREATE TABLE IF NOT EXISTS questions (
  id          bigserial PRIMARY KEY,
  sha         text NOT NULL,
  page        int  NOT NULL,
  student_id  text REFERENCES students(id) ON DELETE SET NULL,
  question    text NOT NULL,
  answer      text NOT NULL,
  pointer     text NOT NULL DEFAULT '',
  attachment  text NOT NULL DEFAULT '',
  provider    text NOT NULL DEFAULT '',
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per secret the app needs at run time. A provider key lives here so it
-- can be rotated without a redeploy, and so nothing secret sits in the repo.
CREATE TABLE IF NOT EXISTS settings (
  key        text PRIMARY KEY,
  value      text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- What a student actually opened. The planner may only say something a row can
-- back: this table is how it knows he was on page 41 and has never seen 12.
CREATE TABLE IF NOT EXISTS page_opens (
  student_id text NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  sha        text NOT NULL,
  page       int  NOT NULL,
  opens      int  NOT NULL DEFAULT 1,
  last_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (student_id, sha, page)
);
CREATE INDEX IF NOT EXISTS page_opens_recent ON page_opens (student_id, last_at DESC);

-- Answers to questions that carried no attachment, keyed only by the book, the
-- page, the prompt version and the normalised question text. Nothing personal is
-- in the key, so a hit can only ever be the same question about the same page.
-- A question that arrived with a file is never written here.
CREATE TABLE IF NOT EXISTS answer_cache (
  sha        text NOT NULL,
  page       int  NOT NULL,
  prompt_ver text NOT NULL,
  q_norm     text NOT NULL,
  answer     text NOT NULL,
  pointer    text NOT NULL DEFAULT '',
  provider   text NOT NULL DEFAULT '',
  hits       int  NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (sha, page, prompt_ver, q_norm)
);

-- What the student answered on a page's quiz and how it was marked. This is the
-- Examiner's record: the planner reads it so "النهاردة" is built from what he got
-- wrong, not only from which pages he happened to open.
CREATE TABLE IF NOT EXISTS quiz_attempts (
  id         bigserial PRIMARY KEY,
  student_id text NOT NULL,
  sha        text NOT NULL,
  page       int  NOT NULL,
  q_index    int  NOT NULL,
  question   text NOT NULL,
  answer     text NOT NULL,
  correct    boolean NOT NULL,
  why        text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS quiz_attempts_student ON quiz_attempts (student_id, created_at DESC);

-- Today's plan, written once per student per day from the same rows the planner
-- reads, so the three things do not shuffle under him while he works through
-- them, and so "done" means he actually did it rather than that it vanished.
CREATE TABLE IF NOT EXISTS plan_items (
  id         bigserial PRIMARY KEY,
  student_id text NOT NULL,
  day        date NOT NULL,
  sha        text NOT NULL,
  page       int  NOT NULL,
  kind       text NOT NULL,
  text       text NOT NULL,
  why        text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  done_at    timestamptz,
  UNIQUE (student_id, day, sha, page, kind)
);
CREATE INDEX IF NOT EXISTS plan_items_day ON plan_items (student_id, day);

-- Which quiz question the mistake item refers to, so the planner can take the
-- student straight to that question instead of the top of the page.
ALTER TABLE plan_items ADD COLUMN IF NOT EXISTS q_index int;

-- The host's own record of assignment engine runs. The engine keeps its jobs in
-- process memory, so a run that hangs inside a provider call looks alive forever and
-- a restart erases it. This is the host's copy: what was submitted, its deadline, and
-- the last thing known about it, so a stale run can be failed here instead of trusted.
CREATE TABLE IF NOT EXISTS ae_jobs (
  id           text PRIMARY KEY,
  brief        text,
  submitted_at timestamptz NOT NULL DEFAULT now(),
  deadline_s   integer NOT NULL DEFAULT 1800,
  status       text NOT NULL DEFAULT 'running',
  stage        text,
  note         text,
  updated_at   timestamptz NOT NULL DEFAULT now()
);

-- The engine's job state, where every worker can read it. The engine module keeps nothing
-- in the worker that started a run: this row is the job, so a poll from either gunicorn
-- worker returns the same status, a restart does not erase it, and the deck a student asked
-- for is still there when he comes back. Before this, a job lived in one worker's memory and
-- a status read was a coin flip between "running" and "unknown job" (main 2026-12-18 09:40).
CREATE TABLE IF NOT EXISTS engine_runs (
  id           text PRIMARY KEY,
  status       text NOT NULL DEFAULT 'running',
  meta         jsonb NOT NULL DEFAULT '{}'::jsonb,
  pptx         bytea,
  pdf          bytea,
  submitted_at timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz
);
CREATE INDEX IF NOT EXISTS engine_runs_live ON engine_runs (submitted_at DESC)
  WHERE status = 'running';

-- One run at a time, across every worker. A single row claimed by exactly one caller: the
-- UPDATE ... WHERE claimed_at IS NULL is the atomic step the in-memory lock used to be.
CREATE TABLE IF NOT EXISTS engine_slot (
  id         int PRIMARY KEY,
  job_id     text,
  claimed_at timestamptz,
  CONSTRAINT engine_slot_one CHECK (id = 1)
);
INSERT INTO engine_slot (id) VALUES (1) ON CONFLICT (id) DO NOTHING;
