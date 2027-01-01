import os
import re
import tempfile
import unittest

from sparky import kbdplace
from sparky.kbd import Keyboard, hand_min_size, pointing_tips
from sparky.kbdlayout import (HAND_MIN_SIZE, Action, Engine, HandGate, OneEuro, build_layout, hand_size, index_extended,
                              to_keyboard)


def centre(e, kid):
    k = e.by_id[kid]
    return k.x + k.w / 2, k.y + k.h / 2


def hold(e, point, seconds, start=0.0, fps=30):
    """Feed one fingertip standing at `point` for a while; collect every action."""
    out, t = [], start
    while t <= start + seconds:
        _, acts = e.update([point], t)
        out += acts
        t += 1 / fps
    return out, t


def glide(e, a, b, start, seconds=0.25, fps=30):
    """Move the fingertip from a to b in a straight line, as a real hand does."""
    out, t, n = [], start, max(1, int(seconds * fps))
    for i in range(1, n + 1):
        f = i / n
        _, acts = e.update([(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)], t)
        out += acts
        t += 1 / fps
    return out, t


class Layout(unittest.TestCase):
    def test_tiles_without_gaps_or_overlap(self):
        keys, aspect = build_layout()
        self.assertAlmostEqual(aspect, 3.0)
        self.assertAlmostEqual(sum(k.w * k.h for k in keys), 1.0)
        for k in keys:
            self.assertEqual([o.id for o in keys if o.contains(k.x + k.w / 2, k.y + k.h / 2)], [k.id])

    def test_every_printable_ascii_is_reachable(self):
        e = Engine()
        have = set()
        for k in e.keys:
            if k.kind == 'char':
                have |= {k.char, k.schar}
        have.add(' ')
        missing = [c for c in map(chr, range(32, 127)) if c not in have]
        self.assertEqual(missing, [])


class Dwell(unittest.TestCase):
    def test_types_after_the_dwell_and_not_before(self):
        e = Engine()
        acts, _ = hold(e, centre(e, 'k:q'), 0.6)
        self.assertEqual(acts, [])
        acts, _ = hold(e, centre(e, 'k:q'), 0.9)
        self.assertEqual([(a.kind, a.value) for a in acts], [('type', 'q')])

    def test_progress_runs_zero_to_one(self):
        e = Engine()
        frame, _ = e.update([centre(e, 'k:a')], 0.0)
        self.assertEqual(frame['tips'][0]['p'], 0.0)
        frame, _ = e.update([centre(e, 'k:a')], 0.35)
        self.assertAlmostEqual(frame['tips'][0]['p'], 0.5, delta=0.01)
        self.assertEqual(frame['tips'][0]['key'], 'k:a')

    def test_staying_on_a_letter_types_it_again_each_dwell(self):
        e = Engine()
        acts, _ = hold(e, centre(e, 'k:r'), 3.0)
        self.assertEqual([a.value for a in acts], ['r'] * 4)

    def test_staying_on_shift_or_enter_does_not_repeat(self):
        for kid in ('shiftL', 'caps', 'enter', 'done'):
            e = Engine()
            acts, _ = hold(e, centre(e, kid), 3.0)
            self.assertLessEqual(len(acts), 1, kid)
        e = Engine()
        hold(e, centre(e, 'shiftL'), 3.0)
        self.assertTrue(e.shift)            # pressed once, not toggled back off

    def test_double_letter_by_stepping_off_and_back(self):
        e = Engine()
        c = centre(e, 'k:l')
        acts, t = hold(e, c, 0.8)
        k = e.by_id['k:l']
        away = (c[0], c[1] - k.h * 1.5)
        _, t = glide(e, c, away, t)
        _, t = glide(e, away, c, t)
        acts2, _ = hold(e, c, 0.9, start=t)
        self.assertEqual(len(acts + acts2), 2)

    def test_moving_across_keys_types_nothing(self):
        e = Engine()
        acts = []
        for i, c in enumerate('qwertyuiop'):
            a, _ = hold(e, centre(e, f'k:{c}'), 0.2, start=i * 0.3)
            acts += a
        self.assertEqual(acts, [])

    def test_slack_keeps_the_countdown_at_the_edge(self):
        e = Engine()
        k = e.by_id['k:g']
        edge = (k.x + k.w * 0.5, k.y + k.h + 0.04 * k.h)        # a little below the key: inside the slack
        hold(e, centre(e, 'k:g'), 0.3)
        frame, _ = e.update([edge], 0.4)
        self.assertEqual(frame['tips'][0]['key'], 'k:g')

    def test_a_short_loss_of_the_hand_is_forgiven_a_long_one_is_not(self):
        e = Engine()
        c = centre(e, 'k:m')
        hold(e, c, 0.3)
        e.update([], 0.35)
        self.assertEqual(len(e.pointers), 1)
        e.update([], 1.0)
        self.assertEqual(len(e.pointers), 0)

    def test_two_hands_count_separately(self):
        e = Engine()
        a, b = centre(e, 'k:f'), centre(e, 'k:j')
        got, t = [], 0.0
        while t < 0.9:
            _, acts = e.update([a, b], t)
            got += [x.value for x in acts]
            t += 1 / 30
        self.assertEqual(sorted(got), ['f', 'j'])


class Modifiers(unittest.TestCase):
    def press(self, e, kid, t=0.0):
        _, t = hold(e, centre(e, kid), 0.8, start=t)
        _, t = hold(e, (0.5, 0.5), 0.2, start=t + 0.05)         # step away (middle of the keyboard)
        return t + 0.1

    def typed(self, e, ids):
        out, t, here = [], 0.0, (0.5, 0.5)
        for kid in ids:
            target = centre(e, kid)
            if target == here:                                  # a repeated key: step off it and back
                away = (here[0], here[1] - 0.3)
                _, t = glide(e, here, away, t)
                here = away
            acts, t = glide(e, here, target, t, 0.4)
            out += acts
            acts, t = hold(e, target, 0.9, start=t)
            out += acts
            here = target
        return [a.value for a in out]

    def test_shift_is_one_shot(self):
        e = Engine()
        self.assertEqual(self.typed(e, ['shiftL', 'k:a', 'k:a']), ['A', 'a'])

    def test_shift_gives_symbols_on_the_number_row(self):
        e = Engine()
        self.assertEqual(self.typed(e, ['shiftR', 'k:1', 'k:2']), ['!', '2'])

    def test_caps_locks_letters_only(self):
        e = Engine()
        self.assertEqual(self.typed(e, ['caps', 'k:a', 'k:1', 'k:b']), ['A', '1', 'B'])

    def test_shift_inverts_caps(self):
        e = Engine()
        self.assertEqual(self.typed(e, ['caps', 'shiftL', 'k:a', 'k:a']), ['a', 'A'])

    def test_enter_done_and_cancel_are_actions(self):
        e = Engine()
        out = []
        for kid in ('enter', 'done'):
            acts, _ = hold(e, centre(e, kid), 0.9)
            out += [(a.kind, a.value) for a in acts]
            e = Engine() if kid == 'enter' else e
        self.assertEqual(out, [('key', 'enter'), ('done', '')])

    def test_backspace_repeats_while_held(self):
        e = Engine()
        acts, _ = hold(e, centre(e, 'bksp'), 2.4)
        self.assertGreaterEqual(len(acts), 4)
        self.assertTrue(all(a.value == 'backspace' for a in acts))

    def test_the_frame_never_carries_what_was_typed(self):
        e = Engine()
        frame = None
        t = 0.0
        while t < 0.9:
            frame, _ = e.update([centre(e, 'k:z')], t)
            t += 1 / 30
        self.assertNotIn('"z"', str(frame).replace("'z'", '"z"').replace('k:z', ''))
        self.assertEqual(frame['typed'], 1)


class Peek(unittest.TestCase):
    def test_the_overlay_hears_a_character_only_when_asked_and_only_briefly(self):
        quiet = Keyboard(sim=True)
        quiet.act(Action('type', 'q'))
        self.assertIsNone(quiet.peeking(quiet.peeked[1] + 0.1))
        peeking = Keyboard(sim=True, peek=True)
        peeking.act(Action('type', 'q'))
        at = peeking.peeked[1]
        self.assertEqual(peeking.peeking(at + 0.3), 'q')
        self.assertIsNone(peeking.peeking(at + 1.2))


class Report(unittest.TestCase):
    """The sentence the brain gets back: how it ended, never what was typed."""

    def test_the_wording(self):
        from sparky.daemon import Sparky
        r = Sparky.kbd_result
        self.assertEqual(r(b'{"result": "done", "characters": 14, "enter": true}\n'), (True, 'done: 14 characters typed, Enter pressed'))
        self.assertEqual(r(b'{"result": "done", "characters": 3, "enter": false}'), (True, 'done: 3 characters typed, Enter not pressed'))
        self.assertFalse(r(b'{"result": "cancel", "characters": 2, "enter": false}')[0])
        self.assertIn('timed out', r(b'{"result": "timeout", "characters": 0, "enter": false}')[1])
        self.assertIn('failed', r(b'')[1])


class Camera(unittest.TestCase):
    def test_the_picture_is_mirrored(self):
        left_of_picture = to_keyboard(0.2, 0.4)
        right_of_picture = to_keyboard(0.8, 0.4)
        self.assertGreater(left_of_picture[0], right_of_picture[0])

    def test_a_hand_far_outside_the_region_is_ignored(self):
        self.assertIsNone(to_keyboard(0.5, 0.98))
        self.assertIsNotNone(to_keyboard(0.5, 0.4))


class Smoothing(unittest.TestCase):
    def test_jitter_is_damped_and_a_step_is_followed(self):
        f = OneEuro()
        out = [f(0.5 + (0.004 if i % 2 else -0.004), i / 30) for i in range(30)]
        self.assertLess(max(out[10:]) - min(out[10:]), 0.004)
        for i in range(30, 45):
            y = f(0.8, i / 30)
        self.assertAlmostEqual(y, 0.8, delta=0.03)


def hand(tip_y, pip_y=0.55, mcp_y=0.70):
    """A hand with the wrist at the bottom of the picture: landmarks 0 (wrist), 5, 6 and 8 matter."""
    lm = [(0.5, 0.9)] * 21
    lm[5], lm[6], lm[8] = (0.5, mcp_y), (0.5, pip_y), (0.5, tip_y)
    return lm


class Pointing(unittest.TestCase):
    def test_a_pointing_finger_counts_and_a_fist_does_not(self):
        self.assertTrue(index_extended(hand(tip_y=0.25)))
        self.assertFalse(index_extended(hand(tip_y=0.62, pip_y=0.60, mcp_y=0.68)))


def palm(size, x=0.5, y=0.5):
    """A pointing hand whose palm is `size` of the picture's height, the wrist at (x, y)."""
    lm = [(x, y)] * 21
    lm[5] = lm[9] = lm[17] = (x, y - size)
    lm[6], lm[8] = (x, y - size * 1.4), (x, y - size * 2)
    return lm


class Distance(unittest.TestCase):
    def test_the_size_is_the_palm_in_picture_heights(self):
        self.assertAlmostEqual(hand_size(palm(0.2)), 0.2)
        sideways = [(0.5, 0.5)] * 21
        sideways[9] = (0.65, 0.5)                                   # across the picture counts in heights too
        self.assertAlmostEqual(hand_size(sideways), 0.2)

    def test_a_small_far_hand_does_not_press(self):
        gate = HandGate(0.07)
        self.assertEqual(gate.update([palm(0.035)], 0.0), [False])
        self.assertEqual(gate.update([palm(0.16)], 0.1), [True])

    def test_hysteresis_keeps_a_hand_at_the_limit_steady(self):
        gate = HandGate(0.07)
        sizes = (0.060, 0.071, 0.060, 0.069, 0.058, 0.050, 0.060)
        got = [gate.update([palm(s)], i / 10)[0] for i, s in enumerate(sizes)]
        self.assertEqual(got, [False, True, True, True, True, False, False])

    def test_an_accepted_hand_does_not_vouch_for_another_or_for_later(self):
        gate = HandGate(0.07)
        self.assertEqual(gate.update([palm(0.15, 0.2), palm(0.06, 0.8)], 0.0), [True, False])
        self.assertEqual(gate.update([palm(0.06, 0.8)], 0.1), [False])
        self.assertEqual(gate.update([palm(0.06, 0.2)], 0.2), [True])         # missed for a picture or two
        self.assertEqual(gate.update([palm(0.06, 0.2)], 2.0), [False])

    def test_zero_turns_it_off(self):
        self.assertEqual(HandGate(0).update([palm(0.01)], 0.0), [True])

    def test_only_a_near_hand_becomes_a_pointer(self):
        class Mark:
            def __init__(self, xy):
                self.x, self.y = xy
        near, far = [[Mark(q) for q in palm(s, y=0.6)] for s in (0.15, 0.03)]
        self.assertEqual(len(pointing_tips([near, far], HandGate(0.07), 0.0)), 1)
        self.assertEqual(pointing_tips([far], HandGate(0.07), 0.0), [])

    def test_the_setting_comes_from_the_config_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'config.toml')
            self.assertEqual(hand_min_size(path), HAND_MIN_SIZE)
            for text, want in (('hand_min_size = 0.1\n', 0.1), ('hand_min_size = "big"\n', HAND_MIN_SIZE),
                               ('oops [', HAND_MIN_SIZE)):
                with open(path, 'w') as f:
                    f.write(text)
                self.assertEqual(hand_min_size(path), want, text)


class Fake:
    def __init__(self):
        self.sent = []

    def send(self, kind, value):
        self.sent.append((kind, value))


class Placement(unittest.TestCase):
    SCREEN = (0, 0, 1920, 1080)

    def assertOnScreen(self, box, monitor=SCREEN):
        x, y, w, h = box
        mx, my, mw, mh = monitor
        self.assertTrue(mx <= x and my + kbdplace.TOP_BAR <= y and x + w <= mx + mw and y + h <= my + mh, box)
        self.assertAlmostEqual(h, kbdplace.height(w), delta=1)

    def test_every_place_is_on_screen_on_any_screen(self):
        for monitor in (self.SCREEN, (1920, 0, 1366, 768), (0, 0, 3840, 2160), (0, 0, 1080, 1920)):
            for place in kbdplace.PLACES:
                got, box = kbdplace.choose(place, monitor)
                self.assertEqual(got, place)
                self.assertOnScreen(box, monitor)

    def test_the_places_are_where_they_say(self):
        box = {p: kbdplace.choose(p, self.SCREEN)[1] for p in kbdplace.PLACES}
        self.assertEqual(box['top'][1], kbdplace.TOP_BAR)
        self.assertEqual(box['bottom'][1] + box['bottom'][3], 1080 - kbdplace.BOTTOM)
        self.assertEqual(box['left'][0], kbdplace.EDGE)
        self.assertEqual(box['right'][0] + box['right'][2], 1920 - kbdplace.EDGE)
        self.assertAlmostEqual(box['middle'][0] + box['middle'][2] / 2, 960, delta=1)
        self.assertLess(box['left'][2], box['bottom'][2])

    def test_auto_stays_clear_of_the_text_field(self):
        for field in ((600, 120, 700, 40), (600, 960, 700, 40), (600, 520, 700, 40), (40, 500, 300, 40),
                      (1500, 1000, 400, 40)):
            place, box = kbdplace.choose('auto', self.SCREEN, window=(0, 32, 1920, 1048), field=field)
            self.assertEqual(kbdplace.overlap(field, box), 0, (field, place, box))
            self.assertOnScreen(box)

    def test_auto_picks_the_far_side_of_the_screen(self):
        self.assertEqual(kbdplace.choose('auto', self.SCREEN, field=(600, 150, 700, 40))[0], 'bottom')
        self.assertEqual(kbdplace.choose('auto', self.SCREEN, field=(600, 950, 700, 40))[0], 'top')

    def test_auto_shrinks_to_clear_a_small_window(self):
        window = (643, 300, 700, 520)
        _, box = kbdplace.choose('auto', self.SCREEN, window=window, field=(643, 350, 700, 60))
        self.assertEqual(kbdplace.overlap((643, 350, 700, 60), box), 0)
        self.assertGreaterEqual(box[2], kbdplace.MIN_WIDTH)
        _, box = kbdplace.choose('auto', self.SCREEN, window=(700, 330, 520, 420))
        self.assertEqual(kbdplace.overlap((700, 330, 520, 420), box), 0)

    def test_a_named_place_shrinks_but_does_not_move(self):
        field = (600, 600, 700, 40)
        place, box = kbdplace.choose('bottom', self.SCREEN, field=field)
        self.assertEqual(place, 'bottom')
        self.assertEqual(kbdplace.overlap(field, box), 0)
        self.assertLess(box[2], kbdplace.full_width('bottom', self.SCREEN))

    def test_with_nothing_to_go_by_it_is_the_bottom(self):
        for window in (None, (0, 32, 1920, 1048)):
            self.assertEqual(kbdplace.choose('auto', self.SCREEN, window=window)[0], 'bottom')
        self.assertEqual(kbdplace.choose('auto', self.SCREEN, field=(0, 32, 1920, 1048))[0], 'bottom')

    def test_the_overlay_has_the_same_shape(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, 'extension', 'sparky@iron-mind.ai', 'keyboard.js')) as f:
            js = f.read()
        for name in ('PAD', 'BAND'):
            value = float(re.search(rf'export const {name} = ([\d.]+);', js).group(1))
            self.assertEqual(value, getattr(kbdplace, name))
        self.assertAlmostEqual(build_layout()[1], kbdplace.ASPECT)


class Secrecy(unittest.TestCase):
    def test_keys_go_to_the_relay_and_the_summary_has_only_counts(self):
        relay = Fake()
        kb = Keyboard(sim=True, injector=relay)
        for a in (Action('type', 'h'), Action('type', 'U'), Action('key', 'enter'), Action('done')):
            kb.act(a)
        kb.engine.typed = 2
        self.assertEqual(relay.sent, [('T', 'h'), ('T', 'U'), ('K', 'enter')])
        summary = kb.summary()
        self.assertEqual(summary, {'result': 'done', 'characters': 2, 'enter': True, 'place': 'bottom'})

    def test_a_broken_relay_ends_it_as_an_error(self):
        class Broken:
            def send(self, *a):
                raise RuntimeError('cannot type: the keyboard relay stopped')
        kb = Keyboard(sim=True, injector=Broken())
        kb.act(Action('type', 'x'))
        self.assertEqual(kb.summary()['result'], 'error')


if __name__ == '__main__':
    unittest.main()
