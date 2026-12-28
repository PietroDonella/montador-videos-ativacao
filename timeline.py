"""Sorteio, sequência, transições e ajuste à duração do áudio."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from clips import ClipInfo


@dataclass
class TimelineClip:
    source: ClipInfo
    duration: float
    source_duration: float

    @property
    def cache_path(self):
        return self.source.cache_path or self.source.path

    @property
    def name(self) -> str:
        return self.source.name


@dataclass
class Timeline:
    clips: list[TimelineClip] = field(default_factory=list)
    transition: float = 2.0
    target_duration: float = 0.0

    @property
    def duration(self) -> float:
        return timeline_duration(self.clips, self.transition)


def timeline_duration(clips: list[TimelineClip], transition: float) -> float:
    if not clips:
        return 0.0
    total = clips[0].duration
    overlap = max(transition, 0.0)
    for clip in clips[1:]:
        total += clip.duration - overlap
    return total


def min_clip_duration(transition: float) -> float:
    if transition <= 0:
        return 0.4
    return transition + 0.25


class _Deck:
    def __init__(
        self,
        clips: list[ClipInfo],
        random_order: bool,
        no_repeat_consecutive: bool,
        rng: random.Random,
    ) -> None:
        self.clips = list(clips)
        self.random_order = random_order
        self.no_repeat_consecutive = no_repeat_consecutive
        self.rng = rng
        self.deck: list[ClipInfo] = []
        self.last: ClipInfo | None = None

    def draw(self) -> ClipInfo:
        if not self.deck:
            self._refill()
        clip = self.deck.pop(0)
        self.last = clip
        return clip

    def _refill(self) -> None:
        self.deck = list(self.clips)
        if self.random_order:
            self.rng.shuffle(self.deck)
        if (
            self.no_repeat_consecutive
            and self.last is not None
            and len(self.deck) > 1
            and _same_clip(self.deck[0], self.last)
        ):
            for index in range(1, len(self.deck)):
                if not _same_clip(self.deck[index], self.last):
                    self.deck[0], self.deck[index] = self.deck[index], self.deck[0]
                    break


def _same_clip(left: ClipInfo, right: ClipInfo) -> bool:
    left_key = str(left.cache_path or left.path)
    right_key = str(right.cache_path or right.path)
    return left_key == right_key


def usable_clips(clips: list[ClipInfo], transition: float) -> list[ClipInfo]:
    minimum = min_clip_duration(transition)
    return [clip for clip in clips if clip.duration + 1e-3 >= minimum]


def build_timeline(
    clips: list[ClipInfo],
    target_duration: float,
    transition: float = 2.0,
    random_order: bool = True,
    no_repeat_consecutive: bool = True,
    seed: int | None = None,
) -> Timeline:
    if target_duration <= 0:
        raise ValueError("A duração do áudio precisa ser maior que zero.")
    if not clips:
        raise ValueError("Não há clipes de fundo válidos para montar o vídeo.")

    transition = max(float(transition), 0.0)
    usable = usable_clips(clips, transition)
    if not usable:
        # Clipes curtos demais para a transição: reduz a transição para conseguir montar.
        shortest = min(clip.duration for clip in clips)
        transition = max(0.0, min(transition, max(shortest - 0.3, 0.0)))
        usable = usable_clips(clips, transition) or list(clips)

    if transition > 0 and target_duration <= transition + 0.2:
        transition = 0.0

    rng = random.Random(seed)
    deck = _Deck(usable, random_order, no_repeat_consecutive, rng)
    sequence: list[TimelineClip] = []

    safety = 0
    while timeline_duration(sequence, transition) + 1e-3 < target_duration:
        safety += 1
        if safety > 5000:
            raise RuntimeError("Não foi possível cobrir a duração do áudio com os clipes disponíveis.")
        chosen = deck.draw()
        sequence.append(
            TimelineClip(
                source=chosen,
                duration=chosen.duration,
                source_duration=chosen.duration,
            )
        )

    _fit_to_duration(sequence, target_duration, transition, deck)
    fitted = timeline_duration(sequence, transition)
    if abs(fitted - target_duration) > 0.08:
        # Último recurso: alonga ou corta o último clipe até bater a duração.
        _force_exact_duration(sequence, target_duration, transition)

    return Timeline(clips=sequence, transition=transition, target_duration=target_duration)


def _fit_to_duration(
    sequence: list[TimelineClip],
    target: float,
    transition: float,
    deck: _Deck,
) -> None:
    minimum = min_clip_duration(transition)
    guard = 0
    while sequence and guard < 200:
        guard += 1
        current = timeline_duration(sequence, transition)
        if abs(current - target) <= 0.04:
            return
        if current > target:
            excess = current - target
            last = sequence[-1]
            trimmed = last.duration - excess
            if len(sequence) == 1 or trimmed + 1e-3 >= minimum:
                last.duration = max(trimmed, 0.1)
                return
            sequence.pop()
            continue

        deficit = target - current
        last = sequence[-1]
        room = last.source_duration - last.duration
        if room > 0.02:
            last.duration += min(room, deficit)
            continue

        chosen = deck.draw()
        sequence.append(
            TimelineClip(
                source=chosen,
                duration=chosen.duration,
                source_duration=chosen.duration,
            )
        )


def _force_exact_duration(
    sequence: list[TimelineClip],
    target: float,
    transition: float,
) -> None:
    if not sequence:
        return
    current = timeline_duration(sequence, transition)
    delta = target - current
    last = sequence[-1]
    stretched = last.duration + delta
    last.duration = min(max(stretched, 0.1), last.source_duration)


def describe_timeline(timeline: Timeline) -> list[str]:
    lines = []
    for index, clip in enumerate(timeline.clips, start=1):
        lines.append(f"{index:02d}. {clip.name} ({clip.duration:.2f}s)")
    return lines
