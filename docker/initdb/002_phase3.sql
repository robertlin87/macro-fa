-- Phase 3 增量迁移：事件版本 / 来源健康 / 分析任务 / 品种状态 / 发布历史。
-- 只 CREATE TABLE IF NOT EXISTS，不重建旧库、不删旧表，对既有数据卷幂等。

-- 事件与修订：同一事实跨来源、跨品种、跨修订可恢复
CREATE TABLE IF NOT EXISTS event_versions (
  id           BIGSERIAL PRIMARY KEY,
  event_id     TEXT NOT NULL,             -- 具体分项 + 统计期
  revision_id  TEXT NOT NULL,             -- initial / revised
  release_id   TEXT NOT NULL,             -- 同一公布批次
  region       TEXT NOT NULL,
  indicator    TEXT NOT NULL,
  period       TEXT NOT NULL,
  basis        TEXT,                      -- YoY/MoM/level
  adjustment   TEXT,                      -- SA/NSA
  unit         TEXT,
  scheduled_at TIMESTAMPTZ,
  released_at  TIMESTAMPTZ,
  first_seen_at TIMESTAMPTZ,
  forecast     NUMERIC,
  forecast_observed_at TIMESTAMPTZ,
  actual       NUMERIC,
  previous     NUMERIC,
  previous_revised NUMERIC,
  source       TEXT NOT NULL,
  source_ref   TEXT,
  supersedes   TEXT,                      -- 被本版本替代的 revision_id
  tier         TEXT,                      -- 事件分级 S/A/B（Phase 4 风险分级用），空=未分级
  UNIQUE (event_id, revision_id)
);

-- 来源健康：正常静默与抓取失败可区分
CREATE TABLE IF NOT EXISTS feed_health (
  id           BIGSERIAL PRIMARY KEY,
  source       TEXT NOT NULL,
  scope        TEXT NOT NULL,             -- 如 finnhub:general / fred:FEDFUNDS
  last_success TIMESTAMPTZ,
  last_checked TIMESTAMPTZ,
  gap_start    TIMESTAMPTZ,               -- 缺口起点（无缺口为 NULL）
  healthy      BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (source, scope)
);

-- 分析任务：重算失败、重启、旧任务晚到不会让旧方向重新有效
CREATE TABLE IF NOT EXISTS analysis_jobs (
  id              BIGSERIAL PRIMARY KEY,
  symbol          TEXT NOT NULL,
  required_generation BIGINT NOT NULL,    -- 所需证据代次
  refresh_slot    TIMESTAMPTZ,
  policy_version  TEXT NOT NULL,
  lane            TEXT NOT NULL,          -- prod / research / replay
  state           TEXT NOT NULL,          -- queued / running / done / failed
  lease_owner     TEXT,                   -- 执行器标识（租约）
  lease_until     TIMESTAMPTZ,
  retry_count     INT NOT NULL DEFAULT 0,
  run_id          UUID,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (symbol, required_generation, refresh_slot, policy_version, lane)
);

-- 品种状态：当前正式运行 ID、已发布代次、状态序号
CREATE TABLE IF NOT EXISTS symbol_state (
  symbol             TEXT PRIMARY KEY,
  required_generation BIGINT NOT NULL DEFAULT 0,
  state_seq          BIGINT NOT NULL DEFAULT 0,
  current_run_id     UUID,                -- 当前正式分析
  published_generation BIGINT,
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 发布历史：确认某条新闻是否真的进入分析，区分首次可用与生成时刻
CREATE TABLE IF NOT EXISTS publication_history (
  id              BIGSERIAL PRIMARY KEY,
  symbol          TEXT NOT NULL,
  pub_seq         BIGINT NOT NULL,        -- 每品种发布序号唯一
  run_id          UUID NOT NULL,
  as_of           TIMESTAMPTZ NOT NULL,
  timestamp       TIMESTAMPTZ NOT NULL,
  available_at    TIMESTAMPTZ NOT NULL,
  valid_until     TIMESTAMPTZ NOT NULL,
  bias            TEXT NOT NULL,
  prev_pub_seq    BIGINT,                 -- 前序发布（连续起点判定）
  trigger_codes   JSONB,
  change_reason_codes JSONB,
  UNIQUE (symbol, pub_seq)
);

-- 来源登记：外部来源 + 授权/核验状态（calendar/biquote、news feed 等）
CREATE TABLE IF NOT EXISTS event_sources (
  id           SERIAL PRIMARY KEY,
  name         TEXT NOT NULL UNIQUE,      -- 如 biquote-calendar
  kind         TEXT NOT NULL,             -- calendar / news / macro
  authorized   BOOLEAN NOT NULL DEFAULT FALSE,  -- 授权状态
  verified_at  TIMESTAMPTZ,
  UNIQUE (name)
);

-- 事件 × 品种关联：同一事件跨品种各自成关系，评级不互相复制
CREATE TABLE IF NOT EXISTS symbol_events (
  id           BIGSERIAL PRIMARY KEY,
  event_id     TEXT NOT NULL,             -- 对应 event_versions.event_id
  symbol       TEXT NOT NULL,
  relevance    TEXT NOT NULL,             -- high/medium/no_effect/unclassified
  reason       TEXT NOT NULL,
  evidence_ref TEXT,
  rule_version TEXT NOT NULL,
  assessed_at  TIMESTAMPTZ NOT NULL,
  UNIQUE (event_id, symbol, rule_version)
);

-- 监测检查记录：区分正常静默与失败
CREATE TABLE IF NOT EXISTS monitor_checks (
  id           BIGSERIAL PRIMARY KEY,
  symbol       TEXT NOT NULL,
  trigger_type TEXT NOT NULL,             -- release/news_high/expiry/source_health/scheduled
  decision     TEXT NOT NULL,             -- skip/investigate/enqueue/coalesced/failed
  reason_codes JSONB,
  evidence_ref TEXT,
  task_id      UUID,
  checked_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  next_check_at TIMESTAMPTZ
);

-- 分析覆盖：确认某条新闻/事件究竟有没有进入某次分析（Phase 4 可追溯前提）
CREATE TABLE IF NOT EXISTS analysis_coverage (
  id           BIGSERIAL PRIMARY KEY,
  run_id       UUID NOT NULL,
  event_id     TEXT NOT NULL,             -- 关键事实标识（无结构化 id 时用 article id）
  symbol       TEXT NOT NULL,
  covered      BOOLEAN NOT NULL,          -- 是否真的进入送模文本
  UNIQUE (run_id, event_id, symbol)
);

-- Phase 4 增量：event_versions 补 tier 列（对已存在的旧表幂等，新表需上面 CREATE 已含）
ALTER TABLE event_versions ADD COLUMN IF NOT EXISTS tier TEXT;