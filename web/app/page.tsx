"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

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
  | "music"
  | "audio"
  | "motion"
  | "thumbnail";

type Mode = "clip" | "create" | "script" | "animated" | "trending" | "full";

type StageStatus = "pending" | "active" | "done";

interface Clip {
  index: number;
  title: string;
  description: string;
  file: string;
  url: string;
  thumbnail?: string;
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
      thumbnail?: string | null;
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

const FULL_STAGES: { key: Stage; label: string }[] = [
  { key: "audio", label: "Audio" },
  { key: "images", label: "Backgrounds" },
  { key: "motion", label: "Motion" },
  { key: "render", label: "Render" },
];

const MAX_CLIP_OPTIONS = [3, 5, 8, 10];

const AUDIO_EXTS = ".mp3,.wav,.m4a,.aac,.ogg,.flac,.opus";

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

function YouTubeIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
      <path d="M23 12s0-3.8-.5-5.6a2.9 2.9 0 0 0-2-2C18.7 4 12 4 12 4s-6.7 0-8.5.4a2.9 2.9 0 0 0-2 2C1 8.2 1 12 1 12s0 3.8.5 5.6a2.9 2.9 0 0 0 2 2C5.3 20 12 20 12 20s6.7 0 8.5-.4a2.9 2.9 0 0 0 2-2C23 15.8 23 12 23 12ZM10 15.5v-7l6 3.5-6 3.5Z" />
    </svg>
  );
}

function InstagramIcon() {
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
      <rect x="3" y="3" width="18" height="18" rx="5" />
      <circle cx="12" cy="12" r="4" />
      <circle cx="17.5" cy="6.5" r="1.1" fill="currentColor" stroke="none" />
    </svg>
  );
}

function UploadIcon() {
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
      <path d="M12 16V4M7 9l5-5 5 5M5 20h14" />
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

/* ------------------------- Upload platforms ------------------------- */
// Add a platform here to make it appear in the Upload popup. The `id` must match a key in
// the API's PUBLISHERS map (and a publish_<id>.py script). `privacy` shows YouTube-style
// visibility options; `authHint` is shown when the platform isn't set up yet.
type Platform = {
  id: string;
  label: string;
  Icon: () => React.ReactElement;
  privacy?: boolean;
  authHint: React.ReactNode;
};

const PLATFORMS: Platform[] = [
  {
    id: "youtube",
    label: "YouTube",
    Icon: YouTubeIcon,
    privacy: true,
    authHint: (
      <>
        Not connected, or your session expired (Google revokes it after ~7 days in Testing mode).
        Re-authorize in a terminal: <code>./venv/bin/python publish_youtube.py auth</code>
      </>
    ),
  },
  {
    id: "instagram",
    label: "Instagram",
    Icon: InstagramIcon,
    authHint: (
      <>
        Set up the Instagram Graph API (business account + tokens) — see{" "}
        <code>PUBLISHING.md</code>.
      </>
    ),
  },
];

/* --------------------------- Component ---------------------------- */

export default function Home() {
  const [mode, setMode] = useState<Mode>("clip");
  const [url, setUrl] = useState("");
  const [topic, setTopic] = useState("");
  const [script, setScript] = useState("");
  const [scriptTitle, setScriptTitle] = useState("");
  const [broll, setBroll] = useState("");
  const [animText, setAnimText] = useState("");
  const [niche, setNiche] = useState("");
  const [hook, setHook] = useState("");
  const [research, setResearch] = useState(true); // ground Create scripts in current news

  const [trendingTopics, setTrendingTopics] = useState<string[]>([]);
  const [selectedTopic, setSelectedTopic] = useState("");
  const [loadingTopics, setLoadingTopics] = useState(false);
  const [lang, setLang] = useState("en");
  const [maxClips, setMaxClips] = useState(5);
  const [transcript, setTranscript] = useState(true);

  // Full video: lyrics + an uploaded audio track -> a 16:9 long-form video.
  const [lyrics, setLyrics] = useState("");
  const [fullTitle, setFullTitle] = useState("");
  const [theme, setTheme] = useState("");
  const [fullHashtags, setFullHashtags] = useState("");
  const [lead, setLead] = useState(0);
  const [linesPerCard, setLinesPerCard] = useState(2);
  const [audio, setAudio] = useState<{ path: string; name: string; size: number } | null>(null);
  const [audioUploading, setAudioUploading] = useState(false);
  const [audioError, setAudioError] = useState<string | null>(null);

  const STAGES =
    mode === "clip"
      ? CLIP_STAGES
      : mode === "animated"
      ? ANIMATED_STAGES
      : mode === "full"
      ? FULL_STAGES
      : CREATE_STAGES; // create, script, and trending share the script→voice→captions→compose stages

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

  // Per-platform auth: null = unknown/not-checked, true/false = authorized state.
  const [authByPlatform, setAuthByPlatform] = useState<Record<string, boolean | null>>({});
  // Upload state keyed by `${clipIndex}:${platform}` so each platform tracks independently.
  const [uploads, setUploads] = useState<
    Record<
      string,
      { status: "uploading" | "done" | "error"; url?: string; error?: string; note?: string }
    >
  >({});
  const [privacyByClip, setPrivacyByClip] = useState<Record<number, string>>({});
  // Which clip's Upload popup is open (null = none).
  const [menuOpenFor, setMenuOpenFor] = useState<number | null>(null);

  // Fetch trending topic options (no render) so the user can pick one before generating.
  const suggestTopics = useCallback(async () => {
    setLoadingTopics(true);
    setSelectedTopic("");
    setTrendingTopics([]);
    try {
      const r = await fetch(`/api/trending?niche=${encodeURIComponent(niche)}&count=3`);
      const d = await r.json();
      const topics: string[] = Array.isArray(d?.topics) ? d.topics : [];
      setTrendingTopics(topics);
      if (topics.length) setSelectedTopic(topics[0]); // default-select the first
    } catch {
      setTrendingTopics([]);
    } finally {
      setLoadingTopics(false);
    }
  }, [niche]);

  const copyCaption = useCallback((clip: Clip) => {
    const desc = clip.description && clip.description !== clip.title ? clip.description : "";
    const text = [clip.title, desc, clip.hashtags.join(" ")]
      .filter(Boolean)
      .join("\n\n");
    void navigator.clipboard?.writeText(text);
    setCopiedIndex(clip.index);
    window.setTimeout(() => setCopiedIndex(null), 1500);
  }, []);

  // Check each platform's auth once results appear, so the popup can hint before first upload.
  useEffect(() => {
    if (clips.length === 0) return;
    for (const p of PLATFORMS) {
      if (authByPlatform[p.id] !== undefined) continue;
      setAuthByPlatform((a) => ({ ...a, [p.id]: null })); // mark in-flight
      fetch(`/api/upload?platform=${p.id}`)
        .then((r) => r.json())
        .then((d) => setAuthByPlatform((a) => ({ ...a, [p.id]: Boolean(d?.authorized) })))
        .catch(() => setAuthByPlatform((a) => ({ ...a, [p.id]: false })));
    }
  }, [clips.length, authByPlatform]);

  // Close the upload modal on Escape.
  useEffect(() => {
    if (menuOpenFor === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpenFor(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpenFor]);

  const uploadTo = useCallback(
    async (clip: Clip, platform: string) => {
      setMenuOpenFor(null);
      const key = `${clip.index}:${platform}`;
      // clip.url is `/api/clips/{jobDir}/{file}` — the only place the job dir is carried.
      const m = clip.url.match(/\/api\/clips\/([^/]+)\/(.+)$/);
      if (!m) {
        setUploads((u) => ({ ...u, [key]: { status: "error", error: "bad clip url" } }));
        return;
      }
      const [, jobDir, file] = m;
      const thumbMatch = clip.thumbnail?.match(/\/api\/clips\/[^/]+\/(.+)$/);
      const thumbFile = thumbMatch ? thumbMatch[1] : "";
      const privacy = privacyByClip[clip.index] ?? "private";
      setUploads((u) => ({ ...u, [key]: { status: "uploading" } }));
      try {
        const res = await fetch("/api/upload", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            platform,
            jobDir,
            file,
            thumbFile,
            title: clip.title,
            description:
              clip.description && clip.description !== clip.title ? clip.description : "",
            hashtags: clip.hashtags,
            privacy,
          }),
        });
        const data = await res.json();
        if (data?.ok) {
          setAuthByPlatform((a) => ({ ...a, [platform]: true }));
          const note =
            data.thumbnail === "unverified" || data.thumbnail === "failed"
              ? "Thumbnail is built into the video's first frame — no channel verification needed."
              : undefined;
          setUploads((u) => ({ ...u, [key]: { status: "done", url: data.url, note } }));
        } else if (data?.error === "not_authorized") {
          setAuthByPlatform((a) => ({ ...a, [platform]: false }));
          setUploads((u) => ({
            ...u,
            [key]: { status: "error", error: "Set this platform up first (see note above)." },
          }));
        } else if (data?.error === "instagram_not_configured") {
          setAuthByPlatform((a) => ({ ...a, [platform]: false }));
          setUploads((u) => ({
            ...u,
            [key]: { status: "error", error: "Instagram needs a public URL (see PUBLISHING.md)." },
          }));
        } else {
          setUploads((u) => ({
            ...u,
            [key]: { status: "error", error: String(data?.error || "upload failed") },
          }));
        }
      } catch {
        setUploads((u) => ({ ...u, [key]: { status: "error", error: "network error" } }));
      }
    },
    [privacyByClip],
  );

  const esRef = useRef<EventSource | null>(null);
  const finishedRef = useRef(false);

  const urlValid = useMemo(() => looksLikeUrl(url), [url]);
  const topicValid = topic.trim().length >= 3;
  const scriptValid = script.trim().length >= 10;
  const animValid = animText.trim().length >= 10;
  const fullValid = lyrics.trim().length >= 10 && !!audio && !audioUploading;
  const inputValid =
    mode === "clip"
      ? urlValid
      : mode === "create"
      ? topicValid
      : mode === "animated"
      ? animValid
      : mode === "full"
      ? fullValid
      : mode === "trending"
      ? selectedTopic.trim().length > 0 // pick one of the suggested topics first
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

  // Park the chosen track in input/uploads/ and remember the path the pipeline should read.
  const handleAudioPick = useCallback(async (file: File | null) => {
    setAudioError(null);
    setAudio(null);
    if (!file) return;
    setAudioUploading(true);
    try {
      const body = new FormData();
      body.append("file", file);
      const res = await fetch("/api/audio", { method: "POST", body });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.error || `Upload failed (${res.status})`);
      setAudio({ path: data.path, name: data.name, size: data.size });
    } catch (err) {
      setAudioError(err instanceof Error ? err.message : String(err));
    } finally {
      setAudioUploading(false);
    }
  }, []);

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
        mode === "trending"
          ? // render the picked topic through Create — branded intro/outro + always news-grounded
            `/api/generate?mode=create&topic=${encodeURIComponent(
              selectedTopic
            )}&preset=trending&research=1&hook=${encodeURIComponent(hook)}&lang=${lang}`
          : mode === "create"
          ? `/api/generate?mode=create&topic=${encodeURIComponent(
              topic
            )}&hook=${encodeURIComponent(hook)}&research=${research ? 1 : 0}&lang=${lang}`
          : mode === "animated"
          ? `/api/generate?mode=animated&transcriptText=${encodeURIComponent(
              animText
            )}&lang=${lang}`
          : mode === "full"
          ? `/api/generate?mode=full&lyrics=${encodeURIComponent(
              lyrics
            )}&audioPath=${encodeURIComponent(audio?.path ?? "")}&title=${encodeURIComponent(
              fullTitle
            )}&theme=${encodeURIComponent(theme)}&hashtags=${encodeURIComponent(
              fullHashtags
            )}&lead=${lead}&linesPerCard=${linesPerCard}&lang=${lang}`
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
                  thumbnail: msg.thumbnail ?? undefined,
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
      niche,
      hook,
      research,
      selectedTopic,
      lang,
      maxClips,
      transcript,
      lyrics,
      audio,
      fullTitle,
      theme,
      fullHashtags,
      lead,
      linesPerCard,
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
            <button
              type="button"
              role="tab"
              aria-selected={mode === "full"}
              className={`mode-btn ${mode === "full" ? "is-active" : ""}`}
              onClick={() => setMode("full")}
              disabled={isRunning}
            >
              Full video
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "trending"}
              className={`mode-btn ${mode === "trending" ? "is-active" : ""}`}
              onClick={() => setMode("trending")}
              disabled={isRunning}
            >
              Trending 🔥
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
          <div className="script-fields">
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
            <div className="input-wrap">
              <span className="input-icon">
                <SparkIcon />
              </span>
              <input
                type="text"
                placeholder="Optional hook — your scroll-stopping first line (blank = AI writes it)"
                value={hook}
                onChange={(e) => setHook(e.target.value)}
                disabled={isRunning}
                aria-label="Custom hook"
                spellCheck={false}
              />
            </div>
            <label className={`toggle-row ${research ? "is-on" : ""}`}>
              <input
                type="checkbox"
                className="toggle-input"
                checked={research}
                onChange={(e) => setResearch(e.target.checked)}
                disabled={isRunning}
              />
              <span className="toggle-box" aria-hidden="true">
                {research && <CheckIcon />}
              </span>
              <span className="toggle-text">
                <span className="toggle-title">Ground in current news (accuracy)</span>
                <span className="toggle-hint">
                  {research
                    ? "Pulls today's Google News headlines about the topic so facts are real & current — best for news."
                    : "Off — the AI writes from its own knowledge (may be outdated). Fine for evergreen tips."}
                </span>
              </span>
            </label>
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
          ) : mode === "animated" ? (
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
          ) : mode === "full" ? (
          <div className="script-fields">
            <textarea
              className="script-textarea"
              placeholder="Paste the lyrics — one line per sung line, a blank line between stanzas. [Structure tags] are ignored."
              value={lyrics}
              onChange={(e) => setLyrics(e.target.value)}
              disabled={isRunning}
              aria-label="Lyrics"
              rows={8}
              spellCheck={false}
            />

            <label className={`file-drop ${audio ? "is-loaded" : ""}`}>
              <input
                type="file"
                accept={AUDIO_EXTS}
                className="file-input"
                onChange={(e) => handleAudioPick(e.target.files?.[0] ?? null)}
                disabled={isRunning || audioUploading}
                aria-label="Audio track"
              />
              <span className="file-drop-icon" aria-hidden="true">
                🎵
              </span>
              <span className="file-drop-text">
                {audioUploading ? (
                  <>
                    <span className="spinner" /> Uploading…
                  </>
                ) : audio ? (
                  <>
                    <strong>{audio.name}</strong>
                    <em>{(audio.size / 1e6).toFixed(1)} MB — click to replace</em>
                  </>
                ) : (
                  <>
                    <strong>Choose the audio track</strong>
                    <em>mp3, wav, m4a, flac… — the video is built to its exact length</em>
                  </>
                )}
              </span>
            </label>
            {audioError && <p className="field-error">{audioError}</p>}

            <div className="forge-row">
              <div className="input-wrap">
                <span className="input-icon">
                  <SparkIcon />
                </span>
                <input
                  type="text"
                  placeholder="Video title — e.g. Hanuman Chalisa"
                  value={fullTitle}
                  onChange={(e) => setFullTitle(e.target.value)}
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
                aria-label="Lyrics language"
              >
                <option value="en">English</option>
                <option value="hi">Hindi</option>
                <option value="ar">Arabic</option>
              </select>
            </div>

            <div className="input-wrap">
              <span className="input-icon">
                <SparkIcon />
              </span>
              <input
                type="text"
                placeholder="Background visuals (English) — e.g. Lord Hanuman devotional art, temple"
                value={theme}
                onChange={(e) => setTheme(e.target.value)}
                disabled={isRunning}
                aria-label="Background theme"
                spellCheck={false}
              />
            </div>

            <div className="forge-row">
              <label className="num-field">
                <span>Intro before first line</span>
                <input
                  type="number"
                  min={0}
                  step={0.5}
                  value={lead}
                  onChange={(e) => setLead(Math.max(0, Number(e.target.value) || 0))}
                  disabled={isRunning}
                  aria-label="Lead-in seconds"
                />
                <span className="num-unit">sec</span>
              </label>
              <label className="num-field">
                <span>Lines on screen</span>
                <input
                  type="number"
                  min={1}
                  max={4}
                  step={1}
                  value={linesPerCard}
                  onChange={(e) =>
                    setLinesPerCard(Math.min(4, Math.max(1, Number(e.target.value) || 1)))
                  }
                  disabled={isRunning}
                  aria-label="Lyric lines per card"
                />
              </label>
            </div>

            <div className="input-wrap">
              <span className="input-icon">
                <SparkIcon />
              </span>
              <input
                type="text"
                placeholder="Hashtags (optional, comma-separated) — e.g. hanuman, bhakti, chalisa"
                value={fullHashtags}
                onChange={(e) => setFullHashtags(e.target.value)}
                disabled={isRunning}
                aria-label="Hashtags"
                spellCheck={false}
              />
            </div>
          </div>
          ) : (
          <div className="script-fields">
            <div className="forge-row">
              <div className="input-wrap">
                <span className="input-icon">
                  <SparkIcon />
                </span>
                <input
                  type="text"
                  placeholder="Optional niche — e.g. AI, finance, health (blank = any US trend)"
                  value={niche}
                  onChange={(e) => setNiche(e.target.value)}
                  disabled={isRunning || loadingTopics}
                  aria-label="Niche"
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
                <SparkIcon />
              </span>
              <input
                type="text"
                placeholder="Optional hook — your scroll-stopping line, after the intro (blank = none)"
                value={hook}
                onChange={(e) => setHook(e.target.value)}
                disabled={isRunning}
                aria-label="Custom hook"
                spellCheck={false}
              />
            </div>
            <button
              type="button"
              className="suggest-btn"
              onClick={suggestTopics}
              disabled={isRunning || loadingTopics}
            >
              {loadingTopics ? (
                <>
                  <span className="spinner" /> Finding trending topics…
                </>
              ) : (
                <>💡 Suggest topics</>
              )}
            </button>
            {trendingTopics.length > 0 && (
              <div className="topic-list" role="radiogroup" aria-label="Pick a topic">
                {trendingTopics.map((t) => (
                  <button
                    key={t}
                    type="button"
                    role="radio"
                    aria-checked={selectedTopic === t}
                    className={`topic-option ${selectedTopic === t ? "is-selected" : ""}`}
                    onClick={() => setSelectedTopic(t)}
                    disabled={isRunning}
                  >
                    <span className="topic-radio" aria-hidden="true" />
                    <span className="topic-text">{t}</span>
                  </button>
                ))}
              </div>
            )}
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
                  : mode === "full"
                  ? "Rendering full video…"
                  : mode === "trending"
                  ? "Finding a trending topic…"
                  : "Creating short…"}
              </>
            ) : (
              <>
                <SparkIcon />{" "}
                {mode === "clip"
                  ? "Generate Shorts"
                  : mode === "animated"
                  ? "Animate Video"
                  : mode === "full"
                  ? "Generate Full Video"
                  : mode === "trending"
                  ? "Make Trending Short"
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
          {mode === "full" && (
            <p className="hint">
              A full-length <strong>16:9</strong> video built around a track you already have — a
              chant, a bhajan, a narration. The audio is the master clock, so the video matches it
              exactly; lyrics are spread evenly across it and burned in over slow-panning
              backgrounds. Use <strong>Intro before first line</strong> to skip an instrumental
              opening.
            </p>
          )}
          {mode === "full" && lyrics.trim().length >= 10 && !audio && !audioUploading && (
            <p className="hint hint-warn">Choose an audio track to build the video around.</p>
          )}
          {mode === "trending" && (
            <p className="hint">
              Click <strong>Suggest topics</strong> to pull 3 hot U.S. topics from Google Trends +
              Google News (filtered for relevance). Pick one, then generate — it writes, voices, and
              edits the Short, all local. Add a niche to steer the picks.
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
            {clips.map((clip) => {
              return (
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
                  {clip.thumbnail && (
                    <div className="thumb">
                      <a href={clip.thumbnail} target="_blank" rel="noreferrer">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={clip.thumbnail} alt={`${clip.title} thumbnail`} />
                      </a>
                      <a
                        className="thumb-dl"
                        href={`${clip.thumbnail}?download`}
                        download
                      >
                        <DownloadIcon /> Thumbnail
                      </a>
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
                  <div className="clip-actions upload-actions">
                    {/* Links for any platform this clip was already published to. */}
                    {PLATFORMS.map((p) => {
                      const u = uploads[`${clip.index}:${p.id}`];
                      if (u?.status !== "done") return null;
                      return (
                        <a
                          key={p.id}
                          className="platform-link"
                          href={u.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          <p.Icon /> View on {p.label}
                        </a>
                      );
                    })}

                    <div className="upload-menu-wrap">
                      <button
                        type="button"
                        className="upload-btn"
                        aria-haspopup="dialog"
                        aria-expanded={menuOpenFor === clip.index}
                        onClick={() =>
                          setMenuOpenFor((cur) => (cur === clip.index ? null : clip.index))
                        }
                      >
                        <UploadIcon /> Upload
                      </button>
                    </div>
                  </div>

                  {/* Per-platform error / note messages for this clip. */}
                  {PLATFORMS.map((p) => {
                    const u = uploads[`${clip.index}:${p.id}`];
                    if (!u) return null;
                    return (
                      <div key={p.id}>
                        {u.status === "error" && (
                          <p className="upload-error">
                            {p.label}: {u.error}
                          </p>
                        )}
                        {u.status === "done" && u.note && (
                          <p className="upload-note">{u.note}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </article>
              );
            })}
          </div>
        </section>
      )}

      {/* Upload platform picker — a centered modal on the main window (portaled to <body>
          so the clip card can never clip it). */}
      {menuOpenFor !== null &&
        typeof document !== "undefined" &&
        (() => {
          const clip = clips.find((c) => c.index === menuOpenFor);
          if (!clip) return null;
          return createPortal(
            <div
              className="upload-modal-overlay"
              role="dialog"
              aria-modal="true"
              aria-label="Choose a platform to upload to"
              onClick={() => setMenuOpenFor(null)}
            >
              <div className="upload-modal" onClick={(e) => e.stopPropagation()}>
                <div className="upload-modal-head">
                  <div>
                    <div className="upload-modal-title">Upload to…</div>
                    <div className="upload-modal-sub" title={clip.title}>
                      {clip.title}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="upload-modal-close"
                    aria-label="Close"
                    onClick={() => setMenuOpenFor(null)}
                  >
                    ✕
                  </button>
                </div>

                <div className="upload-modal-body">
                  {PLATFORMS.map((p) => {
                    const u = uploads[`${clip.index}:${p.id}`];
                    const authed = authByPlatform[p.id];
                    return (
                      <div key={p.id} className="upload-modal-row">
                        <button
                          type="button"
                          className={`upload-modal-item platform-${p.id}`}
                          disabled={u?.status === "uploading"}
                          onClick={() => uploadTo(clip, p.id)}
                        >
                          <span className="upload-modal-icon">
                            <p.Icon />
                          </span>
                          <span className="upload-modal-label">{p.label}</span>
                          <span className="upload-modal-state">
                            {u?.status === "uploading"
                              ? "Uploading…"
                              : u?.status === "done"
                              ? "Uploaded ✓"
                              : authed === false
                              ? "Setup needed"
                              : "Upload →"}
                          </span>
                        </button>
                        {p.privacy && (
                          <select
                            className="privacy-select"
                            aria-label={`${p.label} privacy`}
                            value={privacyByClip[clip.index] ?? "private"}
                            onChange={(e) =>
                              setPrivacyByClip((pv) => ({
                                ...pv,
                                [clip.index]: e.target.value,
                              }))
                            }
                          >
                            <option value="private">Private</option>
                            <option value="unlisted">Unlisted</option>
                            <option value="public">Public</option>
                          </select>
                        )}
                        {authed === false && (
                          <p className="upload-modal-hint">{p.authHint}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>,
            document.body,
          );
        })()}

      <footer className="footer">
        <span>ShortsForge — forge runs locally on your machine.</span>
      </footer>
    </main>
  );
}
