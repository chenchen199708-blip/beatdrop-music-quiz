/**
 * LocalStorage persistence for high scores, recent matches, and audio preferences.
 */

const STORAGE_KEY = "beatdrop_state_v1";

function defaultState() {
  return {
    bestScores: {},
    recentMatches: [],
    audio: {
      volume: 80,
      muted: false,
    },
    selection: {
      mode: "classic",
      difficulty: "normal",
      genre: "all",
    },
  };
}

function readState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return defaultState();
    const parsed = JSON.parse(raw);
    return {
      ...defaultState(),
      ...parsed,
      audio: { ...defaultState().audio, ...(parsed.audio || {}) },
      selection: { ...defaultState().selection, ...(parsed.selection || {}) },
    };
  } catch {
    return defaultState();
  }
}

function writeState(state) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore storage quota or private-mode restrictions
  }
}

export function makeRecordKey(mode, genre, difficulty) {
  return `${mode}:${genre}:${difficulty}`;
}

export function getSavedSelection() {
  return readState().selection;
}

export function saveSelection(selection) {
  const state = readState();
  state.selection = { ...state.selection, ...selection };
  writeState(state);
}

export function getAudioPrefs() {
  return readState().audio;
}

export function saveAudioPrefs(audio) {
  const state = readState();
  state.audio = { ...state.audio, ...audio };
  writeState(state);
}

export function getBestRecord(mode, genre, difficulty) {
  const state = readState();
  return state.bestScores[makeRecordKey(mode, genre, difficulty)] || null;
}

export function getAllRecords() {
  const state = readState();
  return {
    bestScores: state.bestScores,
    recentMatches: state.recentMatches,
  };
}

export function saveMatchResult({
  mode,
  genre,
  difficulty,
  score,
  correctCount,
  totalCount,
  bestStreak,
  grade,
}) {
  const state = readState();
  const key = makeRecordKey(mode, genre, difficulty);
  const existing = state.bestScores[key];
  const isNewRecord = !existing || score > existing.score;

  if (isNewRecord) {
    state.bestScores[key] = {
      mode,
      genre,
      difficulty,
      score,
      correctCount,
      totalCount,
      bestStreak,
      grade,
      updatedAt: new Date().toISOString(),
    };
  }

  state.recentMatches.unshift({
    mode,
    genre,
    difficulty,
    score,
    correctCount,
    totalCount,
    bestStreak,
    grade,
    playedAt: new Date().toISOString(),
  });
  state.recentMatches = state.recentMatches.slice(0, 15);
  writeState(state);

  return { isNewRecord, best: state.bestScores[key] };
}

export function clearAllRecords() {
  const state = readState();
  state.bestScores = {};
  state.recentMatches = [];
  writeState(state);
}
