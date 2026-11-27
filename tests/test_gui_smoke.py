"""Smoke tests of the two windows with the SDL "dummy" video driver.

They check that the windows can be built, that input moves the state and that
nothing raises while drawing.  How the window looks on a real screen cannot be
checked here.
"""

import json

import pytest
import os
import subprocess
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

import match as match_mod  # noqa: E402
import rules  # noqa: E402
from agent_runner import KIND_TIMEOUT, DecisionOutcome  # noqa: E402
from gui import BAD, BoardView, GameWindow, HistoryPanel, GuiError, WINDOW_SIZE, event_color, load_font  # noqa: E402
from gui_replay import ReplayWindow, run_replay_gui, stat_rows  # noqa: E402
from helpers import FakeRunner, decision, fill  # noqa: E402
from recorder import RecordWriter  # noqa: E402
from replay import ReplayNavigator  # noqa: E402
from state import GameState  # noqa: E402


def key(*keys):
    event = pygame.event.Event(pygame.KEYDOWN, key=keys[0])
    return event


def press(window, code):
    window.handle(pygame.event.Event(pygame.KEYDOWN, key=code))


def click(window, point):
    window.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=point))


def make_match(script1, script2, config=None):
    match = match_mod.Match(config or match_mod.MatchConfig(max_no_progress=30), {1: FakeRunner(1, script1), 2: FakeRunner(2, script2)})
    return match


def make_record(tmp_path, name="game.json"):
    match = make_match(
        [decision((5, 3), (6, 0)), "D4", KIND_TIMEOUT, decision((4, 3), (6,1))],
        [decision((5, 3), (0, 0)), decision((4, 3), (0, 2)), fill(1)[0]],
    )
    path = str(tmp_path / name)
    writer = RecordWriter(path, {"rows": 7, "cols": 7}, {1: {"file": "a.py", "class": "A"}, 2: {"file": "b.py", "class": "B"}}, match_mod.initial_state_dict(match.state))
    assert writer.start()
    match.recorder = writer
    result = match.run()
    return path, match


@pytest.fixture
def window_factory():
    windows = []

    def make(window):
        windows.append(window)
        return window

    yield make
    for window in windows:
        try:
            window.close()
        except Exception:
            pass


# ------------------------------------------------------------------- board
def test_board_geometry_covers_the_area():
    view = BoardView(GameState.initial(7, 7), pygame.Rect(0, 0, 640, 720))
    assert view.cell > 20
    assert view.rect.right <= 640 and view.rect.bottom <= 720
    assert view.cell_at(view.cell_rect((2, 3)).center) == (2, 3)
    assert view.cell_at((0, 0)) is None  # outside the board
    assert view.cell_at((9999, 9999)) is None


def test_board_can_be_drawn(tmp_path):
    pygame.init()
    screen = pygame.display.set_mode(WINDOW_SIZE)
    view = BoardView(GameState.initial(7, 7), pygame.Rect(0, 0, 640, 720))
    fonts = {"label": load_font(15), "pawn": load_font(26)}
    view.draw(screen, GameState.initial(7, 7), fonts)
    pygame.image.save(screen, str(tmp_path / "board.png"))


def test_history_panel_follows_the_end_and_scrolls():
    panel = HistoryPanel(pygame.Rect(664, 150, 320, 230))  # 10 lines fit
    panel.set_lines([f"line {i}" for i in range(30)])
    assert panel.visible_count() == 10
    assert panel.follow and panel.first == 20
    panel.scroll(-5)
    assert panel.first == 15 and panel.follow is False
    panel.scroll(100)
    assert panel.first == 20 and panel.follow is True
    panel.scroll(-100)
    assert panel.first == 0
    panel.set_lines([f"line {i}" for i in range(31)])
    assert panel.first == 0  # not following: the new line does not jump the view
    panel.scroll(100)
    assert panel.first == 21


def test_event_colors():
    assert event_color("#1 P1: D1 -> D2 | Remove: A1") == (236, 239, 245)
    assert event_color("#2 P1: Invalid: malformed_action") == BAD
    assert event_color("#3 P1: Timeout") != (236, 239, 245)


# -------------------------------------------------------------- game window
def test_game_window_shows_the_game_and_the_result(tmp_path, window_factory):
    match = make_match(
        [decision((5, 3), (6, 0)), "D4", decision((4, 3), (6, 1))],
        [decision((5, 3), (0, 0)), decision((4, 3), (0, 2))],
    )
    window = window_factory(GameWindow(match, delay=0.0))
    window.pump()
    window.draw()
    assert window.status_lines() == ["Turn 1  |  Player 1 is thinking  (0.0 s left)"]
    assert window.lines == []

    match.run(on_update=window.on_event, on_tick=window.tick)
    assert window.render_errors == 0
    assert window.lines == [e.format() for e in match.events]
    assert match.result is not None
    assert window.status_lines() == [match.result.summary()]
    window.draw()
    pygame.image.save(window.screen, str(tmp_path / "game_end.png"))
    assert window.history.follow and window.history.first >= 0

    assert window.history.follow and window.history.lines == window.lines  # a short game needs no scrolling
    press(window, pygame.K_UP)
    assert window.history.first == 0
    press(window, pygame.K_PAGEDOWN)
    assert window.history.follow
    window.pump()

    press(window, pygame.K_ESCAPE)
    assert window.closing


def test_closing_the_window_while_an_agent_thinks_aborts_the_match(window_factory):
    match = make_match([decision((5, 3), (6, 0)), "D4"], [decision((5, 3), (0, 0))])
    window = window_factory(GameWindow(match, delay=0.0))
    ticks = []

    def runner_decide(agent_state, time_limit, on_tick=None):
        window.handle(pygame.event.Event(pygame.QUIT))  # the user closes the window
        if on_tick is not None and on_tick(1.0):
            ticks.append(True)
            return DecisionOutcome("aborted")  # what the real runner does
        return DecisionOutcome("decision", decision=decision((5, 3), (6, 0)))

    match.runners[1].decide = runner_decide
    result = match.run(on_update=window.on_event, on_tick=window.tick)
    assert ticks == [True]  # the tick asked for the abort
    assert result.reason == rules.REASON_ABORTED and result.turns == 0
    assert window.lines == []


def test_the_delay_pauses_after_every_turn(window_factory):
    match = make_match(
        [decision((5, 3), (6, 0)), decision((4, 3), (6, 1))],
        [decision((5, 3), (0, 0)), decision((4, 3), (0, 2))],
    )
    window = window_factory(GameWindow(match, delay=0.15))
    started = time.monotonic()
    match.run(on_update=window.on_event, on_tick=window.tick)
    elapsed = time.monotonic() - started
    assert len(match.events) == 4  # four applied turns, then the scripts run out
    assert elapsed >= 0.6  # 4 turns x 0.15 s, the moves do not rush by
    assert elapsed < 10
    assert not window.closing
    assert window.history.follow and len(window.lines) == 4


def test_closing_the_window_during_the_turn_pause_ends_it_at_once(window_factory):
    match = make_match(
        [decision((5, 3), (6, 0)), decision((4, 3), (6, 1))],
        [decision((5, 3), (0, 0)), decision((4, 3), (0, 2))],
    )
    window = window_factory(GameWindow(match, delay=30.0))
    pygame.event.post(pygame.event.Event(pygame.QUIT))  # the user closes during the pause
    started = time.monotonic()
    match.run(on_update=window.on_event, on_tick=window.tick)
    assert time.monotonic() - started < 5  # no pause waited out the 30 s
    assert window.closing
    assert len(window.lines) == 4  # the rest of the match ran on without pauses


def test_window_cannot_open_without_a_display(monkeypatch):
    def broken(*args, **kwargs):
        raise pygame.error("No display")

    with monkeypatch.context() as patched:
        patched.setattr(pygame.display, "set_mode", broken)
        with pytest.raises(GuiError, match="headless"):
            GameWindow(make_match([], []))
    pygame.quit()
    pygame.init()
    pygame.display.set_mode(WINDOW_SIZE)


# ------------------------------------------------------------- replay window
def test_replay_window_navigation(tmp_path, window_factory):
    path, _ = make_record(tmp_path)
    nav = ReplayNavigator(path)
    window = window_factory(ReplayWindow(nav, 0.0))
    window.draw()
    assert nav.index == 0 and window.history.lines == []
    assert window.playing is False

    press(window, pygame.K_RIGHT)
    assert nav.index == 1
    press(window, pygame.K_RIGHT)
    assert nav.index == 2 and len(window.history.lines) == 2
    press(window, pygame.K_LEFT)
    assert nav.index == 1
    press(window, pygame.K_HOME)
    assert nav.index == 0
    window.do("end")
    assert nav.at_end and not window.playing

    play_button, start_button, next_button = window.buttons[2], window.buttons[0], window.buttons[3]
    click(window, start_button.rect.center)
    assert nav.index == 0
    click(window, next_button.rect.center)
    assert nav.index == 1
    click(window, play_button.rect.center)
    assert window.playing
    window.advance(time.monotonic() + 10)
    assert nav.index == 2 and window.playing
    click(window, play_button.rect.center)
    assert not window.playing

    # playing stops by itself at the end of the record
    window.do("end")
    window.do("prev")
    window.do("play")
    window.last_step = -1e9
    for _ in range(100):
        window.advance(1e9)
    assert nav.at_end and not window.playing
    window.draw()
    pygame.image.save(window.screen, str(tmp_path / "replay_end.png"))
    assert nav.index == nav.total
    assert window.history.first + window.history.visible_count() >= len(window.history.lines)

    press(window, pygame.K_ESCAPE)
    assert window.closing


def test_invalid_event_details_are_shown(tmp_path, window_factory):
    path, _ = make_record(tmp_path)
    nav = ReplayNavigator(path)
    window = window_factory(ReplayWindow(nav, 0.5))
    nav.go_to(3)  # P1's malformed decision "D4"
    window.draw()
    lines = window.detail_lines()
    assert lines[0].startswith("Turn 3 of")
    assert "Error code: malformed_action" in lines
    assert "'D4'" in " ".join(lines)


def test_timeout_and_error_details_are_shown(tmp_path, window_factory):
    path, _ = make_record(tmp_path)
    nav = ReplayNavigator(path)
    window = window_factory(ReplayWindow(nav, 0.5))
    nav.go_to(5)  # P1's timeout
    assert any("no decision" in line for line in window.detail_lines())
    nav.go_to(2)
    lines = window.detail_lines()
    assert "Move applied" in lines[1]


def test_replay_window_at_the_end_shows_the_statistics(tmp_path, window_factory):
    path, _ = make_record(tmp_path)
    nav = ReplayNavigator(path)
    window = window_factory(ReplayWindow(nav, 0.5))
    window.do("end")
    window.draw()
    assert nav.at_end and nav.result is not None
    rows = stat_rows(nav.stats)
    assert rows[0][0] == "Total turns" and rows[-1][0] == "Status"
    assert rows[1][1] >= 1


def test_play_at_the_end_starts_again(tmp_path, window_factory):
    path, _ = make_record(tmp_path)
    nav = ReplayNavigator(path)
    window = window_factory(ReplayWindow(nav, 0.0))
    window.do("end")
    window.do("play")
    assert nav.index == 0 and window.playing


def test_stat_rows_of_an_incomplete_record():
    assert stat_rows(None) == []
    assert stat_rows({}) == []


def test_run_replay_gui_returns_zero(tmp_path, monkeypatch, window_factory):
    path, _ = make_record(tmp_path)
    nav = ReplayNavigator(path)
    window_factory(ReplayWindow(nav, 0.0))  # a window already exists; the runner creates its own
    monkeypatch.setattr(ReplayWindow, "frame", lambda self: self.handle(pygame.event.Event(pygame.QUIT)))
    assert run_replay_gui(nav, 0.0) == 0


def test_game_window_drawing_error_is_reported_not_raised(window_factory, capsys):
    match = make_match([], [])
    window = window_factory(GameWindow(match))
    window.screen = None  # makes every draw call fail
    window.draw()
    assert window.render_errors == 1
    assert "Could not draw" in capsys.readouterr().err
    for _ in range(10):
        window.draw()
    assert window.render_errors == 11
    assert capsys.readouterr().err.count("Could not draw") == 2  # reported at most three times
