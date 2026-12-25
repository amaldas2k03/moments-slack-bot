import json
from pathlib import Path

from messages import EXAMPLES, FEELINGS, WHERE_TO_FIND_ME, escape, slack_time

SUPPORT = json.loads((Path(__file__).parent / "support.json").read_text(encoding="utf-8"))


def text(s):
    return {"type": "plain_text", "text": s}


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


def add_moment_modal(before_minutes, after_minutes):
    return {
        "type": "modal",
        "callback_id": "add_moment",
        "title": text("Add a moment"),
        "submit": text("Save"),
        "close": text("Cancel"),
        "blocks": [
            {
                "type": "input",
                "block_id": "title",
                "label": text("What's coming up?"),
                "element": {
                    "type": "plain_text_input",
                    "action_id": "value",
                    "max_length": 150,
                    "placeholder": text("e.g. Presenting at the team review"),
                },
            },
            {
                "type": "input",
                "block_id": "when",
                "label": text("When is it?"),
                "element": {"type": "datetimepicker", "action_id": "value"},
            },
            {
                "type": "input",
                "block_id": "feeling",
                "label": text("How are you feeling about it?"),
                "element": {
                    "type": "static_select",
                    "action_id": "value",
                    "options": [{"text": text(label), "value": value} for value, label in FEELINGS.items()],
                },
            },
            context(f"I'll DM you {before_minutes} minutes before and {after_minutes} minutes after. "
                    "Only you will see these messages."),
        ],
    }


def home_view(user_id, upcoming, paused):
    blocks = [
        section(f"Hello <@{user_id}> :wave: I'm Dost, a bot. Tell me about something coming up "
                "and I'll check in briefly before and after. I'm not a therapist, and nobody else sees this."),
        {"type": "actions", "elements": [button("Add a moment", "open_add_moment", style="primary")]},
        {"type": "divider"},
        {"type": "header", "text": text("Upcoming moments")},
    ]
    if not upcoming:
        blocks.append(section("Nothing coming up. Use *Add a moment* above or from the shortcuts menu."))
    for m in upcoming:
        blocks.append({
            **section(f"*{escape(m['title'])}*\n{slack_time(m['at'])} - {FEELINGS[m['feeling']]}"),
            "accessory": button("Delete", "delete_moment", str(m["id"]),
                                confirm=confirm("Delete this moment?", "Its check-ins will be cancelled.", "Delete")),
        })
    blocks += [
        {"type": "divider"},
        {"type": "header", "text": text("How I work")},
        section("1. You tell me about something coming up and how you feel about it.\n"
                "2. I send you one short message before and one after.\n"
                "3. You answer with one tap, or not at all. If you go quiet, so do I."),
        section(f"*For example*\n{EXAMPLES}"),
        section(f"*Where to find me*\n{WHERE_TO_FIND_ME}"),
        {"type": "divider"},
        section("*Check-ins are paused.* I won't message you until you resume." if paused
                else "*Check-ins are on.*"),
        {"type": "actions", "elements": [
            button("Resume check-ins", "resume") if paused else button("Pause check-ins", "pause"),
            button("Find support", "find_support"),
            button("What I can and can't see", "privacy"),
            button("Tell a colleague", "tell_colleague"),
            button("Delete everything", "delete_everything", style="danger", confirm=confirm(
                "Delete everything?",
                "This cancels every pending check-in and permanently removes all your moments, answers "
                "and usage records. It can't be undone.",
                "Delete everything")),
        ]},
    ]
    return {"type": "home", "blocks": blocks}


def info_modal(title, blocks):
    return {"type": "modal", "title": text(title), "close": text("Close"), "blocks": blocks}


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


def minute_modal():
    # Fixed text, no AI. Opening it isn't logged.
    return info_modal("Take a minute", [
        section("*Breathe in a box*\n"
                "1. Breathe in for 4 seconds\n2. Hold for 4\n3. Breathe out for 4\n4. Hold for 4\n"
                "Four rounds take about a minute. If holding feels uncomfortable, skip it and just breathe slowly."),
        {"type": "divider"},
        section("*Or notice what's around you*\n"
                "5 things you can see\n4 you can feel\n3 you can hear\n2 you can smell\n1 you can taste"),
        {"type": "actions", "elements": [button("Find support", "find_support")]},
        context("Nothing about this is saved."),
    ])


def tell_colleague_modal(team_id, app_id):
    link = f"slack://app?team={team_id}&id={app_id}&tab=home"
    message = ("I've been using Dost, a small Slack bot that checks in before and after things like "
               f"presentations and tough meetings. It can't read our messages. Have a look: {link}")
    return info_modal("Tell a colleague", [
        section("Copy this and send it to anyone you like. I won't post it for you."),
        section(f"```{escape(message)}```"),
    ])


def safety_modal(sent_to_ai=False):
    # Fixed text, never generated. Shown instead of saving the text, calling the AI or showing its output.
    privacy = ("I haven't saved this message. It was sent to Groq, an AI provider, before I showed you this."
               if sent_to_ai else "I didn't save what you wrote or send it anywhere.")
    return info_modal("You're not alone", [
        section("It sounds like you might be going through something really painful. I'm only a bot, "
                "so I'm not the right help for this, but you deserve support from a person, "
                "right now if you can."),
        {"type": "divider"},
        *support_blocks(),
        context(privacy),
    ])


def privacy_modal():
    return info_modal("What I can see", [
        section("*What I can see*\n"
                "- The moments you add: title, time and how you feel about it\n"
                "- Which check-in buttons you tap\n"
                "- What Slack sends with every tap or command, such as your username and the channel "
                "you're in. I don't use or save those\n"
                "- A message you choose with *Talk this through*. It is sent to Groq, an AI provider, "
                "to write a reply, and I never save it"),
        section("*What I can't see*\n"
                "- Any channel, DM or message you haven't chosen to show me\n"
                "- Your profile, email or timezone\n"
                "- Reactions, files or who you talk to"),
        section("*Who sees your data*\nOnly you. There are no reports for managers or anyone else. "
                "Moments and usage records are deleted after 90 days, and *Delete everything* on the "
                "Home tab removes all of it now."),
    ])


AI_NOTICE = "The text of the message was sent to Groq, an AI provider, to write this. Dost doesn't save it."


def thinking_modal():
    return info_modal("Talk this through", [
        section(":hourglass_flowing_sand: Thinking..."),
        context("Unless it raises a safety concern, the message text is sent to Groq, an AI provider. "
                "Dost never saves it."),
    ])


def talk_modal(status, result):
    if status in ("safety", "safety_output"):
        return safety_modal(sent_to_ai=status == "safety_output")
    if status == "empty":
        blocks = [section("There's no text in that message for me to read. It might be only an image or a file.")]
    elif status == "error":
        blocks = [section("Sorry, I couldn't think this one through just now. Please try again in a minute.")]
    else:
        # AI output goes in plain_text so it can't render links or @mentions.
        blocks = [
            section("*How I'd read it*"),
            {"type": "section", "text": text(result["reading"])},
            section("*You could say*"),
            {"type": "section", "text": text(result["draft"])},
            context("This is an AI suggestion and may be wrong. Change it so it sounds like you."),
            context(AI_NOTICE),
        ]
    return info_modal("Talk this through", blocks)
