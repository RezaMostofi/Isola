"""Replay viewer (pygame): step through a saved record, no agent runs.

Controls: ``|< Start``, ``< Prev``, ``Play/Pause`` (Space), ``Next >`` and
``End >|`` on the buttons or with Home / Left / Space / Right / End on the
keyboard.  The board is rebuilt by ``replay``; this module only draws it.
"""

from __future__ import annotations

import time

import pygame

import match as match_mod
import rules
from gui import (
    BAD,
    BG,
    BOARD_AREA,
    DIM,
    ERROR,
    LINE_HEIGHT,
    PANEL_WIDTH,
    PANEL_X,
    TEXT,
    GOOD,
    WINDOW_SIZE,
    BoardView,
    GuiError,
    HistoryPanel,
    event_color,
    load_font,
    open_window,
    wrap,
)
from replay import ReplayNavigator

BAR_HEIGHT = 64
TOP = pygame.Rect(0, 0, WINDOW_SIZE[0], BAR_HEIGHT)
BUTTON_STYLE_OFF = (58, 64, 78)
BUTTON_STYLE_ON = (86, 140, 230)


class Button:
    def __init__(self, rect: pygame.Rect, label: str, key: str):
        self.rect = rect
        self.label = label
        self.key = key
        self.hovered = False

    def draw(self, surface, font, active: bool = False) -> None:
        color = BUTTON_STYLE_ON if (active or self.hovered) else BUTTON_STYLE_OFF
        pygame.draw.rect(surface, color, self.rect, border_radius=8)
        text = font.render(self.label, True, TEXT)
        surface.blit(text, text.get_rect(center=self.rect.center))


class ReplayWindow:
    def __init__(self, navigator: ReplayNavigator, delay: float):
        self.nav = navigator
        self.delay = max(0.0, float(delay))
        self.screen = open_window(f"Isola replay - {navigator.path or ''}")
        self.fonts = {"text": load_font(17, mono=True), "table": load_font(16, mono=True), "label": load_font(16), "pawn": load_font(26), "title": load_font(20)}
        self.view = BoardView(navigator.step(0).state, pygame.Rect(0, BAR_HEIGHT, BOARD_AREA.w, BOARD_AREA.h - BAR_HEIGHT))
        self.history = HistoryPanel(pygame.Rect(PANEL_X, 190, PANEL_WIDTH, WINDOW_SIZE[1] - 190 - 16))
        self.buttons = self._make_buttons()
        self.playing = False
        self.last_step = time.monotonic()
        self.closing = False

    def _make_buttons(self) -> list:
        width, height, gap, x = 108, 38, 10, 16
        specs = [
            ("|< Start", "start"),
            ("< Prev", "prev"),
            ("Play/Pause", "play"),
            ("Next >", "next"),
            ("End >|", "end"),
        ]
        return [Button(pygame.Rect(x + i * (width + gap), 13, width, height), label, key) for i, (label, key) in enumerate(specs)]

    # --- interaction ------------------------------------------------------
    def handle(self, event) -> None:
        if event.type == pygame.QUIT:
            self.closing = True
        elif event.type == pygame.KEYDOWN:
            keymap = {
                pygame.K_SPACE: "play", pygame.K_LEFT: "prev", pygame.K_RIGHT: "next",
                pygame.K_HOME: "start", pygame.K_END: "end", pygame.K_ESCAPE: "close",
            }
            action = keymap.get(event.key)
            if action:
                self.do(action)
            elif event.key == pygame.K_UP:
                self.history.scroll(-3)
            elif event.key == pygame.K_DOWN:
                self.history.scroll(3)
        elif event.type == pygame.MOUSEWHEEL:
            self.history.scroll(-event.y * 2)
        elif event.type == pygame.MOUSEMOTION:
            for button in self.buttons:
                button.hovered = button.rect.collidepoint(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for button in self.buttons:
                if button.rect.collidepoint(event.pos):
                    self.do(button.key)

    def do(self, action: str) -> None:
        try:
            self._do(action)
        finally:
            self.history.set_lines(self.nav.history_lines())

    def _do(self, action: str) -> None:
        if action == "close":
            self.closing = True
        elif action == "play":
            if self.nav.at_end:
                self.nav.to_start()
            self.playing = not self.playing
        elif action == "start":
            self.playing = False
            self.nav.to_start()
        elif action == "end":
            self.playing = False
            self.nav.to_end()
        elif action == "prev":
            self.playing = False
            self.nav.previous()
        elif action == "next":
            self.playing = False
            self.nav.next()

    def advance(self, now: float) -> None:
        """Move one step forward while playing (called from the frame loop)."""
        if self.playing and now - self.last_step >= self.delay:
            self.nav.next()
            self.last_step = now
            self.history.set_lines(self.nav.history_lines())
            if self.nav.at_end:
                self.playing = False

    # --- drawing ----------------------------------------------------------
    def detail_lines(self) -> list:
        step = self.nav.step()
        event = step.event
        if event is None:
            lines = [f"Position 0 of {self.nav.total}: initial position."]
        else:
            lines = [f"Turn {step.index} of {self.nav.total}: {event.format()}"]
            if event.type == rules.EVENT_MOVE:
                lines.append(f"Move applied: {event.frm} -> {event.to}, removed {event.remove}")
            else:
                error = event.error or {}
                lines.append(f"Action: turn burned (board unchanged)")
                if event.type == rules.EVENT_INVALID_MOVE:
                    lines.append(f"Error code: {error.get('code')}")
                    lines.append(str(error.get("message", "")))
                    lines.append(f"Agent decision (its own frame): {event.raw_decision!r}")
                elif event.type == rules.EVENT_TIMEOUT:
                    lines.append(str(error.get("message", "")))
                else:
                    lines.append(f"{error.get('error_type')}: {error.get('message', '')}")
        return lines

    def draw(self) -> None:
        surface = self.screen
        surface.fill(BG)
        state = self.nav.step().state
        last = self.nav.step().event
        self.view.draw(surface, state, self.fonts, last, None, 0.0)
        pygame.draw.rect(surface, (36, 40, 50), TOP)
        for button in self.buttons:
            button.draw(surface, self.fonts["label"], active=(button.key == "play" and self.playing))
        hint = "Space: play/pause   <-/->: step   Home/End: first/last   Esc: close"
        surface.blit(self.fonts["label"].render(hint, True, DIM), (self.buttons[-1].rect.right + 40, 24))
        y = BAR_HEIGHT + 10
        surface.blit(self.fonts["title"].render("Replay", True, TEXT), (PANEL_X, y))
        y += LINE_HEIGHT + 6
        for line in self.nav.description():
            for piece in wrap(line, self.fonts["text"], PANEL_WIDTH):
                surface.blit(self.fonts["text"].render(piece, True, DIM), (PANEL_X, y))
                y += LINE_HEIGHT
        y += 8
        for line in self.detail_lines():
            color = BAD if self.nav.step().event and self.nav.step().event.type == rules.EVENT_INVALID_MOVE else TEXT
            if self.nav.step().event and self.nav.step().event.type in (rules.EVENT_TIMEOUT, rules.EVENT_AGENT_ERROR):
                color = ERROR
            for piece in wrap(line, self.fonts["text"], PANEL_WIDTH):
                surface.blit(self.fonts["text"].render(piece, True, color), (PANEL_X, y))
                y += LINE_HEIGHT
        if self.nav.at_end and self.nav.result is not None:
            y += 8
            surface.blit(self.fonts["text"].render("Final statistics", True, GOOD), (PANEL_X, y))
            y += LINE_HEIGHT
            for line in match_mod.format_stat_table(stat_rows(self.nav.stats)):
                surface.blit(self.fonts["table"].render(line.rstrip(), True, TEXT), (PANEL_X, y))
                y += LINE_HEIGHT
        surface.blit(self.fonts["text"].render("History up to this position", True, DIM), (PANEL_X, y + 8))
        self.history.area.y = y + 8 + LINE_HEIGHT
        self.history.area.h = WINDOW_SIZE[1] - self.history.area.y - 16
        self.history.set_lines(self.nav.history_lines())
        self.history.draw(surface, self.fonts["text"], event_color)
        pygame.display.flip()

    def frame(self) -> None:
        clock = pygame.time.Clock()
        while not self.closing:
            for event in pygame.event.get():
                self.handle(event)
            self.advance(time.monotonic())
            self.draw()
            clock.tick(60)

    def close(self) -> None:
        pygame.quit()


def stat_rows(stats) -> list:
    """The recorded stats as (label, p1, p2) rows; empty when the record has none."""
    if not stats:
        return []
    one, two = stats.get("1", {}), stats.get("2", {})
    codes = sorted(set(one.get("invalid_by_type", {})) | set(two.get("invalid_by_type", {})))
    rows = [
        ("Total turns", one.get("turns_total"), two.get("turns_total")),
        ("Valid moves", one.get("valid_moves"), two.get("valid_moves")),
        ("Invalid moves", one.get("invalid_moves"), two.get("invalid_moves")),
        ("Timeouts", one.get("timeouts"), two.get("timeouts")),
        ("Agent errors", one.get("agent_errors"), two.get("agent_errors")),
    ]
    for code in codes:
        rows.append((f"  {code}", one.get("invalid_by_type", {}).get(code, 0), two.get("invalid_by_type", {}).get(code, 0)))
    rows.append(("Status", one.get("status"), two.get("status")))
    return rows


def run_replay_gui(navigator: ReplayNavigator, delay: float) -> int:
    window = ReplayWindow(navigator, delay)
    try:
        window.frame()
    finally:
        window.close()
    return 0
