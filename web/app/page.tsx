"use client";

import { useCallback, useMemo, useRef, useState } from "react";

/* ----------------------------- Types ----------------------------- */

type Stage =
  | "download"
  | "transcribe"
  | "highlights"
  | "render"
  | "script"
  | "voiceover"
  | "captions"
  | "visuals"
  | "scenes"
  | "storyboard"
  | "prompts"
  | "images"
  | "animate"
  | "music";

type Mode = "clip" | "create" | "script" | "animated";

type StageStatus = "pending" | "active" | "done";

interface Clip {
  index: number;
  title: string;
  description: string;
  file: string;
  url: string;
  duration: number;
  hashtags: string[];
}

type SSEMessage =
  | { type: "job"; id: string }
  | { type: "progress"; stage: Stage; label: string; pct: number }
  | { type: "log"; message: string }
  | {
      type: "clip";
      index: number;
      title: string;
      description?: string;
      file: string;
      url: string;
      duration: number;
      hashtags?: string[];
    }
  | { type: "done"; count: number }
  | { type: "error"; message: string };

/* --------------------------- Constants ---------------------------- */

const CLIP_STAGES: { key: Stage; label: string }[] = [
  { key: "download", label: "Download" },
  { key: "transcribe", label: "Transcribe" },
  { key: "highlights", label: "Find highlights" },
  { key: "render", label: "Render clips" },
];

const CREATE_STAGES: { key: Stage; label: string }[] = [
  { key: "script", label: "Script" },
  { key: "voiceover", label: "Voiceover" },
  { key: "captions", label: "Captions" },
  { key: "render", label: "Compose" },
];

const ANIMATED_STAGES: { key: Stage; label: string }[] = [
  { key: "scenes", label: "Scenes" },
  { key: "images", label: "Images" },
  { key: "voiceover", label: "Voiceover" },
  { key: "animate", label: "Animate" },
  { key: "render", label: "Render" },
];

const MAX_CLIP_OPTIONS = [3, 5, 8, 10];

/* ---------------------------- Helpers ----------------------------- */

function looksLikeUrl(value: string): boolean {
  const v = value.trim();
  if (!v) return false;
  try {
    const u = new URL(v.includes("://") ? v : `https://${v}`);
    return !!u.hostname && u.hostname.includes(".");
  } catch {
    return false;
  }
}

function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${r.toString().padStart(2, "0")}`;
}

/* ----------------------------- Icons ------------------------------ */

function LinkIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M10 13a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
      <path d="M14 11a5 5 0 0 0-7.07 0l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

function SparkIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8" />
    </svg>
  );
}

function DownloadIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3v12M7 11l5 5 5-5M5 21h14" />
    </svg>
  );
}

function CopyIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15V5a2 2 0 0 1 2-2h10" />
    </svg>
  );
}

function AlertIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 9v4M12 17h.01" />
      <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
    </svg>
  );
}

/* --------------------------- Component ---------------------------- */

export default function Home() {
  const [mode, setMode] = useState<Mode>("clip");
  const [url, setUrl] = useState("");
  const [topic, setTopic] = useState("");
  const [script, setScript] = useState("");
  const [scriptTitle, setScriptTitle] = useState("");
  const [broll, setBroll] = useState("");
  const [animText, setAnimText] = useState("");
  const [lang, setLang] = useState("en");
  const [maxClips, setMaxClips] = useState(5);
  const [transcript, setTranscript] = useState(true);

  const STAGES =
    mode === "clip"
      ? CLIP_STAGES
      : mode === "animated"
      ? ANIMATED_STAGES
      : CREATE_STAGES;

  const [isRunning, setIsRunning] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [pct, setPct] = useState(0);
  const [statusLabel, setStatusLabel] = useState("");
  const [activeStage, setActiveStage] = useState<Stage | null>(null);
  const [completedStages, setCompletedStages] = useState<Set<Stage>>(
    new Set()
  );
  const [clips, setClips] = useState<Clip[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);

  const copyCaption = useCallback((clip: Clip) => {
    const desc = clip.description && clip.description !== clip.title ? clip.description : "";
    const text = [clip.title, desc, clip.hashtags.join(" ")]
      .filter(Boolean)
      .join("\n\n");
    void navigator.clipboard?.writeText(text);
    setCopiedIndex(clip.index);
    window.setTimeout(() => setCopiedIndex(null), 1500);
  }, []);

  const esRef = useRef<EventSource | null>(null);
  const finishedRef = useRef(false);

  const urlValid = useMemo(() => looksLikeUrl(url), [url]);
  const topicValid = topic.trim().length >= 3;
  const scriptValid = script.trim().length >= 10;
  const animValid = animText.trim().length >= 10;
  const inputValid =
    mode === "clip"
      ? urlValid
      : mode === "create"
      ? topicValid
      : mode === "animated"
      ? animValid
      : scriptValid;
  const canSubmit = inputValid && !isRunning;

  const stageStatus = useCallback(
    (stage: Stage): StageStatus => {
      if (completedStages.has(stage)) return "done";
      if (activeStage === stage) return "active";
      return "pending";
    },
    [completedStages, activeStage]
  );

  const stopStream = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
    setIsRunning(false);
  }, []);

  const handleSubmit = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      if (!canSubmit) return;

      // Reset previous run state.
      if (esRef.current) {
        esRef.current.close();
        esRef.current = null;
      }
      finishedRef.current = false;
      setError(null);
      setClips([]);
      setPct(0);
      setStatusLabel("Starting…");
      setActiveStage(null);
      setCompletedStages(new Set());
      setJobId(null);
      setIsRunning(true);

      const endpoint =
        mode === "create"
          ? `/api/generate?mode=create&topic=${encodeURIComponent(topic)}&lang=${lang}`
          : mode === "animated"
          ? `/api/generate?mode=animated&transcriptText=${encodeURIComponent(
              animText
            )}&lang=${lang}`
          : mode === "script"
          ? `/api/generate?mode=script&script=${encodeURIComponent(
              script
            )}&title=${encodeURIComponent(scriptTitle)}&broll=${encodeURIComponent(
              broll
            )}&lang=${lang}`
          : `/api/generate?url=${encodeURIComponent(url)}&maxClips=${maxClips}&transcript=${
              transcript ? 1 : 0
            }`;
      const es = new EventSource(endpoint);
      esRef.current = es;

      es.onmessage = (event: MessageEvent) => {
        let msg: SSEMessage;
        try {
          msg = JSON.parse(event.data) as SSEMessage;
        } catch {
          return;
        }

        switch (msg.type) {
          case "job":
            setJobId(msg.id);
            break;

          case "progress": {
            setPct(Math.max(0, Math.min(100, msg.pct)));
            setStatusLabel(msg.label);
            setActiveStage(msg.stage);
            // Mark all earlier stages complete once we advance.
            setCompletedStages((prev) => {
              const next = new Set(prev);
              const idx = STAGES.findIndex((s) => s.key === msg.stage);
              for (let i = 0; i < idx; i++) next.add(STAGES[i].key);
              return next;
            });
            break;
          }

          case "log":
            setStatusLabel(msg.message);
            break;

          case "clip":
            setClips((prev) => {
              if (prev.some((c) => c.index === msg.index)) return prev;
              const next = [
                ...prev,
                {
                  index: msg.index,
                  title: msg.title,
                  description: msg.description ?? "",
                  file: msg.file,
                  url: msg.url,
                  duration: msg.duration,
                  hashtags: msg.hashtags ?? [],
                },
              ];
              next.sort((a, b) => a.index - b.index);
              return next;
            });
            break;

          case "done":
            finishedRef.current = true;
            setPct(100);
            setActiveStage(null);
            setCompletedStages(new Set(STAGES.map((s) => s.key)));
            setStatusLabel(
              `Done — forged ${msg.count} clip${msg.count === 1 ? "" : "s"}.`
            );
            stopStream();
            break;

          case "error":
            finishedRef.current = true;
            setError(msg.message);
            stopStream();
            break;
        }
      };

      es.onerror = () => {
        // A normal stream close after "done" also fires onerror — ignore it.
        if (finishedRef.current) return;
        setError("Connection to the generator was lost. Please try again.");
        stopStream();
      };
    },
    [
      canSubmit,
      mode,
      url,
      topic,
      script,
      scriptTitle,
      broll,
      animText,
      lang,
      maxClips,
      transcript,
      STAGES,
      stopStream,
    ]
  );

  const stepClips = (delta: number) => {
    setMaxClips((prev) => {
      const idx = MAX_CLIP_OPTIONS.indexOf(prev);
      const nextIdx = Math.min(
        MAX_CLIP_OPTIONS.length - 1,
        Math.max(0, idx + delta)
      );
      return MAX_CLIP_OPTIONS[nextIdx];
    });
  };

  return (
    <main className="page">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">
            <SparkIcon />
          </span>
          <span className="brand-name">ShortsForge</span>
        </div>
        <span className="pill">
          <span className="pill-dot" /> 100% local
        </span>
      </header>

      <section className="hero">
        <span className="eyebrow">YouTube → vertical clips</span>
        <h1 className="hero-title">
          Turn long videos into
          <span className="grad-text"> viral shorts</span>
        </h1>
        <p className="hero-sub">
          Paste a link and ShortsForge finds the best moments, then renders
          ready-to-post 9:16 clips — all on your machine. No uploads, no cloud,
          no limits.
        </p>

        {/* Forge form */}
        <form className="forge card" onSubmit={handleSubmit}>
          <div className="mode-switch" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "clip"}
              className={`mode-btn ${mode === "clip" ? "is-active" : ""}`}
              onClick={() => setMode("clip")}
              disabled={isRunning}
            >
              Clip from URL
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "create"}
              className={`mode-btn ${mode === "create" ? "is-active" : ""}`}
              onClick={() => setMode("create")}
              disabled={isRunning}
            >
              Create from topic
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "script"}
              className={`mode-btn ${mode === "script" ? "is-active" : ""}`}
              onClick={() => setMode("script")}
              disabled={isRunning}
            >
              From script
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "animated"}
              className={`mode-btn ${mode === "animated" ? "is-active" : ""}`}
              onClick={() => setMode("animated")}
              disabled={isRunning}
            >
              Animated video
            </button>
          </div>

          {mode === "clip" ? (
          <div className="forge-row">
            <div
              className={`input-wrap ${
                url && !urlValid ? "input-invalid" : ""
              }`}
            >
              <span className="input-icon">
                <LinkIcon />
              </span>
              <input
                type="text"
                inputMode="url"
                placeholder="https://www.youtube.com/watch?v=…"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                disabled={isRunning}
                aria-label="YouTube video URL"
                spellCheck={false}
                autoComplete="off"
              />
            </div>

            <div className="stepper" aria-label="Maximum clips">
              <button
                type="button"
                className="stepper-btn"
                onClick={() => stepClips(-1)}
                disabled={isRunning || maxClips === MAX_CLIP_OPTIONS[0]}
                aria-label="Fewer clips"
              >
                −
              </button>
              <div className="stepper-value">
                <span className="stepper-num">{maxClips}</span>
                <span className="stepper-label">clips</span>
              </div>
              <button
                type="button"
                className="stepper-btn"
                onClick={() => stepClips(1)}
                disabled={
                  isRunning ||
                  maxClips === MAX_CLIP_OPTIONS[MAX_CLIP_OPTIONS.length - 1]
                }
                aria-label="More clips"
              >
                +
              </button>
            </div>
          </div>
          ) : mode === "create" ? (
          <div className="forge-row">
            <div className="input-wrap">
              <span className="input-icon">
                <SparkIcon />
              </span>
              <input
                type="text"
                placeholder="Topic — e.g. 3 AI tools every founder should use"
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                disabled={isRunning}
                aria-label="Short topic"
                spellCheck={false}
              />
            </div>
            <select
              className="lang-select"
              value={lang}
              onChange={(e) => setLang(e.target.value)}
              disabled={isRunning}
              aria-label="Voiceover language"
            >
              <option value="en">English</option>
              <option value="hi">Hindi</option>
              <option value="ar">Arabic</option>
            </select>
          </div>
          ) : mode === "script" ? (
          <div className="script-fields">
            <textarea
              className="script-textarea"
              placeholder="Paste your script here — it's read aloud and shown as captions, word for word."
              value={script}
              onChange={(e) => setScript(e.target.value)}
              disabled={isRunning}
              aria-label="Video script"
              rows={6}
              spellCheck={false}
            />
            <div className="forge-row">
              <div className="input-wrap">
                <span className="input-icon">
                  <SparkIcon />
                </span>
                <input
                  type="text"
                  placeholder="Title (optional)"
                  value={scriptTitle}
                  onChange={(e) => setScriptTitle(e.target.value)}
                  disabled={isRunning}
                  aria-label="Video title"
                  spellCheck={false}
                />
              </div>
              <select
                className="lang-select"
                value={lang}
                onChange={(e) => setLang(e.target.value)}
                disabled={isRunning}
                aria-label="Voiceover language"
              >
                <option value="en">English</option>
                <option value="hi">Hindi</option>
                <option value="ar">Arabic</option>
              </select>
            </div>
            <div className="input-wrap">
              <span className="input-icon">
                <LinkIcon />
              </span>
              <input
                type="text"
                placeholder="B-roll keywords (optional, English) — e.g. city skyline, typing laptop"
                value={broll}
                onChange={(e) => setBroll(e.target.value)}
                disabled={isRunning}
                aria-label="B-roll keywords"
                spellCheck={false}
              />
            </div>
          </div>
          ) : (
          <div className="script-fields">
            <textarea
              className="script-textarea"
              placeholder="Paste a transcript — it's split into scenes, each with its own AI visual, voiceover and captions."
              value={animText}
              onChange={(e) => setAnimText(e.target.value)}
              disabled={isRunning}
              aria-label="Transcript"
              rows={6}
              spellCheck={false}
            />
            <div className="forge-row">
              <select
                className="lang-select"
                value={lang}
                onChange={(e) => setLang(e.target.value)}
                disabled={isRunning}
                aria-label="Voiceover language"
              >
                <option value="en">English</option>
                <option value="hi">Hindi</option>
                <option value="ar">Arabic</option>
              </select>
            </div>
          </div>
          )}

          {mode === "clip" && (
          <>
          <label className={`toggle-row ${transcript ? "is-on" : ""}`}>
            <input
              type="checkbox"
              className="toggle-input"
              checked={transcript}
              onChange={(e) => setTranscript(e.target.checked)}
              disabled={isRunning}
            />
            <span className="toggle-box" aria-hidden="true">
              {transcript && <CheckIcon />}
            </span>
            <span className="toggle-text">
              <span className="toggle-title">Generate transcript &amp; captions</span>
              <span className="toggle-hint">
                {transcript
                  ? "Burns English subtitles and uses AI to pick the best moments."
                  : "Off — faster, plain clips with no subtitles (split evenly by time)."}
              </span>
            </span>
          </label>

          </>
          )}

          <button type="submit" className="generate-btn" disabled={!canSubmit}>
            {isRunning ? (
              <>
                <span className="spinner" />{" "}
                {mode === "clip"
                  ? "Forging shorts…"
                  : mode === "animated"
                  ? "Animating video…"
                  : "Creating short…"}
              </>
            ) : (
              <>
                <SparkIcon />{" "}
                {mode === "clip"
                  ? "Generate Shorts"
                  : mode === "animated"
                  ? "Animate Video"
                  : "Create Short"}
              </>
            )}
          </button>

          {mode === "clip" && url && !urlValid && (
            <p className="hint hint-warn">Enter a valid video URL.</p>
          )}
          {mode === "create" && (
            <p className="hint">
              Original AI-scripted voiceover Short — no copyright issues. Best for
              Business / SaaS / AI tips.
            </p>
          )}
          {mode === "script" && (
            <p className="hint">
              Your script, read aloud with captions over cinematic stock b-roll — spoken in the
              language you pick (auto-translated if your script is in another language). Leave
              keywords blank and we&apos;ll choose visuals for you.
            </p>
          )}
          {mode === "animated" && (
            <p className="hint">
              A fully synthetic animated Short: the transcript is split into scenes, each gets an
              AI image (ComfyUI/SDXL if running, else stock photo), motion, voiceover, captions and
              a mood-matched music bed. No source footage needed.
            </p>
          )}
        </form>
      </section>

      {/* Error */}
      {error && (
        <section className="error card" role="alert">
          <span className="error-icon">
            <AlertIcon />
          </span>
          <div>
            <strong>Something went wrong</strong>
            <p>{error}</p>
          </div>
        </section>
      )}

      {/* Progress */}
      {(isRunning || (pct > 0 && !error)) && (
        <section className="progress card" aria-live="polite">
          <div className="stepper-track">
            {STAGES.map((s, i) => {
              const status = stageStatus(s.key);
              return (
                <div key={s.key} className={`step step-${status}`}>
                  <div className="step-node">
                    {status === "done" ? (
                      <CheckIcon />
                    ) : (
                      <span className="step-num">{i + 1}</span>
                    )}
                  </div>
                  <span className="step-label">{s.label}</span>
                  {i < STAGES.length - 1 && <span className="step-line" />}
                </div>
              );
            })}
          </div>

          <div className="bar">
            <div
              className="bar-fill"
              style={{ width: `${pct}%` }}
              role="progressbar"
              aria-valuenow={Math.round(pct)}
              aria-valuemin={0}
              aria-valuemax={100}
            />
          </div>

          <div className="status-line">
            <span className="status-pct">{Math.round(pct)}%</span>
            <span className="status-text">{statusLabel || "Working…"}</span>
            {jobId && <span className="status-job">job {jobId}</span>}
          </div>
        </section>
      )}

      {/* Results */}
      {clips.length > 0 && (
        <section className="results">
          <div className="results-head">
            <h2>Your shorts</h2>
            <span className="results-count">{clips.length} ready</span>
          </div>
          <div className="grid">
            {clips.map((clip) => (
              <article key={clip.index} className="clip card">
                <div className="clip-video">
                  <video src={clip.url} controls playsInline preload="metadata" />
                  <span className="duration-badge">
                    {formatDuration(clip.duration)}
                  </span>
                </div>
                <div className="clip-body">
                  <h3 className="clip-title" title={clip.title}>
                    {clip.title}
                  </h3>
                  {clip.description && clip.description !== clip.title && (
                    <p className="clip-desc">{clip.description}</p>
                  )}
                  {clip.hashtags.length > 0 && (
                    <div className="hashtags">
                      {clip.hashtags.map((tag) => (
                        <span key={tag} className="hashtag">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                  <div className="clip-actions">
                    <a className="download-btn" href={clip.url} download>
                      <DownloadIcon /> Download
                    </a>
                    <button
                      type="button"
                      className="copy-btn"
                      onClick={() => copyCaption(clip)}
                    >
                      <CopyIcon />
                      {copiedIndex === clip.index ? "Copied!" : "Copy caption"}
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      <footer className="footer">
        <span>ShortsForge — forge runs locally on your machine.</span>
      </footer>
    </main>
  );
}
