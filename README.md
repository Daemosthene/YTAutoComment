# YTAutoComment

Posts a fixed comment on every new public upload to your YouTube channel. It uses the
official YouTube Data API v3 and runs every 15 minutes as a Windows scheduled task.

The comment text is in `config.json`. Edit it there at any time; no restart is needed.

## One-time setup

### 1. Google Cloud project (about 10 minutes, in the browser)

1. Go to https://console.cloud.google.com/ and sign in with the Google account that owns the channel.
2. Create a project (any name, e.g. `YTAutoComment`).
3. **APIs & Services → Library**, search **YouTube Data API v3**, click **Enable**.
4. **APIs & Services → OAuth consent screen** (shown as **Google Auth Platform**):
   - User type: **External**. App name: anything. Support and developer email: your email.
   - **Audience**: add your own Google account under **Test users**.
5. **Clients → Create client** (or **Credentials → Create credentials → OAuth client ID**):
   - Application type: **Desktop app**. Create it.
   - Click **Download JSON** and save the file in this folder as **`client_secret.json`**.
6. **Branding**: set the home page to `https://daemosthene.github.io/YTAutoComment/`, the privacy
   policy to `https://daemosthene.github.io/YTAutoComment/privacy.html` and add the authorized
   domain `daemosthene.github.io`. These pages are served from the `docs/` folder by GitHub Pages.
7. **Audience → Publish app** so the status reads **In production**.
   Skip this and the sign-in expires every 7 days. Google may show an "unverified app"
   notice; that's expected for a personal tool and needs no review because you're the only user.

### 2. Install (PowerShell, in this folder)

```powershell
.\setup.ps1
```

If PowerShell blocks the script, run this once first:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### 3. Sign in

```powershell
.venv\Scripts\python.exe yt_autocomment.py --auth
```

A browser opens. Pick the account (and the channel, if it asks), click **Advanced → Go to app (unsafe)**
on the unverified-app screen, and allow access. The terminal prints the channel name.

### 4. First run (baseline)

```powershell
.venv\Scripts\python.exe yt_autocomment.py
```

This records every video already on the channel as handled and **posts nothing**, so old
videos are never commented on. From now on only new uploads get the comment.

### 5. Turn on the schedule

```powershell
.\install_task.ps1
```

It runs every 15 minutes while you're logged in to Windows. Use `.\install_task.ps1 -Minutes 5`
to change the interval, and `.\uninstall_task.ps1` to turn it off.

## Everyday use

- **Check what it did:** open `yt_autocomment.log`.
- **Test without posting:** `.venv\Scripts\python.exe yt_autocomment.py --dry-run`
- **Change the comment:** edit `comment_text` in `config.json` (`\n` is a line break).

## How it behaves

- Comments only once per video. `state.json` keeps the list of videos already handled.
- Private, unlisted, scheduled and still-processing videos are skipped and retried on later
  runs. Premieres get commented on once they go live.
- If comments are turned off on a video, it logs that and doesn't try again.
- Each comment uses 50 of your 10,000 free daily API units; each check uses about 2.
- The API can't pin comments. Pin them yourself in YouTube Studio if you want them on top.
- If the PC is off or asleep, nothing runs; new videos get their comment on the next run.

## Files

| File | What it is |
| --- | --- |
| `yt_autocomment.py` | The script |
| `config.json` | Comment text and settings |
| `client_secret.json` | Your OAuth client from Google Cloud. **Keep private.** |
| `token.json` | Your saved sign-in. **Keep private.** Delete it to sign out. |
| `state.json` | Videos already handled. Delete it to re-baseline. |
| `yt_autocomment.log` | Activity log |
