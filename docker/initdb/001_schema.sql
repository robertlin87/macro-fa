-- 业务库最小 schema（Phase 1 冻结，Phase 2 加用户/组织只需加列）

CREATE TABLE assets (
  id          SERIAL PRIMARY KEY,
  symbol      TEXT UNIQUE NOT NULL,        -- EURUSD/XAUUSD/SPX500/BTCUSD/USDJPY
  asset_class TEXT NOT NULL                -- fx/commodity/index/crypto
);

CREATE TABLE analysis_runs (
  id            BIGSERIAL PRIMARY KEY,
  run_id        UUID NOT NULL UNIQUE,
  asset_id      INT  NOT NULL REFERENCES assets(id),
  mode          TEXT NOT NULL CHECK (mode IN ('live','replay')),
  eval_date     DATE NOT NULL,             -- 分析基准日（live=今天）
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  prompt_version   TEXT NOT NULL,          -- 复现必需
  model         TEXT NOT NULL,
  provider      TEXT NOT NULL,
  bias          TEXT NOT NULL CHECK (bias IN ('strong_bullish','bullish','neutral','bearish','strong_bearish')),
  confidence    INT  NOT NULL CHECK (confidence BETWEEN 0 AND 100),
  payload       JSONB NOT NULL,            -- 完整契约输出（原始凭证）
  context_hash  TEXT NOT NULL,             -- 输入 context 哈希（复现/去重）
  input_tokens  INT,
  output_tokens INT,
  cache_read_tokens INT,
  cache_write_tokens INT,
  cost_usd      NUMERIC(10,6),
  latency_ms    INT,
  stop_reasons  JSONB,                     -- 各步 stop_reason 数组
  retry_count   INT NOT NULL DEFAULT 0,    -- repair 重试次数
  source_ref    TEXT                       -- replay 对应 EVAL-xxx；live 为 NULL
);
CREATE INDEX idx_runs_asset_date ON analysis_runs (asset_id, eval_date);

CREATE TABLE outcomes (                     -- 每品种×日期×时间窗的真实结果
  id          BIGSERIAL PRIMARY KEY,
  asset_id    INT  NOT NULL REFERENCES assets(id),
  eval_date   DATE NOT NULL,
  horizon_h   INT  NOT NULL CHECK (horizon_h IN (4,24,168)),
  direction   TEXT NOT NULL CHECK (direction IN ('up','down','flat')),
  pct_change  NUMERIC(12,6) NOT NULL,
  base_price  NUMERIC(20,6),
  end_price   NUMERIC(20,6),
  price_source TEXT NOT NULL,              -- FRED/AV/user_csv（口径透明）
  UNIQUE (asset_id, eval_date, horizon_h)
);

CREATE TABLE scores (                       -- 运行×结果 的评分联结
  id         BIGSERIAL PRIMARY KEY,
  run_id     UUID NOT NULL REFERENCES analysis_runs(run_id),
  outcome_id INT  NOT NULL REFERENCES outcomes(id),
  is_correct BOOLEAN NOT NULL,
  score      REAL NOT NULL,                -- 1 / 0 / -1
  score_rule TEXT NOT NULL                 -- 规则版本（evaluation.md 冻结版号）
);

-- 五个 Phase 1 品种
INSERT INTO assets (symbol, asset_class) VALUES
  ('EURUSD', 'fx'),
  ('XAUUSD', 'commodity'),
  ('SPX500', 'index'),
  ('BTCUSD', 'crypto'),
  ('USDJPY', 'fx')
ON CONFLICT (symbol) DO NOTHING;
