# Publishing Shorts

Auto-upload generated Shorts to social platforms. Each platform needs **your own** developer
credentials (tied to your accounts) — set them up once, then uploads are one command.

Secrets (`client_secret.json`, `.youtube_token.json`, `.x_token.json`, keys in `.env`) are gitignored.

---

## ✅ YouTube (works today)

### One-time setup (~5 min)
1. Go to https://console.cloud.google.com/ → create a project.
2. **APIs & Services → Library** → enable **“YouTube Data API v3”**.
3. **APIs & Services → OAuth consent screen** → choose **External** → fill app name/email →
   under **Test users**, add your own Google account (the one that owns the channel).
4. **APIs & Services → Credentials → Create Credentials → OAuth client ID** → type **Desktop app** →
   **Download JSON** → save it as `client_secret.json` in the project root.
5. Authorize (opens a browser, sign in, allow):
   ```bash
   ./venv/bin/python publish_youtube.py auth
   ```

### Upload a Short
```bash
./venv/bin/python publish_youtube.py upload output/short-XXXXXXXX --privacy private
# --privacy private | unlisted | public
```
It reads the video + `caption.txt` (title, description, hashtags) from the job folder and posts it
(with `#Shorts`).

### ⚠️ Important
- While your Google Cloud project is **unaudited**, the API can only publish as **private/unlisted**.
  Flip the video to **public** in YouTube Studio (one click), or request an API audit to publish public
  automatically. This is a Google policy, not a tool limitation.
- Free quota ≈ 6 uploads/day.

---

## ✅ X.com (works today)

### One-time setup
1. Apply for a free developer account at https://developer.x.com/ → create a **Project + App**.
2. In the App's **User authentication settings**: enable **OAuth 1.0a**, App permissions **Read and Write**.
3. Generate: **API Key & Secret** and an **Access Token & Secret** (for your account).
4. Add them to `.env`:
   ```
   X_API_KEY=...
   X_API_SECRET=...
   X_ACCESS_TOKEN=...
   X_ACCESS_SECRET=...
   ```

### Post a Short
```bash
./venv/bin/python publish_x.py output/short-XXXXXXXX
```
Posts the video with a tweet built from `caption.txt` (title + hashtags, trimmed to 270 chars).

### Notes
- Free tier ≈ 500 posts/month (write). Video ≤ 140s, mp4 — our Shorts qualify.
- Media upload uses API v1.1 (chunked), tweet creation uses API v2 — both available on the free tier
  for your own account.

---

## ⚠️ Instagram (hardest — assess later)
Official auto-publish (Reels) requires **all** of:
- an Instagram **Business/Creator** account linked to a Facebook Page,
- a Facebook Developer app with `instagram_content_publish` (needs **App Review**),
- the video served from a **public URL** (the API pulls from a URL; no direct file upload).

Because of this, Instagram can't be a simple local upload. Realistic options: (a) do the Meta setup +
host clips on a public URL, or (b) keep Instagram manual (download from the app, upload yourself).
Unofficial auto-posters violate Meta's ToS and risk account bans — not recommended.
