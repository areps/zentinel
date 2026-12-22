"""The main loop. Run with: python3 -m zentinel --config /path/zentinel.json"""

import argparse
import contextlib
import json
import logging
import os
import signal
import sys
import threading
import time

from . import __version__, config, discord, gateway
from .collectors import ALL
from .commands import Commands
from .pipeline import Pipeline

log = logging.getLogger("zentinel")
MAX_LOG_BYTES = 5_000_000  # then alerts.log becomes alerts.log.1


def collect_once(settings, pipeline, collectors=ALL):
    """Run every configured collector. One failure never stops the others."""
    new = []
    for name, options in settings["collectors"].items():
        if not options.get("enabled", True):
            continue
        try:
            conditions, events = collectors[name](options)
        except Exception as error:  # isolation: any collector bug is reported, not fatal
            log.warning("collector %s failed: %s: %s", name, type(error).__name__, error)
            new += pipeline.source_failed(name, type(error).__name__)
            continue
        new += pipeline.source_recovered(name)
        new += pipeline.process(name, conditions, events)
    return new


def deliver(settings, pipeline, sender):
    channels = settings.get("discord", {}).get("channels", {})
    queues = {}
    for alert in pipeline.pending():
        queues.setdefault(channels.get(alert.topic), []).append(alert)  # None: the default channel
    refused = None
    for channel, alerts in queues.items():
        # Build every message first: the loop below shortens the list.
        for text, count in list(discord.batches(alerts, settings["system_alias"])):
            try:
                sent = sender.send(text, channel)
            except discord.FatalSendError as error:
                # One wrong channel must not silence the others. Stop after them.
                log.error("discord channel %s (%s): %s", channel or "default", alerts[0].topic, error)
                refused = error
                break
            if not sent:
                log.warning("delivery failed; %d alerts stay queued", len(pipeline.pending()))
                break  # the other channels may still work
            pipeline.delivered(alerts[:count])
            del alerts[:count]
    if pipeline.state["dropped"]:
        log.warning("%d alerts were dropped from the full queue; see alerts.log", pipeline.state["dropped"])
        pipeline.state["dropped"] = 0
    if refused:
        raise refused


def record(path, alerts):
    """The local alert log is the record of truth; Discord is only a notification."""
    if os.path.exists(path) and os.path.getsize(path) > MAX_LOG_BYTES:
        os.replace(path, f"{path}.1")
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        for alert in alerts:
            handle.write(json.dumps(alert.to_dict()) + "\n")


def start_gateway(settings, sender):
    """Show the bot online and answer its slash commands, in a second thread."""
    commands = Commands(sender, settings)
    thread = gateway.Gateway(
        lambda: discord.read_token(sender.token_file), sender.context, settings["system_alias"],
        commands.ready, commands.interaction,
    )
    thread.start()
    return thread


def main(argv=None):
    parser = argparse.ArgumentParser(prog="zentinel", description="z/OS monitoring agent")
    parser.add_argument("--config", required=True)
    parser.add_argument("--once", action="store_true", help="collect once, then stop")
    parser.add_argument("--dry-run", action="store_true", help="print alerts; send and remember nothing")
    args = parser.parse_args(argv)
    logging.Formatter.converter = time.gmtime  # UTC, like the alerts
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(message)s", stream=sys.stdout)

    try:
        settings = config.load(args.config)
    except (OSError, ValueError) as error:
        log.error("configuration: %s", error)
        return 12

    state_dir = settings["state_dir"]
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    state_path = os.path.join(state_dir, "dry-run.json" if args.dry_run else "state.json")
    stop_file = os.path.join(state_dir, "stop")
    if args.dry_run and os.path.exists(state_path):
        os.remove(state_path)
    if os.path.exists(stop_file) and not (args.dry_run or args.once):
        os.remove(stop_file)  # left over from an earlier run
    # A dry run is one pass, so it shows problems that a real run would first watch for a while.
    pipeline = Pipeline(state_path, limits=settings.get("limits"), immediate=args.dry_run)

    sender = None
    if not args.dry_run:
        try:
            options = settings["discord"]
            sender = discord.Sender(options["channel_id"], options["token_file"], options.get("ca_file"))
            discord.read_token(options["token_file"])
        except (OSError, discord.FatalSendError) as error:
            log.error("discord: %s", error)
            return 8

    if args.dry_run and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")  # not every code page has the marks
    stopping = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stopping.set())

    log.info("zentinel %s started", __version__)
    online = None
    # Only the long-running agent goes online: a second connection would answer twice.
    if settings["discord"].get("commands") and not (args.dry_run or args.once):
        online = start_gateway(settings, sender)
    while not stopping.is_set():
        new = collect_once(settings, pipeline)
        if args.dry_run:
            for alert in new:
                print(f"{alert.topic:<11} {discord.format_alert(alert, settings['system_alias'])}")
            log.info("dry run: %d alerts, nothing sent", len(new))
        else:
            try:
                record(os.path.join(state_dir, "alerts.log"), new)
                pipeline.save()  # queued alerts survive a failure while sending
            except OSError as error:  # for example a full file system: still send
                log.error("cannot write in %s: %s", state_dir, error)
            try:
                deliver(settings, pipeline, sender)
            except (OSError, discord.FatalSendError) as error:
                log.error("discord: %s", error)
                with contextlib.suppress(OSError):
                    pipeline.save()
                return 8
            try:
                pipeline.save()
            except OSError as error:
                log.error("cannot write in %s: %s", state_dir, error)
        if args.once:
            break
        # A stop file lets an operator or developer end the agent cleanly.
        for _ in range(settings["interval_seconds"]):
            if os.path.exists(stop_file):
                os.remove(stop_file)
                stopping.set()
            if stopping.wait(1):
                break
    if online:
        online.stop()
        online.join(5)
    log.info("zentinel stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
