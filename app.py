import json
import logging
import os
import re
import textwrap
import threading
import time

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk.errors import SlackApiError

import db
import gcal
import home
import llm
import messages
import moments
import safety
import web

load_dotenv()
# INFO shows connection status only. Never raise to DEBUG: it logs request payloads, which contain message text.
logging.basicConfig(level=logging.INFO)

app = App(token=os.environ["SLACK_BOT_TOKEN"])


def publish_home(client, user_id):
    calendar = "connected" if gcal.connected(user_id) else "connect" if gcal.enabled() else None
    view = home.home_view(moments.upcoming(user_id), moments.is_paused(user_id),
                          moments.past(user_id), moments.looking_back(user_id), calendar)
    client.views_publish(user_id=user_id, view=view)


@app.event("app_home_opened")
def on_home_opened(client, event):
    if event.get("tab") == "home":
        publish_home(client, event["user"])
    elif event.get("tab") == "messages":
        moments.welcome(client, event["user"])


# --- /dost ---

@app.command("/dost")
def on_dost(ack, body, client, context):
    typed = body.get("text", "").strip().lower()
    if typed == "add":
        return open_add_moment(ack, body, client, context)
    if typed == "minute":
        return open_minute(ack, body, client)
    if safety.is_risky(typed):  # someone may type to Dost as if it were a person
        ack()
        client.views_open(trigger_id=body["trigger_id"], view=home.safety_modal())
    else:
        ack(response_type="ephemeral", text=messages.HELP)


# --- I need a minute ---

@app.shortcut("need_a_minute")
@app.action("breathe")  # the button on "before" check-ins and the Home tab
def open_minute(ack, body, client):
    ack()  # not logged, same as Find support
    # The written steps open first and the GIF is added after, so trouble loading it never leaves someone with nothing.
    opened = client.views_open(trigger_id=body["trigger_id"], view=home.minute_modal())
    add_gif(client, opened["view"]["id"])


def add_gif(client, view_id):
    """True if it is on screen."""
    if not web.gif_url():
        return False
    try:
        client.views_update(view_id=view_id, view=home.minute_modal(gif=web.gif_url()))
        return True
    except SlackApiError as e:  # Slack couldn't load it, or the window is already closed
        logging.warning("breathing GIF not shown: %s", e.response["error"])
        return False


@app.action(re.compile(r"^minute:"))
def on_minute_choice(ack, body, action, client):
    ack()
    way, view_id = action["action_id"].split(":")[1], body["view"]["id"]
    if way == "around" or not add_gif(client, view_id):
        client.views_update(view_id=view_id, view=home.minute_modal(way))


# --- Add or edit a moment ---

MAX_TITLE = 80  # of a message, when it becomes the name of a moment; people can type up to 150


def moment_view(user_id, form=None, moment=None):
    """The moment form: as filled in so far (form), for editing (moment), or empty."""
    usual, now = moments.usual_minutes(user_id), int(time.time())
    return home.moment_modal(form or home.new_form(usual, now, moment), usual, now,
                             paused=moments.is_paused(user_id), opening=form is None)


@app.shortcut("add_moment")
@app.action("open_add_moment")
def open_add_moment(ack, body, client, context):
    ack()
    # context.user_id because commands and buttons put the user in different places in body.
    client.views_open(trigger_id=body["trigger_id"], view=moment_view(context.user_id))


@app.shortcut("check_in_message")
def on_check_in_message(ack, shortcut, client):
    """Check in on me, from a message: the same form with the message as the name. Nothing is saved until they save it."""
    ack()
    user_id, message = shortcut["user"]["id"], messages.plain(shortcut["message"].get("text", ""))
    if safety.is_risky(message):
        view = home.safety_modal(someone_else=True)
    else:
        title = message if len(message) <= MAX_TITLE else textwrap.wrap(message, MAX_TITLE - 3)[0] + "..."
        view = moment_view(user_id, {**home.new_form(moments.usual_minutes(user_id), int(time.time())), "title": title})
    client.views_open(trigger_id=shortcut["trigger_id"], view=view)


@app.action("edit_moment")
def on_edit_moment(ack, body, action, client):
    ack()
    user_id = body["user"]["id"]
    moment = moments.get(user_id, int(action["value"]))
    if moment is None:  # deleted since this Home tab was drawn
        return publish_home(client, user_id)
    client.views_open(trigger_id=body["trigger_id"], view=moment_view(user_id, moment=moment))


@app.action(re.compile(r"^moment:"))
def on_moment_form(ack, body, action, client):
    """Any tap or date change in the form: draw it again so the preview matches."""
    ack()
    form = home.tap_form(home.read_form(body["view"]), action)
    client.views_update(view_id=body["view"]["id"], view=moment_view(body["user"]["id"], form))


def minutes(values, block_id):
    """A timing choice as a number, or None for "My usual" and "Default"."""
    chosen = values[block_id]["value"]["selected_option"]["value"]
    return int(chosen) if chosen.isdigit() else None


@app.view("add_moment")
def submit_moment(ack, body, view, client):
    # Slack waits 3s for ack. We validate and schedule first so we can show errors inside the modal;
    # that is a local query plus two quick API calls, or up to four when editing. With a note, the AI writes first.
    user_id = body["user"]["id"]
    form = home.read_form(view)
    title, note, at = form["title"].strip(), form["note"].strip(), form["at"]
    editing = form["id"]

    if not title:
        return ack(response_action="errors", errors={"title": "Give it a short name."})
    if safety.is_risky(title) or safety.is_risky(note):
        return ack(response_action="update", view=home.safety_modal())  # nothing is saved
    error = moments.validate(user_id, at, ignore_id=editing, after_minutes=form["after"])
    if error:
        return ack(response_action="errors", errors={"when": error})
    old = moments.get(user_id, editing) if editing else None
    lines, write = {}, bool(note)
    if note and old and (old["title"], old["note"], old["feeling"]) == (title, note, form["feeling"]):
        lines, write = {"before": old["before_line"], "after": old["after_line"]}, False  # nothing new to say
    if write:
        ack()  # the AI can take longer than Slack waits, so close the form first
        lines = llm.checkin_lines(title, messages.FEELINGS.get(form["feeling"], ""), note)
    try:
        moments.add(client, user_id, title, form["feeling"], at, before_minutes=form["before"],
                    after_minutes=form["after"], replaces=editing, note=note, lines=lines)
    except SlackApiError:
        if write:  # the form is already closed
            client.chat_postMessage(channel=user_id, text=messages.NOT_SAVED.format(title=messages.escape(title)))
            return
        return ack(response_action="errors", errors={"when": "Slack couldn't schedule that. Please try again."})
    if not write:
        ack()
    publish_home(client, user_id)


# --- Google Calendar (optional) ---

@app.action("connect_calendar")
def on_connect_calendar(ack, body, client):
    ack()
    if gcal.enabled():
        view = home.connect_modal(gcal.start(body["user"]["id"]))
        client.views_open(trigger_id=body["trigger_id"], view=view)


@app.action("google_sign_in")
def on_google_sign_in(ack):
    ack()  # the button is a link, but Slack still expects an answer


@app.view("connect_calendar")
def submit_connect_calendar(ack, body, view, client):
    user_id = body["user"]["id"]
    error = gcal.check_code(user_id, view["state"]["values"]["code"]["value"]["value"])
    if error:
        return ack(response_action="errors", errors={"code": error})
    ack(response_action="update", view=home.calendar_message("Connecting..."))
    result = ("Connected. *Pick from my calendar* is now on my Home tab." if gcal.finish(user_id)
              else "Sorry, I couldn't connect just now. Please try again from my Home tab.")
    client.views_update(view_id=view["id"], view=home.calendar_message(result))
    publish_home(client, user_id)


@app.action("pick_from_calendar")
def on_pick_from_calendar(ack, body, client):
    ack()
    user_id = body["user"]["id"]
    # trigger_id expires in about 3 seconds, so open a placeholder before asking Google.
    opened = client.views_open(trigger_id=body["trigger_id"], view=home.calendar_message("Looking at your calendar..."))
    status, events = gcal.events(user_id)
    client.views_update(view_id=opened["view"]["id"], view=home.calendar_modal(status, events))
    if status == "disconnected":
        publish_home(client, user_id)


@app.action("choose_event")
def on_choose_event(ack, body, action, client):
    ack()
    # Only fills in the usual form. Nothing is saved until it's submitted, which runs the usual checks.
    user_id = body["user"]["id"]
    form = {**home.new_form(moments.usual_minutes(user_id), int(time.time())), **json.loads(action["value"])}
    client.views_update(view_id=body["view"]["id"], view=moment_view(user_id, form))


def disconnect_calendar(body, client):
    opened = client.views_open(trigger_id=body["trigger_id"], view=home.calendar_message("Disconnecting..."))
    result = ("Google Calendar is disconnected, and I've deleted my access." if gcal.disconnect(body["user"]["id"])
              else "I've deleted my access, but couldn't confirm it with Google. To be sure, remove Dost at "
                   "https://myaccount.google.com/connections.")
    client.views_update(view_id=opened["view"]["id"], view=home.calendar_message(result))


@app.action("disconnect_calendar")
def on_disconnect_calendar(ack, body, client):
    ack()
    disconnect_calendar(body, client)
    publish_home(client, body["user"]["id"])


# --- Check-in replies ---

@app.action(re.compile(r"^checkin:"))
def on_checkin_button(ack, body, action, respond, client):
    ack()
    choice = action["action_id"].split(":")[1]
    reply = moments.answer(client, body["user"]["id"], action["value"], choice)
    blocks = [home.section(reply)]
    if choice == "went_well":
        blocks.append({"type": "actions", "elements": [
            home.button("Got something else coming up?", "open_add_moment")]})
    # response_url edits the DM in place without needing any extra scope.
    respond(replace_original=True, text=reply, blocks=blocks)


# --- App Home buttons ---

@app.action("delete_moment")
def on_delete_moment(ack, body, action, client):
    ack()
    moments.delete_moment(client, body["user"]["id"], int(action["value"]))
    publish_home(client, body["user"]["id"])


@app.action("settings")
def on_settings(ack, body, client):
    ack()
    view = home.settings_modal(moments.settings(body["user"]["id"]), moments.default_minutes())
    client.views_open(trigger_id=body["trigger_id"], view=view)


@app.view("settings")
def submit_settings(ack, body, view):
    values = view["state"]["values"]
    moments.save_settings(body["user"]["id"], minutes(values, "before"), minutes(values, "after"))
    ack()


@app.action("pause")
def on_pause(ack, body, client):
    ack()
    moments.pause(client, body["user"]["id"])
    db.log_event(body["user"]["id"], "paused")
    publish_home(client, body["user"]["id"])


@app.action("resume")
def on_resume(ack, body, client):
    ack()
    moments.resume(client, body["user"]["id"])
    db.log_event(body["user"]["id"], "resumed")
    publish_home(client, body["user"]["id"])


@app.action("delete_everything")
def on_delete_everything(ack, body, client):
    ack()  # Slack's confirm dialog has already asked "are you sure?"
    user_id = body["user"]["id"]
    try:
        revoked = gcal.disconnect(user_id)  # also drops a half-finished connection
    finally:  # nothing about Google may stop the deletion
        moments.delete_everything(client, user_id)
    if body.get("view", {}).get("type") == "modal":  # a Home tab drawn before this moved to Settings has no modal
        client.views_update(view_id=body["view"]["id"], view=home.deleted_modal(revoked))
    publish_home(client, body["user"]["id"])


@app.action("find_support")
def on_find_support(ack, body, client):
    ack()  # deliberately not logged as an event: who looked for support is nobody's metric
    # From inside a modal, stack on top so closing it goes back.
    in_modal = body.get("view", {}).get("type") == "modal"
    show = client.views_push if in_modal else client.views_open
    show(trigger_id=body["trigger_id"], view=home.support_modal())


@app.action("privacy")
def on_privacy(ack, body, client):
    ack()
    client.views_open(trigger_id=body["trigger_id"], view=home.privacy_modal())


@app.action("tell_colleague")
def on_tell_colleague(ack, body, client):
    ack()
    client.views_open(trigger_id=body["trigger_id"],
                      view=home.tell_colleague_modal(body["team"]["id"], body["api_app_id"]))


# --- Talk this through ---

@app.shortcut("talk_through")
def on_talk_through(ack, shortcut, client):
    ack()
    # trigger_id expires in about 3 seconds, so open a placeholder before calling the AI.
    opened = client.views_open(trigger_id=shortcut["trigger_id"], view=home.thinking_modal())
    message = shortcut["message"].get("text", "")
    status, result = llm.talk_through(message)
    client.views_update(view_id=opened["view"]["id"], view=home.talk_modal(status, result, message))


@app.action(re.compile(r"^reply_style:"))
def on_reply_style(ack, body, action, client):
    ack()
    view, message = body["view"], action["value"]
    state, style, found = home.read_talk(view), action["action_id"].split(":")[1], ()
    if style != "own" and style not in state["replies"]:
        # Asked for on the first tap, not up front, because most people won't need them and Groq limits calls per day.
        found = llm.other_replies(message)
    client.views_update(view_id=view["id"], view=home.talk_view(home.pick_style(state, style, found), message))


@app.action("check_own")
def on_check_own(ack, body, action, client):
    ack()
    view_id, message, state = body["view"]["id"], action["value"], home.read_talk(body["view"])
    draft = state["mine"].strip()
    if safety.is_risky(draft):
        return client.views_update(view_id=view_id, view=home.safety_modal())
    if draft:
        client.views_update(view_id=view_id, view=home.talk_view(state, message, "checking"))
    status, result = llm.talk_through(draft, llm.DRAFT_PROMPT)
    if status == "safety_output":
        return client.views_update(view_id=view_id, view=home.safety_modal(sent_to_ai=True))
    client.views_update(view_id=view_id, view=home.talk_view(state, message, (status, result)))


@app.view("talk")
def on_talk_done(ack):
    ack()  # Done only closes the window: nothing is sent or saved


# --- How might this land? ---

@app.shortcut("check_draft")
@app.action("check_draft")  # the button on the Home tab
def open_check_draft(ack, body, client):
    ack()
    client.views_open(trigger_id=body["trigger_id"], view=home.draft_modal())


@app.view("check_draft")
def submit_check_draft(ack, view, client):
    [(box, fields)] = view["state"]["values"].items()  # the form only has one text box
    title = view["title"]["text"]
    draft = fields["value"]["value"].strip()
    if not draft:
        return ack(response_action="errors", errors={box: "Write a message first."})
    if safety.is_risky(draft):
        return ack(response_action="update", view=home.safety_modal())
    ack(response_action="update", view=home.thinking_modal(title))
    status, result = llm.talk_through(draft, llm.DRAFT_PROMPT)
    client.views_update(view_id=view["id"], view=home.check_modal(status, result, draft, title))


def hourly_jobs():
    while True:
        try:
            moments.auto_pause(app.client)
        except Exception:
            logging.exception("auto-pause run failed")  # keep the loop alive; try again next hour
        try:
            moments.purge_old()
        except Exception:
            logging.exception("purge run failed")
        time.sleep(60 * 60)


if __name__ == "__main__":
    db.init()
    if gcal.enabled() or web.gif_url():
        web.start()
    threading.Thread(target=hourly_jobs, daemon=True).start()
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
