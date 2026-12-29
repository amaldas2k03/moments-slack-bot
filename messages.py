"""Prewritten text. Check-ins use it unless someone said what's on their mind and the AI wrote theirs (llm.py)."""

import html
import re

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

HEADLINES = {"before": "*{title}* starts at {time}.", "after": "*{title}* should be done now."}

BEFORE = {
    "excited": "Ooh, it's nearly time. Go enjoy it!",
    "nervous": "Deep breath first. Rooting for you!",
    "unsure": "You don't need it all figured out. Just show up, I'm rooting for you.",
    "dreading": "Just get through the first five minutes. I'm rooting for you.",
    "ready": "Go get 'em!",
    "none": "Good luck in there! I'll check in after.",
}

AFTER = {
    "excited": "So?! Was it as good as you hoped?",
    "nervous": "Phew, that's behind you. How'd it go?",
    "unsure": "How'd it turn out?",
    "dreading": "It's over! How was it?",
    "ready": "So, how'd it go?",
    "none": "How'd it go?",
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

NOT_SAVED = "Slack couldn't save *{title}* just now. Please add it again from my Home tab."

EXAMPLES = "• Presenting at the team review\n• An appraisal with my manager\n• First day on a new project"

WELCOME = (
    "Hi, I'm Dost, a bot. :wave: Got something big coming up at work? Tell me about it. I'll message you right "
    "before it starts and ask how it went afterward. Only you see these messages."
)
WELCOME_NOTE = "You can't type to me here. To see everything else I can do, open my Home tab."

HELP = (
    "*Here's what I can do*\n"
    "• `/dost add` - tell me about something coming up\n"
    "• `/dost minute` - take a minute to breathe\n"
    "• `/dost help` - show this message\n"
    "• *⋮* on any message → *Talk this through* - see what it's saying and find a reply\n"
    "• *⋮* on any message → *Check in on me* - get a check-in before and after what it's about\n"
    "• My Home tab → *Check a message* - see how your own draft might land before you send it\n\n"
    "Only you can see this."
)


def escape(text):
    # Slack treats &, < and > as control characters in message text.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def plain(text):
    """A message as people see it, on one line: Slack sends links, mentions and &, < and > in its own markup."""
    text = re.sub(r"<[^|>]+\|([^>]+)>", r"\1", text)  # <https://x.y|label> and <#C1|general>
    text = re.sub(r"<[@!#][^>]*>", "", text)  # mentions, which arrive as IDs
    text = re.sub(r"<([^>]+)>", r"\1", text)  # bare links
    return " ".join(html.unescape(text).split())


def slack_time(ts, fallback="soon"):
    # Slack renders this in each reader's own timezone, so we never need the users:read scope.
    return f"<!date^{ts}^{{date_short_pretty}} at {{time}}|{fallback}>"


def slack_clock(ts):
    """Just the time, for when the day is already on screen."""
    return f"<!date^{ts}^{{time}}|soon>"


def headline(kind, title, at):
    # Only the time: Slack writes "Today" with a capital, which reads wrong in the middle of a sentence.
    return HEADLINES[kind].format(title=escape(title), time=slack_clock(at))


def checkin_text(kind, feeling, line=None):
    """line: what the AI wrote for this moment, if anything."""
    return escape(line) if line else (BEFORE if kind == "before" else AFTER)[feeling]


def answered_text(kind, choice, feeling, title, at):
    """What a check-in shrinks to once it is answered."""
    reply = REPLIES[choice][feeling]
    if kind == "after" and choice != "stop":
        return f"*{escape(title)}*: {dict(BUTTONS['after']).get(choice, '').lower()}\n{reply}"
    return f"{headline(kind, title, at)}\n{reply}"


def checkin_blocks(moment_id, kind, feeling, text, support=False):
    """support: add a Find support button, because what they wrote sounded like real distress."""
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
            ] + ([{"type": "button", "text": {"type": "plain_text", "text": "Find support"},
                   "action_id": "find_support"}] if support else []),
        },
    ]
