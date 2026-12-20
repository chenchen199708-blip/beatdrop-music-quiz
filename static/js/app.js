/**
 * Main frontend state machine for BeatDrop Music Quiz.
 *
 * Resilience guarantees:
 * - Automatic song swap on YouTube playback error/timeout (up to 6 consecutive retries)
 * - Permanent per-session brokenIds blacklist so unplayable songs never reappear after cycle_reset
 * - Manual "換一首（不扣命）" & "點擊開始播放" controls during slow/blocked loading
 * - Dedicated Stage Recovery overlay whenever API or YouTube fails so the game can NEVER deadlock
 */

import { fetchMeta, fetchQuestion, submitAnswer } from "./api.js?v=2";
import {
  clearAllRecords,
  getAllRecords,
  getAudioPrefs,
  getBestRecord,
  getSavedSelection,
  saveAudioPrefs,
  saveMatchResult,
  saveSelection,
} from "./storage.js?v=2";
import { preloadYouTubeApi, SoundEffects, YouTubeStagePlayer } from "./youtube.js?v=2";

const RING_CIRCUMFERENCE = 2 * Math.PI * 52; // matches r="52" in SVG
const MAX_CONSECUTIVE_SKIP_ERRORS = 6;
const AUTO_SWAP_COOLDOWN_MS = 260;

const state = {
  meta: null,
  selection: getSavedSelection(),
  artistSearch: "",
  view: "lobby", // lobby | stage | result
  game: null,
  brokenSongIds: new Set(), // Songs confirmed unplayable during this browser session
};

const ytPlayer = new YouTubeStagePlayer("yt-player-host");
const sfx = new SoundEffects();

// DOM references
const el = {
  viewLobby: document.getElementById("view-lobby"),
  viewStage: document.getElementById("view-stage"),
  viewResult: document.getElementById("view-result"),

  btnHomeBrand: document.getElementById("btn-home-brand"),
  btnMute: document.getElementById("btn-mute"),
  muteIcon: document.getElementById("mute-icon"),
  volumeSlider: document.getElementById("volume-slider"),
  btnOpenRecords: document.getElementById("btn-open-records"),

  modeList: document.getElementById("mode-list"),
  difficultyList: document.getElementById("difficulty-list"),
  tabStageGenre: document.getElementById("tab-stage-genre"),
  tabStageArtist: document.getElementById("tab-stage-artist"),
  artistCountBadge: document.getElementById("artist-count-badge"),
  genreStagePane: document.getElementById("genre-stage-pane"),
  artistStagePane: document.getElementById("artist-stage-pane"),
  artistSearchInput: document.getElementById("artist-search-input"),
  genreList: document.getElementById("genre-list"),
  artistList: document.getElementById("artist-list"),
  heroBadge: document.getElementById("hero-badge"),
  lobbyCatalogBadge: document.getElementById("lobby-catalog-badge"),
  summaryText: document.getElementById("summary-text"),
  summaryBest: document.getElementById("summary-best"),
  btnRetryMeta: document.getElementById("btn-retry-meta"),
  btnStartGame: document.getElementById("btn-start-game"),

  btnQuitStage: document.getElementById("btn-quit-stage"),
  hudProgress: document.getElementById("hud-progress"),
  hudLives: document.getElementById("hud-lives"),
  hudTags: document.getElementById("hud-tags"),
  hudCombo: document.getElementById("hud-combo"),
  hudComboNum: document.getElementById("hud-combo-num"),
  hudScore: document.getElementById("hud-score"),
  stageToast: document.getElementById("stage-toast"),

  stageVeil: document.getElementById("stage-veil"),
  stageStatusPill: document.getElementById("stage-status-pill"),
  btnUnlockPlay: document.getElementById("btn-unlock-play"),
  btnManualSwap: document.getElementById("btn-manual-swap"),
  btnReplayClip: document.getElementById("btn-replay-clip"),
  stageRecovery: document.getElementById("stage-recovery"),
  recoveryMessage: document.getElementById("recovery-message"),
  btnRecoverySwap: document.getElementById("btn-recovery-swap"),
  btnRecoveryReset: document.getElementById("btn-recovery-reset"),
  btnRecoveryLobby: document.getElementById("btn-recovery-lobby"),
  vinylDisc: document.getElementById("vinyl-disc"),
  eqBars: document.getElementById("eq-bars"),
  timerRingBox: document.querySelector(".timer-ring-box"),
  timerProgress: document.getElementById("timer-progress"),
  timerSeconds: document.getElementById("timer-seconds"),

  revealPanel: document.getElementById("reveal-panel"),
  revealVerdict: document.getElementById("reveal-verdict"),
  revealPoints: document.getElementById("reveal-points"),
  revealBreakdown: document.getElementById("reveal-breakdown"),
  revealSongTitle: document.getElementById("reveal-song-title"),
  revealSongMeta: document.getElementById("reveal-song-meta"),
  revealYtLink: document.getElementById("reveal-yt-link"),
  btnNextQuestion: document.getElementById("btn-next-question"),
  optionsGrid: document.getElementById("options-grid"),

  resultNewRecord: document.getElementById("result-new-record"),
  resultGrade: document.getElementById("result-grade"),
  resultHeadline: document.getElementById("result-headline"),
  resultSubline: document.getElementById("result-subline"),
  statScore: document.getElementById("stat-score"),
  statAccuracy: document.getElementById("stat-accuracy"),
  statStreak: document.getElementById("stat-streak"),
  statAvgTime: document.getElementById("stat-avg-time"),
  btnPlayAgain: document.getElementById("btn-play-again"),
  btnBackLobby: document.getElementById("btn-back-lobby"),
  resultHistoryList: document.getElementById("result-history-list"),

  recordsModal: document.getElementById("records-modal"),
  btnCloseRecords: document.getElementById("btn-close-records"),
  btnCloseRecordsFooter: document.getElementById("btn-close-records-footer"),
  btnClearRecords: document.getElementById("btn-clear-records"),
  recordsBestList: document.getElementById("records-best-list"),
  recordsRecentList: document.getElementById("records-recent-list"),
};

// ==================== HELPERS ====================
function getLabelMap(list) {
  const map = {};
  (list || []).forEach((item) => {
    map[item.id] = item.label;
  });
  return map;
}

function formatMultiplier(multiplier) {
  const num = Number(multiplier);
  if (!Number.isFinite(num)) return String(multiplier);
  return Number.isInteger(num) ? num.toFixed(1) : String(num);
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function switchView(nextView) {
  state.view = nextView;
  el.viewLobby.hidden = nextView !== "lobby";
  el.viewStage.hidden = nextView !== "stage";
  el.viewResult.hidden = nextView !== "result";
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function showStageToast(message, autoHideMs = 4200) {
  el.stageToast.textContent = message;
  el.stageToast.hidden = false;
  clearTimeout(showStageToast._timer);
  if (autoHideMs > 0) {
    showStageToast._timer = setTimeout(() => {
      el.stageToast.hidden = true;
    }, autoHideMs);
  }
}

function hideStageToast() {
  clearTimeout(showStageToast._timer);
  el.stageToast.hidden = true;
}

function showStageRecovery(message, { primaryLabel = "⏭ 換一首繼續", onPrimary = null } = {}) {
  el.recoveryMessage.textContent = message;
  el.btnRecoverySwap.textContent = primaryLabel;
  el.stageRecovery.hidden = false;
  el.stageRecovery._customPrimary = onPrimary;
}

function hideStageRecovery() {
  el.stageRecovery.hidden = true;
  el.stageRecovery._customPrimary = null;
}

function syncAudioUI() {
  const prefs = getAudioPrefs();
  el.volumeSlider.value = String(prefs.volume);
  el.muteIcon.textContent = prefs.muted || prefs.volume === 0 ? "🔇" : prefs.volume < 45 ? "🔉" : "🔊";
  ytPlayer.setAudioPrefs(prefs);
  sfx.setMuted(prefs.muted || prefs.volume === 0);
}

function getStageDisplayName({ genre, artist }, genreLabels) {
  if (artist) {
    return `🎸 ${artist} 專場`;
  }
  return genreLabels[genre] || genre;
}

function renderArtistCards() {
  if (!state.meta) return;
  const artists = state.meta.artists || [];
  const keyword = state.artistSearch.trim().toLowerCase();
  const filtered = keyword
    ? artists.filter(
        (a) =>
          a.label.toLowerCase().includes(keyword) ||
          a.genre_label.toLowerCase().includes(keyword)
      )
    : artists;

  if (!filtered.length) {
    el.artistList.innerHTML =
      '<div class="artist-empty-state">找不到符合的歌手或樂團，換個關鍵字試試吧！</div>';
    return;
  }

  const effectiveMode = state.selection.mode === "guess_artist" ? "classic" : state.selection.mode;
  el.artistList.innerHTML = filtered
    .map((a) => {
      const selected = state.selection.stageType === "artist" && state.selection.artist === a.id;
      const best = getBestRecord(effectiveMode, a.genre, state.selection.difficulty, a.id);
      const bestText = best ? `🏆 ${best.score.toLocaleString()}` : "未挑戰";
      const marqueeBadge = a.is_marquee ? '<span class="artist-marquee-pill">🔥 熱門專場</span>' : "";
      return `
        <button
          class="genre-card artist-card ${selected ? "is-selected" : ""}"
          style="--card-accent: ${a.accent}"
          data-artist="${escapeHtml(a.id)}"
          type="button"
        >
          <div class="artist-card-header">
            <span class="genre-name">${escapeHtml(a.label)}</span>
            ${marqueeBadge}
          </div>
          <span class="genre-sub">${escapeHtml(a.genre_label)}・同歌手四選一專場</span>
          <div class="genre-meta-row">
            <span>${a.song_count} 首</span>
            <span class="genre-best-pill">${bestText}</span>
          </div>
        </button>
      `;
    })
    .join("");
}

// ==================== LOBBY RENDERING ====================
function renderLobby() {
  if (!state.meta) return;
  const { modes, difficulties, genres, artists = [], total_songs: totalSongs } = state.meta;

  el.btnRetryMeta.hidden = true;
  if (el.heroBadge) {
    el.heroBadge.textContent = `LIVE AUDIO CHALLENGE • ${totalSongs.toLocaleString()} VERIFIED TRACKS`;
  }
  el.lobbyCatalogBadge.textContent = `共收錄 ${totalSongs.toLocaleString()} 首已驗證曲目`;
  if (el.artistCountBadge) {
    el.artistCountBadge.textContent = String(artists.length);
  }

  el.modeList.innerHTML = modes
    .map((m) => {
      const selected = state.selection.mode === m.id;
      const badge = m.total_questions ? `${m.total_questions} 題制` : `${m.initial_lives} 條命`;
      return `
        <button class="choice-card ${selected ? "is-selected" : ""}" data-mode="${m.id}" type="button">
          <div class="choice-title-row">
            <span class="choice-title">${escapeHtml(m.label)}</span>
            <span class="choice-tag">${badge}</span>
          </div>
          <span class="choice-desc">${escapeHtml(m.description)}</span>
        </button>
      `;
    })
    .join("");

  el.difficultyList.innerHTML = difficulties
    .map((d) => {
      const selected = state.selection.difficulty === d.id;
      return `
        <button class="choice-card ${selected ? "is-selected" : ""}" data-difficulty="${d.id}" type="button">
          <div class="choice-title-row">
            <span class="choice-title">${escapeHtml(d.label)}</span>
            <span class="choice-tag">×${formatMultiplier(d.multiplier)}</span>
          </div>
          <span class="choice-desc">${escapeHtml(d.description)}</span>
        </button>
      `;
    })
    .join("");

  const isArtistTab = state.selection.stageType === "artist" && artists.length > 0;
  el.tabStageGenre.classList.toggle("is-active", !isArtistTab);
  el.tabStageGenre.setAttribute("aria-selected", String(!isArtistTab));
  el.tabStageArtist.classList.toggle("is-active", isArtistTab);
  el.tabStageArtist.setAttribute("aria-selected", String(isArtistTab));
  el.genreStagePane.hidden = isArtistTab;
  el.artistStagePane.hidden = !isArtistTab;

  el.genreList.innerHTML = genres
    .map((g) => {
      const selected = !isArtistTab && state.selection.genre === g.id;
      const best = getBestRecord(state.selection.mode, g.id, state.selection.difficulty);
      const bestText = best ? `🏆 ${best.score.toLocaleString()}` : "未挑戰";
      return `
        <button
          class="genre-card ${selected ? "is-selected" : ""}"
          style="--card-accent: ${g.accent}"
          data-genre="${g.id}"
          type="button"
        >
          <span class="genre-name">${escapeHtml(g.label)}</span>
          <span class="genre-sub">${escapeHtml(g.subtitle)}</span>
          <div class="genre-meta-row">
            <span>${g.song_count} 首</span>
            <span class="genre-best-pill">${bestText}</span>
          </div>
        </button>
      `;
    })
    .join("");

  renderArtistCards();

  const modeLabels = getLabelMap(modes);
  const diffLabels = getLabelMap(difficulties);
  const genreLabels = getLabelMap(genres);

  const selectedArtist = isArtistTab ? state.selection.artist : null;
  const stageLabel = getStageDisplayName(
    { genre: state.selection.genre, artist: selectedArtist },
    genreLabels
  );

  el.summaryText.textContent = `${modeLabels[state.selection.mode]}・${diffLabels[state.selection.difficulty]}・${stageLabel}`;
  const currentBest = getBestRecord(
    state.selection.mode,
    state.selection.genre,
    state.selection.difficulty,
    selectedArtist
  );
  el.summaryBest.textContent = currentBest
    ? `本機最高紀錄：${currentBest.score.toLocaleString()} 分（最高 ${currentBest.bestStreak} 連擊）`
    : "此組合尚無本機紀錄，等你開局破蛋！";

  el.btnStartGame.disabled = isArtistTab && !selectedArtist;
}

// ==================== GAMEPLAY ENGINE ====================
function clearLoadingHints() {
  clearTimeout(loadNextQuestion._unlockHintTimer);
  clearTimeout(loadNextQuestion._swapHintTimer);
  el.btnUnlockPlay.hidden = true;
  el.btnManualSwap.hidden = true;
}

function stopAnswerTimer() {
  if (state.game && state.game.timerRaf) {
    cancelAnimationFrame(state.game.timerRaf);
    state.game.timerRaf = null;
  }
}

function setTimerVisual(remainingSec, totalSec) {
  const ratio = Math.max(0, Math.min(1, remainingSec / Math.max(1, totalSec)));
  const offset = RING_CIRCUMFERENCE * (1 - ratio);
  el.timerProgress.style.strokeDashoffset = String(offset);
  el.timerSeconds.textContent = remainingSec >= 10 ? String(Math.ceil(remainingSec)) : remainingSec.toFixed(1);

  el.timerRingBox.classList.toggle("is-warning", remainingSec <= 5 && remainingSec > 3);
  el.timerRingBox.classList.toggle("is-danger", remainingSec <= 3);
}

function setPlayingVisuals(isPlaying, statusText) {
  el.vinylDisc.classList.toggle("is-spinning", isPlaying);
  el.eqBars.classList.toggle("is-active", isPlaying);
  el.stageStatusPill.classList.toggle("is-playing", isPlaying);
  if (statusText) {
    el.stageStatusPill.textContent = statusText;
  }
}

function updateStageHud() {
  const g = state.game;
  if (!g) return;
  const modeLabels = getLabelMap(state.meta.modes);
  const diffLabels = getLabelMap(state.meta.difficulties);
  const genreLabels = getLabelMap(state.meta.genres);

  if (g.mode === "survival") {
    el.hudProgress.textContent = `無盡第 ${g.questionIndex} 題`;
    el.hudLives.hidden = false;
    let heartsHtml = "";
    for (let i = 0; i < g.maxLives; i += 1) {
      const lost = i >= g.lives;
      heartsHtml += `<span class="heart ${lost ? "is-lost" : ""}" aria-hidden="true">${lost ? "💔" : "❤️"}</span>`;
    }
    el.hudLives.setAttribute("aria-label", `剩餘 ${g.lives} / ${g.maxLives} 顆愛心`);
    el.hudLives.innerHTML = heartsHtml;
  } else {
    el.hudProgress.textContent = `第 ${g.questionIndex} / ${g.totalQuestions} 題`;
    el.hudLives.hidden = true;
  }

  const stageLabel = getStageDisplayName({ genre: g.genre, artist: g.artist }, genreLabels);
  el.hudTags.textContent = `${stageLabel}・${diffLabels[g.difficulty]}・${modeLabels[g.mode]}`;
  el.hudScore.textContent = g.score.toLocaleString();

  if (g.streak >= 2) {
    el.hudCombo.hidden = false;
    el.hudComboNum.textContent = String(g.streak);
  } else {
    el.hudCombo.hidden = true;
  }
}

function renderOptions(options, disabled = false) {
  el.optionsGrid.innerHTML = options
    .map((opt, idx) => {
      return `
        <button
          class="option-btn"
          data-option-id="${opt.id}"
          data-key-index="${idx + 1}"
          type="button"
          ${disabled ? "disabled" : ""}
        >
          <span class="option-key">${idx + 1}</span>
          <span class="option-body">
            <span class="option-title">${escapeHtml(opt.title)}</span>
            <span class="option-artist">${escapeHtml(opt.artist)}</span>
          </span>
        </button>
      `;
    })
    .join("");
}

function buildExcludeIds(game) {
  return Array.from(new Set([...game.excludeIds, ...state.brokenSongIds]));
}

async function startNewGame() {
  if (!state.meta) return;
  const modeSpec = state.meta.modes.find((m) => m.id === state.selection.mode);

  const isArtistStage =
    state.selection.stageType === "artist" &&
    state.selection.mode !== "guess_artist" &&
    Boolean(state.selection.artist);

  state.game = {
    mode: state.selection.mode,
    quizType: state.selection.mode === "guess_artist" ? "artist" : "song",
    difficulty: state.selection.difficulty,
    genre: state.selection.genre,
    artist: isArtistStage ? state.selection.artist : null,
    totalQuestions: modeSpec.total_questions || null,
    maxLives: modeSpec.initial_lives || 3,
    lives: modeSpec.initial_lives || 3,
    questionIndex: 0,
    score: 0,
    streak: 0,
    bestStreak: 0,
    correctCount: 0,
    totalElapsedMs: 0,
    excludeIds: [],
    history: [],
    currentQuestion: null,
    phase: "loading", // loading | playing | submitting | revealed | error
    questionStartAt: 0,
    timerRaf: null,
    consecutiveSkipErrors: 0,
    loadSeq: 0,
    pendingSubmit: null,
  };

  el.stageToast.hidden = true;
  hideStageRecovery();
  switchView("stage");

  setPlayingVisuals(false, "正在初始化 YouTube 播放器...");
  try {
    await ytPlayer.ensureReady();
  } catch (err) {
    state.game.phase = "error";
    showStageToast(err.message || "YouTube 播放器載入失敗", 0);
    showStageRecovery(
      `${err.message || "YouTube 播放器初始化失敗"}。請確認網路連線，或點擊下方重建播放器再試。`,
      {
        primaryLabel: "↻ 重新載入並開始",
        onPrimary: async () => {
          hideStageRecovery();
          await startNewGame();
        },
      }
    );
    return;
  }

  await loadNextQuestion();
}

async function loadNextQuestion({ isAutoSwap = false, resetErrorCount = false } = {}) {
  const g = state.game;
  if (!g) return;

  stopAnswerTimer();
  clearLoadingHints();
  hideStageRecovery();
  ytPlayer.stop();

  if (!isAutoSwap) {
    g.questionIndex += 1;
    g.consecutiveSkipErrors = 0;
  } else if (resetErrorCount) {
    g.consecutiveSkipErrors = 0;
  }

  g.phase = "loading";
  g.currentQuestion = null;
  g.pendingSubmit = null;
  const seq = ++g.loadSeq;
  updateStageHud();

  el.stageVeil.classList.remove("is-revealed");
  el.revealPanel.hidden = true;
  el.revealPanel.classList.remove("is-correct", "is-wrong");
  el.btnReplayClip.disabled = true;
  setPlayingVisuals(false, isAutoSwap ? "正在自動替換新曲..." : "正在抽取歌曲與載入音軌...");
  el.timerSeconds.textContent = "--";
  el.timerProgress.style.strokeDashoffset = "0";
  el.timerRingBox.classList.remove("is-warning", "is-danger");

  let question;
  try {
    question = await fetchQuestion({
      genre: g.genre,
      artist: g.artist,
      quizType: g.quizType,
      difficulty: g.difficulty,
      excludeIds: buildExcludeIds(g),
    });
  } catch (err) {
    if (!state.game || state.game.loadSeq !== seq) return;
    g.phase = "error";
    setPlayingVisuals(false, "出題連線失敗");
    showStageToast(`出題失敗：${err.message}`, 0);
    showStageRecovery(
      `無法向後端取得題目（${err.message}）。請確認伺服器已啟動或網路正常，然後點擊重試！`,
      {
        primaryLabel: "↻ 重新抽取題目",
        onPrimary: () => loadNextQuestion({ isAutoSwap: true, resetErrorCount: true }),
      }
    );
    return;
  }

  if (!state.game || state.game.loadSeq !== seq) return;

  if (question.cycle_reset) {
    g.excludeIds = [question.song_ref];
    showStageToast("本分類可用曲目已輪完一輪！已自動開啟新一輪隨機洗牌 🔀");
  } else {
    g.excludeIds.push(question.song_ref);
  }

  g.currentQuestion = question;
  renderOptions(question.options, true);
  setTimerVisual(question.time_limit_sec, question.time_limit_sec);

  // Show manual play-unlock & swap-track controls quickly if loading lags or autoplay is blocked
  loadNextQuestion._unlockHintTimer = setTimeout(() => {
    if (state.game && state.game.phase === "loading" && state.game.loadSeq === seq) {
      el.btnUnlockPlay.hidden = false;
      setPlayingVisuals(false, "若未自動播放，請點「▶ 點擊開始播放」或「⏭ 換一首」");
    }
  }, 1800);

  loadNextQuestion._swapHintTimer = setTimeout(() => {
    if (state.game && state.game.phase === "loading" && state.game.loadSeq === seq) {
      el.btnManualSwap.hidden = false;
    }
  }, 2400);

  await ytPlayer.playClip({
    videoId: question.youtube_id,
    startSec: question.start_sec,
    clipSec: question.clip_sec,
    onPlaying: () => {
      if (!state.game || state.game.loadSeq !== seq) return;
      if (state.game.phase !== "loading") return;

      clearLoadingHints();
      hideStageRecovery();
      hideStageToast();
      state.game.phase = "playing";
      state.game.consecutiveSkipErrors = 0;
      state.game.questionStartAt = performance.now();

      el.btnReplayClip.disabled = false;
      enableOptions();
      const listeningText =
        g.quizType === "artist"
          ? `猜歌手／樂團・聆聽中（${question.clip_sec} 秒）`
          : `聆聽中・片段 ${question.clip_sec} 秒`;
      setPlayingVisuals(true, listeningText);
      startAnswerCountdown(question.time_limit_sec);
    },
    onClipEnded: () => {
      if (!state.game || state.game.phase !== "playing" || state.game.loadSeq !== seq) return;
      setPlayingVisuals(false, "片段播畢，把握時間作答！（可按 R 重聽）");
    },
    onError: (code) => {
      handlePlaybackError(code, question, seq);
    },
  });
}

function enableOptions() {
  el.optionsGrid.querySelectorAll(".option-btn").forEach((btn) => {
    btn.disabled = false;
  });
}

function startAnswerCountdown(timeLimitSec) {
  stopAnswerTimer();
  const g = state.game;
  if (!g) return;
  const limitMs = timeLimitSec * 1000;

  const tick = (now) => {
    if (!state.game || state.game.phase !== "playing") return;
    const elapsed = Math.max(0, now - state.game.questionStartAt);
    const remainingMs = Math.max(0, Math.min(limitMs, limitMs - elapsed));
    setTimerVisual(remainingMs / 1000, timeLimitSec);

    if (remainingMs <= 0) {
      handleAnswerSubmission(null);
      return;
    }
    state.game.timerRaf = requestAnimationFrame(tick);
  };

  g.timerRaf = requestAnimationFrame(tick);
}

async function handlePlaybackError(errorCode, failedQuestion, seq) {
  const g = state.game;
  if (!g || g.loadSeq !== seq || g.currentQuestion?.round_token !== failedQuestion.round_token) return;
  if (g.phase === "revealed" || g.phase === "submitting") return;

  stopAnswerTimer();
  clearLoadingHints();

  // Remember unplayable tracks so they are never drawn again in this session
  if (failedQuestion?.song_ref && errorCode !== "STARTUP_TIMEOUT") {
    state.brokenSongIds.add(failedQuestion.song_ref);
  }

  g.consecutiveSkipErrors += 1;

  if (g.consecutiveSkipErrors >= MAX_CONSECUTIVE_SKIP_ERRORS) {
    g.phase = "error";
    setPlayingVisuals(false, "連續多首無法播放");
    showStageToast(
      `YouTube 連續載入失敗（代碼 ${errorCode}），請點下方「換一首繼續」或「重建播放器」。`,
      0
    );
    showStageRecovery(
      `連續 ${MAX_CONSECUTIVE_SKIP_ERRORS} 首歌曲載入異常（代碼：${errorCode}）。可能是網路暫時波動、廣告阻擋器或地區限制；你可以重建播放器或立即換一首繼續（不扣分、不扣命）。`,
      {
        primaryLabel: "⏭ 換一首繼續",
        onPrimary: () => loadNextQuestion({ isAutoSwap: true, resetErrorCount: true }),
      }
    );
    return;
  }

  const reasonLabel = errorCode === "STARTUP_TIMEOUT" ? "載入逾時" : `無法嵌入（${errorCode}）`;
  showStageToast(`此首歌曲${reasonLabel}，正在自動換下一首（不扣時間・不扣命）...`);
  setPlayingVisuals(false, `自動換題中（第 ${g.consecutiveSkipErrors} 次重試）...`);

  // Short cooldown lets YouTube IFrame clear its internal error state cleanly
  await sleep(AUTO_SWAP_COOLDOWN_MS);
  if (!state.game || state.game.loadSeq !== seq) return;

  await loadNextQuestion({ isAutoSwap: true });
}

async function handleAnswerSubmission(selectedOptionId, forcedElapsedMs = null) {
  const g = state.game;
  if (!g || !g.currentQuestion) return;
  const isRetrySubmit = forcedElapsedMs !== null && g.phase === "error";
  if (g.phase !== "playing" && !isRetrySubmit) return;

  const seq = g.loadSeq;
  g.phase = "submitting";
  stopAnswerTimer();
  clearLoadingHints();
  hideStageRecovery();

  const maxLimitMs = g.currentQuestion.time_limit_sec * 1000;
  const rawElapsedMs = forcedElapsedMs !== null
    ? forcedElapsedMs
    : selectedOptionId === null
      ? maxLimitMs
      : performance.now() - g.questionStartAt;
  const elapsedMs = Math.max(0, Math.min(maxLimitMs, rawElapsedMs));

  g.pendingSubmit = { selectedOptionId, elapsedMs };

  el.btnReplayClip.disabled = true;
  el.optionsGrid.querySelectorAll(".option-btn").forEach((btn) => {
    btn.disabled = true;
  });

  let result;
  try {
    result = await submitAnswer({
      roundToken: g.currentQuestion.round_token,
      selectedOptionId,
      elapsedMs,
      currentStreak: g.streak,
    });
  } catch (err) {
    if (!state.game || state.game.loadSeq !== seq) return;
    g.phase = "error";
    showStageToast(`批改送出失敗：${err.message}`, 0);
    showStageRecovery(
      `送出答案時連線失敗（${err.message}），你可以重新送出剛剛的作答，或換一首繼續。`,
      {
        primaryLabel: "↻ 重新送出本題答案",
        onPrimary: () => handleAnswerSubmission(selectedOptionId, elapsedMs),
      }
    );
    return;
  }

  if (!state.game || state.game.loadSeq !== seq) return;

  g.phase = "revealed";
  g.pendingSubmit = null;
  g.score += result.points_earned;
  g.streak = result.new_streak;
  g.bestStreak = Math.max(g.bestStreak, g.streak);
  g.totalElapsedMs += elapsedMs;

  if (result.is_correct) {
    g.correctCount += 1;
    sfx.playCorrect();
  } else {
    sfx.playWrong();
    if (g.mode === "survival") {
      g.lives = Math.max(0, g.lives - 1);
    }
  }

  g.history.push({
    index: g.questionIndex,
    isCorrect: result.is_correct,
    timedOut: result.timed_out,
    pointsEarned: result.points_earned,
    elapsedSec: elapsedMs / 1000,
    song: result.song,
  });

  // Update HUD & bump score animation
  updateStageHud();
  if (result.points_earned > 0) {
    el.hudScore.classList.remove("is-bumping");
    void el.hudScore.offsetWidth;
    el.hudScore.classList.add("is-bumping");
  }

  // Highlight options
  el.optionsGrid.querySelectorAll(".option-btn").forEach((btn) => {
    const optId = btn.dataset.optionId;
    if (optId === result.correct_option_id) {
      btn.classList.add("is-correct");
    } else if (optId === selectedOptionId) {
      btn.classList.add("is-wrong");
    } else {
      btn.classList.add("is-dimmed");
    }
  });

  // Reveal MV & song details
  setPlayingVisuals(false, "揭曉答案");
  el.stageVeil.classList.add("is-revealed");
  ytPlayer.enterRevealMode();

  el.revealPanel.hidden = false;
  el.revealPanel.classList.toggle("is-correct", result.is_correct);
  el.revealPanel.classList.toggle("is-wrong", !result.is_correct);

  if (result.is_correct) {
    el.revealVerdict.textContent = `✔ 答對了！（${(elapsedMs / 1000).toFixed(1)} 秒）`;
    el.revealPoints.textContent = `+${result.points_earned.toLocaleString()} 分`;
    const b = result.breakdown;
    const comboText = b.combo_bonus > 0 ? ` + 連擊 ${b.combo_bonus}` : "";
    el.revealBreakdown.textContent = `(基礎 ${b.base} + 速度 ${b.speed_bonus}${comboText}) × ${formatMultiplier(b.multiplier)}`;
  } else if (result.timed_out) {
    el.revealVerdict.textContent = "⏱ 時間到！";
    el.revealPoints.textContent = "+0 分";
    el.revealBreakdown.textContent = g.mode === "survival" ? "扣除 1 顆愛心" : "連擊歸零";
  } else {
    el.revealVerdict.textContent = "✘ 答錯了";
    el.revealPoints.textContent = "+0 分";
    el.revealBreakdown.textContent = g.mode === "survival" ? "扣除 1 顆愛心" : "連擊歸零";
  }

  el.revealSongTitle.textContent = result.song.title;
  const yearSuffix = result.song.year ? `・${result.song.year}` : "";
  el.revealSongMeta.textContent = `${result.song.artist}・${result.song.genre_label}${yearSuffix}`;
  el.revealYtLink.href = result.song.youtube_url;

  const isGameOver =
    (g.totalQuestions !== null && g.questionIndex >= g.totalQuestions) ||
    (g.mode === "survival" && g.lives <= 0);

  el.btnNextQuestion.innerHTML = isGameOver
    ? '查看結算戰報 → <kbd>Enter</kbd>'
    : '下一題 → <kbd>Enter</kbd>';
}

function computeGrade(game) {
  const total = Math.max(1, game.history.length);
  const accuracy = game.correctCount / total;
  if (game.mode === "survival") {
    if (game.correctCount >= 15) return "S";
    if (game.correctCount >= 10) return "A";
    if (game.correctCount >= 5) return "B";
    return "C";
  }
  if (accuracy >= 0.9) return "S";
  if (accuracy >= 0.7) return "A";
  if (accuracy >= 0.5) return "B";
  return "C";
}

function finishGame() {
  const g = state.game;
  if (!g) return;
  stopAnswerTimer();
  clearLoadingHints();
  hideStageRecovery();
  ytPlayer.stop();

  const totalPlayed = Math.max(1, g.history.length);
  const accuracyPct = Math.round((g.correctCount / totalPlayed) * 100);
  const avgSec = g.totalElapsedMs / totalPlayed / 1000;
  const grade = computeGrade(g);

  const { isNewRecord } = saveMatchResult({
    mode: g.mode,
    genre: g.genre,
    artist: g.artist,
    difficulty: g.difficulty,
    score: g.score,
    correctCount: g.correctCount,
    totalCount: g.history.length,
    bestStreak: g.bestStreak,
    grade,
  });

  if (isNewRecord && g.score > 0) {
    sfx.playFanfare();
  }

  const modeLabels = getLabelMap(state.meta.modes);
  const diffLabels = getLabelMap(state.meta.difficulties);
  const genreLabels = getLabelMap(state.meta.genres);
  const stageLabel = getStageDisplayName({ genre: g.genre, artist: g.artist }, genreLabels);

  const showNewRecord = isNewRecord && g.score > 0;
  el.resultNewRecord.hidden = !showNewRecord;
  el.resultGrade.textContent = grade;
  el.resultHeadline.textContent =
    g.mode === "survival"
      ? `無盡挑戰生存 ${g.correctCount} 題！`
      : accuracyPct >= 80
        ? g.mode === "guess_artist"
          ? "黃金辨聲耳，一眼認出本尊！"
          : "你是行走的曲庫！"
        : accuracyPct >= 50
          ? "表現很棒，再衝一把！"
          : showNewRecord
            ? "成功刷新個人紀錄，繼續挑戰更高分！"
            : "多聽幾首，下次一定破紀錄！";
  el.resultSubline.textContent = `${modeLabels[g.mode]}・${diffLabels[g.difficulty]}・${stageLabel}`;

  el.statScore.textContent = g.score.toLocaleString();
  el.statAccuracy.textContent = `${g.correctCount}/${g.history.length} (${accuracyPct}%)`;
  el.statStreak.textContent = `${g.bestStreak}x`;
  el.statAvgTime.textContent = `${avgSec.toFixed(1)}s`;

  el.resultHistoryList.innerHTML = g.history
    .map((item) => {
      const statusBadge = item.isCorrect ? "✔ 答對" : item.timedOut ? "⏱ 超時" : "✘ 答錯";
      return `
        <div class="history-item ${item.isCorrect ? "is-correct" : "is-wrong"}">
          <div class="history-main">
            <div class="history-title">#${item.index} ${escapeHtml(item.song.title)}</div>
            <div class="history-meta">${escapeHtml(item.song.artist)}・${escapeHtml(item.song.genre_label)}・${statusBadge}（${item.elapsedSec.toFixed(1)}s）</div>
          </div>
          <div class="history-right">
            <span class="history-pts">+${item.pointsEarned.toLocaleString()}</span>
            <a class="ghost-btn small" href="${item.song.youtube_url}" target="_blank" rel="noopener noreferrer">🎧 重聽</a>
          </div>
        </div>
      `;
    })
    .join("");

  renderLobby();
  switchView("result");
}

function advanceAfterReveal() {
  const g = state.game;
  if (!g || g.phase !== "revealed") return;

  const isGameOver =
    (g.totalQuestions !== null && g.questionIndex >= g.totalQuestions) ||
    (g.mode === "survival" && g.lives <= 0);

  if (isGameOver) {
    finishGame();
  } else {
    loadNextQuestion();
  }
}

// ==================== RECORDS MODAL ====================
function openRecordsModal() {
  const { bestScores, recentMatches } = getAllRecords();
  const modeLabels = getLabelMap(state.meta?.modes);
  const diffLabels = getLabelMap(state.meta?.difficulties);
  const genreLabels = getLabelMap(state.meta?.genres);

  const bestList = Object.values(bestScores).sort((a, b) => b.score - a.score);
  el.recordsBestList.innerHTML = bestList.length
    ? bestList
        .map((r) => {
          const stageName = getStageDisplayName({ genre: r.genre, artist: r.artist }, genreLabels);
          return `
        <div class="record-row">
          <span><strong>${escapeHtml(stageName)}</strong>・${escapeHtml(modeLabels[r.mode] || r.mode)}・${escapeHtml(diffLabels[r.difficulty] || r.difficulty)}</span>
          <span class="accent-cyan"><strong>${r.score.toLocaleString()}</strong> 分 (${r.bestStreak}x)</span>
        </div>
      `;
        })
        .join("")
    : '<div class="empty-note">目前還沒有完成任何一局挑戰喔！</div>';

  el.recordsRecentList.innerHTML = recentMatches.length
    ? recentMatches
        .slice(0, 8)
        .map((m) => {
          const stageName = getStageDisplayName({ genre: m.genre, artist: m.artist }, genreLabels);
          const dateText = new Date(m.playedAt).toLocaleString("zh-TW", {
            month: "numeric",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          });
          return `
        <div class="record-row">
          <span>${escapeHtml(stageName)}・${escapeHtml(modeLabels[m.mode] || m.mode)}・${escapeHtml(diffLabels[m.difficulty] || m.difficulty)}（${m.correctCount}/${m.totalCount}）</span>
          <span><strong class="accent-cyan">${m.score.toLocaleString()}</strong> 分・<small style="color:var(--text-muted)">${dateText}</small></span>
        </div>
      `;
        })
        .join("")
    : '<div class="empty-note">尚無近期戰績。</div>';

  el.recordsModal.hidden = false;
}

function closeRecordsModal() {
  el.recordsModal.hidden = true;
}

function isGameOverState(game) {
  if (!game) return false;
  return (
    (game.totalQuestions !== null && game.questionIndex >= game.totalQuestions && game.phase === "revealed") ||
    (game.mode === "survival" && game.lives <= 0 && game.phase === "revealed")
  );
}

function leaveToLobby(skipConfirm = false) {
  const g = state.game;
  const shouldConfirm =
    !skipConfirm &&
    state.view === "stage" &&
    g &&
    g.phase !== "error" &&
    !isGameOverState(g);

  if (shouldConfirm) {
    const confirmOpenedAt = performance.now();
    const ok = window.confirm("確定要離開目前的挑戰回到大廳嗎？");
    if (!ok) {
      if (g.phase === "playing" && g.questionStartAt > 0) {
        g.questionStartAt += performance.now() - confirmOpenedAt;
      }
      return;
    }
  }
  stopAnswerTimer();
  clearLoadingHints();
  hideStageRecovery();
  ytPlayer.stop();
  state.game = null;
  renderLobby();
  switchView("lobby");
}

// ==================== EVENT BINDINGS ====================
function bindEvents() {
  el.btnHomeBrand.addEventListener("click", () => leaveToLobby(false));
  el.btnQuitStage.addEventListener("click", () => leaveToLobby(false));
  el.btnBackLobby.addEventListener("click", () => {
    state.game = null;
    renderLobby();
    switchView("lobby");
  });

  el.btnRetryMeta.addEventListener("click", loadMetaAndInitLobby);
  el.btnStartGame.addEventListener("click", startNewGame);
  el.btnPlayAgain.addEventListener("click", startNewGame);
  el.btnNextQuestion.addEventListener("click", advanceAfterReveal);

  el.btnUnlockPlay.addEventListener("click", () => {
    setPlayingVisuals(false, "正在啟動音軌...");
    ytPlayer.forcePlay();
  });

  el.btnManualSwap.addEventListener("click", () => {
    if (!state.game || state.game.phase !== "loading") return;
    showStageToast("已手動換下一首（不扣時間・不扣命）");
    loadNextQuestion({ isAutoSwap: true, resetErrorCount: true });
  });

  el.btnRecoverySwap.addEventListener("click", () => {
    const custom = el.stageRecovery._customPrimary;
    if (typeof custom === "function") {
      custom();
      return;
    }
    loadNextQuestion({ isAutoSwap: true, resetErrorCount: true });
  });

  el.btnRecoveryReset.addEventListener("click", async () => {
    hideStageRecovery();
    setPlayingVisuals(false, "正在重建 YouTube 播放器...");
    try {
      await ytPlayer.resetPlayer();
      showStageToast("播放器已重建，正在重新載入歌曲！");
      const alreadyLoaded = Boolean(state.game && state.game.questionIndex > 0);
      await loadNextQuestion({ isAutoSwap: alreadyLoaded, resetErrorCount: true });
    } catch (err) {
      showStageRecovery(
        `重建播放器失敗（${err.message}），請確認網路連線後再試。`,
        { primaryLabel: "↻ 再試一次" }
      );
    }
  });

  el.btnRecoveryLobby.addEventListener("click", () => leaveToLobby(true));

  el.btnReplayClip.addEventListener("click", () => {
    if (!state.game || state.game.phase !== "playing") return;
    ytPlayer.replayClip();
    setPlayingVisuals(true, `重播中・片段 ${state.game.currentQuestion.clip_sec} 秒`);
  });

  el.modeList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-mode]");
    if (!btn) return;
    state.selection.mode = btn.dataset.mode;
    if (state.selection.mode === "guess_artist" && state.selection.stageType === "artist") {
      // Guess Artist mode draws across multiple artists within a genre
      state.selection.stageType = "genre";
    }
    saveSelection(state.selection);
    renderLobby();
  });

  el.difficultyList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-difficulty]");
    if (!btn) return;
    state.selection.difficulty = btn.dataset.difficulty;
    saveSelection(state.selection);
    renderLobby();
  });

  const handleStageTabSwitch = (nextType) => {
    if (!state.meta) return;
    state.selection.stageType = nextType;
    if (nextType === "artist") {
      if (state.selection.mode === "guess_artist") {
        state.selection.mode = "classic";
      }
      const artists = state.meta.artists || [];
      if (!artists.some((a) => a.id === state.selection.artist) && artists.length > 0) {
        state.selection.artist = artists[0].id;
      }
    }
    saveSelection(state.selection);
    renderLobby();
  };

  el.tabStageGenre.addEventListener("click", () => handleStageTabSwitch("genre"));
  el.tabStageArtist.addEventListener("click", () => handleStageTabSwitch("artist"));

  el.genreList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-genre]");
    if (!btn) return;
    state.selection.stageType = "genre";
    state.selection.genre = btn.dataset.genre;
    saveSelection(state.selection);
    renderLobby();
  });

  el.artistList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-artist]");
    if (!btn) return;
    state.selection.stageType = "artist";
    state.selection.artist = btn.dataset.artist;
    if (state.selection.mode === "guess_artist") {
      state.selection.mode = "classic";
    }
    saveSelection(state.selection);
    renderLobby();
  });

  el.artistSearchInput.addEventListener("input", (e) => {
    state.artistSearch = e.target.value || "";
    renderArtistCards();
  });

  el.optionsGrid.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-option-id]");
    if (!btn || btn.disabled) return;
    handleAnswerSubmission(btn.dataset.optionId);
  });

  // Audio controls
  el.volumeSlider.addEventListener("input", (e) => {
    const volume = Number(e.target.value);
    saveAudioPrefs({ volume, muted: volume === 0 });
    syncAudioUI();
  });

  el.btnMute.addEventListener("click", () => {
    const prefs = getAudioPrefs();
    const nextMuted = !prefs.muted;
    saveAudioPrefs({ muted: nextMuted });
    syncAudioUI();
  });

  // Records modal
  el.btnOpenRecords.addEventListener("click", openRecordsModal);
  el.btnCloseRecords.addEventListener("click", closeRecordsModal);
  el.btnCloseRecordsFooter.addEventListener("click", closeRecordsModal);
  el.recordsModal.addEventListener("click", (e) => {
    if (e.target === el.recordsModal) closeRecordsModal();
  });
  el.btnClearRecords.addEventListener("click", () => {
    if (!window.confirm("確定要清除全部本機最高分與歷史戰績嗎？")) return;
    clearAllRecords();
    openRecordsModal();
    renderLobby();
  });

  // Keyboard shortcuts during gameplay
  window.addEventListener("keydown", (e) => {
    if (!el.recordsModal.hidden) {
      if (e.key === "Escape") closeRecordsModal();
      return;
    }
    if (state.view !== "stage" || !state.game) return;
    if (e.target && ["INPUT", "TEXTAREA"].includes(e.target.tagName)) return;

    if (state.game.phase === "playing") {
      if (["1", "2", "3", "4"].includes(e.key)) {
        const btn = el.optionsGrid.querySelector(`[data-key-index="${e.key}"]`);
        if (btn && !btn.disabled) {
          e.preventDefault();
          handleAnswerSubmission(btn.dataset.optionId);
        }
      } else if (e.key.toLowerCase() === "r" && !el.btnReplayClip.disabled) {
        e.preventDefault();
        el.btnReplayClip.click();
      }
    } else if (state.game.phase === "revealed" && e.key === "Enter") {
      e.preventDefault();
      advanceAfterReveal();
    }
  });
}

// ==================== BOOTSTRAP ====================
async function loadMetaAndInitLobby() {
  el.lobbyCatalogBadge.textContent = "載入曲庫中...";
  el.btnRetryMeta.hidden = true;
  el.btnStartGame.disabled = true;

  try {
    state.meta = await fetchMeta();
    if (!state.meta.modes.some((m) => m.id === state.selection.mode)) {
      state.selection.mode = "classic";
    }
    if (!state.meta.difficulties.some((d) => d.id === state.selection.difficulty)) {
      state.selection.difficulty = "normal";
    }
    if (!state.meta.genres.some((g) => g.id === state.selection.genre)) {
      state.selection.genre = "all";
    }
    const artists = state.meta.artists || [];
    if (!artists.some((a) => a.id === state.selection.artist)) {
      state.selection.artist = artists.length > 0 ? artists[0].id : null;
    }
    if (state.selection.stageType !== "artist" && state.selection.stageType !== "genre") {
      state.selection.stageType = "genre";
    }
    if (state.selection.mode === "guess_artist" && state.selection.stageType === "artist") {
      state.selection.stageType = "genre";
    }
    renderLobby();
  } catch (err) {
    el.lobbyCatalogBadge.textContent = "連線失敗";
    el.summaryText.textContent = `無法連線到後端 API：${err.message}`;
    el.summaryBest.textContent = "請確認本機伺服器已啟動（uvicorn main:app --port 8765）後點右側重試";
    el.btnRetryMeta.hidden = false;
  }
}

async function init() {
  syncAudioUI();
  bindEvents();
  preloadYouTubeApi();
  await loadMetaAndInitLobby();
}

init();
