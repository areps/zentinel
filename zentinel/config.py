"""Load and check the JSON configuration. No secret is ever stored in it."""

import json

from .alerts import SEVERITIES, TOPICS
from .collectors import ALL
from .collectors.tasks import JOB_NAME

REQUIRED = ("system_alias", "interval_seconds", "state_dir", "collectors", "discord")


class ConfigError(ValueError):
    pass


def load(path):
    with open(path, encoding="utf-8") as handle:
        config = json.load(handle)
    check(config)
    return config


def check(config):
    missing = [name for name in REQUIRED if name not in config]
    if missing:
        raise ConfigError(f"missing settings: {', '.join(missing)}")
    if type(config["interval_seconds"]) is not int or config["interval_seconds"] < 30:
        raise ConfigError("interval_seconds must be a whole number, at least 30")
    collectors = config["collectors"]
    if not isinstance(collectors, dict) or not all(isinstance(value, dict) for value in collectors.values()):
        raise ConfigError("collectors, and each collector in it, must be JSON objects")
    if not isinstance(collectors.get("messages", {}).get("message_ids", {}), dict):
        raise ConfigError("messages.message_ids must be a JSON object")
    wanted = collectors.get("health", {}).get("severities", [])
    if not isinstance(wanted, list) or any(value not in SEVERITIES for value in wanted):
        raise ConfigError(f"health.severities must be a list of: {', '.join(SEVERITIES)}")
    unknown = [name for name in collectors if name not in ALL]
    if unknown:
        raise ConfigError(f"unknown collectors: {', '.join(unknown)}")
    for name in collectors.get("tasks", {}).get("watch", []):
        if not JOB_NAME.fullmatch(name):
            raise ConfigError(f"not a job name: {name!r}")
    for message_id, severity in collectors.get("messages", {}).get("message_ids", {}).items():
        if severity not in SEVERITIES:
            raise ConfigError(f"{message_id}: severity must be one of {', '.join(SEVERITIES)}")
    for name in ("channel_id", "token_file"):
        if name not in config["discord"]:
            raise ConfigError(f"missing setting: discord.{name}")
    channels = config["discord"].get("channels", {})
    if not isinstance(channels, dict) or any(topic not in TOPICS for topic in channels):
        raise ConfigError(f"discord.channels may only name: {', '.join(TOPICS)}")
    if not all(isinstance(value, str) and value.isdigit() for value in channels.values()):
        raise ConfigError("every discord.channels value must be a numeric channel ID in quotes")
    if "token" in config["discord"]:
        raise ConfigError("do not put the token in the configuration; use discord.token_file")
