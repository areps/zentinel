"""Load and check the JSON configuration. No secret is ever stored in it."""

import json

from .alerts import SEVERITIES, TOPICS
from .collectors import ALL
from .collectors.tasks import JOB_NAME
from .pipeline import LIMITS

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
    limits = config.get("limits", {})
    if not isinstance(limits, dict) or any(name not in LIMITS for name in limits):
        raise ConfigError(f"limits may only name: {', '.join(LIMITS)}")
    if not all(type(value) is int and value >= 1 for value in limits.values()):
        raise ConfigError("every limit must be a whole number, at least 1")
    collectors = config["collectors"]
    if not isinstance(collectors, dict) or not all(isinstance(value, dict) for value in collectors.values()):
        raise ConfigError("collectors, and each collector in it, must be JSON objects")
    if not isinstance(collectors.get("messages", {}).get("message_ids", {}), dict):
        raise ConfigError("messages.message_ids must be a JSON object")
    if not isinstance(collectors.get("messages", {}).get("include_text", False), bool):
        raise ConfigError("messages.include_text must be true or false")
    wanted = collectors.get("health", {}).get("severities", [])
    if not isinstance(wanted, list) or any(value not in SEVERITIES for value in wanted):
        raise ConfigError(f"health.severities must be a list of: {', '.join(SEVERITIES)}")
    dasd = collectors.get("dasd")
    if dasd is not None and dasd.get("enabled", True):
        if not all(type(dasd.get(name)) is int for name in ("warn_percent", "high_percent")):
            raise ConfigError("dasd needs whole numbers warn_percent and high_percent")
        ignore = dasd.get("ignore", [])
        if not isinstance(ignore, list) or not all(isinstance(value, str) for value in ignore):
            raise ConfigError("dasd.ignore must be a list of volume names or patterns")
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
    if not isinstance(config["discord"].get("commands", False), bool):
        raise ConfigError("discord.commands must be true or false")
    users = config["discord"].get("command_users", [])
    if not isinstance(users, list) or not all(isinstance(value, str) and value.isdigit() for value in users):
        raise ConfigError("discord.command_users must be a list of numeric user IDs in quotes")
    if "token" in config["discord"]:
        raise ConfigError("do not put the token in the configuration; use discord.token_file")
