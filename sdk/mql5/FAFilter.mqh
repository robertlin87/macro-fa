//+------------------------------------------------------------------+
//| FAFilter.mqh — macro-fa 只讀方向查詢的 MQL5 終端過濾器（標頭檔案） |
//| Phase 4 W3。                                                      |
//|                                                                  |
//| 標頭檔案只含型別與類定義，不含 input、不含 #property、不依賴任何   |
//| 外部 include（DoO 等定製終端不帶 JAson.mqh，故用固定欄位解析）。  |
//| 可配置引數經 Configure() 由主程式（.mq5）注入。                   |
//| 時間一律讀後端返回的 *_epoch 秒數（Unix 秒）。                   |
//+------------------------------------------------------------------+

// ---- 模式 ---------------------------------------------------------
enum ENUM_FA_MODE { MODE_JOINT = 0, MODE_EVENT_ONLY = 1 };  // 聯合 / 僅事件

// ---- 終端側狀態 ---------------------------------------------------
struct FABias {
   string      symbol;
   string      bias;           // bullish / bearish / neutral
   bool        stale;
   int         risk;           // 0..3
   bool        allow_new_entries;
   long        valid_until;    // 方向有效期（Unix 秒）
   long        checked_at;     // 服務端檢查時刻（Unix 秒）
   long        next_block;     // 下一獨立視窗起點（0=無）
   uint        received_tick;  // 本地單調接收時刻（GetTickCount 毫秒）
   bool        fresh;          // 是否有有效快照
};

// ---- 固定欄位 JSON 提取（零外部依賴）-----------------------------
// 後端響應結構固定、鍵名唯一，用「帶引號完整鍵名」定位即可精確命中。
string _ExtractStr(const string body, const string key) {
   int pos = StringFind(body, "\"" + key + "\":");
   if(pos < 0) return "";
   int colon = pos + StringLen(key) + 2;   // 冒號位置
   int q1 = StringFind(body, "\"", colon + 1);
   if(q1 < 0) return "";
   int q2 = StringFind(body, "\"", q1 + 1);
   if(q2 < 0) return "";
   return StringSubstr(body, q1 + 1, q2 - q1 - 1);
}

long _ExtractLong(const string body, const string key) {
   int pos = StringFind(body, "\"" + key + "\":");
   if(pos < 0) return 0;
   int i = pos + StringLen(key) + 3;       // "key": 之後第一個字元
   while(i < StringLen(body)
         && (StringGetCharacter(body, i) == ' '
             || StringGetCharacter(body, i) == '\t')) i++;
   if(i + 3 < StringLen(body) && StringSubstr(body, i, 4) == "null") return 0;
   string num = "";
   while(i < StringLen(body)) {
      ushort c = StringGetCharacter(body, i);
      if(c == '-' || (c >= '0' && c <= '9')) { num += ShortToString(c); i++; }
      else break;
   }
   return (long)StringToInteger(num);
}

bool _ExtractBool(const string body, const string key) {
   int pos = StringFind(body, "\"" + key + "\":");
   if(pos < 0) return false;
   int i = pos + StringLen(key) + 3;       // "key": 之後第一個字元
   while(i < StringLen(body)
         && (StringGetCharacter(body, i) == ' '
             || StringGetCharacter(body, i) == '\t')) i++;
   if(StringSubstr(body, i, 4) == "true") return true;
   return false;
}

//+------------------------------------------------------------------+
class FAFilter {
private:
   string        m_apiBase;
   string        m_apiKey;
   int           m_pollEveryS;
   int           m_maxSnapAgeS;
   int           m_maxClockSkewS;
   int           m_timeoutMs;
   ENUM_FA_MODE  m_mode;

   FABias        m_snapshot;
   uint          m_lastPoll;    // 上次輪詢（GetTickCount 毫秒，單調）
   bool          m_hasSnapshot;

   bool FetchBias(const string symbol, FABias &out);
   bool ParseResponse(const string body, FABias &out);

public:
   FAFilter();
   void Configure(const string apiBase, const string apiKey,
                  const int pollEveryS, const int maxSnapAgeS,
                  const int maxClockSkewS, const int timeoutMs,
                  const ENUM_FA_MODE mode);
   bool CheckBias(const string symbol);                    // 拉取並更新快照
   bool AllowsEntry(const string symbol, const int side);  // side: 1 多 / -1 空
};

//+------------------------------------------------------------------+
FAFilter::FAFilter() {
   m_apiBase       = "";
   m_apiKey        = "";
   m_pollEveryS    = 30;
   m_maxSnapAgeS   = 60;
   m_maxClockSkewS = 5;
   m_timeoutMs     = 5000;
   m_mode          = MODE_JOINT;
   m_hasSnapshot   = false;
   m_lastPoll      = 0;
   m_snapshot.fresh = false;
}

//+------------------------------------------------------------------+
void FAFilter::Configure(const string apiBase, const string apiKey,
                         const int pollEveryS, const int maxSnapAgeS,
                         const int maxClockSkewS, const int timeoutMs,
                         const ENUM_FA_MODE mode) {
   m_apiBase       = apiBase;
   m_apiKey        = apiKey;
   m_pollEveryS    = pollEveryS;
   m_maxSnapAgeS   = maxSnapAgeS;
   m_maxClockSkewS = maxClockSkewS;
   m_timeoutMs     = timeoutMs;
   m_mode          = mode;
}

//+------------------------------------------------------------------+
// 拉取一次 bias，返回是否取得有效快照。
//+------------------------------------------------------------------+
bool FAFilter::CheckBias(const string symbol) {
   if(m_hasSnapshot && (GetTickCount() - m_lastPoll) < (uint)(m_pollEveryS * 1000))
      return m_snapshot.fresh;

   m_lastPoll = GetTickCount();

   FABias tmp;
   if(!FetchBias(symbol, tmp))
      return m_snapshot.fresh;   // 失敗：保留舊快照（按年齡判定失效）

   m_snapshot = tmp;
   m_hasSnapshot = true;
   return m_snapshot.fresh;
}

//+------------------------------------------------------------------+
// 訊號到達時的本地複核。預設聯合模式：事件放行 + 方向有效同向才透過。
//+------------------------------------------------------------------+
bool FAFilter::AllowsEntry(const string symbol, const int side) {
   CheckBias(symbol);

   if(!m_hasSnapshot || !m_snapshot.fresh)
      return false;
   int age = (int)((GetTickCount() - m_snapshot.received_tick) / 1000);
   if(age > m_maxSnapAgeS)
      return false;

   // B.1 終端快取：即使本輪沒輪詢，到達 next_block 時刻後本地也必須暫停。
   // next_block 是 UTC epoch 秒，用 TimeGMT()（UTC）比較，不是本地牆上鍾。
   if(m_snapshot.next_block > 0 && (long)TimeGMT() >= m_snapshot.next_block)
      return false;

   // 事件暫停：allow_new_entries=false 時拒絕新開倉
   if(!m_snapshot.allow_new_entries)
      return false;

   // 僅事件模式：過事件時效即可透過，不查方向
   if(m_mode == MODE_EVENT_ONLY)
      return true;

   // 聯合模式：方向必須有效且同向
   if(m_snapshot.stale)
      return false;
   // valid_until 是 UTC epoch 秒，用 TimeGMT()（UTC）比較
   if((long)TimeGMT() >= m_snapshot.valid_until)
      return false;   // 方向已到期，即使事件快照新鮮也不放行

   string b = m_snapshot.bias;
   if(side > 0 && b != "bullish")  return false;
   if(side < 0 && b != "bearish")  return false;
   return true;
}

//+------------------------------------------------------------------+
// 實際 HTTP GET（WebRequest）。目標域名必須已在終端 Tools→Options 授權。
//+------------------------------------------------------------------+
bool FAFilter::FetchBias(const string symbol, FABias &out) {
   string url = m_apiBase + "/api/v1/bias?symbol=" + symbol;
   string headers = "X-API-Key: " + m_apiKey + "\r\n" +
                    "Cache-Control: no-store\r\n";
   uchar  post[];
   uchar  ret[];
   string result_headers;
   int    code = WebRequest("GET", url, headers, m_timeoutMs, post, ret, result_headers);
   if(code != 200)
      return false;
   string body = CharArrayToString(ret, 0, WHOLE_ARRAY, CP_UTF8);
   return ParseResponse(body, out);
}

//+------------------------------------------------------------------+
// 解析 JSON 響應。欄位全讀 epoch 秒數；欄位缺失/非法列舉 → 撤銷快照。
//+------------------------------------------------------------------+
bool FAFilter::ParseResponse(const string body, FABias &out) {
   out.bias      = _ExtractStr(body, "bias");
   out.stale     = _ExtractBool(body, "stale");
   out.risk      = (int)_ExtractLong(body, "risk");
   out.valid_until = _ExtractLong(body, "valid_until_epoch");
   out.checked_at  = _ExtractLong(body, "checked_utc_epoch");
   out.next_block  = _ExtractLong(body, "next_block_utc_epoch");
   out.allow_new_entries = _ExtractBool(body, "allow_new_entries");

   // 非法列舉 → 視為不安全
   if(out.bias != "bullish" && out.bias != "bearish" && out.bias != "neutral")
      return false;
   // 必需欄位缺失（epoch 為 0 視為解析失敗）
   if(out.valid_until == 0)
      return false;

   out.received_tick = GetTickCount();  // 單調毫秒，與牆上鍾回檔無關

   // 時鐘偏差超限 → 撤銷。checked_at 是 UTC epoch 秒，用 TimeGMT()（UTC）比較。
   long skew = (long)TimeGMT() - out.checked_at;
   if(MathAbs((double)skew) > m_maxClockSkewS)
      return false;

   out.fresh = true;
   return true;
}