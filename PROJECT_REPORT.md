# BeatDrop 音樂問答網站 — 專案開發與部署成果報告

> **專案名稱**：BeatDrop — 暗黑霓虹聽音猜歌舞台  
> **核心技術**：Python 3.13、FastAPI、原生 HTML5 / CSS3 / ES Modules、YouTube IFrame Player API  
> **部署平台**：GitHub + Vercel Serverless（Fluid Compute + CDN）  
> **原始碼倉庫**：https://github.com/chenchen199708-blip/beatdrop-music-quiz  
> **曲庫規模**：1,000 首線上驗證曲目（橫跨 6 大曲風、312 組歌手與樂團）

---

## 一、專案背景與設計目標

本專案旨在從零打造一個 **輕量、免安裝、免註冊即可在電腦與手機上流暢遊玩** 的「聽音猜歌」音樂問答網站，並完整實踐 **Python 後端開發 → 自動化測試 → 題庫工程化管理 → GitHub 版本控制 → Vercel 雲端自動化部署（CI/CD）** 的現代全端開發流程。

在前期需求規劃階段，針對「Python + 音樂問答 + Vercel Serverless」架構的實際限制，確立了以下核心設計決策：

| 設計面向 | 決策方案 | 選擇理由 |
| :--- | :--- | :--- |
| **音訊來源** | YouTube IFrame Player API 串流播放 | 免上傳大量 MP3 至伺服器，完全避開版權儲存與 Vercel 套件體積上限，答題後還能直接揭曉原曲 MV |
| **遊玩模式** | 純單人雙模式（經典 10 題 / 無盡生存） | 契合 Vercel 無狀態 Serverless 架構，無需維護長連線 WebSocket 伺服器 |
| **資料保存** | 瀏覽器 `localStorage` | 零外部資料庫維運成本，免登入即可保存各項目個人最高分、最高連擊與近期戰報 |
| **防作弊與狀態** | 無狀態 HMAC-SHA256 簽章 Token | 徹底避開 Serverless 冷啟動與多實例間不共用記憶體的問題 |
| **前端架構** | 原生 HTML / CSS / JavaScript (ES Modules) | 零 Node.js 編譯流程，整包純 Python 專案即可零設定部署至 Vercel |

---

## 二、系統架構與技術選型

### 2.1 整體系統架構圖

```mermaid
flowchart LR
    User["玩家瀏覽器 (PC / 手機)"] -->|"靜態資源 (HTML / CSS / JS)"| CDN["Vercel CDN (static/)"]
    User -->|"串流播放音訊與揭曉 MV"| YT["YouTube IFrame API"]
    User -->|"REST API (出題 / 驗章計分)"| API["FastAPI Serverless (main.py)"]
    API -->|"讀取唯讀題庫 (234 KB)"| JSON["app/data/songs.json (1,000 首)"]
    User -->|"保存最高分與歷史紀錄"| LS["瀏覽器 localStorage"]
```

### 2.2 技術堆疊一覽

- **後端框架**：Python 3.13 + FastAPI + Pydantic v2 + Uvicorn
- **安全驗章**：Python 標準函式庫 `hmac` + `hashlib` (SHA-256) + `base64`（無額外加密套件相依）
- **前端介面**：原生語意化 HTML5、CSS3（深色霓虹舞台光暈、玻璃擬態、黑膠旋轉與 EQ 音波動畫、SVG 環形倒數、RWD 響應式版面）、原生 JavaScript ES Modules、Web Audio API 即時合成答題音效
- **題庫與驗證工具**：自建 Python CLI 工具群（單首／批次匯入、YouTube 播放清單抓取、官方 `oEmbed` 線上驗證）
- **測試與部署**：`pytest` + `FastAPI TestClient` 自動化測試、GitHub 版本管理、Vercel 零設定 FastAPI 雲端部署

---

## 三、核心功能與遊戲體驗設計

### 3.1 遊戲模式與難度分級

1. **雙遊戲模式**
   - **經典 10 題（Classic）**：一局固定 10 題、同局內不重複抽歌；依答題速度與連擊數累計總分，結算頒發 `S / A / B / C` 霓虹等級勳章。
   - **無盡生存（Survival）**：起始 3 顆發光愛心，答錯或超時扣 1 顆心直到 Game Over；若同一分類所有歌曲挑戰完一輪，後端自動洗牌重置循環，實現真正的無盡挑戰。
2. **三段難度切換**

| 難度 | 播放片段秒數 | 限時作答秒數 | 分數倍率 |
| :--- | :---: | :---: | :---: |
| **簡單（Easy）** | 15 秒 | 15 秒 | `× 1.0` |
| **普通（Normal）** | 10 秒 | 12 秒 | `× 1.25` |
| **困難（Hard）** | 5 秒（副歌精華） | 10 秒 | `× 1.5` |

### 3.2 智慧誘答與計分公式

- **同曲風優先誘答**：出題引擎抽取 3 個干擾選項時，優先從**與正解相同曲風且不同歌手**的歌曲中挑選，避免跨語種或跨風格一眼秒猜的失衡體驗。
- **計分機制**（答錯或超時得 `0` 分並重置連擊）：
  - 基礎分：`500` 分
  - 速度加成：`round(500 × 剩餘時間比例)`（最高 `+500` 分）
  - 連擊加成（Combo）：連續答對第 2 題起每段 `+100` 分（上限 `+500` 分）
  - 最終單題得分：`round((基礎分 + 速度加成 + 連擊加成) × 難度倍率)`

### 3.3 暗黑霓虹音樂舞台體驗

- **大廳（Lobby）**：置頂「全部混合 1,000 首」橫幅搭配 3×2 六大曲風卡片，直接顯示各分類曲數與玩家本機最佳紀錄。
- **作答舞台（Stage）**：猜題期間於 16:9 舞台上方覆蓋旋轉黑膠唱片、動態 12 柱 EQ 音波與 SVG 環形倒數計時器（低於 5 秒轉琥珀警示、低於 3 秒轉霓虹紅脈衝）；作答後遮罩流暢滑開，揭曉真實 YouTube MV、歌名、歌手、分數拆解與完整 MV 連結，由玩家按「下一題」掌控節奏。
- **操作效率**：電腦版支援鍵盤快捷鍵 `1`–`4` 快選作答、`R` 重聽片段、`Enter` 進入下一題；頂部常駐音量滑桿與靜音開關（同步套用至 YouTube 播放器與 Web Audio 音效）。
- **結算戰報（Result）**：顯示總分、答對率、最高連擊、平均反應秒數、破紀錄慶祝特效與本局歌單回顧（每首皆可一鍵開啟 YouTube 重溫）。

---

## 四、關鍵工程挑戰與解決方案

### 4.1 挑戰一：Vercel Serverless 無狀態防作弊驗章

在 Vercel Serverless 環境中，每次冷啟動或水平擴展都不共用伺服器記憶體，無法把進行中的遊戲題目答案存放在 Python 全域字典。

**解法**：設計無狀態的 **HMAC-SHA256 簽章驗證碼（`round_token`）**，將題目 ID、正解選項代碼、難度、限時與 10 分鐘過期時間打包簽章後交給前端；作答時由後端驗章與計算分數，既不需要資料庫，也能防止竄改得分或重放過期請求。

```mermaid
sequenceDiagram
    participant C as 玩家瀏覽器
    participant S as FastAPI (Vercel Serverless)
    C->>S: POST /api/question (genre, difficulty, exclude_ids)
    S->>S: 同曲風抽題 + 產生 HMAC-SHA256 round_token (不含明文答案)
    S-->>C: 回傳 youtube_id, start_sec, 4 個選項, round_token
    C->>C: 遮罩播放音樂片段 + 開播後開始倒數
    C->>S: POST /api/answer (round_token, selected_option_id, elapsed_ms, streak)
    S->>S: 驗證 HMAC 簽章與效期 + 計算得分與連擊
    S-->>C: 回傳對錯結果、得分拆解、正解與 MV 資訊
    C->>C: 揭曉遮罩顯示真實 MV 與答題戰果
```

### 4.2 挑戰二：YouTube IFrame 嵌入錯誤（Error 150 / 153）與行動端播放限制

開發實測時發現 YouTube 對於嵌入來源的 `Referer` 標頭與裸 IP 位址（如 `127.0.0.1`）極為敏感，且行動端瀏覽器會阻擋隱藏（`display: none`）或未經互動的播放器。

**解法**：
1. 在 HTML `<meta>`、FastAPI HTTP Middleware（[main.py](main.py)）、[vercel.json](vercel.json) 與動態建立的 `<iframe>` 上全面宣告 `Referrer-Policy: strict-origin-when-cross-origin`。
2. 播放器維持合規可見的 16:9 舞台尺寸，改以表層霓虹黑膠遮罩達成防劇透；並確保**待 YouTube 回報 `PLAYING` 狀態才啟動答題倒數**，避免網路緩衝吃掉玩家時間。

### 4.3 挑戰三：影片失效或連線異常的「零死鎖」容錯機制

初期測試發現一旦單曲無法載入或 API 短暫斷線，選項按鈕保持停用會造成遊戲卡死。

**解法**（實作於 [youtube.js](static/js/youtube.js) 與 [app.js](static/js/app.js)）：
- **自動換題＋壞歌黑名單**：遇 YouTube 錯誤碼（`2 / 5 / 100 / 101 / 150`）或載入逾時，將該曲加入當次工作階段黑名單（避免洗牌後重複抽中），冷卻 260ms 讓播放器清空錯誤狀態後自動替換新曲（最多連續重試 6 次，**不扣時間、不扣愛心**）。
- **手動逃生鈕**：若載入超過 1.8～2.4 秒尚未開播，自動浮現「▶ 點擊開始播放」與「⏭ 換一首」按鈕。
- **舞台恢復面板**：當後端斷線、播放器初始化失敗或連續換題達上限時，呈現恢復面板（「↻ 重新抽取題目 / 換一首繼續」、「🔧 重建播放器」、「← 回大廳」），確保任何狀態都不會卡死。

### 4.4 挑戰四：1,000 首高品質曲庫建置與 YouTube 限流應對

在將曲庫從 48 首擴充至 1,000 首的過程中，遇上大量抓取 YouTube `/watch` 網頁觸發 `HTTP 429 Too Many Requests` 限流，以及亞洲多語系 MV 標題夾雜括號、4K 標籤與韓文團名前綴等資料清理問題。

**解法**：
- **正規輕量驗證**：將驗證與匯入工具改採 YouTube 官方專為嵌入設計的輕量 **`oEmbed` API**，搭配合理併發數與曲長過濾（110～440 秒），排除串燒、翻唱、預告、直播與無效影片。
- **自動化標題精修**：開發針對中文（`【】`、`《》`、`〈〉`）、日文（`「」`、`［Official Video］`）與韓文（`(엔하이픈) '`）標題格式的正規表達式清理器，精修全部雜訊殘字，保留乾淨一致的歌名與歌手名。
- **六大曲風均衡配置**（檔案僅 **234 KB**，涵蓋 **312 組**歌手與樂團）：

| 曲風代碼 | 曲風名稱 | 曲目數 | 代表歌手／樂團 |
| :--- | :--- | :---: | :--- |
| `mandopop` | 華語流行 | **200** | 周杰倫、五月天、林俊傑、鄧紫棋、蔡依林、田馥甄、陳奕迅、韋禮安等 |
| `acg_jpop` | 日系動漫 | **180** | YOASOBI、米津玄師、Official髭男dism、Ado、LiSA、Aimer、RADWIMPS、Eve 等 |
| `western` | 歐美流行 | **180** | Taylor Swift、The Weeknd、Ed Sheeran、Bruno Mars、Adele、Billie Eilish、Coldplay 等 |
| `kpop` | K-POP | **160** | BTS、BLACKPINK、TWICE、NewJeans、aespa、IVE、LE SSERAFIM、SEVENTEEN、IU 等 |
| `classic_retro` | 經典懷舊 | **140** | Queen、Michael Jackson、ABBA、Linkin Park、Avril Lavigne、Beyond、張雨生、S.H.E 等 |
| `indie_rock` | 獨立搖滾 | **140** | 告五人、茄子蛋、草東沒有派對、落日飛車、美秀集團、老王樂隊、Radiohead、Arctic Monkeys 等 |
| **合計** | **全部混合** | **1,000** | **100% 通過線上 `oEmbed` 嵌入驗證** |

---

## 五、API 介面規格與專案結構

### 5.1 REST API 端點一覽

| Method & Endpoint | 功能說明 | 核心回傳內容 |
| :--- | :--- | :--- |
| `GET /` | 載入主頁面 | `static/index.html` |
| `GET /api/health` | 服務健康檢查 | `status`, `song_count` (1000), 各曲風統計, Secret 設定狀態 |
| `GET /api/meta` | 取得大廳初始化設定 | 模式清單、三段難度參數、六大曲風曲數與配色 |
| `POST /api/question` | 抽取單題（同曲風誘答） | `youtube_id`, `start_sec`, `clip_sec`, `time_limit_sec`, 4 個選項, `round_token` |
| `POST /api/answer` | 驗章批改與計分 | `is_correct`, `points_earned`, `breakdown`, `new_streak`, 完整歌曲與 MV 資訊 |

### 5.2 專案目錄結構

```text
beatdrop-music-quiz/
├── .python-version          # 鎖定 Python 3.13（對齊本機與 Vercel Runtime）
├── requirements.txt         # FastAPI / Uvicorn / Pydantic 正式相依
├── pyproject.toml           # 專案設定、pytest 路徑與 Vercel entrypoint
├── vercel.json              # Referrer-Policy 與靜態資源快取標頭
├── main.py                  # FastAPI 應用程式進入點
├── app/
│   ├── config.py            # 曲風、難度、模式與常數設定
│   ├── models.py            # Pydantic v2 Request / Response 模型
│   ├── repository.py        # 題庫載入、快取與同曲風抽題邏輯
│   ├── scoring.py           # 基礎分＋速度＋連擊＋難度倍率計算
│   ├── token.py             # 無狀態 HMAC-SHA256 簽章與驗章
│   ├── routes.py            # REST API 路由實作
│   └── data/songs.json      # 1,000 首已驗證多曲風題庫（234 KB）
├── static/                  # 原生暗黑霓虹前端介面
│   ├── index.html
│   ├── favicon.svg
│   ├── css/style.css
│   └── js/{api,storage,youtube,app}.js
├── scripts/
│   ├── import_songs.py      # 單首互動式 / 文字檔批次加歌 CLI
│   ├── import_playlist.py   # YouTube 播放清單 / 關鍵字批次匯入 CLI
│   └── validate_songs.py    # 離線結構檢查＋線上嵌入驗證 CLI
└── tests/                   # pytest 自動化測試套件
```

---

## 六、測試與品質驗證紀錄

本專案在部署前後皆執行了多層次驗證，結果全數通過：

| 驗證項目 | 測試方式與範圍 | 實測結果 |
| :--- | :--- | :--- |
| **單元與 API 自動化測試** | `pytest -v` 測試健康檢查、6 曲風同類誘答、循環洗牌、計分拆解、竄改／過期 Token 攔截、CLI 解析與題庫完整性 | **9 / 9 項全數通過**（耗時 `0.42s`） |
| **1,000 首線上驗證** | 執行 `scripts/validate_songs.py --check-online` 逐首檢驗 JSON 格式、ID 唯一性與 YouTube `oEmbed` 可嵌入狀態 | **1,000 / 1,000 首全部通過** |
| **多曲風瀏覽器實機測試** | 實測大廳 1,000 首與 7 張曲風卡排版、華語流行／歐美流行／經典懷舊／獨立搖滾開播、作答批改與 MV 揭曉 | **全流程通過，0 JS Console 錯誤** |
| **故障注入容錯壓測** | 刻意注入無效影片 ID (`00000000000` / Error 150) 與後端 `HTTP 503` 斷線情境 | 失效影片 **0.5 秒自動換曲且不扣命**；503 觸發恢復面板，一鍵重試後題號不跳號並恢復開播 |

---

## 七、GitHub 與 Vercel 自動化部署流程

```mermaid
flowchart LR
    Dev["本機開發 / CLI 擴充題庫"] -->|"pytest + validate_songs.py"| Commit["git commit & git push origin main"]
    Commit -->|"推送至 GitHub"| Repo["chenchen199708-blip/beatdrop-music-quiz"]
    Repo -->|"GitHub App Webhook 自動觸發"| Build["Vercel 自動偵測 FastAPI + Python 3.13"]
    Build -->|"約 12 秒完成建置"| Prod["正式 HTTPS 生產環境上線"]
```

- **部署耗時**：首次匯入 GitHub 倉庫並點擊 Deploy 後，Vercel 於 **12 秒** 內完成 Python 3.13 環境建置與靜態資源 CDN 發佈，上線首頁即刻載入完整 1,000 首曲庫。
- **後續維護**：日後只需在本機執行 [import_songs.py](scripts/import_songs.py) 或 [import_playlist.py](scripts/import_playlist.py) 新增歌曲並執行 `git push`，線上網站就會全自動更新。

---

## 八、未來可擴充方向

1. **雲端排行榜與每日挑戰**：串接免費雲端資料庫（如 Supabase Postgres 或 Upstash Redis），新增「每日統一 10 題挑戰」與暱稱排行榜。
2. **進階玩法擴充**：增加「手打歌名模糊比對模式」與「Heardle 漸進前奏模式（1秒 → 2秒 → 4秒逐步解鎖）」。
3. **玩家自訂歌單開房**：整合 YouTube Data API v3，讓玩家貼上自己的公開 YouTube 播放清單網址即可即時開局猜歌。
4. **多人即時派對模式**：搭配 Supabase Realtime 或 Pusher 實作開房搶答，克服 Serverless 原生不支援長連線 WebSocket 的限制。
