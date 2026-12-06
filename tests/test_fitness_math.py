from datetime import date, datetime
from app.services import fitness_math as fm

def prof(**k):
    base = dict(sex='male', weight_kg=100.0, height_cm=180.0, birth_date=date(1986, 6, 1), activity_level='light', goal='lose_fat', goal_weight_kg=90.0, parq={})
    base.update(k); return base

def test_mifflin_st_jeor_matches_the_formula():
    b, how = fm.bmr('male', 100, 180, 40)
    assert how == 'Mifflin-St Jeor' and round(b) == 10*100 + 6.25*180 - 5*40 + 5
    b, _ = fm.bmr('female', 60, 165, 30)
    assert round(b) == round(10*60 + 6.25*165 - 150 - 161)

def test_katch_mcardle_with_body_fat():
    b, how = fm.bmr('male', 100, 180, 40, body_fat=25)
    assert how == 'Katch-McArdle' and round(b) == round(370 + 21.6 * 75)

def test_fat_loss_target_is_safe_and_explained():
    t = fm.targets(prof(), )
    assert t['tdee'] > t['target_kcal'] >= t['bmr']
    assert 300 <= t['deficit'] <= 750
    assert t['protein_g'] == round(1.76 * 90)
    assert 'lb a week' in t['explain']

def test_never_below_bmr_or_minimum():
    t = fm.targets(prof(sex='female', weight_kg=52, height_cm=150, activity_level='sedentary', goal_weight_kg=48))
    assert t['target_kcal'] >= max(t['bmr'], 1200)

def test_safety_answers_keep_the_deficit_smaller():
    risky = fm.targets(prof(weight_kg=140, parq={'0': True}))
    assert risky['deficit'] <= 500 and 'doctor' in risky['explain']

def test_kids_get_no_calorie_target():
    t = fm.targets(prof(birth_date=date(2016, 1, 1)), minor=True)
    assert t['target_kcal'] is None and t['protein_g'] is None and 'no calorie target' in t['explain']
    assert fm.is_minor(date(date.today().year - 10, 1, 1))

def test_missing_details_ask_for_them():
    assert fm.targets({'sex': 'male'})['bmr'] is None

def test_watch_average_beats_the_activity_guess():
    t = fm.targets(prof(goal='health'), avg_active_kcal=700)
    assert t['tdee'] == t['bmr'] + 700 and t['target_kcal'] == t['tdee']

def test_hands_and_workout_estimates():
    assert fm.hand_portions('male', 'lose_fat') == '🤚🤚 ✊✊ 🫳 👍👍'
    assert fm.hand_portions('female', 'gain_muscle') == '🤚 ✊ 🫳🫳 👍'
    assert round(fm.workout_kcal('running', 60, 80)) == round(8.8 * 80)
    assert fm.resting_so_far(1440, datetime(2026, 1, 1, 12, 0)) == 720
