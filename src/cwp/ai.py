"""Opt-in AI operations. Only the application assigns evidence and changes drafts."""

import json
import re
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from cwp.demo import REGIONS
from cwp.evidence import Fact, lookup, resolve
from cwp.models import AIRun, Period
from cwp.providers import Provider, ProviderError, request
from cwp.reports import content, editions, eligible, log, save, validate


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Passage(Strict):
    id: str
    text: str


class Writing(Strict):
    passages: list[Passage]


class Verdict(Strict):
    id: str
    supported: bool


class Review(Strict):
    verdicts: list[Verdict]


class Candidate(Strict):
    title: str
    countries: list[str]
    category: str
    status: str
    excerpt: str


def digest(data):
    return sha256(data.encode()).hexdigest()


def call(s, sid, provider: Provider, task, payload, schema, refs):
    prompt = Path(__file__).with_name("prompts").joinpath(task + ".txt").read_text(encoding="utf8")
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    if len(data.encode()) > 64000:
        raise ProviderError("Input too large. Choose one smaller section.")
    key = digest(
        json.dumps(
            [provider.name, provider.model, task, prompt, data, schema.model_json_schema(), refs],
            sort_keys=True,
        )
    )
    cached = lookup(s, AIRun, sid, cache_key=key)
    if cached:
        return schema.model_validate(cached.result), cached.id
    answer, usage = request(provider, prompt, data, schema)
    run = AIRun(
        season_id=sid,
        provider=provider.name,
        model=provider.model,
        task=task,
        prompt_hash=digest(prompt),
        cache_key=key,
        dependencies=refs,
        result=answer.model_dump(),
        usage=usage,
    )
    s.add(run)
    s.flush()
    return answer, run.id


def extract(s, sid, provider, ref):
    rev, _, _ = resolve(s, sid, ref)
    body = rev.payload["body"]
    candidate, _ = call(
        s, sid, provider, "extract", {"source": body, "roster": sorted(REGIONS)}, Candidate, [ref]
    )
    if (
        not candidate.excerpt.strip()
        or candidate.excerpt not in body
        or not set(candidate.countries) <= REGIONS.keys()
        or candidate.status not in Fact.model_json_schema()["properties"]["status"]["enum"]
    ):
        raise ProviderError("Unusable extraction. Check the original source.")
    return candidate


def mapped(items, expected):
    result = {item.id: item for item in items}
    if len(result) != len(items) or result.keys() != expected.keys():
        raise ProviderError("Missing, repeated or invented evidence ID")
    return result


def draft(s, report, number, provider, section=None):
    sid = report.season_id
    current = editions(s, report)[0]
    if current.number != number or current.state != "draft":
        raise ProviderError("Select the latest draft with --number")
    p = s.get(Period, report.period_id)
    rows = eligible(s, sid, p, report.scope)
    validate(s, current, rows)
    by_key = {r["key"]: r for r in rows}
    sections = deepcopy(content(s, current))
    selected = {}
    items = {}
    for heading, lines in sections.items():
        if (section and section != heading) or heading in {
            "Chronology",
            "Chronological developments",
        }:
            continue
        for line in lines:
            ident = str(len(items) + 1)
            selected[ident] = line
            row = by_key[line["key"]]
            items[ident] = {
                "section": heading,
                "evidence": {
                    k: row[k]
                    for k in ("date", "countries", "status", "text", "title", "verification")
                },
            }
    if not items:
        raise ProviderError("No eligible prose for this selection")
    refs = [line["ref"] for line in selected.values()]
    writing, writer = call(
        s, sid, provider, "write", {"scope": report.scope, "items": items}, Writing, refs
    )
    passages = mapped(writing.passages, items)
    for ident, passage in passages.items():
        text = passage.text.strip()
        facts = items[ident]["evidence"]
        if (
            not text
            or len(text) > 800
            or re.search(r"https?://|www\.|[\[\]<>@\r\n]", text, re.IGNORECASE)
        ):
            raise ProviderError("Unsafe or empty passage")
        if set(re.findall(r"\d+(?:[.,]\d+)*", text)) - set(
            re.findall(r"\d+(?:[.,]\d+)*", facts["text"] + " " + facts["date"])
        ):
            raise ProviderError("Unsupported numeric detail")
        items[ident]["passage"] = text
    check, reviewer = call(s, sid, provider, "verify", items, Review, refs)
    if not all(v.supported for v in mapped(check.verdicts, items).values()):
        raise ProviderError("Verification flagged unsupported text. Original draft retained.")
    for ident, line in selected.items():
        line["text"] = items[ident]["passage"]
    result = save(s, report, rows, sections, provider.name)
    log(s, result, provider.name, "ai-check", f"{writer} / {reviewer}")
    return result
