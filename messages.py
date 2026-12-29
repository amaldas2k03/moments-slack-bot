"""Prewritten check-in text. No LLM: the words here are chosen, not generated."""

FEELINGS = {
    "excited": "Excited",
    "nervous": "Nervous",
    "unsure": "Unsure",
    "dreading": "Dreading it",
    "ready": "Ready",
}
NO_FEELING = "none"  # saying how you feel is optional

FEELING_EMOJI = {
    "nervous": ":cold_sweat:",
    "unsure": ":thinking_face:",
    "dreading": ":persevere:",
    "ready": ":muscle:",
    "excited": ":star-struck:",
}

# A check-in is a headline and one line that depends on the feeling. The form shows that line before anything is sent.
HEADLINES = {"before": "*{title}* starts at {time}.", "after": "*{title}* should be done now."}

BEFORE = {
    "excited": "Hope it's as good as you're expecting!",
    "nervous": "Nerves often just mean it matters to you.",
    "unsure": "You don't need it all figured out to show up.",
    "dreading": "Getting through it is enough. One slow breath first can help.",
    "ready": "You've got this. Good luck!",
    "none": "Heads up, it's almost time. Good luck!",
}

AFTER = {
    "excited": "How did it go?",
    "nervous": "You got through it. How did it go?",
    "unsure": "How did it turn out?",
    "dreading": "Whatever happened, you got through it. How was it?",
    "ready": "How did it go?",
    "none": "Hey, how did it go?",
}


BUTTONS = {
    "before": [("thanks", "Thanks"), ("stop", "Skip the follow-up")],
    "after": [("went_well", "Went well"), ("okay", "It was okay"), ("rough", "It was rough"),
              ("stop", "Rather not say")],
}

REPLIES = {
    "thanks": {
        "excited": "Have a great time.",
        "nervous": "Good luck. I'll check in after.",
        "unsure": "Go easy on yourself. I'll check in after.",
        "dreading": "Nearly there. I'll check in after.",
        "ready": "Go get it. I'll check in after.",
        "none": "Good luck. I'll check in after.",
    },
    # No longer a button, but check-ins sent before it was removed still have it.
    "not_now": {f: "No problem. I'll leave you to it." for f in (*FEELINGS, NO_FEELING)},
    "went_well": {
        "excited": "Love that. Glad it lived up to it.",
        "nervous": "Nice. Worth remembering the nerves didn't stop you.",
        "unsure": "Good to hear it came together.",
        "dreading": "That's a relief. Sometimes the dread is the worst part.",
        "ready": "Love that. You were ready for it.",
        "none": "Love that. Thanks for telling me.",
    },
    "okay": {
        "excited": "Okay still counts. Thanks for telling me.",
        "nervous": "You got through it, and that counts.",
        "unsure": "Okay is a fair result for something you weren't sure about.",
        "dreading": "Okay is a win when you were dreading it.",
        "ready": "Okay still counts. Thanks for telling me.",
        "none": "Okay still counts. Thanks for telling me.",
    },
    "rough": {
        "excited": "I'm sorry it didn't go the way you hoped. That stings when you were looking forward to it.",
        "nervous": "I'm sorry it was rough. It's fine to take a few minutes before the next thing.",
        "unsure": "I'm sorry it was rough. It's fine to take a few minutes before the next thing.",
        "dreading": "I'm sorry it was as hard as you expected. You still got through it.",
        "ready": "I'm sorry it didn't go the way you hoped. It's fine to take a few minutes before the next thing.",
        "none": "I'm sorry it was rough. It's fine to take a few minutes before the next thing.",
    },
    "stop": {f: "Got it. I won't ask about this one again." for f in (*FEELINGS, NO_FEELING)},
}

AUTO_PAUSED = (
    "I haven't heard back on my last couple of check-ins, so I've paused them. "
    "No problem at all. You can resume any time from my Home tab."
)

EXAMPLES = "• Presenting at the team review\n• An appraisal with my manager\n• First day on a new project"

MORE_HELP = (
    "• *Did a message sting?* Hover over it, click *⋮*, then *Talk this through*.\n"
    "• *About to send something tricky?* Click *+* by the message box, then *How might this land?*\n"
    "• *Need a breather?* Type `/dost minute` anywhere.\n"
    "• *Something else coming up?* Type `/dost add` anywhere."
)

WELCOME = (
    "Hi, I'm Dost, a bot. :wave: Got something big coming up at work? Tell me about it. I'll message you right "
    "before it starts and ask how it went afterward. Only you see these messages."
)
WELCOME_NOTE = "You can't type to me here. To see everything else I can do, open my Home tab."

HELP = (
    "• *Did a message sting?* Hover over it, click *⋮*, then *Talk this through*.\n"
    "• *About to send something tricky?* Click *+* by the message box, then *How might this land?*\n"
    "• *Need a breather?* Type `/dost minute` anywhere.\n"
    "• *Something else coming up?* Type `/dost add` anywhere."
)

WELCOME = (
    "Hi, I'm Dost, a bot. :wave: Tell me about something coming up at work and I'll check in briefly "
    "before and after. Only you see these messages.\n\n"
    f"*For example*\n{EXAMPLES}\n\n"
    f"*Other ways I can help*\n{MORE_HELP}\n\n"
    "You can't type to me here, and that's on purpose: I only know what you choose to tell me. "
    "I won't message you again unless you add a moment."
)

HELP = (
    "*Here's what I can do*\n"
    "• `/dost add` - tell me about something coming up\n"
    "• `/dost minute` - take a minute to breathe\n"
    "• `/dost help` - show this message\n"
    "• *⋮* on any message → *Talk this through* - get a calm reading and a draft reply\n"
    "• *+* → *How might this land?* - check your own draft before you send it\n\n"
    "Only you can see this."
)


def escape(text):
    # Slack treats &, < and > as control characters in message text.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def slack_time(ts, fallback="soon"):
    # Slack renders this in each reader's own timezone, so we never need the users:read scope.
    return f"<!date^{ts}^{{date_short_pretty}} at {{time}}|{fallback}>"


def slack_clock(ts):
    """Just the time, for when the day is already on screen."""
    return f"<!date^{ts}^{{time}}|soon>"


def headline(kind, title, at):
    # Only the time: Slack writes "Today" with a capital, which reads wrong in the middle of a sentence.
    return HEADLINES[kind].format(title=escape(title), time=slack_clock(at))


def preview(kind, feeling):
    """The line under the headline."""
    return (BEFORE if kind == "before" else AFTER)[feeling]


def checkin_text(kind, feeling, title, at):
    return f"{headline(kind, title, at)}\n{preview(kind, feeling)}"


def answered_text(kind, choice, feeling, title, at):
    """What a check-in shrinks to once it is answered."""
    reply = REPLIES[choice][feeling]
    if kind == "after" and choice != "stop":
        return f"*{escape(title)}*: {dict(BUTTONS['after']).get(choice, '').lower()}\n{reply}"
    return f"{headline(kind, title, at)}\n{reply}"


def checkin_blocks(moment_id, kind, feeling, text):
    breathe = []
    if kind == "before" and feeling in ("nervous", "dreading"):
        breathe = [{"type": "button", "text": {"type": "plain_text", "text": "Breathe first"}, "action_id": "breathe"}]
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
        {
            "type": "actions",
            "elements": breathe + [
                # value says which check-in this is; action_id says which answer
                {"type": "button", "text": {"type": "plain_text", "text": label},
                 "action_id": f"checkin:{answer}", "value": f"{moment_id}:{kind}"}
                for answer, label in BUTTONS[kind]
            ],
        },
    ]
