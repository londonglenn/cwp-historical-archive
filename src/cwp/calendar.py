"""Calendar months are labels, never assumed event dates."""

from datetime import date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from cwp.models import Audit, Entry, Period, Rule, Season

Month = Annotated[str, Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")]
Day = timedelta(days=1)


def number(label):
    y, m = map(int, label.split("-"))
    return y * 12 + m - 1


def label(n):
    y, m = divmod(n, 12)
    if not 1000 <= y <= 9999:
        raise ValueError("Simulation month out of range")
    return f"{y:04}-{m + 1:02}"


def period(month):
    y, m = map(int, month.split("-"))
    return y, 1 if m <= 6 else 2


def bounds(year, half):
    if half not in (1, 2):
        raise ValueError("Invalid half")
    return (
        (date(year, 1, 1), date(year, 6, 30))
        if half == 1
        else (date(year, 7, 1), date(year, 12, 31))
    )


class HistoricalDate(BaseModel):
    year: int = Field(ge=1000, le=9999)
    month: int | None = None
    day: int | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.day is not None and self.month is None:
            raise ValueError("Day requires a month")
        date(
            self.year,
            self.month if self.month is not None else 1,
            self.day if self.day is not None else 1,
        )
        return self

    @property
    def precision(self):
        return "day" if self.day else "month" if self.month else "year"

    @property
    def half(self):
        return None if self.month is None else 1 if self.month <= 6 else 2


class Calendar(BaseModel):
    reference: date
    month: Month
    timezone: str = "America/Chicago"
    weekdays: set[Annotated[int, Field(ge=0, le=6)]] = {6}
    pauses: set[date] = set()
    corrections: dict[date, Month] = {}

    @model_validator(mode="after")
    def valid(self):
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown time zone") from exc
        if any(d < self.reference for d in self.corrections):
            raise ValueError("Corrections must start at or after reference")
        return self

    def paused(self, d):
        return d.weekday() in self.weekdays or d in self.pauses

    def local_day(self, instant: datetime):
        if instant.utcoffset() is None:
            raise ValueError("Timezone-aware timestamp required")
        return instant.astimezone(ZoneInfo(self.timezone)).date()

    def timeline(self, end):
        if end < self.reference:
            raise ValueError("Day precedes calendar reference")
        n = number(self.month)
        for offset in range((end - self.reference).days + 1):
            d = self.reference + offset * Day
            if d in self.corrections:
                n = number(self.corrections[d])
            elif offset and not self.paused(d):
                n += 1
            yield d, label(n), self.paused(d)

    def at(self, d):
        return list(self.timeline(d))[-1][1]


def latest(s, season_id):
    return s.scalar(select(Rule).where(Rule.season_id == season_id).order_by(Rule.version.desc()))


def configure(s, season: Season, calendar: Calendar, actor: str, reason: str):
    if not reason.strip() or not actor.strip():
        raise ValueError("Actor and reason required")
    if any(
        m < season.divergence.isoformat()[:7]
        for m in [calendar.month, *calendar.corrections.values()]
    ):
        raise ValueError("Calendar cannot predate season")
    old = latest(s, season.id)
    if old and Calendar.model_validate(old.config) == calendar:
        return old
    rule = Rule(
        season_id=season.id,
        version=old.version + 1 if old else 1,
        config=calendar.model_dump(mode="json"),
    )
    s.add(rule)
    s.flush()
    s.add(
        Audit(
            season_id=season.id,
            actor=actor,
            action="calendar.configure",
            details={
                "version": rule.version,
                "reason": reason,
                "previous": old.id if old else None,
                "rule": rule.id,
            },
        )
    )
    return rule


def record(s, rule, end):
    """Persist one rule's history and reserve each closed half once per season."""
    cal = Calendar.model_validate(rule.config)
    seen = set(s.scalars(select(Entry.real_day).where(Entry.rule_id == rule.id)))
    closed = set(
        s.execute(
            select(Period.year, Period.half).where(Period.season_id == rule.season_id)
        ).tuples()
    )
    previous = None
    for d, month, paused in cal.timeline(end):
        if d not in seen:
            s.add(
                Entry(
                    season_id=rule.season_id,
                    rule_id=rule.id,
                    real_day=d,
                    game_month=month,
                    paused=paused,
                )
            )
        current = number(month) // 6
        if previous is not None:
            for i in range(previous, current):
                key = (i // 2, i % 2 + 1)
                if key not in closed:
                    s.add(Period(season_id=rule.season_id, year=key[0], half=key[1], closed_on=d))
                    closed.add(key)
        previous = current
    s.flush()
