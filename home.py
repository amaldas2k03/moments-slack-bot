import json
from pathlib import Path

from messages import (BUTTONS, EXAMPLES, FEELING_EMOJI, FEELINGS, NO_FEELING, WELCOME, WELCOME_NOTE, escape, slack_clock,
                      slack_time)

SUPPORT = json.loads((Path(__file__).parent / "support.json").read_text(encoding="utf-8"))


def text(s):
    return {"type": "plain_text", "text": s, "emoji": True}


def section(mrkdwn):
    return {"type": "section", "text": {"type": "mrkdwn", "text": mrkdwn}}


def context(mrkdwn):
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": mrkdwn}]}


def button(label, action_id, value=None, style=None, confirm=None):
    b = {"type": "button", "text": text(label), "action_id": action_id}
    if value:  # Slack rejects an empty string, so leave the field out instead
        b["value"] = value
    if style:
        b["style"] = style
    if confirm:
        b["confirm"] = confirm
    return b


def confirm(title, body, yes):
    return {"title": text(title), "text": text(body), "confirm": text(yes), "deny": text("Cancel"), "style": "danger"}


def welcome_blocks():
    return [
        section(WELCOME),
        {"type": "actions", "elements": [button("Tell me what's coming up", "open_add_moment", style="primary")]},
        context(WELCOME_NOTE),
    ]


def select(options, initial=None, action_id="value"):
    options = [{"text": text(label), "value": value} for value, label in options.items()]
    element = {"type": "static_select", "action_id": action_id, "options": options}
    if initial:
        element["initial_option"] = next(o for o in options if o["value"] == initial)
    return element


def field(block_id, label, element):
    return {"type": "input", "block_id": block_id, "label": text(label), "element": element}


# These five fit on one line with a little room to spare for Slack's loading spinner, so keep them short.
FEELING_CHIPS = {"nervous": "Nervous", "dreading": "Dread", "unsure": "Unsure", "ready": "Ready",
                 "excited": "Excited"}
BEFORE_CHOICES = {"10": "10 minutes", "15": "15 minutes", "30": "30 minutes", "60": "1 hour"}
AFTER_CHOICES = {"30": "30 minutes", "60": "1 hour", "120": "2 hours"}
HALF_HOUR = 30 * 60


def new_form(usual, now, moment=None):
    """What the moment form starts with. usual: this person's (before, after) minutes. moment: the one to edit."""
    if moment:
        return {"id": moment["id"], "title": moment["title"], "at": moment["at"], "feeling": moment["feeling"],
                "before": moment["before_minutes"], "after": moment["after_minutes"], "times": False,
                "note": moment["note"] or ""}
    # The next half hour that still leaves room for the "before" message.
    at = -(-(now + usual[0] * 60 + 60) // HALF_HOUR) * HALF_HOUR
    return {"id": None, "title": "", "at": at, "feeling": NO_FEELING, "before": None, "after": None,
            "times": False, "note": ""}


def read_form(view):
    """The form as it stands: private_metadata holds what was tapped, state holds what was typed or picked."""
    form = json.loads(view["private_metadata"])
    typed = {block_id: next(iter(fields.values())) for block_id, fields in view["state"]["values"].items()}
    form["title"] = typed["title"].get("value") or ""
    form["note"] = typed["note"].get("value") or ""
    form["at"] = typed["when"].get("selected_date_time")
    for key in ("before", "after"):
        if key in typed:  # only there once "Change times" has been tapped
            chosen = typed[key]["selected_option"]["value"]
            form[key] = int(chosen) if chosen.isdigit() else None
    return form


def tap_form(form, action):
    """The form after a tap. Changes to the fields need nothing here: read_form has already picked them up."""
    _, what, *_ = action["action_id"].split(":")
    if what == "feeling":  # tapping the same one again clears it
        return {**form, "feeling": NO_FEELING if form["feeling"] == action["value"] else action["value"]}
    if what == "times":
        return {**form, "times": True}
    return form


def rows(label, blocks):
    """Blocks under each other, evenly spaced and with the same left edge.

    Outside a layout, Slack stretches buttons in a modal into a two-column grid. With only the buttons in a layout,
    they sit further right than the fields and further down. So the whole form goes in layouts, up to 5 rows each.
    """
    return {"type": "layout", "label": label, "rows": [
        {"items": [{"horizontal_alignment": "start", "block": b} if b["type"] == "actions" else {"block": b}]}
        for b in blocks]}


def message_preview(form, usual, now, paused):
    """When Dost will write, and why. Not the words: they're often written only once the form is saved."""
    heading = section("*I'll message you*")
    if not form["times"]:
        heading["accessory"] = button("Change times", "moment:times")
    if paused:
        return [heading, context("Check-ins are paused, so I won't message you until you resume them on my Home tab.")]
    if not form["at"]:
        return [heading]
    before, after = form["before"] or usual[0], form["after"] or usual[1]
    shown = []
    for why, post_at in (("To wish you luck", form["at"] - before * 60), ("To ask how it went", form["at"] + after * 60)):
        if post_at >= now + 60:  # moments.add skips a check-in that is closer than this
            shown.append(f">{slack_time(post_at)}\n>{why}")
    return [heading, section("\n\n".join(shown))] if shown else [heading]


NOTE_HINT = ("I use this to write your messages. It goes to Groq, an AI service, with the event name "
             "and how you feel.")


def moment_modal(form, usual, now, paused=False, opening=False):
    """Add or edit a moment. It is drawn again on every tap, so the preview always matches the choices."""
    title = {"type": "plain_text_input", "action_id": "value", "max_length": 150,
             "placeholder": text("e.g. Presenting at the team review")}
    if form["title"]:
        title["initial_value"] = form["title"]
    if opening:
        title["focus_on_load"] = True
    when = {"type": "datetimepicker", "action_id": "moment:when"}
    if form["at"]:
        when["initial_date_time"] = form["at"]
    feelings = [button(f"{FEELING_EMOJI[key]} {label}", f"moment:feeling:{key}", key,
                       style="primary" if key == form["feeling"] else None) for key, label in FEELING_CHIPS.items()]
    note = {"type": "plain_text_input", "action_id": "value", "max_length": 300,
            "placeholder": text("e.g. I'll blank on the numbers")}
    if form["note"]:
        note["initial_value"] = form["note"]
    times = []
    if form["times"]:
        for key, label, choices, minutes in (("before", "How long before?", BEFORE_CHOICES, usual[0]),
                                             ("after", "How long after?", AFTER_CHOICES, usual[1])):
            options = {"usual": f"My usual ({minutes} minutes)", **choices}
            times.append({**field(key, label, select(options, str(form[key] or "usual"), f"moment:{key}")),
                          "dispatch_action": True})
    kept = {key: form[key] for key in ("id", "feeling", "before", "after", "times")}
    return {
        "type": "modal",
        "callback_id": "add_moment",
        "private_metadata": json.dumps(kept),
        "title": text("Edit moment" if form["id"] else "Got something coming up?"),
        "submit": text("Save" if form["id"] else "Check in on me"),
        "close": text("Never mind"),
        "blocks": [
            rows("Your moment", [
                field("title", "What is it?", title),
                {**field("when", "When is it?", when), "dispatch_action": True},
                {**field("note", "What's on your mind about it?", note), "optional": True, "hint": text(NOTE_HINT)},
            ]),
            {"type": "divider"},
            rows("How you feel", [
                # Rich text, because Slack leaves less space under it than under a section.
                {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
                    {"type": "text", "text": "How are you feeling?", "style": {"bold": True}}]}]},
                {"type": "actions", "elements": feelings},
            ]),
            {"type": "divider"},
            rows("Messages", [*message_preview(form, usual, now, paused), *times]),
        ],
    }


def settings_modal(chosen, default):
    before, after = (str(minutes or "default") for minutes in chosen)
    return {
        "type": "modal",
        "callback_id": "settings",
        "title": text("Settings"),
        "submit": text("Save"),
        "close": text("Cancel"),
        "blocks": [
            field("before", "Check in before a moment",
                  select({"default": f"Default ({default[0]} minutes)", **BEFORE_CHOICES}, before)),
            field("after", "Check in after a moment",
                  select({"default": f"Default ({default[1]} minutes)", **AFTER_CHOICES}, after)),
            context("This applies to moments you add or edit from now on."),
            {"type": "divider"},
            {**section("*Delete everything*\nRemoves all your moments, answers and usage records."),
             "accessory": button("Delete", "delete_everything", style="danger", confirm=confirm(
                 "Delete everything?",
                 "This cancels every pending check-in and permanently removes all your moments, answers "
                 "and usage records. It also disconnects Google Calendar if you connected it. It can't be undone.",
                 "Delete everything"))},
        ],
    }


LOOKING_BACK = {"excited": "excited about", "nervous": "nervous about", "unsure": "unsure about", "dreading": "dreading",
                "ready": "ready for"}


def looking_back_line(row):
    if row["good"]:
        return f"Of {row['total']} things you were {LOOKING_BACK[row['feeling']]}, {row['good']} went okay or well."
    return f"{row['total']} things you were {LOOKING_BACK[row['feeling']]} were rough, and you got through all of them."


def outcome(moment):
    if moment["stopped"]:
        return "You skipped this one"
    if moment["answer"]:
        return dict(BUTTONS["after"])[moment["answer"]]
    return "No answer" if moment["status"] == "scheduled" else "Not asked, check-ins were paused"


MAX_LISTED = 20  # Slack allows 100 blocks on the Home tab, and each moment uses three


def next_messages(moment):
    """When Dost will write about this moment, or None if nothing more is on its way."""
    times = [slack_clock(moment[key]) for key in ("before_at", "after_at") if moment[key]]
    return f"I'll message you at {' and again at '.join(times)}." if times else None


def more_help():
    # Buttons, not directions: there is no message box on this page, so nobody can type a command here.
    return [
        section("*Other ways I can help*"),
        {**section("*About to send something tricky?* I'll tell you how it might land."),
         "accessory": button("Check a message", "check_draft")},
        {**section("*Need a breather?* Here's a one-minute reset."), "accessory": button("Take a minute", "breathe")},
        section("*Did a message sting?* Hover over it, click *⋮*, then *Talk this through*."),
    ]


def home_view(upcoming, paused, past=(), looking_back=(), calendar=None):
    """calendar: "connect" to offer Google Calendar, "connected" once it is, None if it isn't set up."""
    calendar_buttons = {"connect": [button("Connect Google Calendar", "connect_calendar")],
                        "connected": [button("Pick from my calendar", "pick_from_calendar")]}.get(calendar, [])
    disconnect = [button("Disconnect Google Calendar", "disconnect_calendar", confirm=confirm(
        "Disconnect Google Calendar?", "Moments you've already added will stay.", "Disconnect"))]
    blocks = [
        section("Hey :wave: I'm Dost. If something big is coming up at work, tell me about it. I'll message you "
                "right before it starts and ask how it went afterward. It stays between us."),
        {"type": "actions", "elements": [
            button("Tell me what's coming up", "open_add_moment", style="primary"), *calendar_buttons]},
        {"type": "divider"},
        {"type": "header", "text": text("Coming up")},
    ]
    if not upcoming:
        blocks.append(section("Nothing yet. Use *Tell me what's coming up* above, "
                              "or *Add a moment* from the shortcuts menu."))
    for m in upcoming[:MAX_LISTED]:
        # A stopped moment can't be edited: saving it would start its check-ins again.
        stopped = "\n_Check-ins stopped_" if m["stopped"] else ""
        edit = [] if stopped else [button("Change", "edit_moment", str(m["id"]))]
        said = ""
        if m["feeling"] != NO_FEELING:
            said = " You said: " + f"{FEELING_EMOJI.get(m['feeling'], '')} {FEELINGS[m['feeling']].lower()}".strip()
        next_up = next_messages(m)
        blocks += [
            section(f"*{escape(m['title'])}*\n{slack_time(m['at'])}.{said}{stopped}"),
            *([context(next_up)] if next_up else []),
            {"type": "actions", "elements": edit + [
                button("Remove", "delete_moment", str(m["id"]),
                       confirm=confirm("Remove this moment?", "Its check-ins will be cancelled.", "Remove"))]},
        ]
    if len(upcoming) > MAX_LISTED:
        blocks.append(context(f"And {len(upcoming) - MAX_LISTED} more after these."))
    if past:
        blocks += [{"type": "divider"}, {"type": "header", "text": text("Past moments")}]
        blocks += [section(f"*{escape(m['title'])}*\n{slack_time(m['at'])} - {outcome(m)}") for m in past]
    if looking_back:
        blocks += [
            {"type": "divider"},
            {"type": "header", "text": text("Looking back")},
            section("\n".join(looking_back_line(row) for row in looking_back)),
            context("From the check-ins you answered in the last 90 days. Only you can see this."),
        ]
    blocks += [
        {"type": "divider"},
        {"type": "header", "text": text("How I work")},
        section("1. You tell me about something coming up and how you feel about it.\n"
                "2. I send you one short message before and one after.\n"
                "3. You answer with one tap, or not at all. If you go quiet, so do I."),
        section(f"*For example*\n{EXAMPLES}"),
        *more_help(),
        {"type": "divider"},
        section("*Check-ins are paused.* I won't message you until you resume." if paused
                else "*Check-ins are on.*"),
        {"type": "actions", "elements": [
            button("Resume check-ins", "resume") if paused else button("Pause check-ins", "pause"),
            button("Settings", "settings"),
            button("Find support", "find_support"),
            button("What I can and can't see", "privacy"),
            button("Tell a colleague", "tell_colleague"),
            *(disconnect if calendar == "connected" else []),
        ]},
    ]
    return {"type": "home", "blocks": blocks}


def deleted_modal(google_revoked=True):
    done = "Done. Everything I had about you is deleted. A check-in due in the next few minutes may still arrive."
    if not google_revoked:
        done += ("\n\nI couldn't confirm it with Google. To be sure, remove Dost at "
                 "https://myaccount.google.com/connections.")
    return info_modal("Settings", [section(done)])


def info_modal(title, blocks):
    return {"type": "modal", "title": text(title), "close": text("Close"), "blocks": blocks}


def calendar_message(message):
    return info_modal("Google Calendar", [section(message)])


def connect_modal(link):
    return {
        "type": "modal",
        "callback_id": "connect_calendar",
        "title": text("Google Calendar"),
        "submit": text("Connect"),
        "close": text("Cancel"),
        "blocks": [
            section("*This is optional.* Once connected, you can pick a coming event instead of typing it in.\n\n"
                    "- I only look when you press *Pick from my calendar*\n"
                    "- I ask Google only for titles and start times, though its permission would allow more\n"
                    "- I never change your calendar, and only save the events you pick"),
            {"type": "actions", "elements": [
                {**button("1. Sign in with Google", "google_sign_in", style="primary"), "url": link}]},
            field("code", "2. Type the code shown after you sign in",
                  {"type": "plain_text_input", "action_id": "value", "max_length": 20}),
            context("The link and code work once and expire after 10 minutes. Don't share either of them."),
        ],
    }


def calendar_modal(status, events):
    if status == "disconnected":
        return calendar_message("Google has ended the connection, or I can no longer use it. Nothing is wrong with your "
                                "moments. You can connect again from my Home tab.")
    if status == "error":
        return calendar_message("Sorry, I couldn't reach your calendar just now. Please try again in a minute.")
    if not events:
        return calendar_message("There are no timed events on your main calendar in the next 7 days.")
    return info_modal("Pick an event", [
        section("Which one matters to you? I won't save anything until you've checked it on the next screen."),
        *({**section(f"*{escape(e['title'] or 'No title')}*\n{slack_time(e['at'])}"),
           "accessory": button("Choose", "choose_event", json.dumps(e))} for e in events),
        context("Timed events from your main calendar, next 7 days. I don't save the ones you don't pick."),
    ])


def support_blocks():
    blocks = []
    for c in SUPPORT["contacts"]:
        label = ":warning: *SAMPLE, NOT A REAL CONTACT*\n" if c["sample"] else ""
        blocks.append(section(f"{label}*{c['name']}*\n{c['detail']}"))
    blocks.append(context(SUPPORT["emergency"]))
    return blocks


def support_modal():
    return info_modal("Find support",
                      [section("Talking to a person can help. These are here whenever you want them.")]
                      + support_blocks())


MINUTE_WAYS = {"breathe": "Breathe", "around": "Look around"}


def minute_modal(way="breathe", gif=None):
    """One way to pause at a time. Fixed text, no AI, and opening it isn't logged. gif: the breathing guide's address."""
    options = [button(label, f"minute:{key}", key, style="primary" if key == way else None)
               for key, label in MINUTE_WAYS.items()]
    if way == "around":
        guide = titled("Take your time and find:", "5 things you can see\n4 things you can feel\n3 things you can hear\n"
                                                   "2 things you can smell\n1 thing you can taste")
    elif gif:
        guide = {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
            {"type": "text", "text": "In for 4, out for 6. Six rounds take a minute."}]}]}
    else:
        guide = titled("Breathe in for 4 seconds, then out for 6", "Six rounds take a minute. Go at your own pace.")
    image = [{"type": "image", "image_url": gif, "alt_text": "A circle that grows for 4 seconds as you breathe in, "
              "then shrinks for 6 seconds as you breathe out"}] if gif and way == "breathe" else []
    return {"type": "modal", "callback_id": "minute", "title": text("Take a minute"), "close": text("Done"), "blocks": [
        rows("Options", [{"type": "actions", "elements": options}]),
        *image,
        rows("How", [guide]),
        rows("Support", [{"type": "actions", "elements": [button("Find support", "find_support")]},
                         context("Nothing about this is saved.")]),
    ]}


def tell_colleague_modal(team_id, app_id):
    link = f"slack://app?team={team_id}&id={app_id}&tab=home"
    message = ("I've been using Dost, a small Slack bot that checks in before and after things like "
               f"presentations and tough meetings. It can't read our messages. Have a look: {link}")
    return info_modal("Tell a colleague", [
        section("Copy this and send it to anyone you like. I won't post it for you."),
        section(f"```{escape(message)}```"),
    ])


def safety_modal(sent_to_ai=False, someone_else=False):
    """someone_else: the text is a message the person picked, so they may not be the one who needs help."""
    # Fixed text, never generated. Shown instead of saving the text, calling the AI or showing its output.
    privacy = ("I haven't saved this message. It was sent to Groq, an AI provider, before I showed you this."
               if sent_to_ai else "I didn't save this text or send it anywhere.")
    title = "You're not alone"
    words = ("It sounds like you might be going through something really painful. I'm only a bot, "
             "so I'm not the right help for this, but you deserve support from a person, "
             "right now if you can.")
    if someone_else:
        title = "Someone may need help"
        words = ("This message sounds like someone may be in real pain. I'm only a bot, so I'm not the right help "
                 "for this, but a person can be. Reach out to them now if you can: ask how they are, listen, and share "
                 "the contacts below. You don't have to handle it alone.\n\n"
                 "If these are your own words, this support is for you too.")
    return info_modal(title, [
        section(words),
        {"type": "divider"},
        *support_blocks(),
        context(privacy),
    ])


def privacy_modal():
    return info_modal("What I can see", [
        section("*What I can see*\n"
                "- The moments you add: title, time, how you feel about it, what's on your mind and when to check in. "
                "If you say what's on your mind, I send that, the title and the feeling to Groq, an AI provider, "
                "to write your check-ins, and save them with the moment\n"
                "- Which check-in buttons you tap\n"
                "- What Slack sends with every tap or command, such as your username and the channel "
                "you're in. I don't use or save those\n"
                "- A message you choose with *Check in on me*. It fills in the name of the moment, which you can change, "
                "and nothing is saved until you save the form\n"
                "- A message you choose with *Talk this through*, or a draft you paste into *How might this "
                "land?*. It is sent to Groq, an AI provider, to write a reply, and I never save it\n"
                "- If you connect Google Calendar: titles and start times on your main calendar for the next 7 days, "
                "only when you open the picker. Slack shows you the list, and I save only what you pick. "
                "It only goes to Groq if you add what's on your mind, and then just the title"),
        section("*What I can't see*\n"
                "- Any channel, DM or message you haven't chosen to show me\n"
                "- Your profile, email or timezone\n"
                "- Reactions, files or who you talk to\n"
                "- Your calendar, unless you connect it. Google's permission would let me read event details too, "
                "but I never ask for guests, descriptions, locations or links"),
        section("*Who sees your data*\nOnly you. There are no reports for managers or anyone else. "
                "Moments and usage records are deleted after 90 days, and *Delete everything* in "
                "Settings removes all of it now. A Google Calendar connection is stored encrypted until you disconnect it."),
    ])


AI_NOTICE = ("I'm a bot using AI, so I might have read this wrong. The text was sent to Groq, an AI provider, "
             "to write this. Dost doesn't save it.")


GROQ_NOTICE = "Unless it raises a safety concern, the text is sent to Groq, an AI provider. Dost never saves it."


MAX_DRAFT = 3000  # Slack's limit for a text box


def quote(plain):
    # Plain text elements, never mrkdwn, so AI output can't create @mentions.
    return {"type": "rich_text", "elements": [
        {"type": "rich_text_quote", "elements": [{"type": "text", "text": plain}]}]}


STYLES = {"calm": "Calm and direct", "time": "Buy time", "boundary": "Set a boundary"}


def bold(plain):
    return {"type": "rich_text_section", "elements": [{"type": "text", "text": plain, "style": {"bold": True}}]}


def titled(heading, plain):
    """A bold heading with text right under it. Plain text elements, for the same reason as quote()."""
    return {"type": "rich_text", "elements": [
        bold(heading + "\n"), {"type": "rich_text_section", "elements": [{"type": "text", "text": plain}]}]}


def support_button(result):
    """Only when the words sound like real distress. Shown on everything, it would just be noise."""
    return [{"type": "actions", "elements": [button("Find support", "find_support")]}] if result["support"] else []


def draft_form(title, blocks, label, written=""):
    """A text box whose button checks how the person's own message sounds. written: what they typed last time."""
    element = {"type": "plain_text_input", "action_id": "value", "multiline": True, "max_length": MAX_DRAFT}
    if written:
        element["initial_value"] = written
    return {
        "type": "modal",
        "callback_id": "check_draft",
        "title": text(title),
        "submit": text("Check how this sounds"),
        "close": text("Close"),
        # No block_id on the box, so Slack makes a new one each time instead of restoring old text.
        "blocks": [*blocks, {"type": "input", "label": text(label), "element": element, "hint": text(GROQ_NOTICE)}],
    }


def draft_modal():
    return draft_form("How might this land?", [], "Paste a message you're about to send")


def thinking_modal(title="Talk this through"):
    return info_modal(title, [section(":hourglass_flowing_sand: Thinking..."), context(GROQ_NOTICE)])


def talk_modal(status, result, message=""):
    """Talk this through: what the message is saying, then ways to respond."""
    title = "Talk this through"
    if status in ("safety", "safety_output"):
        return safety_modal(sent_to_ai=status == "safety_output", someone_else=True)
    if status == "empty":
        return info_modal(title, [
            section("There's no text in that message for me to read. It might be only an image or a file.")])
    if status == "error":
        return info_modal(title, [
            section("Sorry, I couldn't think this one through just now. Please try again in a minute.")])
    return talk_view({"saying": result["reading"][:MAX_SAYING], "replies": {"calm": result["draft"][:MAX_REPLY]},
                      "style": "calm", "note": "", "mine": "", "support": result["support"]}, message)


TALK_NOTICE = ("Only you can see this. AI wrote it, so it can be wrong. Groq reads the text, and Dost doesn't save it.")
# What is on screen travels in the modal's private_metadata, so nothing is stored. Slack allows 3000 characters.
MAX_SAYING, MAX_REPLY, MAX_METADATA = 800, 500, 3000
BUTTON_VALUE = 2000  # Slack's limit


def talk_view(state, message, check=None):
    """The message, the options, then the reply for the chosen one. "own" shows a text box instead of an AI reply.

    message: what they picked, carried by the buttons so another style can be written for it. check: (status, result)
    for their own reply, or "checking".
    """
    style, own = state["style"], state["style"] == "own"
    carried = message[:BUTTON_VALUE] or "-"  # Slack refuses an empty value
    options = [button(label, f"reply_style:{key}", carried, style="primary" if key == style else None)
               for key, label in {**STYLES, "own": "Write my own"}.items()]
    blocks = [
        rows("The message", [titled("What they're saying", state["saying"])]),
        {"type": "divider"},
        rows("Options", [{"type": "rich_text", "elements": [bold("How do you want to respond?")]},
                         {"type": "actions", "elements": options}]),
    ]
    if own:
        box = {"type": "plain_text_input", "action_id": "value", "multiline": True, "max_length": MAX_DRAFT}
        if state["mine"]:
            box["initial_value"] = state["mine"]
        blocks.append(rows("Your reply", [
            # Optional, or Slack won't let people press Done with the box empty.
            {"type": "input", "block_id": "own", "label": text("Your reply"), "element": box, "optional": True},
            {"type": "actions", "elements": [button("Check how it sounds", "check_own", carried)]},
        ]))
        if check:
            blocks.append(rows("How it might sound", own_check(check)))
    else:
        note = [context(state["note"])] if state["note"] else []
        blocks.append(rows("Reply", [quote(state["replies"][style]), *note]))
    distressed = state["support"] or (isinstance(check, tuple) and check[1] and check[1]["support"])
    blocks.append(rows("Note", [*support_button({"support": distressed}), context(TALK_NOTICE)]))
    kept = json.dumps(state, ensure_ascii=False)
    if len(kept) > MAX_METADATA:  # only a very long reply of their own can do this
        kept = json.dumps({**state, "mine": ""}, ensure_ascii=False)
    view = {"type": "modal", "callback_id": "talk", "private_metadata": kept, "title": text("Talk this through"),
            "close": text("Done"), "blocks": blocks}
    if own:  # Slack insists on a submit button when there is a text box
        view.update(submit=text("Done"), close=text("Close"))
    return view


def own_check(check):
    """What to say about their own reply."""
    if check == "checking":
        return [context("Reading it...")]
    status, result = check
    if status == "empty":
        return [context("Write something first, then I'll check it.")]
    if status == "error":
        return [context("Sorry, I couldn't check that just now. Please try again in a minute.")]
    if result["ok"]:
        return [titled("How it might sound", "This sounds good. You can send it as it is.")]
    return [titled("How it might sound", result["reading"]), context("You could try:"), quote(result["draft"])]


def read_talk(view):
    """The state of an open modal, with whatever is in the text box now."""
    state = json.loads(view["private_metadata"])
    if state["style"] == "own":
        state["mine"] = view["state"]["values"]["own"]["value"].get("value") or ""
    return state


def pick_style(state, style, found=()):
    """state after tapping an option. found: what llm.other_replies returned, if it was asked."""
    state = {**state, "style": style, "note": ""}
    if found is None:
        return {**state, "style": "calm", "note": "I couldn't write that one just now. Please try again in a minute."}
    if found:
        state["replies"] = {**state["replies"], **{key: reply[:MAX_REPLY] for key, reply in found.items()}}
    if style != "own" and style not in state["replies"]:
        return {**state, "style": "calm", "note": "That style doesn't really fit this message."}
    return state


def check_modal(status, result, draft, title):
    """How the person's own message sounds: good to send, or what might land badly and a softer version."""
    if status == "safety_output":
        return safety_modal(sent_to_ai=True)
    if status == "error":
        return draft_form(title, [
            section("Sorry, I couldn't check that just now. Your message is still here, so you can try again."),
        ], "✍️ Your message", draft)
    if result["ok"]:
        return info_modal(title, [
            {"type": "alert", "level": "success", "text": text("This sounds good. You can send it as it is.")},
            quote(draft),
            *support_button(result),
            context(AI_NOTICE),
        ])
    return draft_form(title, [
        section(":thought_balloon: Okay, I read it the way they might."),
        {"type": "section", "text": text(result["reading"])},
        section("Maybe something like:"),
        quote(result["draft"]),
        *support_button(result),
        context(AI_NOTICE),
    ], "✍️ Here's yours. Change what you like and I'll check it again.", draft)
