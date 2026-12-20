# BeatDrop — 暗黑霓虹聽音猜歌舞台

以 **Python (FastAPI) + 原生 HTML/CSS/JS + YouTube IFrame API** 打造的單人聽音猜歌網站，專為 **GitHub → Vercel Serverless** 零維運自動部署設計。

---

## 核心特色

- **三大遊戲模式**：
  - **經典 10 題**：限時搶答，依答題速度與連擊（Combo）累計分數，結算頒發 `S / A / B / C` 勳章。
  - **無盡生存**：3 顆愛心挑戰極限，答錯或超時扣血直到 Game Over（題庫跑完一輪自動洗牌續戰）。
  - **猜歌手／樂團**：10 題聽音辨識主唱歌手或樂團，選項僅顯示歌手／樂團與曲風，完全不劇透歌名。
- **三段難度切換**：簡單（15s 片段 ×1.0）、普通（10s 片段 ×1.25）、困難（5s 副歌 ×1.5）。
- **曲風舞台 × 34 組歌手／樂團歷代專場（內建 1,990 首線上驗證曲目，橫跨 319 組歌手與樂團）**：
  - **六大曲風分類**：K-POP（451）、華語流行（388）、日系動漫（351）、歐美流行（293）、經典懷舊（275）、獨立搖滾（232），加上「全部混合」。
  - **34 組歌手／樂團專場**：內建周杰倫（75）、五月天（69）、BTS（58）、Linkin Park（49）、Taylor Swift（47）、米津玄師（44）、Coldplay（42）、SEVENTEEN（42）、蘇打綠（40）、鄧紫棋（39）、TWICE（35）、The Beatles（33）、Queen（27）、BABYMONSTER（25）、Beyond（19）等歷代與最新專場，專場內四選一皆為同歌手／樂團曲目並支援即時搜尋。
- **防劇透黑膠舞台＋自動容錯**：猜題期間覆蓋旋轉黑膠與動態音波遮罩（真正開始播放才倒數計時），作答後揭曉真實 MV 與曲目資訊；遇失效或受限影片自動換題且不扣時間、不扣命。
- **Vercel Serverless 無狀態防作弊**：採用 HMAC-SHA256 簽章的無狀態 `round_token`，不依賴伺服器記憶體與外部資料庫，瀏覽器 `localStorage` 保存個人最高分與戰報回顧。
- **鍵盤快捷鍵**：`1`–`4` 快速作答、`R` 重聽片段、`Enter` 進入下一題。

---

## 本機開發啟動（Windows PowerShell）

> **環境需求**：Python 3.12 / 3.13（本專案鎖定 `.python-version` 為 `3.13`）

```powershell
# 1. 建立並啟用虛擬環境（若尚未建立）
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安裝相依套件（含測試工具）
pip install -r requirements.txt pytest httpx

# 3. 啟動本機開發伺服器
uvicorn main:app --reload --port 8765
```

> **重要提醒**：本機請使用 **`http://localhost:8765`** 開啟（不要用 `http://127.0.0.1:8765`），因為 YouTube IFrame 嵌入機制對裸 IP 網域容易觸發錯誤代碼 150/153。

Swagger API 文件位置：`http://localhost:8765/docs`

---

## 題庫管理 CLI 工具

題庫位於 `app/data/songs.json`，提供兩支本機 Python 工具幫你輕鬆擴充與防雷檢查：

### 1. 新增歌曲（互動式 / 單首 / 批次）

```powershell
# 互動式精靈（貼上 YouTube 網址，自動抓歌名並驗證是否可嵌入）
python scripts/import_songs.py

# 單首快速匯入
python scripts/import_songs.py --url "https://www.youtube.com/watch?v=dQw4w9WgXcQ" --genre western --title "Never Gonna Give You Up" --artist "Rick Astley" --start 43 --year 1987

# 批次匯入（links.txt 每行格式：URL 或 URL | 歌名 | 歌手 | 起始秒 | 年份）
python scripts/import_songs.py --from-file links.txt --genre mandopop

# 從公開 YouTube 播放清單或關鍵字批次匯入（自動過濾雜訊、清歌名並線上驗證）
python scripts/import_playlist.py --playlist "https://www.youtube.com/playlist?list=..." --genre indie_rock --limit 30
python scripts/import_playlist.py --search "周杰倫 Official MV" --genre mandopop --limit 10
```

### 2. 題庫體檢與線上嵌入驗證

```powershell
# 離線結構與去重檢查
python scripts/validate_songs.py

# 線上實測每首歌是否存在、無年齡限制且允許外部網站嵌入
python scripts/validate_songs.py --check-online
```

### 3. 執行自動化測試

```powershell
pytest -v
```

---

## 上傳到 GitHub 並部署到 Vercel

### Step 1：推送至 GitHub

1. 登入 [GitHub](https://github.com/new) 建立一個全新的空 Repository（例如命名為 `beatdrop-music-quiz`，**不要**勾選自動建立 README / .gitignore）。
2. 在本專案資料夾內執行以下指令（將 `<你的帳號>` 與 `<Repo名稱>` 換成你剛建立的網址）：

```powershell
git remote add origin https://github.com/<你的帳號>/<Repo名稱>.git
git branch -M main
git push -u origin main
```

### Step 2：一鍵部署到 Vercel

1. 登入 [Vercel](https://vercel.com/new)，點擊 **Add New... → Project**。
2. 選擇並匯入剛剛推送上去的 GitHub Repository（`beatdrop-music-quiz`）。
3. Vercel 會自動偵測 `main.py`（FastAPI）與 `.python-version`（Python 3.13），**不需修改 Build Command**。
4. 展開 **Environment Variables**，新增一組環境變數（選填但強烈建議）：
   - **Key**: `QUIZ_SECRET_KEY`
   - **Value**: 填入任意 32 字元以上的隨機字串（用於簽署無狀態題目驗證碼）
5. 點擊 **Deploy**，約 30–60 秒後即可取得專屬 HTTPS 正式網址（例如 `https://beatdrop-music-quiz.vercel.app`）！
6. 上線後可開啟 `https://<你的網址>/api/health` 確認回傳 `{"status": "ok", "song_count": 1990, ...}`。

之後只要在本機用 `scripts/import_songs.py` 加新歌、跑完 `validate_songs.py --check-online` 後 `git push`，Vercel 就會自動重新建置並更新你的線上網站。

---

## 專案目錄結構

```text
├── .python-version          # 指定 Python 3.13
├── requirements.txt         # Vercel Python 正式相依套件
├── pyproject.toml           # 專案設定與 pytest / Vercel entrypoint
├── vercel.json              # Referrer-Policy 與快取標頭設定
├── main.py                  # FastAPI 進入點（匯出 app）
├── app/
│   ├── config.py            # 模式、難度、曲風與設定常數
│   ├── models.py            # Pydantic API 資料模型
│   ├── repository.py        # 題庫載入與同曲風抽題引擎
│   ├── scoring.py           # 速度＋連擊＋難度倍率計分模組
│   ├── token.py             # 無狀態 HMAC-SHA256 驗章模組
│   ├── routes.py            # REST API 路由
│   └── data/songs.json      # 1,990 首已驗證的多曲風與歷代歌手／樂團題庫
├── static/                  # 原生暗黑霓虹前端介面
│   ├── index.html
│   ├── favicon.svg
│   ├── css/style.css
│   └── js/{api,storage,youtube,app}.js
├── scripts/
│   ├── import_songs.py      # YouTube 單首 / 文字檔匯入工具
│   ├── import_playlist.py   # YouTube 播放清單 / 關鍵字批次匯入工具
│   └── validate_songs.py    # 離線＋線上可嵌入驗證工具
└── tests/                   # pytest 自動化測試套件
```
