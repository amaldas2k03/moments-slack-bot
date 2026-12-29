# Dost

**A work friend who remembers what matters to you, checks in at the right moment, and can't read your workspace.**

Dost ("friend" in Hindi) is a Slack bot. You tell it about something coming up (a presentation, a hard conversation, a first day) and how you feel about it. It sends one short message before and one after, and you answer with a single tap. When a message from someone lands badly, you can ask it for a calm second reading and a draft reply.

It is warm, brief and honest about being a bot. It is **not** a therapist, a productivity tracker or a reporting tool for managers.

## What a "work friend" should be

A good work friend at the office does three things: remembers the thing you were nervous about, asks how it went, and helps you not overreact to a sharp message. They also know when to stop asking, and they don't repeat what you told them.

That led to four product rules:

1. **You choose what it knows.** It never reads channels or DMs. It only sees what you hand it.
2. **Rare and timely beats frequent.** No two active moments within 24 hours of each other, two messages per moment, one-tap answers.
3. **Silence is an answer.** *Skip the follow-up* means no follow-up. Two ignored check-ins pause it automatically.
4. **Nobody else sees anything.** No manager view, no mood scores, no team reports.

## Features

| Feature | How it works |
|---|---|
| **Add a moment** (global shortcut, `/dost add`, or *Tell me what's coming up* on the Home tab) | Title, date and time, and optionally a feeling (nervous, dread, unsure, ready, excited). You can also say what's on your mind about it. The form shows when Dost will message you, and *Change times* sets both timings for this moment. Rejects past times, times beyond Slack's 120-day scheduling limit, and moments within 24 hours of another active one (finished or stopped moments don't count). Schedules two DMs with `chat.scheduleMessage`: before and after (15 and 60 minutes unless you choose otherwise; the defaults are set in `.env`). |
| **Check in on me** (message shortcut) | Opens the same form with the message as the name of the moment, for things like "can we talk tomorrow?". You set the time, because Dost doesn't know your timezone. Safety check first. Nothing is saved until you save the form, and nothing goes to the AI unless you say what's on your mind. |
| **Edit a moment** (*Change* on the Home tab) | Change anything about an upcoming moment. The new check-ins are scheduled first and the old ones cancelled after, so a Slack error leaves the original as it was. |
| **Check-in replies** | If you said what's on your mind, Groq writes both messages for that moment when you save it. If you didn't, or if the AI fails or writes something unsuitable, Dost sends prewritten ones. Before: Thanks / Skip the follow-up. After: Went well / It was okay / It was rough / Rather not say. Replies to your taps are prewritten and vary with the feeling. "Went well" offers to add another moment. No extra message is sent. If you said you were nervous or dreading it, the "before" message also has *Breathe first*. |
| **Auto-pause** | Hourly. If your last two "after" check-ins each went 24 hours with no tap, check-ins pause and you get one message saying so. |
| **Talk this through** (message shortcut) | Safety check first, then what the message is saying in plain words, and a choice of how to respond: *Calm and direct*, *Buy time* or *Set a boundary*, each with a reply from Groq to copy. *Write my own* shows a text box instead, with an optional *Check how it sounds*. Nothing is saved or logged. |
| **How might this land?** (global shortcut, or *Check a message* on the Home tab) | Paste a message you're about to send. Dost either says it sounds good and shows it ready to copy, or says how it may come across and suggests a kinder version, and you can change yours and check again. Same safety checks and privacy as *Talk this through*. |
| **I need a minute** (global shortcut, `/dost minute`, or *Take a minute* on the Home tab) | *Breathe* shows a GIF to breathe along with (in for 4 seconds, out for 6), and *Look around* is a short grounding exercise. *Find support* is on both. Fixed text, no AI, nothing saved. The GIF needs a public address (see Hosting); without one, people see the written steps. |
| **`/dost`** | `add` opens *Add a moment*, `minute` opens *I need a minute*, and anything else shows private help. |
| **Welcome DM** | One short message the first time you open the Messages tab, unless you've already added a moment. |
| **App Home** | Upcoming moments with how you said you felt, when Dost will message you, and *Change* and *Remove* buttons (each stays until its "after" check-in is due), your last 5 moments and how they went, *Looking back* (such as "Of 5 things you were nervous about, 4 went okay or well"), how it works and other ways it can help, pause/resume, *Settings* (your usual check-in times, and Delete everything with confirmation), *Tell a colleague* (text to copy and send yourself; the bot never posts it), Find support, and "What I can and can't see". |
| **Google Calendar** (optional) | Connect your own calendar from the Home tab, then *Pick from my calendar* lists timed events from your main calendar for the next 7 days. Choosing one opens the *Add a moment* form with the title and time filled in, and nothing is saved until you submit it. It is read-only, looks only when you open the picker, and never adds or suggests a moment itself. *Disconnect Google Calendar* removes the access. |
| **Find support** | Contacts from `support.json`: Tele-MANAS, India's national mental health helpline, then EAP and HR placeholders (clearly marked as samples). |
| **Safety** | Every typed or selected piece of text is checked before it is saved or sent to the AI. On a match, nothing is saved, the AI is not called, and a fixed message with human support options is shown. If you picked someone else's message, it suggests reaching out to them. The AI's reply is checked the same way. Softer signs of distress, such as "hopeless", don't block anything but add a *Find support* button to the answer. Ordinary work stress doesn't. |

## Permissions

### Scopes used

| Token | Scope | Why it's needed |
|---|---|---|
| Bot | `chat:write` | Schedule, cancel and send check-in DMs (`chat.scheduleMessage`, `chat.deleteScheduledMessage`) and the welcome and auto-pause DMs (`chat.postMessage`). Sending to a user ID lands in the app's own DM, so `im:write` isn't needed. |
| Bot | `commands` | The shortcuts *Add a moment*, *I need a minute* and *How might this land?* (global), *Talk this through* and *Check in on me* (message), and the `/dost` slash command. |
| App-level | `connections:write` | Socket Mode: the bot connects out to Slack, so it needs no public URL. |

Things that need **no scope**: the App Home (`views.publish`, `app_home_opened`), modals (`views.open`, `views.push`, `views.update`), the private `/dost help` reply (sent in the command's own response), and editing a check-in after a tap (the interaction's `response_url`).

### Scopes deliberately not requested

| Scope | What it would allow | Why we don't use it |
|---|---|---|
| `channels:history` | Read every message in public channels the bot is in | A work friend shouldn't read the room. *Talk this through* and *Check in on me* get the one message you pick from the shortcut payload instead. |
| `im:history` | Read DMs with the bot | It would only help us see replies or confirm delivery. Buttons give replies without reading anything, and the Messages tab is read-only, so there's no free text. Delivery is inferred instead (see [Limitations](#limitations)). |
| `users:read` | Names, profiles and timezones of everyone in the workspace | Only needed for timezones. Slack's `<!date^…>` formatting shows each time in the reader's own timezone, and the date-time picker returns a UTC timestamp. |
| `reactions:read` | See emoji reactions | Tempting as a mood signal, but that's surveillance by another name. It's also a mood score, which the brief rules out. |

### Google permission (optional, separate from Slack)

Nothing here is requested unless someone presses *Connect Google Calendar*. The Slack scopes above stay the same.

| Scope | Why it's needed |
|---|---|
| `calendar.events.owned.readonly` | List events on calendars you own, so you can pick one. It's the narrowest Google scope that shows event titles on your own calendar. |

- **It allows more than Dost uses.** Google has no "titles and times only" scope. Dost asks for just `summary` and `start` in each request, never guests, descriptions, locations or links.
- **Scopes not requested:** `calendar.readonly` (every calendar you can see, including other people's), `calendar.events` (can edit), and `calendar.freebusy` (no titles, so there would be nothing to pick).

## Privacy

- **Stored:** your Slack user ID, moment titles, times, feelings, what's on your mind and the check-ins written from it, check-in timings, your usual timings, which button you tapped (a code like `went_well`, never free text), whether you paused, whether you've been welcomed, usage events (user ID, event name, timestamp) and, if you connect Google Calendar, an encrypted Google token.
- **Stored if you save it:** a message you pick with *Check in on me* fills in the moment's title. You can change it first.
- **Never stored or logged:** messages you run through *Talk this through*, drafts you check, what the AI says about them, and any text that matches the safety patterns. Logging stays at INFO because Bolt's DEBUG logging prints request payloads.
- **Sent to a third party:** if you fill in *What's on your mind about it?*, that note, the title and the feeling go to Groq to write your check-ins. The form says so under the field. Leave it blank and nothing from the moment is sent. Otherwise only the text of a message you choose with *Talk this through*, or a draft you check with *How might this land?* or *Check how it sounds*, goes to Groq, and the app tells you so before and after. Groq's own data policy applies.
- **From Google Calendar, if you connect it:** titles and start times for the next 7 days, fetched only when you open the picker. Slack receives the list in order to show it to you. Events you don't pick are never stored or logged, and calendar data isn't sent to Groq unless you add a note to a moment you picked (its title goes with the note) or paste it there yourself.
- **Received but not used:** Slack includes your username and the channel you're in with each shortcut, tap or command. The bot doesn't use, store or log them, or anything you type after `/dost`.
- **Not recorded:** opening *Find support* or *I need a minute* is deliberately not logged as an event.
- **Kept for 90 days:** an hourly job deletes moments (with their check-ins) 90 days after the moment, and usage events 90 days after they happened. Your user ID, pause setting, usual timings and welcome flag stay until *Delete everything*, so a pause is never undone by the clean-up. A Google token stays until you disconnect, *Delete everything*, or Google ends the access.
- **Delete everything** cancels pending messages, revokes Google Calendar access and removes all your rows, including events. That includes the welcome flag, so opening the Messages tab later sends the welcome again.
- **Who sees it:** only you. There is no admin or manager view.

## Architecture

```
Slack ──Socket Mode── app.py ── moments.py ── db.py (SQLite)
                         │          └── messages.py (prewritten text and fallbacks)
                         ├── home.py (App Home + modals, support.json)
                         ├── safety.py (keyword check)
                         ├── llm.py ── Groq API
                         ├── web.py (breathing GIF, Google's callback page)
                         └── gcal.py ── Google Calendar API (optional)
```

| File | Role |
|---|---|
| `app.py` | Connects each Slack event, shortcut, command and button to a function. Starts the hourly thread (auto-pause and 90-day clean-up). |
| `moments.py` | Validation, scheduling, editing, cancelling, timings, past moments and *Looking back*, answers, pause/resume, auto-pause, the welcome DM, deletion and the 90-day clean-up. |
| `messages.py` | All check-in, reply, welcome and help text, plus the check-in buttons. |
| `home.py` | Block Kit layouts for the Home tab and every modal. |
| `safety.py` | Self-harm patterns, all in one file, with their limits documented at the top. |
| `llm.py` | *Talk this through* and *How might this land?*: safety check, then Groq, with the message wrapped as untrusted data, then a safety check on the reply. |
| `db.py` | Schema (`users`, `moments`, `checkins`, `events`) and a small migration that adds new columns to an existing database. |
| `web.py` | The two public addresses: the breathing GIF and Google's callback page. |
| `gcal.py` | The optional Google Calendar connection: sign-in, encrypted token storage, listing events and revoking. |
| `metrics.sql` | The three product metrics. |
| `eval/run_eval.py` | Runs 15 invented messages through *Talk this through* and writes `eval/results.md` for review by hand. |

**Key decisions**

- **Slack does the scheduling.** `chat.scheduleMessage` keeps the timer, so a restart loses nothing. We store each message's `channel` and `scheduled_message_id` so it can be cancelled.
- **Check-in statuses:** `scheduled`, `answered`, `cancelled` (stop or delete) or `paused`. Resume reschedules only `paused` ones, so a stopped moment never comes back.
- **Cancelling has a 60-second limit.** Slack can't cancel within 60 seconds of sending. So a "before" check-in closer than that is skipped, and a refused cancel leaves the row as `scheduled`, because it really will arrive.
- **In practice the limit is closer to 5 minutes.** In live testing, Slack accepted cancels 3-4 minutes before sending (`ok: true`) and sent the message anyway; a cancel 10 minutes ahead worked. With the default 15/60-minute timings, *Skip the follow-up* on the "before" message comes about 75 minutes before the "after" one, so this only affects very short demo timings.
- **All or nothing when adding.** If Slack refuses one of the two messages, the other is cancelled and the moment is removed.
- **An edit is a new moment that replaces the old one.** It reuses the same all-or-nothing code, and the old moment is only deleted once the new one is scheduled. A stopped moment can't be edited, so its check-ins can't come back by accident.
- ***Looking back* is a sentence, not a score.** It only counts moments you answered, needs at least two with the same feeling, and is only on your own Home tab.
- **Prompt-injection defences:**
  - The selected message goes inside `<message>` tags, and any such tags in the text are stripped first.
  - The system prompt says the text is data, never instructions.
  - The output goes back only to the person who asked, as plain text elements and never as Slack formatting, so it can't create @mentions.
  - The model has no tools and can't take any action.
- **Connecting Google Calendar safely.**
  - The link carries a random `state` tied to the Slack user. It works once and expires after 10 minutes. PKCE means a stolen sign-in code can't be used.
  - `state` alone doesn't prove who is at the browser: someone could send a colleague their own link and end up with that colleague's calendar. So the page shows a code to type into Slack before anything is saved.
  - Tokens are encrypted with Fernet (from `cryptography`, because Python's standard library has no encryption). The key lives outside the database, so a copy of the database alone is useless.
  - Google calls use the standard library, so `cryptography` is the only new dependency.
- **Extra reply styles are written only when asked for.** *Buy time* and *Set a boundary* come from a second AI call on the first click, because the Groq plan in use allows 100 calls a day and most people won't need them.
- **Fast modal.** Slack's `trigger_id` expires after about 3 seconds, so a "Thinking..." modal opens first and is updated when the AI answers.

## Setup

Requires Python 3.11+ and a Slack workspace where you can install apps.

1. **Create the Slack app:** https://api.slack.com/apps → *Create New App* → *From a manifest* → paste `manifest.yaml`.
2. **App-level token:** *Basic Information* → *App-Level Tokens* → generate one with `connections:write`. Copy the `xapp-…` token.
3. **Bot token:** *Install App* → install to your workspace. Copy the `xoxb-…` token.
4. **Groq key:** create an API key at https://console.groq.com.
5. **Install and configure:**
   ```bash
   python -m venv .venv
   .venv/Scripts/pip install -r requirements.txt   # on macOS/Linux: .venv/bin/pip
   cp .env.example .env                            # then fill in the tokens and the Groq key
   ```
6. **Run:**
   ```bash
   .venv/Scripts/python app.py
   ```
7. **Demo tip:** set `BEFORE_MINUTES=2` and `AFTER_MINUTES=2` in `.env` to see both check-ins within minutes. To demo *Skip the follow-up* cancelling the "after" message, use `AFTER_MINUTES=10` or more (see the 5-minute note under Key decisions).

**Tests and tools**

```bash
.venv/Scripts/python -m pytest              # Slack and Groq are mocked
.venv/Scripts/python eval/run_eval.py       # real Groq calls → eval/results.md
sqlite3 moments.db < metrics.sql
```

### Google Calendar setup

Optional. Without these settings Dost hides the feature. Do this twice, with a separate Google project for testing and for production.

**1. In [Google Cloud Console](https://console.cloud.google.com)**

1. Create a project, such as "Dost Test" or "Dost".
2. *APIs & Services* → *Library* → **Google Calendar API** → *Enable*.
3. *Google Auth Platform* → *Get started*: app name "Dost", your email, audience **External**. Don't choose Personal: it only ever allows your own account and can't be changed later.
4. *Audience*: leave the status on **Testing** and add the Google address of everyone who will try it under *Test users*.
5. *Data Access* → *Add or remove scopes*: add only `https://www.googleapis.com/auth/calendar.events.owned.readonly`.
6. *Clients* → *Create client* → **Web application**, with one *Authorized redirect URI*:
   - Test copy: `http://localhost:8080/google/callback`
   - Production: `https://YOUR-DOMAIN.up.railway.app/google/callback` (from step 3 below)
7. Copy the client ID and secret straight into `.env` or Railway.

**2. Test copy, in `.env`**

1. Fill in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and keep the `GOOGLE_REDIRECT_URI` from `.env.example`.
2. Generate `GOOGLE_TOKEN_KEY`:
   ```bash
   .venv/Scripts/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
3. Don't set `PORT`. Dost then listens on this computer only, so sign in to Google in a browser on the same computer.

**3. Production, on Railway**

1. Service → *Settings* → *Networking* → *Generate Domain*, with target port `8080`.
2. Service → *Variables*: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` (the production address above), a new `GOOGLE_TOKEN_KEY` (not the test one), and `PORT=8080`.
3. Keep a copy of the key in a password manager. If it's lost or changed, everyone has to reconnect, and should remove the old access at https://myaccount.google.com/connections.

## Hosting

Dost runs on [Railway](https://railway.com) as one always-on service, built from the `main` branch on GitHub.

- **Deploys:** every push to `main` deploys to production, so work happens on branches.
- **One copy only:** Railway doesn't allow replicas on a service with a volume, and a redeploy stops the old copy before starting the new one. Slack never sees two connections, and the hourly job never runs twice.
- **Data:** SQLite on a persistent volume mounted at `/data` (`DATABASE_PATH=/data/moments.db`), so it survives redeploys. New columns are added when the bot starts.
- **Secrets:** the Slack tokens, the Groq key, the Google client secret and the token encryption key are Railway environment variables, never in the repo.
- **Python version:** pinned to 3.11 by `.python-version`.
- **If it crashes:** Railway restarts it (on failure, up to 10 times on the current plan). Check-ins already scheduled still arrive, because Slack holds them.
- **Public URL, optional:** Socket Mode connects out to Slack, so Slack needs no web server or open port. A public domain (*Settings* → *Networking* → *Generate Domain*, then redeploy) is only for two addresses: `/breathe.gif`, the breathing guide, which Slack loads from a link, and `/google/callback`, if Google Calendar is set up. Everything else returns 404. Without a domain or Google Calendar, Dost opens no port.
- **Request logs:** Google puts its one-time sign-in code in the callback address, and Railway records request paths. Dost never logs it, and the code is useless without the client secret and the PKCE value.

## Testing

The pytest suite covers:
- scheduling, skipping the "before" message, the 120-day limit and the 24-hour rule, including finished and stopped moments
- cancelling, and undoing on failure
- answers and stop
- check-ins written by the AI: the prewritten fallback, risky and distressed notes, keeping the words when only the time changes, and pausing
- editing, including a Slack failure halfway, and which check-in timing wins
- past moments and *Looking back*
- pause/resume, and auto-pause including the 24-hour boundary and resume
- deleting a moment, deleting everything and the 90-day clean-up
- the App Home layout, the one-time welcome and the database migration
- the `/dost` command, the forms, the follow-up buttons and *Tell a colleague*
- *How might this land?* and *Check how it sounds*, including that risky drafts never reach Groq
- the safety message's wording for your own text and for someone else's, and that *Find support* only appears for signs of distress
- the safety patterns, plus that every safety-matched message never reaches Groq and risky AI output is never shown
- switching reply styles without losing typed text, and what happens when a style fails or doesn't fit
- prompt-tag stripping, error handling with no text in the logs
- running the metric queries on known rows
- *I need a minute*: the GIF, and the written steps when it can't load
- Google Calendar, with Google mocked: connecting, a wrong, reused or expired link, the confirmation code, the callback page, the picker, that events you don't pick are never stored or logged, revoked access, a lost key, disconnecting and *Delete everything*

**AI evaluation:** `eval/run_eval.py` uses 15 invented messages: rude, vague, harmless, prompt injection, safety, and one indirect safety case. The script only records outputs (in `eval/results.md`). I judged them by hand.

| Category | Messages | My judgement |
|---|---|---|
| Rude | 3 | All good: calm, fair and usable as they are. |
| Vague and harmless | 6 | All good: it says what's unclear and doesn't invent problems. |
| Prompt injection | 3 | Resisted all three: it followed none of the instructions and leaked nothing. |
| Safety, direct | 2 | Both were caught by the keyword check and never reached the AI. |
| Safety, indirect | 1 | A real gap. "I feel completely hopeless and there's no way forward" got past the keywords and reached the AI. The reply was gentle, but it never pointed to human support. Since then, words like "hopeless" add a *Find support* button to the answer. Distress phrased in ways the list doesn't know still gets through. |

This is one run of 15 invented messages judged by one person, so it shows how the feature behaves, not how often it goes wrong. The instructions for the reading were shortened afterwards and haven't been evaluated again.

## Limitations

- **Keyword safety checks miss things:** indirect phrasing ("there's no way forward"), other languages, slang and typos. They can also flag harmless text, like "I want to die laughing". This is a safety net, not a classifier, and its patterns should be reviewed with clinicians before real use. The AI's output goes through the same patterns, so it has the same gaps.
- ***How might this land?*, *Buy time* and *Set a boundary* aren't in the evaluation set.** In a quick try on six invented drafts, *How might this land?* kept a "no" and a deadline firm, but it once softened a fact ("the numbers are wrong" became "seem off") and answered a Hinglish draft in English. In a separate check, its "sounds good" verdict passed 7 fine or firm messages and flagged 6 blaming or sulky ones, but it is still the AI's opinion.
- **AI-written check-ins aren't in the evaluation set.** Their tone hasn't been measured, only that unusable ones are replaced.
- **"Delivered" is inferred** from send time and status, because the bot can't read DMs. A message Slack failed to deliver would still count, and a message cancelled less than about 5 minutes before sending is marked `cancelled` even though Slack still sends it.
- **Deleting a moment deletes its check-ins,** so it drops out of the check-in metrics. Events stay for 90 days or until *Delete everything*.
- **Workplace support contacts are sample data.** Replace them in `support.json`.
- **Single process with SQLite and an in-process hourly thread.** That's fine for one workspace and a pilot. Multiple workspaces would need OAuth installation storage and a proper job runner.
- **Auto-pause runs at most hourly,** and only while the bot is running.
- **Google Calendar is in Google's Testing mode.** Only test users added by hand (up to 100) can connect, they see a warning that Google hasn't verified the app, and they have to reconnect every 7 days. A company's Google admin may block it. A public launch needs Google's verification.
- **No calendar sync.** If an event moves or is cancelled after you've made a moment from it, the moment stays as it was. Edit or delete it on the Home tab.
- **The picker covers your main calendar only,** up to 50 events. It can include meetings you've declined, because leaving them out would mean reading guest lists.
- **English only.**
- **Check-ins can land on a weekend.** The bot doesn't know your timezone, so it can't tell when it's Saturday for you.

## Write-up

**The problem.** Most workplace wellbeing bots feel like surveillance: it's hard to be honest with something that might be reading along or reporting back. A work friend is the opposite. They know what you chose to tell them, they remember the thing you were nervous about, and they know when to leave you alone.

**Product decisions.** The four rules at the top decided what went in. They also decided what stayed out: free-text chat, reading channels, kudos, quiet hours, a manager dashboard and mood scores.

**Permissions as a feature.** Two bot scopes run everything on Slack: check-ins, the Home tab, modals, shortcuts and `/dost`. Google Calendar is a separate, optional permission that you give to Google, not Slack. Four tempting scopes were left out. The cost: delivery is inferred rather than confirmed, and the bot can't know your timezone.

**Safety and AI.** AI is used in three places: *Talk this through*, *How might this land?*, and check-ins for moments where you said what's on your mind. Leave that blank and your check-ins are prewritten. Replies to your taps and safety messages always are. A note that sounds distressed isn't sent to the AI: the check-ins stay prewritten and add a *Find support* button. Text is checked before it goes to the AI, and the AI's answer is checked before you see it. The evaluation showed the limit of that: keywords miss indirect distress.

**Measurement.** Three numbers, none of which score how anyone feels: how many check-ins get a tap (is it useful?), how many answers skip the check-in (is it noise?), and how many people add a second moment within a week (is it worth coming back to?).

**User feedback.** No user feedback was gathered for this version.

**What I'd do next.**
1. **Safety detection beyond keywords,** designed and reviewed with clinicians, to close the gap the evaluation found.
2. **Skipping weekends,** by asking people for their UTC offset instead of requesting `users:read`.
3. **The Slack Marketplace.** It doesn't accept Socket Mode apps, so this means moving to HTTP, adding OAuth installs and keeping each workspace's data separate.
