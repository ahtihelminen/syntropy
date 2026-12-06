from test_chat import ScriptedAgent

from syntropy import read_arguments, swarm
from syntropy.app import SyntropyApp
from syntropy.intro import IntroScreen


async def test_the_intro_is_the_active_screen_at_start_and_a_key_opens_the_chat():
    app = SyntropyApp(ScriptedAgent(), intro=True)
    async with app.run_test() as pilot:
        assert isinstance(app.screen, IntroScreen)
        await pilot.press("x")
        await pilot.pause()
        assert not isinstance(app.screen, IntroScreen)
        assert app.screen is app.screen_stack[0]


async def test_the_chat_is_the_active_screen_at_start_without_the_intro():
    app = SyntropyApp(ScriptedAgent(), intro=False)
    async with app.run_test():
        assert not isinstance(app.screen, IntroScreen)


async def test_the_no_intro_flag_is_read():
    assert read_arguments(["--no-intro"]).no_intro
    assert not read_arguments([]).no_intro


async def test_the_chat_opens_by_itself_when_the_timer_reaches_the_last_frame():
    app = SyntropyApp(ScriptedAgent(), intro=True)
    async with app.run_test() as pilot:
        intro = app.screen
        assert isinstance(intro, IntroScreen)
        for _ in range(swarm.LAST_FRAME):
            intro.tick()
        assert isinstance(app.screen, IntroScreen)
        intro.tick()
        await pilot.pause()
        assert not isinstance(app.screen, IntroScreen)


async def test_the_chat_input_is_focused_after_the_intro_is_skipped():
    app = SyntropyApp(ScriptedAgent(), intro=True)
    async with app.run_test() as pilot:
        await pilot.press("x")
        await pilot.pause()
        assert app.focused is app.query_one("Input")


async def test_a_second_tick_or_key_after_the_intro_is_done_does_not_pop_the_chat():
    app = SyntropyApp(ScriptedAgent(), intro=True)
    async with app.run_test() as pilot:
        intro = app.screen
        assert isinstance(intro, IntroScreen)
        for _ in range(swarm.LAST_FRAME + 1):
            intro.tick()
        intro.tick()
        intro.on_key(type("Key", (), {"stop": lambda self: None})())
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert not isinstance(app.screen, IntroScreen)


async def test_the_intro_is_skipped_when_the_area_is_too_small_for_the_word():
    app = SyntropyApp(ScriptedAgent(), intro=True)
    async with app.run_test(size=(20, 4)) as pilot:
        await pilot.pause()
        assert not isinstance(app.screen, IntroScreen)
