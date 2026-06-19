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

## 🟡 X.com (planned next)
Needs a free **X Developer** account → an app with API key/secret + access token/secret (stored in `.env`).
Free tier allows ~500 posts/month with video. Setup steps will be added when the uploader lands.

---

## ⚠️ Instagram (hardest — assess later)
Official auto-publish (Reels) requires **all** of:
- an Instagram **Business/Creator** account linked to a Facebook Page,
- a Facebook Developer app with `instagram_content_publish` (needs **App Review**),
- the video served from a **public URL** (the API pulls from a URL; no direct file upload).

Because of this, Instagram can't be a simple local upload. Realistic options: (a) do the Meta setup +
host clips on a public URL, or (b) keep Instagram manual (download from the app, upload yourself).
Unofficial auto-posters violate Meta's ToS and risk account bans — not recommended.
