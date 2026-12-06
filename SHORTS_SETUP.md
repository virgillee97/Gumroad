# YouTube Shorts: one-time setup (phone only, about 40 minutes)

After this, the `YouTube Shorts` workflow makes and uploads 1 Short a day by itself: a
cartoon mascot, drawn in code, tells 3 witty everyday facts (or 5 Chinese words) in a natural
AI voice (Gemini text-to-speech, using the same `GEMINI_API_KEY`).
Until the secrets in part 3 exist, it still makes videos and keeps up to 3 in the `shorts`
folder, but uploads nothing.

## Part 1: the channel (5 min)

1. Open the YouTube app, tap your picture, then **Your channel** (or **Create a channel**).
2. Give it a name that fits light everyday facts, for example "Tiny Daily Facts".
3. Upload a profile picture: a screenshot of the mascot from the first video works.
4. Use the Google account you will use in part 2.

## Part 2: Google login for uploads (20 min)

Use Chrome on the phone and tap **Desktop site** in the menu if a page looks cut off.

1. Open https://console.cloud.google.com and sign in with the channel's Google account.
2. Tap the project picker at the top, then **New project**, name it `shorts-uploader`, tap **Create**.
3. Menu, **APIs & Services**, **Library**. Search `YouTube Data API v3`, open it, tap **Enable**.
4. Menu, **APIs & Services**, **OAuth consent screen** (may be called **Google Auth Platform**). Tap **Get started**: app name `shorts-uploader`, your email, audience **External**, then **Create**.
5. Open **Audience** and tap **Publish app**, then **Confirm**. (In "Testing" mode the login stops working after 7 days.)
6. Open **Clients**, tap **Create client**, type **Web application**. Under **Authorized redirect URIs** add `https://developers.google.com/oauthplayground`. Tap **Create**. Copy the **Client ID** and **Client secret** into a note.
7. Open https://developers.google.com/oauthplayground and tap the gear icon (top right). Tick **Use your own OAuth credentials** and paste the Client ID and Client secret.
8. In the **Step 1** box, type these two lines (one at a time, tap **Add** or press enter after each), then tap **Authorize APIs**:
   - `https://www.googleapis.com/auth/youtube.upload`
   - `https://www.googleapis.com/auth/youtube.readonly`
9. Pick the channel's account. On "Google hasn't verified this app", tap **Advanced**, then **Go to shorts-uploader**, then **Continue**.
10. In **Step 2**, tap **Exchange authorization code for tokens**. Copy the **Refresh token**.

## Part 3: give the keys to GitHub (5 min)

1. Open https://github.com/virgillee97/Gumroad/settings/secrets/actions
2. Tap **New repository secret** three times:
   - `YT_CLIENT_ID`: the Client ID
   - `YT_CLIENT_SECRET`: the Client secret
   - `YT_REFRESH_TOKEN`: the refresh token
3. Delete the note with the keys.

## Part 4: unlock public videos (10 min, then wait)

YouTube keeps every video uploaded by a new, unaudited Google project **private**. The
pipeline notices this after the first upload, stops uploading and opens a
"Shorts alert: uploads are locked to private" issue.

1. Open https://support.google.com/youtube/contact/yt_api_form
2. Choose the audit request. Describe the app as: "A private tool that uploads my own
   educational Shorts to my own channel, 1 a day, using videos.insert and videos.list."
3. When Google approves (this can take weeks, and approval is not guaranteed), close the alert issue. Uploads start again by themselves.

## Part 5: earning money (when the channel qualifies)

YouTube pays for Shorts views only inside the YouTube Partner Program. You apply in
YouTube Studio, **Earn**, once the channel has 1,000 subscribers and 10 million Shorts
views in 90 days. You also need an AdSense account. Both are one-time steps only you can do.

## Controls

- **Pause uploads:** in GitHub, add a file named `PAUSE` in the `shorts` folder (Add file, Create new file, name `shorts/PAUSE`, Commit). Delete it to resume.
- **More per day:** Settings, Secrets and variables, Actions, **Variables** tab, add `SHORTS_PER_DAY` (1 to 3).
- **Only one format:** add variable `SHORTS_FORMATS` with `facts` or `words`.
- **Test without going public:** add variable `SHORTS_PRIVACY` with `private` or `unlisted`.
- **Voice:** variable `TTS_VOICE` picks another Gemini voice (default `Puck`); `TTS_MODEL` changes the speech model if Google renames it. If speech fails 3 runs in a row you get a "Shorts runs keep failing" alert.
- **AI label:** the description says "narrated with an AI voice". To also switch on YouTube's "altered or synthetic content" label, add variable `SHORTS_SYNTHETIC` = `true`.
- **Alerts:** every automatic stop opens one "Shorts alert" issue and posts to Discord. Closing the issue tells the pipeline you have dealt with it.
