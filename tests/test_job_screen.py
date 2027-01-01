from test_belt_screen import ReloadRunner, app_reading, reload, screen_lines

from syntropy.job_screen import JobScreen

KEYS = "u reload · esc back"


def job_view(stage, *roles):
    job = {"stage": stage, "phase": "running", "last_error": None, "history": []}
    runs = [{"role": role, "status": "running", "cost_usd": None} for role in roles]
    return {"job": job, "runs": runs}


async def open_job(app, pilot):
    app.push_screen(JobScreen(app.client, 231, "CON-150"))
    await pilot.pause()
    await pilot.pause()


async def test_u_shows_the_new_stage_and_runs_and_the_key_line_names_it():
    runner = ReloadRunner(
        job_view("implement", "implementer"), job_view("review", "implementer", "reviewer")
    )
    app = app_reading(runner)
    async with app.run_test() as pilot:
        await open_job(app, pilot)
        assert screen_lines(app)[-1] == KEYS
        await reload(pilot)
        assert runner.calls == [["conveyor", "job", "231", "--json"]] * 2
        lines = screen_lines(app)
        assert "Stage: review" in lines
        assert "reviewer · running · no cost" in lines
