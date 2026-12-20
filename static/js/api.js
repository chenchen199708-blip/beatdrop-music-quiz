/**
 * API client wrapper for BeatDrop FastAPI backend.
 */

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    let detail = `伺服器回應錯誤 (${response.status})`;
    try {
      const errData = await response.json();
      if (errData && errData.detail) {
        detail = errData.detail;
      }
    } catch {
      // Ignore JSON parsing failure for non-JSON error pages
    }
    throw new Error(detail);
  }

  return response.json();
}

export function fetchMeta() {
  return requestJson("/api/meta", { method: "GET" });
}

export function fetchQuestion({ genre, artist = null, quizType = "song", difficulty, excludeIds }) {
  return requestJson("/api/question", {
    method: "POST",
    body: JSON.stringify({
      genre,
      artist,
      quiz_type: quizType,
      difficulty,
      exclude_ids: excludeIds,
    }),
  });
}

export function submitAnswer({ roundToken, selectedOptionId, elapsedMs, currentStreak }) {
  return requestJson("/api/answer", {
    method: "POST",
    body: JSON.stringify({
      round_token: roundToken,
      selected_option_id: selectedOptionId,
      elapsed_ms: Math.max(0, Math.round(elapsedMs)),
      current_streak: Math.max(0, currentStreak),
    }),
  });
}
