import json
import logging
import os
import re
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

load_dotenv()
# INFO shows connection status only. Never raise to DEBUG: it logs request payloads, which contain message text.
logging.basicConfig(level=logging.INFO)

app = App(token=os.environ["SLACK_BOT_TOKEN"])


def publish_home(client, user_id):
    calendar = "connected" if gcal.connected(user_id) else "connect" if gcal.enabled() else None
    view = home.home_view(user_id, moments.upcoming(user_id), moments.is_paused(user_id),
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
@app.action("breathe")  # the button on "before" check-ins
def open_minute(ack, body, client):
    ack()  # not logged, same as Find support
    client.views_open(trigger_id=body["trigger_id"], view=home.minute_modal())


# --- Add or edit a moment ---

@app.shortcut("add_moment")
@app.action("open_add_moment")
def open_add_moment(ack, body, client, context):
    ack()
    # context.user_id because commands and buttons put the user in different places in body.
    view = home.add_moment_modal(*moments.usual_minutes(context.user_id))
    client.views_open(trigger_id=body["trigger_id"], view=view)


@app.action("edit_moment")
def on_edit_moment(ack, body, action, client):
    ack()
    user_id = body["user"]["id"]
    moment = moments.get(user_id, int(action["value"]))
    if moment is None:  # deleted since this Home tab was drawn
        return publish_home(client, user_id)
    client.views_open(trigger_id=body["trigger_id"],
                      view=home.add_moment_modal(*moments.usual_minutes(user_id), moment))


@app.action("pick_template")
def on_pick_template(ack, body, action, client):
    ack()
    view = home.with_title(body["view"], action["selected_option"]["value"])
    client.views_update(view_id=body["view"]["id"], view=view)


def minutes(values, block_id):
    """A timing choice as a number, or None for "My usual" and "Default"."""
    chosen = values[block_id]["value"]["selected_option"]["value"]
    return int(chosen) if chosen.isdigit() else None


@app.view("add_moment")
def submit_moment(ack, body, view, client):
    # Slack waits 3s for ack. We validate and schedule first so we can show errors inside the modal;
    # that is a local query plus two quick API calls, or up to four when editing.
    user_id = body["user"]["id"]
    values = view["state"]["values"]
    title_block = next(block_id for block_id in values if block_id.startswith("title"))
    title = values[title_block]["value"]["value"].strip()
    at = values["when"]["value"]["selected_date_time"]
    feeling = values["feeling"]["value"]["selected_option"]["value"]
    before = minutes(values, "before")
    editing = int(view["private_metadata"] or 0) or None

    if not title:
        return ack(response_action="errors", errors={title_block: "Give it a short name."})
    if safety.is_risky(title):
        return ack(response_action="update", view=home.safety_modal())  # nothing is saved
    error = moments.validate(user_id, at, ignore_id=editing)
    if error:
        return ack(response_action="errors", errors={"when": error})
    try:
        moments.add(client, user_id, title, feeling, at, before_minutes=before, replaces=editing)
    except SlackApiError:
        return ack(response_action="errors", errors={"when": "Slack couldn't schedule that. Please try again."})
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
    # Only fills in the usual form. Nothing is saved until Save, which runs the usual checks.
    view = home.add_moment_modal(*moments.usual_minutes(body["user"]["id"]), **json.loads(action["value"]))
    client.views_update(view_id=body["view"]["id"], view=view)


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
    if choice == "rough":  # offered once, in this reply only
        blocks.append({"type": "actions", "elements": [home.button("Find support", "find_support")]})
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
        if gcal.connected(user_id):
            disconnect_calendar(body, client)
    finally:  # a problem with a modal must not stop the deletion
        gcal.disconnect(user_id)  # does nothing if that worked; also drops a half-finished connection
        moments.delete_everything(client, user_id)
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
    status, result = llm.talk_through(shortcut["message"].get("text", ""))
    client.views_update(view_id=opened["view"]["id"], view=home.talk_modal(status, result))


# --- How might this land? ---

@app.shortcut("check_draft")
def open_check_draft(ack, body, client):
    ack()
    client.views_open(trigger_id=body["trigger_id"], view=home.draft_modal())


@app.view("check_draft")
def submit_check_draft(ack, view, client):
    draft = view["state"]["values"]["draft"]["value"]["value"].strip()
    if not draft:
        return ack(response_action="errors", errors={"draft": "Paste a message first."})
    if safety.is_risky(draft):
        return ack(response_action="update", view=home.safety_modal())
    ack(response_action="update", view=home.thinking_modal("How might this land?"))
    status, result = llm.talk_through(draft, llm.DRAFT_PROMPT)
    client.views_update(view_id=view["id"], view=home.talk_modal(status, result, own_draft=True))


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
    if gcal.enabled():
        gcal.start_server()
    threading.Thread(target=hourly_jobs, daemon=True).start()
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
