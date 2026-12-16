from unittest.mock import Mock

import pytest

from cwp import extraction


def test_extract(monkeypatch):
    provider = Mock()

    def configured(settings):
        assert settings.ai_provider == "ollama"
        return provider

    monkeypatch.setattr(extraction, "configured", configured)
    provider.generate.return_value = (
        '{"title":"Pact","countries":["Canada"],"date":"unknown","evidence":[{"kind":"commitment","quote":"Canada commits $65 million"}]}',
        {},
    )
    assert extraction.extract("Canada commits $65 million.").evidence[0].kind == "commitment"
    assert (
        extraction.extract("Canada commits\n$65 million.").evidence[0].quote
        == "Canada commits\n$65 million"
    )
    first = provider.generate.return_value
    provider.generate.side_effect = [
        first,
        (
            '{"title":"Pact","countries":["Canada"],"date":"unknown","evidence":[{"kind":"commitment","number":2}]}',
            {},
        ),
    ]
    with pytest.raises(ValueError, match="verify"):
        extraction.extract("Canada commits $45 million.")
    provider.generate.side_effect = [
        first,
        (
            '{"title":"Pact","countries":["Canada"],"date":"unknown","evidence":[{"kind":"commitment","number":1}]}',
            {},
        ),
    ]
    event = extraction.extract("Canada commits $45 million.")
    assert event.evidence[0].quote == "Canada commits $45 million."
    assert (
        extraction.source_quote("Canada commits $45 million.", "Canada commits $65 million.")
        is None
    )


def test_review(engine, monkeypatch):
    import json
    from datetime import UTC, date, datetime, timedelta
    from types import SimpleNamespace as NS

    from cwp.cli import initialize
    from cwp.collection import archive
    from cwp.db import sessions
    from cwp.event_commands import card, visible
    from cwp.event_review import decide, records, related, save
    from cwp.models import Audit
    from cwp.pilot import Target

    initialize(engine, date(2026, 1, 12))
    db = sessions(engine)
    args = (db, 1, [7])
    archive(db, 1, 10, "track", 7)
    provider = Mock()
    monkeypatch.setattr(extraction, "configured", lambda _: provider)

    def propose(key, title, header, quote):
        msg = NS(
            id=key,
            guild=NS(id=1),
            channel=NS(id=7),
            author=NS(id=9, bot=False),
            webhook_id=None,
            is_system=lambda: False,
            content=header + "\n" + quote,
            created_at=datetime.now(UTC),
            edited_at=None,
            jump_url="https://example.org",
        )
        archive(db, 1, 10, "backfill", 7, [msg])
        rid, _, _ = extraction.latest(db, 1, 7, str(key))
        provider.generate.return_value = (
            json.dumps(
                {
                    "title": title,
                    "date": "1952",
                    "countries": ["Canada", "Cuba"],
                    "evidence": [{"kind": "forecast", "quote": quote}],
                }
            ),
            {},
        )
        event = extraction.extract(msg.content)
        return save(*args, 10, rid, event), msg

    treaty, msg = propose(
        1,
        "Treaty",
        "Signed 18 March 1952",
        "The fifteen-year nickel agreement for $65 million shall enter into force on 1 June 1952.",
    )
    data = treaty.row.candidate
    assert (data["date"], data["effective_date"], data["duration"], data["status"]) == (
        "18 March 1952",
        "1 June 1952",
        "fifteen-year",
        "signed",
    )
    assert data["amounts"] == ["$65 million"]
    bulletin, _ = propose(
        2,
        "Bulletin",
        "Economic Bulletin | 25 March 1952",
        "Nickel investment has risen from $18 million to $63 million.",
    )
    assert bulletin.row.candidate["evidence"][0]["kind"] == "historical observation"
    assert bulletin.row.candidate["date"] == "25 March 1952"
    facility, _ = propose(
        3, "Facility", "12 April 1952", "The nickel plant is expected to employ 1,800 workers."
    )
    assert facility.row.candidate["evidence"][0]["kind"] == "forecast"
    items = records(*args)
    assert len(related(treaty, items)) == 2
    assert "Possible" in card(treaty, items).fields[-1].name
    assert not records(db, 2, [7]) and not records(db, 1, [])
    with pytest.raises(ValueError):
        decide(*args, 11, treaty.key, "correct", "quote 1", "made up")
    fixed = decide(*args, 11, treaty.key, "correct", "kind 1", "commitment")
    assert fixed.row.candidate["evidence"][0]["kind"] == "commitment"
    with pytest.raises(ValueError):
        decide(*args, 11, treaty.key, "approve")
    approved = decide(*args, 11, fixed.key, "approve")
    assert approved.row.state == "approved"
    with pytest.raises(ValueError):
        decide(*args, 11, approved.key, "reject")
    decide(*args, 11, facility.key, "reject")
    assert len(related(approved, records(*args))) == 1
    msg.edited_at = msg.created_at + timedelta(minutes=1)
    msg.content = "New text"
    archive(db, 1, 10, "backfill", 7, [msg])
    assert len(records(*args)) == 2
    with db() as s:
        assert s.query(Audit).filter_by(actor="discord:11").count() == 3
    interaction = NS(
        guild=NS(id=1, owner_id=10, text_channels=[]),
        guild_id=1,
        user=NS(id=11),
        channel_id=3,
        permissions=NS(manage_messages=False),
    )
    assert visible(Target(1, 2, 3), interaction) == []
    interaction.channel_id = 2
    assert visible(Target(1, 2, 3), interaction) == []
    interaction.channel_id = 4
    with pytest.raises(ValueError):
        visible(Target(1, 2, 3), interaction)


def test_mixed_forecasts(monkeypatch):
    import json

    provider = Mock()
    monkeypatch.setattr(extraction, "configured", lambda _: provider)
    quotes = [
        "Production is expected to grow 28%.",
        "Investment has risen from $18 million to $63 million.",
        "Cuba anticipates 4,200 jobs.",
    ]
    provider.generate.return_value = (
        json.dumps(
            {
                "title": "Bulletin",
                "date": "1952",
                "countries": ["Cuba"],
                "amounts": ["18 million", "63 million"],
                "evidence": [{"kind": "historical observation", "quote": q} for q in quotes],
            }
        ),
        {},
    )
    event = extraction.extract("25 March 1952\n" + "\n".join(quotes))
    assert [item.kind for item in event.evidence] == [
        "forecast",
        "historical observation",
        "forecast",
    ]
    assert event.amounts == ["28%", "$18 million", "$63 million"]


def test_event_key():
    from types import SimpleNamespace

    from cwp.event_review import find

    item = SimpleNamespace(key="ff665d79-b5a:1")
    assert find([item], " `FF665D79-B5A:1` ") is item
    with pytest.raises(ValueError):
        find([item], "ff665d79-b5a:2")


def test_treaty_terms(monkeypatch):
    import json

    provider = Mock()
    monkeypatch.setattr(extraction, "configured", lambda _: provider)
    quotes = [
        "Canada shall provide $65 million in development capital.",
        "Cuba shall retain 60% ownership.",
        "The agreement shall enter into force on 1 June 1952.",
    ]
    provider.generate.return_value = (
        json.dumps(
            {
                "title": "Pact",
                "countries": ["Canada", "Cuba"],
                "date": "1952",
                "evidence": [{"quote": q, "kind": "proposal"} for q in quotes],
            }
        ),
        {},
    )
    body = "**TREATY OF HAVANA**\nSigned 18 March 1952\n" + "\n".join(quotes)
    result = extraction.extract(body)
    assert result.title == "Treaty of Havana"
    assert [e.kind for e in result.evidence] == [
        "commitment",
        "commitment",
        "scheduled implementation",
    ]
    assert extraction.extract(body.replace("Signed", "Draft")).evidence[0].kind == "proposal"


def test_headlines():
    body = "The Cuban government has approved the construction of a new\nnickel processing facility in the Oriente Province, following talks."
    assert (
        extraction.headline(body, body[:90])
        == "Nickel Processing Facility Approved in Oriente Province"
    )
    body = "The Government of Canada formally recognizes the Republic of Cuba as a strategic economic partner in the Caribbean."
    assert (
        extraction.headline(body, body[:99])
        == "Canada Recognizes Cuba as a Strategic Economic Partner"
    )


def test_forum_and_offers():
    from types import SimpleNamespace as NS

    from cwp.event_review import related

    quotes = [
        "The United States has offered $30 million in financing.",
        "Financing remains subject to congressional approval.",
    ]
    proposal = extraction.Candidate(
        title="Offer",
        countries=["United States", "Canada"],
        date="1952",
        evidence=[extraction.Evidence(kind="commitment", quote=q) for q in quotes],
    )
    extraction.refine(proposal, " ".join(quotes))
    assert [e.kind for e in proposal.evidence] == ["conditional offer", "condition"]
    assert proposal.status == "proposed"

    def item(key, thread, body):
        return NS(
            key=key,
            row=NS(state="pending", candidate={"countries": ["Canada"]}),
            revision=NS(payload={"thread_id": thread, "body": body}),
        )

    a = item(1, 5, "Canadian industrial development financing")
    b = item(2, 5, "We welcome this initiative.")
    c = item(3, 6, "Canadian industrial development agreement")
    assert related(a, [b, c]) == [(100, b, ["same forum discussion"])]
