"""The graphical mode (pygame): board, history panel and final statistics.

The window is only a view.  Everything that decides the game lives in
``match`` and ``rules``; this module draws the state of the match and lets
the user close the window at any time (the match is then aborted).
"""

from __future__ import annotations

import sys
import time
from typing import Optional

import pygame

import coords
import match as match_mod
from state import GameState

WINDOW_SIZE = (1120, 720)
BOARD_AREA = pygame.Rect(0, 0, 640, 720)
PANEL_X = 664
PANEL_WIDTH = WINDOW_SIZE[0] - PANEL_X - 16

BG = (24, 26, 32)
CELL = (198, 204, 214)
CELL_EDGE = (128, 134, 146)
GRID_LINE = (118, 124, 136)
REMOVED_GRID = (70, 74, 84)
REMOVED = (48, 52, 62)
LAST_MOVE = (90, 200, 110)
LAST_REMOVE = (240, 150, 50)
P_COLORS = {1: (205, 62, 58), 2: (56, 112, 224)}
PAWN_TEXT = (255, 255, 255)
WAITING = (255, 214, 80)
TEXT = (236, 239, 245)
DIM = (150, 158, 172)
BAD = (240, 140, 70)
ERROR = (240, 90, 90)
GOOD = (120, 210, 140)

HISTORY_FONT = 17
LINE_HEIGHT = 23


class GuiError(Exception):
    """No window could be opened (no display, no pygame driver...)."""


# ------------------------------------------------------------------ helpers
def open_window(title: str):
    try:
        pygame.init()
        screen = pygame.display.set_mode(WINDOW_SIZE)
    except pygame.error as exc:
        raise GuiError(f"Could not open a window: {exc}. Use --headless to run without a window.") from exc
    pygame.display.set_caption(title)
    return screen


def load_font(size: int, mono: bool = False):
    name = "consolas,monospace" if mono else "segoeui,arial"
    try:
        return pygame.font.SysFont(name, size)
    except Exception:
        return pygame.font.Font(None, size)


def wrap(text: str, font, width: int) -> list:
    words, lines, current = text.split(" "), [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and font.size(candidate)[0] > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


class BoardView:
    """Geometry and drawing of one board inside a rectangular area."""

    def __init__(self, state: GameState, area: pygame.Rect):
        self.rows, self.cols = state.rows, state.cols
        pad = 40
        self.cell = max(6, int(min((area.w - 2 * pad) / self.cols, (area.h - 2 * pad) / self.rows)))
        width, height = self.cell * self.cols, self.cell * self.rows
        self.area = area
        self.rect = pygame.Rect(area.x + (area.w - width) // 2, area.y + (area.h - height) // 2 + 8, width, height)

    def cell_rect(self, pos) -> pygame.Rect:
        return pygame.Rect(self.rect.x + pos[1] * self.cell, self.rect.y + pos[0] * self.cell, self.cell, self.cell)

    def cell_at(self, point):
        """The (row, col) of the cell under a screen point, or None."""
        if not self.rect.collidepoint(point):
            return None
        c = (point[0] - self.rect.x) // self.cell
        r = (point[1] - self.rect.y) // self.cell
        return (r, c) if 0 <= r < self.rows and 0 <= c < self.cols else None

    def draw(self, surface, state: GameState, fonts, last: Optional[match_mod.TurnEvent] = None,
             waiting: Optional[int] = None, pulse: float = 0.0) -> None:
        last_to = last_remove = None
        if last is not None and last.type == "move":
            last_to = coords.from_notation(state.rows, last.to, state.cols)
            last_remove = coords.from_notation(state.rows, last.remove, state.cols)
        pygame.draw.rect(surface, CELL, self.rect)
        for r in range(self.rows):
            for c in range(self.cols):
                if not state.cells[r][c]:
                    color = (128, 78, 34) if (r, c) == last_remove else REMOVED
                    pygame.draw.rect(surface, color, self.cell_rect((r, c)))
        for r in range(self.rows + 1):
            y = self.rect.y + r * self.cell
            pygame.draw.line(surface, GRID_LINE, (self.rect.left, y), (self.rect.right - 1, y))
        for c in range(self.cols + 1):
            x = self.rect.x + c * self.cell
            pygame.draw.line(surface, GRID_LINE, (x, self.rect.top), (x, self.rect.bottom - 1))
        pygame.draw.rect(surface, CELL_EDGE, self.rect, width=2)
        if last_to is not None:
            pygame.draw.rect(surface, LAST_MOVE, self.cell_rect(last_to).inflate(-6, -6), width=3, border_radius=4)

        for player in (1, 2):
            self.draw_pawn(surface, state.pos(player), player, fonts["pawn"], active=(player == waiting), pulse=pulse)
        self.draw_labels(surface, fonts["label"])

    def draw_pawn(self, surface, pos, player: int, font, active: bool, pulse: float) -> None:
        rect = self.cell_rect(pos)
        center = (rect.centerx, rect.centery)
        radius = int(self.cell * 0.34)
        if active:
            glow = int(radius + 5 + 3 * pulse)
            pygame.draw.circle(surface, WAITING, center, glow + 2, width=3)
        pygame.draw.circle(surface, (0, 0, 0), (center[0] + 2, center[1] + 3), radius)  # shadow
        pygame.draw.circle(surface, P_COLORS[player], center, radius)
        pygame.draw.circle(surface, (255, 255, 255), center, radius, width=2)
        text = font.render(str(player), True, PAWN_TEXT)
        surface.blit(text, text.get_rect(center=center))

    def draw_labels(self, surface, font) -> None:
        for c in range(self.cols):
            text = font.render(coords.column_label(c), True, DIM)
            rect = self.cell_rect((0, c))
            surface.blit(text, text.get_rect(midtop=(rect.centerx, self.rect.bottom + 4)))
        for r in range(self.rows):
            text = font.render(coords.row_label(self.rows, r), True, DIM)
            rect = self.cell_rect((r, 0))
            surface.blit(text, text.get_rect(midright=(self.rect.left - 6, rect.centery)))


class HistoryPanel:
    """A scrollable list of text lines that follows the end until the user scrolls up."""

    def __init__(self, area: pygame.Rect):
        self.area = area
        self.first = 0  # index of the first visible line
        self.follow = True
        self.lines = []

    def set_lines(self, lines: list) -> None:
        self.lines = list(lines)
        if self.follow:
            self.first = max(0, len(self.lines) - self.visible_count())

    def visible_count(self) -> int:
        return max(1, self.area.h // LINE_HEIGHT)

    def scroll(self, delta: int) -> None:
        self.first = max(0, min(self.first + delta, max(0, len(self.lines) - self.visible_count())))
        self.follow = self.first >= len(self.lines) - self.visible_count()

    def draw(self, surface, font, color_of=lambda line: TEXT) -> None:
        count = self.visible_count()
        for slot, line in enumerate(self.lines[self.first:self.first + count]):
            text = font.render(line, True, color_of(line))
            surface.blit(text, (self.area.x, self.area.y + slot * LINE_HEIGHT))
        if self.first > 0:
            surface.blit(font.render("^ more", True, DIM), (self.area.right - 60, self.area.y))
        if self.first + count < len(self.lines):
            surface.blit(font.render("v more", True, DIM), (self.area.right - 60, self.area.bottom - LINE_HEIGHT))


def event_color(line: str) -> tuple:
    if "Invalid:" in line:
        return BAD
    if "Timeout" in line or "Agent error" in line or "Agent crashed" in line:
        return ERROR
    return TEXT


# -------------------------------------------------------------- game window
class GameWindow:
    def __init__(self, match, title: str = "Isola", delay: float = 1.0):
        self.match = match
        self.delay = max(0.0, float(delay))  # seconds a finished turn stays on the screen
        self.screen = open_window(title)
        self.fonts = {
            "label": load_font(15),
            "pawn": load_font(max(14, 28)),
            "text": load_font(HISTORY_FONT, mono=True),
            "table": load_font(16, mono=True),
            "title": load_font(22),
            "status": load_font(18),
        }
        self.view = BoardView(match.state, BOARD_AREA)
        self.history = HistoryPanel(pygame.Rect(PANEL_X, 150, PANEL_WIDTH, WINDOW_SIZE[1] - 150 - 16))
        self.lines = []
        self.last_event = None
        self.waiting = match.state.turn  # the player the match is waiting for
        self.remaining = 0.0
        self.closing = False
        self.render_errors = 0

    # --- callbacks used by the match -------------------------------------
    def on_event(self, event) -> None:
        self.lines.append(event.format())
        self.last_event = event
        self.history.set_lines(self.lines)
        if self.delay > 0:
            self.pause(self.delay)

    def pause(self, seconds: float) -> None:
        """Hold the finished turn on the screen; the window stays responsive."""
        clock = pygame.time.Clock()
        end = time.monotonic() + seconds
        while not self.closing and time.monotonic() < end:
            self.pump()
            self.draw()
            clock.tick(30)

    def tick(self, remaining: float) -> bool:
        """Called about every 50 ms while an agent thinks.  True asks to abort the match."""
        self.remaining = remaining
        self.waiting = self.match.state.turn
        self.pump()
        self.draw()
        return self.closing

    # --- events -----------------------------------------------------------
    def pump(self) -> None:
        for event in pygame.event.get():
            self.handle(event)

    def handle(self, event) -> None:
        if event.type == pygame.QUIT:
            self.closing = True
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.closing = True
            elif event.key in (pygame.K_UP, pygame.K_PAGEUP):
                self.history.scroll(-3 if event.key == pygame.K_UP else -self.history.visible_count())
            elif event.key in (pygame.K_DOWN, pygame.K_PAGEDOWN):
                self.history.scroll(3 if event.key == pygame.K_DOWN else self.history.visible_count())
        elif event.type == pygame.MOUSEWHEEL:
            self.history.scroll(-event.y * 2)

    # --- drawing ----------------------------------------------------------
    def status_lines(self) -> list:
        state = self.match.state
        if self.match.result is not None:
            return [self.match.result.summary()]
        who = f"Player {state.turn}"
        if self.waiting == state.turn:
            who += f" is thinking  ({self.remaining:.1f} s left)"
        turn = len(self.match.events) + 1
        return [f"Turn {turn}  |  {who}"]

    def draw(self) -> None:
        try:
            self._draw()
        except Exception as exc:  # a broken frame must not stop the match
            self.render_errors += 1
            if self.render_errors <= 3:
                print(f"[gui] Could not draw the window: {exc!r}", file=sys.stderr, flush=True)

    def _draw(self) -> None:
        surface = self.screen
        surface.fill(BG)
        pulse = 0.5 + 0.5 * (time.monotonic() % 1.0)
        finished = self.match.result is not None
        self.view.draw(surface, self.match.state, self.fonts, self.last_event, None if finished else self.waiting, pulse)
        y = 16
        surface.blit(self.fonts["title"].render("Isola", True, TEXT), (PANEL_X, y))
        y += 34
        for line in self.wrap_status(self.status_lines()):
            color = GOOD if finished and "wins" in line else (BAD if finished else TEXT)
            surface.blit(self.fonts["status"].render(line, True, color), (PANEL_X, y))
            y += LINE_HEIGHT
        y += 6
        if finished:
            surface.blit(self.fonts["text"].render("Final statistics", True, DIM), (PANEL_X, y))
            y += LINE_HEIGHT
            for line in match_mod.format_stat_table(self.match.result.stat_table()):
                surface.blit(self.fonts["table"].render(line.rstrip(), True, TEXT), (PANEL_X, y))
                y += LINE_HEIGHT
            y += 8
        else:
            agents = self.match.runners
            for player in (1, 2):
                name = getattr(agents.get(player), "name", "?")
                surface.blit(self.fonts["text"].render(f"P{player}  {name}", True, P_COLORS[player]), (PANEL_X, y))
                y += LINE_HEIGHT
            y += 4
        self.history.area.y = y + LINE_HEIGHT
        self.history.area.h = WINDOW_SIZE[1] - self.history.area.y - 16
        self.history.set_lines(self.lines)
        surface.blit(self.fonts["text"].render("History (scroll: wheel / arrows)", True, DIM), (PANEL_X, y))
        self.history.draw(surface, self.fonts["text"], event_color)
        pygame.display.flip()

    def wrap_status(self, lines: list) -> list:
        wrapped = []
        for line in lines:
            wrapped.extend(wrap(line, self.fonts["status"], PANEL_WIDTH))
        return wrapped

    # --- after the game ---------------------------------------------------
    def show_final(self) -> None:
        """Keep the result on the screen until the window is closed."""
        self.waiting = None
        clock = pygame.time.Clock()
        while not self.closing:
            self.pump()
            self.draw()
            clock.tick(30)

    def close(self) -> None:
        pygame.quit()


def run_gui(match, delay: float = 1.0) -> None:
    """Play ``match`` with a window.  Returns when the window is closed."""
    window = GameWindow(match, delay=delay)
    try:
        match.run(on_update=window.on_event, on_tick=window.tick)
        window.show_final()
    finally:
        window.close()
