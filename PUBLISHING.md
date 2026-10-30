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

### Upload from the web UI
After the one-time `auth` above, each finished short in the results grid gets an **Upload to
YouTube** button with a privacy dropdown (Private / Unlisted / Public, default Private). It posts
that clip using its own title/description/hashtags, then shows a **View on YouTube** link. If you
haven't authorized yet, the grid shows a hint to run `publish_youtube.py auth` once in a terminal
(the OAuth browser step can't run inside the web server).

Under the hood the UI calls `POST /api/upload`, which runs
`publish_youtube.py upload-file --video <clip> --title … --privacy …`; `GET /api/upload` reports
whether a channel is authorized.

**Thumbnails:** every short gets a branded vertical cover (`thumb.jpg`) in its job folder. If your
channel is phone-verified, the uploader sets it as the official custom thumbnail (the result line
reads `thumbnail: set`); otherwise it reports `unverified` and you can set `thumb.jpg` manually in
YouTube Studio. The cover is no longer baked into the video's first frame.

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

## ⚙️ Instagram Reels (implemented — needs Meta setup + a public URL)
The **Upload** button in the web UI includes Instagram. It's wired to `publish_instagram.py`
(Instagram Graph API: create media container → poll → publish). Because Instagram **pulls the
video from a public URL** (no direct file upload), it needs a one-time setup:

### One-time setup
1. Convert your Instagram account to **Business** or **Creator** and link it to a **Facebook Page**.
2. Create a **Meta app** at https://developers.facebook.com/ → add **Instagram Graph API**.
3. Get a **long-lived access token** with `instagram_content_publish` (+ `instagram_basic`,
   `pages_read_engagement`). Find your **Instagram Business account id** (`IG_USER_ID`).
   > Publishing on behalf of your own account works in *Development* mode; going live for other
   > accounts needs Meta **App Review**.
4. Add to `.env`:
   ```
   IG_USER_ID=1784xxxxxxxxxxx
   IG_ACCESS_TOKEN=EAAG...            # long-lived
   PUBLIC_BASE_URL=https://<your-tunnel>   # this web app, reachable from the internet
   ```
5. **Expose the app publicly** so Instagram can fetch the clip — e.g.
   `cloudflared tunnel --url http://localhost:3000` (or ngrok) → put that HTTPS URL in
   `PUBLIC_BASE_URL`. The route builds `PUBLIC_BASE_URL/api/clips/<job>/<file>` for the API.

### Upload
Click **Upload → Instagram** on a finished short. The route calls
`publish_instagram.py upload-file --video-url <public-url> --title … --hashtags …`, which posts a
Reel with a caption from the clip's title/description/hashtags, then returns the Reel permalink.
Check status non-interactively with `python publish_instagram.py status`.

### Notes
- Instagram Reels are **public** — there's no per-post privacy (the privacy dropdown is YouTube-only).
- The video must stay reachable at `PUBLIC_BASE_URL` until Instagram finishes fetching/processing it.
- Reel caption limit ≈ 2,200 chars; API rate limit ≈ 50 posts/24h per account.
- Unofficial auto-posters (that bypass the Graph API) violate Meta's ToS and risk bans — not used here.
