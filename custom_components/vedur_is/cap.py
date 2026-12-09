"""CAP message interpretation, separate from weather measurements and forecasts."""

from dataclasses import dataclass
from datetime import UTC, datetime


class InvalidCap(ValueError):
    """A snapshot cannot safely be interpreted as an alert list."""


COLORS = ("yellow", "orange", "red")
SEVERITIES = ("minor", "moderate", "severe", "extreme")


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise InvalidCap("invalid_text")
    return value


def stamp(value):
    try:
        parsed = datetime.fromisoformat(text(value))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(UTC)
    except (ValueError, OverflowError) as err:
        raise InvalidCap("invalid_time") from err


def identity(row):
    if not isinstance(row, dict):
        raise InvalidCap("invalid_identity")
    sender, identifier = text(row.get("sender")), text(row.get("identifier"))
    if max(len(sender), len(identifier)) > 512:
        raise InvalidCap("invalid_identity")
    return sender, identifier, stamp(row.get("sent"))


def items(value):
    return value if isinstance(value, list) else [value]


def display_fields(info):
    """Extract provider metadata for notification templates."""
    fields = {}
    colors = {
        color.casefold()
        for param in items(info.get("parameter"))
        if isinstance(param, dict)
        and str(param.get("valueName", "")).casefold() == "color"
        and isinstance(color := param.get("value"), str)
    }
    if len(colors) == 1 and (color := next(iter(colors))) in COLORS:
        fields["color"] = color
    for resource in items(info.get("resource")):
        if (
            isinstance(resource, dict)
            and isinstance(description := resource.get("resourceDesc"), str)
            and description.casefold().startswith("icon")
            and isinstance(mime := resource.get("mimeType"), str)
            and mime.casefold().startswith("image/")
            and isinstance(uri := resource.get("uri"), str)
            and uri.startswith("https://")
        ):
            fields["icon_url"] = uri
            break
    return fields


def highest_alert_value(alerts, field, levels):
    values = {
        value.casefold()
        for alert in alerts
        if isinstance(value := alert.get(field), str)
    }
    return next((level for level in reversed(levels) if level in values), None)


def references(value):
    if value in (None, ""):
        return ()
    if not isinstance(value, str):
        raise InvalidCap("invalid_references")
    result = []
    for ref in value.split():
        parts = ref.split(",")
        if len(parts) != 3:
            raise InvalidCap("invalid_references")
        result.append(
            identity(dict(zip(("sender", "identifier", "sent"), parts, strict=True)))
        )
    return tuple(result)


@dataclass(frozen=True)
class Info:
    language: str
    effective: datetime
    onset: datetime | None
    expires: datetime
    details: dict

    def phase(self, now):
        if now >= self.expires:
            return None
        if now < self.effective or (self.onset is not None and now < self.onset):
            return "upcoming"
        return "active"


@dataclass(frozen=True)
class Message:
    key: tuple
    kind: str
    public_actual: bool
    refs: tuple
    infos: tuple[Info, ...]

    def localized(self, language):
        # Preserve every block in the chosen language, not just the first hazard.
        languages = list(dict.fromkeys(info.language for info in self.infos))
        chosen = next(
            (lang for lang in languages if lang.split("-")[0] == language), None
        )
        if chosen is None:
            chosen = next((lang for lang in languages if lang.startswith("en")), None)
        if chosen is None and languages:
            chosen = languages[0]
        return [info for info in self.infos if info.language == chosen]


def parse_message(payload, expected):
    if not isinstance(payload, dict) or not isinstance(payload.get("alert"), dict):
        raise InvalidCap("invalid_message")
    row = payload["alert"]
    key = identity(row)
    if key != expected:
        raise InvalidCap("identity_mismatch")
    kind = row.get("msgType")
    if kind not in ("Alert", "Update", "Cancel", "Ack", "Error"):
        raise InvalidCap("invalid_message_type")
    if row.get("status") not in ("Actual", "Exercise", "System", "Test", "Draft"):
        raise InvalidCap("invalid_status")
    if row.get("scope") not in ("Public", "Restricted", "Private"):
        raise InvalidCap("invalid_scope")
    public = row["status"] == "Actual" and row["scope"] == "Public"
    refs = references(row.get("references"))
    if kind in {"Update", "Cancel"} and not refs:
        raise InvalidCap("missing_references")
    if any(ref == key or ref[2] > key[2] for ref in refs):
        raise InvalidCap("invalid_references")
    infos = []
    if public and kind in {"Alert", "Update"}:
        if row.get("info") == []:
            raise InvalidCap("invalid_info")
        for info in items(row.get("info")):
            if not isinstance(info, dict):
                raise InvalidCap("invalid_info")
            categories = items(info.get("category"))
            if not categories or any(not isinstance(item, str) for item in categories):
                raise InvalidCap("invalid_category")
            if "Met" not in categories:
                continue
            effective = stamp(info.get("effective", row["sent"]))
            onset = stamp(info["onset"]) if "onset" in info else None
            # CAP expiry is optional, but this bounded pilot requires it rather
            # than inventing how long a warning lasts or silently dropping it.
            expires = stamp(info.get("expires"))
            if expires <= effective or (onset is not None and expires <= onset):
                raise InvalidCap("invalid_period")
            for field in ("event", "urgency", "severity", "certainty"):
                text(info.get(field))
            areas = items(info.get("area"))
            if any(
                not isinstance(area, dict) or not area.get("areaDesc") for area in areas
            ):
                raise InvalidCap("invalid_area")
            details = {
                field: info[field]
                for field in (
                    "event",
                    "headline",
                    "description",
                    "instruction",
                    "urgency",
                    "severity",
                    "certainty",
                    "responseType",
                    "eventCode",
                    "parameter",
                    "web",
                )
                if field in info
            }
            details.update(display_fields(info))
            details["areas"] = [
                {
                    field: area[field]
                    for field in (
                        "areaDesc",
                        "geocode",
                        "polygon",
                        "circle",
                        "altitude",
                        "ceiling",
                    )
                    if field in area
                }
                for area in areas
            ]
            infos.append(
                Info(
                    text(info.get("language", "en-US")),
                    effective,
                    onset,
                    expires,
                    details,
                )
            )
    return Message(key, kind, public, refs, tuple(infos))


def visible(messages, retired, language, now):
    result = {"active": [], "upcoming": []}
    for message in sorted(messages, key=lambda msg: msg.key):
        if (
            not message.public_actual
            or message.kind not in {"Alert", "Update"}
            or message.key in retired
        ):
            continue
        for info in message.localized(language):
            phase = info.phase(now)
            if phase is None:
                continue
            result[phase].append(
                {
                    "sender": message.key[0],
                    "identifier": message.key[1],
                    "sent": message.key[2].isoformat(),
                    "message_type": message.kind,
                    "language": info.language,
                    "effective": info.effective.isoformat(),
                    "onset": info.onset.isoformat() if info.onset else None,
                    "expires": info.expires.isoformat(),
                    **info.details,
                }
            )
    return result
