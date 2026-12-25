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
    view = home.home_view(user_id, moments.upcoming(user_id), moments.is_paused(user_id))
    client.views_publish(user_id=user_id, view=view)


@app.event("app_home_opened")
def on_home_opened(client, event):
    if event.get("tab") == "home":
        publish_home(client, event["user"])
    elif event.get("tab") == "messages":
        moments.welcome(client, event["user"])


# --- /dost ---

@app.command("/dost")
def on_dost(ack, body, client):
    typed = body.get("text", "").strip().lower()
    if typed == "add":
        return open_add_moment(ack, body, client)
    if typed == "minute":
        ack()
        client.views_open(trigger_id=body["trigger_id"], view=home.minute_modal())
    elif safety.is_risky(typed):  # someone may type to Dost as if it were a person
        ack()
        client.views_open(trigger_id=body["trigger_id"], view=home.safety_modal())
    else:
        ack(response_type="ephemeral", text=messages.HELP)


# --- Add a moment ---

@app.shortcut("add_moment")
@app.action("open_add_moment")
def open_add_moment(ack, body, client):
    ack()
    before, after = moments.offsets()
    client.views_open(trigger_id=body["trigger_id"], view=home.add_moment_modal(before // 60, after // 60))


@app.view("add_moment")
def submit_moment(ack, body, view, client):
    # Slack waits 3s for ack. We validate and schedule first so we can show errors inside the modal;
    # both are a local query plus two quick API calls.
    user_id = body["user"]["id"]
    values = view["state"]["values"]
    title = values["title"]["value"]["value"].strip()
    at = values["when"]["value"]["selected_date_time"]
    feeling = values["feeling"]["value"]["selected_option"]["value"]

    if not title:
        return ack(response_action="errors", errors={"title": "Give it a short name."})
    if safety.is_risky(title):
        return ack(response_action="update", view=home.safety_modal())  # nothing is saved
    error = moments.validate(user_id, at)
    if error:
        return ack(response_action="errors", errors={"when": error})
    try:
        moments.add(client, user_id, title, feeling, at)
    except SlackApiError:
        return ack(response_action="errors", errors={"when": "Slack couldn't schedule that. Please try again."})
    ack()
    publish_home(client, user_id)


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
    moments.delete_everything(client, body["user"]["id"])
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
    threading.Thread(target=hourly_jobs, daemon=True).start()
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
