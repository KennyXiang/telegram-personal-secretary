from datetime import timedelta

from core import timeutil
from skills.fitness.skill import FitnessSkill
from tests.test_core import env, run, setup_skill  # noqa: F401


def test_plan_reminder_and_rest_day(env):
    _store, _n, sink, _l = env
    f = setup_skill(FitnessSkill(), env)
    today = timeutil.now().isoweekday()
    run(f.set_plan(today, "下肢B", "腿举 3×8–12\n提踵 3×10–20"))
    assert run(f.get_plan(today))["plan"]["name"] == "下肢B"
    assert len(run(f.get_plan())["week"]) == 7
    run(f.morning())
    assert "下肢B" in sink.sent[0][0] and "腿举" in sink.sent[0][0]
    run(f.set_plan(today, ""))                      # now a rest day
    run(f.morning())
    assert len(sink.sent) == 1                      # no message on rest days
    assert "error" in run(f.set_plan(8, "x"))


def test_log_workout_and_context(env):
    f = setup_skill(FitnessSkill(), env)
    run(f.set_plan(timeutil.now().isoweekday(), "上肢A", "平推胸 3×8–12"))
    assert "还没记录" in f.context()
    run(f.log_workout("partial", note="肩有点紧"))
    run(f.log_workout("done"))                      # same day overwrites
    h = run(f.fitness_history())
    assert len(h["workouts"]) == 1 and h["workouts"][0]["status"] == "done"
    assert "已记录完成" in f.context()
    assert "error" in run(f.log_workout("maybe"))


def test_body_weekly_average(env):
    f = setup_skill(FitnessSkill(), env)
    today = timeutil.now().date()
    for i, w in enumerate([71.0, 70.0, 70.5]):
        run(f.log_body(weight=w, day=(today - timedelta(days=i)).isoformat()))
    run(f.log_body(waist=80, day=today.isoformat()))  # waist only keeps the weight
    assert f.ctx.store.one("SELECT weight, waist FROM body_metrics WHERE day=?", (today.isoformat(),)) == \
        {"weight": 71.0, "waist": 80.0}
    assert sum(w["n"] for w in f.weekly_avg()) == 3
    assert "error" in run(f.log_body(weight=8.7))
    assert "error" in run(f.log_body())
    assert "已记录" in run(f.cmd_weight("70.2")) and run(f.cmd_weight("abc")).startswith("用法")
