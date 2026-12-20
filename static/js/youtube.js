/**
 * YouTube IFrame API controller + lightweight Web Audio synth sound effects.
 *
 * Resilience guarantees:
 * - Never caches rejected API/player initialization Promises (recoverable without page reload)
 * - Compliant visible 16:9 mount with strict-origin-when-cross-origin referrer policy
 * - Clean cooldown & player reset support to recover from YouTube error states
 * - Exact start_sec / clip_sec playback control + startup watchdog
 */

let ytApiPromise = null;

function loadYouTubeApi() {
  if (window.YT && window.YT.Player) {
    return Promise.resolve(window.YT);
  }
  if (ytApiPromise) {
    return ytApiPromise;
  }

  ytApiPromise = new Promise((resolve, reject) => {
    let settled = false;
    const finishOk = (yt) => {
      if (settled) return;
      settled = true;
      resolve(yt);
    };
    const finishErr = (err) => {
      if (settled) return;
      settled = true;
      ytApiPromise = null; // Allow clean retry later
      reject(err);
    };

    const previousReady = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      if (typeof previousReady === "function") {
        try {
          previousReady();
        } catch {
          // Ignore prior handler errors
        }
      }
      if (window.YT && window.YT.Player) {
        finishOk(window.YT);
      }
    };

    const existingScript = document.querySelector('script[src*="youtube.com/iframe_api"]');
    if (existingScript) {
      // Remove potentially broken script tag if retrying after failure
      if (!window.YT) {
        existingScript.remove();
      }
    }

    if (!document.querySelector('script[src*="youtube.com/iframe_api"]')) {
      const tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.async = true;
      tag.onerror = () => finishErr(new Error("無法載入 YouTube 播放器腳本，請確認網路連線。"));
      document.head.appendChild(tag);
    }

    setTimeout(() => {
      if (window.YT && window.YT.Player) {
        finishOk(window.YT);
      } else {
        finishErr(new Error("YouTube IFrame API 載入逾時，請稍後重試。"));
      }
    }, 10000);
  });

  return ytApiPromise;
}

export function preloadYouTubeApi() {
  loadYouTubeApi().catch(() => {
    // Will retry cleanly when user starts a game
  });
}

export class YouTubeStagePlayer {
  constructor(mountElementId) {
    this.mountElementId = mountElementId;
    this.player = null;
    this.readyPromise = null;
    this.volume = 80;
    this.muted = false;

    this.activeSessionId = 0;
    this.activeClip = null;
    this.clipStarted = false;
    this.clipEnded = false;
    this.inRevealMode = false;

    this.startupWatchdog = null;
    this.clipPollInterval = null;
    this.clipPlayStartedAt = 0;
  }

  async ensureReady() {
    if (this.readyPromise) {
      return this.readyPromise;
    }

    this.readyPromise = (async () => {
      try {
        const YT = await loadYouTubeApi();
        const isRawIp = /^\d{1,3}(\.\d{1,3}){3}$/.test(window.location.hostname);
        const playerVars = {
          autoplay: 0,
          controls: 1,
          modestbranding: 1,
          rel: 0,
          iv_load_policy: 3,
          playsinline: 1,
          disablekb: 1,
        };
        if (!isRawIp && window.location.origin && window.location.origin !== "null") {
          playerVars.origin = window.location.origin;
        }

        return await new Promise((resolve, reject) => {
          let settled = false;
          const readyTimeout = setTimeout(() => {
            if (!settled) {
              settled = true;
              reject(new Error("YouTube 播放器初始化逾時，請點「重建播放器」再試。"));
            }
          }, 10000);

          this.player = new YT.Player(this.mountElementId, {
            width: "100%",
            height: "100%",
            playerVars,
            events: {
              onReady: (event) => {
                if (settled) return;
                settled = true;
                clearTimeout(readyTimeout);
                const iframe = event.target?.getIframe?.();
                if (iframe) {
                  iframe.setAttribute("referrerpolicy", "strict-origin-when-cross-origin");
                  iframe.setAttribute("allow", "autoplay; encrypted-media; picture-in-picture");
                }
                this.applyAudioPrefs();
                resolve(this.player);
              },
              onStateChange: (event) => this.handleStateChange(event),
              onError: (event) => this.handleError(event),
            },
          });
        });
      } catch (err) {
        this.readyPromise = null;
        this.player = null;
        throw err;
      }
    })();

    return this.readyPromise;
  }

  async resetPlayer() {
    this.stop();
    if (this.player && typeof this.player.destroy === "function") {
      try {
        this.player.destroy();
      } catch {
        // Ignore destroy errors
      }
    }
    this.player = null;
    this.readyPromise = null;

    // Ensure clean mount element exists inside #stage-frame
    const frame = document.getElementById("stage-frame");
    let host = document.getElementById(this.mountElementId);
    if (!host && frame) {
      host = document.createElement("div");
      host.id = this.mountElementId;
      host.className = "yt-player-host";
      frame.prepend(host);
    } else if (host) {
      host.className = "yt-player-host";
      host.innerHTML = "";
    }

    return this.ensureReady();
  }

  setAudioPrefs({ volume, muted }) {
    if (typeof volume === "number") {
      this.volume = Math.max(0, Math.min(100, volume));
    }
    if (typeof muted === "boolean") {
      this.muted = muted;
    }
    this.applyAudioPrefs();
  }

  applyAudioPrefs() {
    if (!this.player || typeof this.player.setVolume !== "function") return;
    try {
      this.player.setVolume(this.volume);
      if (this.muted) {
        this.player.mute();
      } else {
        this.player.unMute();
      }
    } catch {
      // Ignore audio setter errors while player is initializing
    }
  }

  clearTimers() {
    if (this.startupWatchdog) {
      clearTimeout(this.startupWatchdog);
      this.startupWatchdog = null;
    }
    if (this.clipPollInterval) {
      clearInterval(this.clipPollInterval);
      this.clipPollInterval = null;
    }
  }

  armStartupWatchdog(sessionId, onError, timeoutMs = 8000) {
    if (this.startupWatchdog) {
      clearTimeout(this.startupWatchdog);
    }
    this.startupWatchdog = setTimeout(() => {
      if (this.activeSessionId === sessionId && !this.clipStarted && !this.inRevealMode) {
        this.clearTimers();
        if (typeof onError === "function") {
          onError("STARTUP_TIMEOUT");
        }
      }
    }, timeoutMs);
  }

  async playClip({ videoId, startSec, clipSec, onPlaying, onClipEnded, onError }) {
    try {
      await this.ensureReady();
    } catch (err) {
      if (typeof onError === "function") {
        onError(err.message || "PLAYER_INIT_FAILED");
      }
      return;
    }

    this.clearTimers();

    const sessionId = ++this.activeSessionId;
    this.clipStarted = false;
    this.clipEnded = false;
    this.inRevealMode = false;
    this.activeClip = {
      sessionId,
      videoId,
      startSec,
      clipSec,
      onPlaying,
      onClipEnded,
      onError,
    };

    this.applyAudioPrefs();
    try {
      this.player.loadVideoById({
        videoId,
        startSeconds: startSec,
      });
      this.player.playVideo();
    } catch {
      if (typeof onError === "function") {
        onError("LOAD_CALL_FAILED");
      }
      return;
    }

    this.armStartupWatchdog(sessionId, onError, 8000);
  }

  forcePlay() {
    if (!this.player || !this.activeClip || this.inRevealMode) return;
    this.applyAudioPrefs();
    // Give the track a fresh startup window when user manually taps play
    this.armStartupWatchdog(this.activeClip.sessionId, this.activeClip.onError, 7500);
    try {
      this.player.seekTo(this.activeClip.startSec, true);
      this.player.playVideo();
    } catch {
      if (typeof this.activeClip.onError === "function") {
        this.activeClip.onError("FORCE_PLAY_FAILED");
      }
    }
  }

  replayClip() {
    if (!this.player || !this.activeClip || this.inRevealMode) return;
    this.clearTimers();
    this.clipEnded = false;
    this.applyAudioPrefs();
    try {
      this.player.seekTo(this.activeClip.startSec, true);
      this.player.playVideo();
      this.startClipDurationMonitor(this.activeClip);
    } catch {
      // Ignore transient replay failure
    }
  }

  enterRevealMode() {
    this.inRevealMode = true;
    this.clearTimers();
    if (this.player && this.clipEnded && typeof this.player.playVideo === "function") {
      try {
        this.player.playVideo();
      } catch {
        // Ignore browser autoplay restrictions
      }
    }
  }

  stop() {
    this.activeSessionId += 1;
    this.activeClip = null;
    this.inRevealMode = false;
    this.clearTimers();
    if (this.player && typeof this.player.pauseVideo === "function") {
      try {
        this.player.pauseVideo();
      } catch {
        // Ignore player state error
      }
    }
  }

  startClipDurationMonitor(clip) {
    if (this.clipPollInterval) {
      clearInterval(this.clipPollInterval);
    }
    this.clipPlayStartedAt = performance.now();
    const targetEndSec = clip.startSec + clip.clipSec;
    let enteredClipWindow = false;

    this.clipPollInterval = setInterval(() => {
      if (this.activeSessionId !== clip.sessionId || this.inRevealMode || !this.player) {
        clearInterval(this.clipPollInterval);
        this.clipPollInterval = null;
        return;
      }

      let currentTime = 0;
      try {
        currentTime = Number(this.player.getCurrentTime()) || 0;
      } catch {
        currentTime = 0;
      }

      if (currentTime < targetEndSec - 0.5) {
        enteredClipWindow = true;
      }

      const wallElapsedSec = (performance.now() - this.clipPlayStartedAt) / 1000;
      const reachedEnd = enteredClipWindow && wallElapsedSec >= 0.8 && currentTime >= targetEndSec;
      if (reachedEnd || wallElapsedSec >= clip.clipSec + 0.8) {
        clearInterval(this.clipPollInterval);
        this.clipPollInterval = null;
        this.clipEnded = true;
        try {
          this.player.pauseVideo();
        } catch {
          // Ignore pause error
        }
        if (typeof clip.onClipEnded === "function") {
          clip.onClipEnded();
        }
      }
    }, 120);
  }

  handleStateChange(event) {
    const clip = this.activeClip;
    if (!clip || this.activeSessionId !== clip.sessionId) return;

    const YTState = window.YT?.PlayerState;
    if (!YTState) return;

    if (event.data === YTState.PLAYING && !this.inRevealMode) {
      let playingVideoId = "";
      try {
        playingVideoId = this.player?.getVideoData?.()?.video_id || "";
      } catch {
        playingVideoId = "";
      }
      if (playingVideoId && playingVideoId !== clip.videoId) {
        return;
      }

      if (!this.clipStarted) {
        this.clipStarted = true;
        if (this.startupWatchdog) {
          clearTimeout(this.startupWatchdog);
          this.startupWatchdog = null;
        }
        this.startClipDurationMonitor(clip);
        if (typeof clip.onPlaying === "function") {
          clip.onPlaying();
        }
      }
    } else if (event.data === YTState.ENDED && !this.inRevealMode && !this.clipEnded) {
      this.clipEnded = true;
      this.clearTimers();
      if (typeof clip.onClipEnded === "function") {
        clip.onClipEnded();
      }
    }
  }

  handleError(event) {
    const clip = this.activeClip;
    if (!clip || this.activeSessionId !== clip.sessionId || this.inRevealMode) return;
    this.clearTimers();
    if (typeof clip.onError === "function") {
      clip.onError(event.data);
    }
  }
}

export class SoundEffects {
  constructor() {
    this.ctx = null;
    this.muted = false;
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
  }

  getContext() {
    if (this.muted) return null;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;
    if (!this.ctx) {
      this.ctx = new AudioCtx();
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  playTone(freq, durationSec, type = "sine", gainPeak = 0.08, delaySec = 0) {
    const ctx = this.getContext();
    if (!ctx) return;
    const now = ctx.currentTime + delaySec;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(gainPeak, now + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + durationSec);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + durationSec + 0.02);
  }

  playCorrect() {
    this.playTone(587.33, 0.14, "triangle", 0.08, 0);
    this.playTone(880.0, 0.22, "triangle", 0.09, 0.09);
  }

  playWrong() {
    this.playTone(210, 0.18, "sawtooth", 0.05, 0);
    this.playTone(155, 0.26, "sawtooth", 0.05, 0.11);
  }

  playFanfare() {
    const notes = [523.25, 659.25, 783.99, 1046.5];
    notes.forEach((n, idx) => this.playTone(n, 0.24, "triangle", 0.08, idx * 0.09));
  }
}
