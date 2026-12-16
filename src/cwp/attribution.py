"""Source-local country hints. Never infer a lasting assignment from NPC speech."""

import re

from cwp.models import Country


def snapshot(s, sid, msg, live, previous):
    if previous:
        return previous.payload.get("country_roles", {})
    names = {
        c.key.casefold(): c.key for c in s.query(Country).filter_by(season_id=sid, active=True)
    }
    roles = {
        str(role.id): names[role.name.casefold()]
        for role in getattr(msg.author, "roles", [])
        if role.name.casefold() in names
    }
    return {
        "observed": "at posting" if live and not msg.edited_at else "later lookup",
        "roles": roles,
    }


def infer(payload, countries):
    body = payload["body"].strip()
    first = body.splitlines()[0].strip(" *#_[]:")
    if re.match(r"^(?:OOC|out of character)\b", first, re.IGNORECASE):
        return "out of character"
    if re.match(r"^(?:mod(?:erator)? ruling|modpost)\b", first, re.IGNORECASE):
        return "moderator ruling"
    roles = payload.get("country_roles", {})
    names = set(roles.get("roles", {}).values())
    explicit = None
    for country in countries:
        if re.fullmatch(
            r"(?:the )?(?:government of |republic of |kingdom of |dominion of |npc[: ]+|speaking for |on behalf of )"
            + re.escape(country),
            first,
            re.IGNORECASE,
        ):
            explicit = country
            break
    if len(names) > 1 or explicit and names and explicit not in names:
        return "conflicting evidence — review required"
    if explicit and not names:
        return f"{explicit} · explicit heading, possible NPC"
    if names:
        return f"{next(iter(names))} · role {roles['observed']}" + (
            " (tentative)" if roles["observed"] != "at posting" else ""
        )
    return "unknown"


def correction(value):
    if value.casefold() in ("unknown", "moderator ruling", "out of character"):
        return value.casefold()
    match = re.fullmatch(r"(npc|player) (.{1,60})", value, re.IGNORECASE)
    if not match:
        raise ValueError(
            "Use NPC Argentina, player Canada, moderator ruling, out of character or unknown."
        )
    return f"{match[2]} · {match[1]} (moderator confirmed)"
