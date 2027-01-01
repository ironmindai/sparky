import json
import math
import os
import tempfile
import unittest
from unittest import mock

from sparky import mouse, mouseprofiles
from sparky.kbd import claim_camera, camera_claimed
from sparky.mouse import Engine, pose, thumb_out

ASPECT = 4 / 3
FRAME = 1 / 30


def hand(shape='point', at=(0.5, 0.5), tip=None, thumb=None):
    """21 landmarks of an upright hand whose palm (landmark 9) is at `at`, in mirrored picture fractions (what
    the user would call left and right). `tip` moves the whole hand so that the index fingertip is there.
    `thumb`: (degrees from straight up, length) of a straight thumb from its middle joint; 'L' sticks it out."""
    up = {'point': (1, 0, 0, 0), 'two': (1, 1, 0, 0), 'open': (1, 1, 1, 1), 'fist': (0, 0, 0, 0),
          'other': (0, 0, 0, 1)}[shape]
    lm = [(0.0, 0.0)] * 21
    lm[0] = (0.0, 0.10)                                     # wrist, below the palm
    for i in (1, 2, 3, 4):
        lm[i] = (-0.03 - 0.008 * i, 0.10 - 0.02 * i)
    if thumb:
        angle, length = (80, 0.1) if thumb == 'L' else thumb
        dx_, dy_ = -math.sin(math.radians(angle)) / ASPECT, -math.cos(math.radians(angle))
        for i, share in ((3, 0.5), (4, 1.0)):
            lm[i] = (lm[2][0] + dx_ * length * share, lm[2][1] + dy_ * length * share)
    for n, mcp in enumerate((5, 9, 13, 17)):
        x = (-0.03, 0.0, 0.025, 0.05)[n]
        lm[mcp] = (x, 0.0)
        heights = (-0.045, -0.075, -0.10) if up[n] else (-0.035, -0.005, 0.025)
        for j, y in enumerate(heights, 1):
            lm[mcp + j] = (x, y)
    dx, dy = at if tip is None else (tip[0] - lm[8][0], tip[1] - lm[8][1])
    return [(1.0 - (x + dx), y + dy) for x, y in lm]


class Run:
    """Feeds an engine frame by frame and keeps what it did."""

    def __init__(self, **kw):
        self.e, self.t, self.actions = Engine(**kw), 100.0, []

    def hold(self, seconds, *hands):
        got = []
        for _ in range(int(round(seconds / FRAME))):
            self.t += FRAME
            self.view, a = self.e.update(list(hands), self.t, ASPECT)
            got += a
        self.actions += got
        return got

    def glide(self, seconds, shape, a, b, tip=False):
        got, n = [], int(round(seconds / FRAME))
        for i in range(1, n + 1):
            p = (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
            got += self.hold(FRAME, hand(shape, tip=p) if tip else hand(shape, at=p))
        return got


def kinds(actions, kind):
    return [a for a in actions if a.kind == kind]


class Poses(unittest.TestCase):
    def test_each_shape_is_told_apart(self):
        for shape in ('point', 'two', 'open', 'fist', 'other'):
            self.assertEqual(pose(hand(shape), ASPECT), shape, shape)


class Pointing(unittest.TestCase):
    def test_the_pointer_follows_the_fingertip_mirrored(self):
        r = Run()
        r.hold(0.5, hand(tip=(0.5, 0.42)))
        self.assertAlmostEqual(r.e.x, 960, delta=5)
        r.glide(0.5, 'point', (0.5, 0.42), (0.7, 0.42), tip=True)
        r.hold(0.5, hand(tip=(0.7, 0.42)))
        self.assertGreater(r.e.x, 1500)                     # the user's right is the screen's right

    def test_the_corners_can_be_reached(self):
        r = Run()
        r.hold(1.0, hand(tip=(0.9, 0.8)))
        self.assertEqual((round(r.e.x), round(r.e.y)), (1919, 1079))


class Dwell(unittest.TestCase):
    def arrive(self, r, to=(0.6, 0.4)):
        r.glide(0.4, 'point', (0.4, 0.4), to, tip=True)
        return r.hold(1.6, hand(tip=to))

    def test_holding_still_clicks_once_where_it_rests(self):
        r = Run()
        acts = self.arrive(r)
        self.assertEqual(len(kinds(acts, 'click')), 1)
        self.assertAlmostEqual(kinds(acts, 'click')[0].x, r.e.x, delta=40)
        self.assertEqual(kinds(r.hold(4, hand(tip=(0.6, 0.4))), 'click'), [])    # no repeat without moving

    def test_moving_away_arms_the_next_click(self):
        r = Run()
        self.arrive(r)
        r.glide(0.4, 'point', (0.6, 0.4), (0.4, 0.5), tip=True)
        self.assertEqual(len(kinds(r.hold(1.6, hand(tip=(0.4, 0.5))), 'click')), 1)

    def test_a_hand_that_appears_and_rests_clicks_nothing(self):
        r = Run()
        self.assertEqual(kinds(r.hold(5, hand(tip=(0.5, 0.4))), 'click'), [])

    def test_the_ring_fills_while_it_counts(self):
        r = Run()
        r.glide(0.4, 'point', (0.4, 0.4), (0.6, 0.4), tip=True)
        r.hold(0.6, hand(tip=(0.6, 0.4)))
        self.assertGreater(r.view['p'], 0.2)
        self.assertLess(r.view['p'], 1.0)

    def test_losing_the_hand_cancels_the_countdown(self):
        r = Run()
        r.glide(0.4, 'point', (0.4, 0.4), (0.6, 0.4), tip=True)
        r.hold(0.6, hand(tip=(0.6, 0.4)))
        r.hold(0.6)
        self.assertEqual(kinds(r.hold(3, hand(tip=(0.6, 0.4))), 'click'), [])

    def test_changing_shape_never_clicks(self):
        for shape in ('fist', 'two', 'open', 'other'):
            r = Run()
            r.glide(0.4, 'point', (0.4, 0.4), (0.6, 0.4), tip=True)
            self.assertEqual(kinds(r.hold(3, hand(shape, at=(0.6, 0.47))), 'click'), [], shape)


class RightClick(unittest.TestCase):
    TO = (0.6, 0.4)

    def arrive(self, r, thumb='L', seconds=1.6):
        r.glide(0.4, 'point', (0.4, 0.4), self.TO, tip=True)
        return r.hold(seconds, hand(tip=self.TO, thumb=thumb))

    def clicks(self, actions):
        return [a.value for a in kinds(actions, 'click')]

    def test_relaxed_thumbs_are_not_out_and_an_l_is(self):
        for angle in (0, 15, 30, 40, 45):
            for length in (0.04, 0.06, 0.085, 0.11):
                self.assertFalse(thumb_out(hand(thumb=(angle, length)), ASPECT), (angle, length))
        self.assertFalse(thumb_out(hand(), ASPECT))
        self.assertFalse(thumb_out(hand(thumb=(80, 0.04)), ASPECT))         # sideways but tucked in
        for angle in (65, 80, 95):
            self.assertTrue(thumb_out(hand(thumb=(angle, 0.1)), ASPECT), angle)
        self.assertEqual(pose(hand(thumb='L'), ASPECT), 'point')

    def test_a_bent_thumb_is_not_out(self):
        lm = hand(thumb='L')
        lm[3] = (lm[3][0], lm[3][1] + 0.04)
        self.assertFalse(thumb_out(lm, ASPECT))

    def test_size_and_which_hand_make_no_difference(self):
        for thumb, want in (('L', True), ((30, 0.07), False)):
            for scale in (0.5, 2.0):
                lm = [(0.5 + (x - 0.5) * scale, 0.5 + (y - 0.5) * scale) for x, y in hand(thumb=thumb)]
                self.assertEqual(thumb_out(lm, ASPECT), want)
            self.assertEqual(thumb_out([(1 - x, y) for x, y in hand(thumb=thumb)], ASPECT), want)

    def test_holding_still_with_the_thumb_out_right_clicks_once(self):
        r = Run()
        self.assertEqual(self.clicks(self.arrive(r)), ['right'])
        self.assertTrue(r.view['right'])
        self.assertEqual(self.clicks(r.hold(4, hand(tip=self.TO, thumb='L'))), [])
        self.assertEqual(self.clicks(r.hold(3, hand(tip=self.TO))), [])      # nor a left one by tucking it in

    def test_a_relaxed_thumb_left_clicks(self):
        r = Run()
        self.assertEqual(self.clicks(self.arrive(r, thumb=(40, 0.085))), [''])
        self.assertFalse(r.view['right'])

    def test_changing_the_thumb_restarts_the_countdown(self):
        for first, then, want in ((None, 'L', 'right'), ('L', None, '')):
            r = Run()
            self.assertEqual(self.clicks(self.arrive(r, first, 0.7)), [])
            self.assertEqual(self.clicks(r.hold(0.8, hand(tip=self.TO, thumb=then))), [])
            self.assertEqual(self.clicks(r.hold(0.6, hand(tip=self.TO, thumb=then))), [want])

    def test_no_left_click_slips_out_while_the_thumb_is_on_its_way(self):
        r = Run()
        self.arrive(r, None, 0.8)
        while r.e.progress < 0.93:
            r.hold(FRAME, hand(tip=self.TO))
        self.assertEqual(self.clicks(r.hold(2, hand(tip=self.TO, thumb='L'))), ['right'])

    def test_a_flickering_frame_changes_nothing(self):
        r = Run()
        acts = self.arrive(r, None, 0.4)
        acts += r.hold(FRAME, hand(tip=self.TO, thumb='L'))
        acts += r.hold(0.8, hand(tip=self.TO))
        self.assertEqual(self.clicks(acts), [''])

    def test_a_thumb_near_the_line_keeps_what_it_was(self):
        near = (45, 0.11)           # between the two angles
        r = Run()
        self.assertEqual(self.clicks(self.arrive(r, near)), [''])
        r = Run()
        self.arrive(r, 'L', 0.5)
        self.assertEqual(self.clicks(r.hold(1.6, hand(tip=self.TO, thumb=near))), ['right'])

    def test_turned_off_it_is_a_left_click(self):
        r = Run(gestures=[])
        self.assertEqual(self.clicks(self.arrive(r)), [''])
        self.assertFalse(r.view['right'])

    def test_two_pointing_hands_with_thumbs_out_still_zoom(self):
        r = Run()
        acts = []
        for gap in (0.2, 0.2, 0.26, 0.32, 0.4):
            acts += r.hold(0.3, hand(thumb='L', at=(0.5 - gap / 2, 0.5)), hand(thumb='L', at=(0.5 + gap / 2, 0.5)))
        self.assertTrue(kinds(acts, 'zoom'))
        self.assertEqual(kinds(acts, 'click'), [])


class Grab(unittest.TestCase):
    def test_a_fist_grabs_what_was_pointed_at_and_drags_it(self):
        r = Run()
        r.hold(0.8, hand(tip=(0.5, 0.35)))
        pointed = (r.e.x, r.e.y)
        acts = r.hold(0.6, hand('fist', at=(0.5, 0.45)))
        grab = kinds(acts, 'grab')
        self.assertEqual(len(grab), 1)
        self.assertAlmostEqual(grab[0].x, pointed[0], delta=2)
        self.assertAlmostEqual(grab[0].y, pointed[1], delta=2)
        self.assertEqual(kinds(acts, 'drag'), [])           # resting fist: the window is not touched
        moved = kinds(r.glide(1.0, 'fist', (0.5, 0.45), (0.6, 0.45)), 'drag')
        self.assertGreater(moved[-1].x, 250)
        self.assertAlmostEqual(moved[-1].y, 0, delta=2)

    def test_opening_the_hand_slowly_puts_it_down(self):
        r = Run()
        r.hold(0.6, hand('fist'))
        r.glide(1.0, 'fist', (0.5, 0.5), (0.6, 0.5))
        r.hold(0.4, hand('fist', at=(0.6, 0.5)))
        drop = kinds(r.hold(0.4, hand('open', at=(0.6, 0.5))), 'drop')
        self.assertEqual([a.value for a in drop], [''])

    def test_letting_go_while_moving_throws(self):
        for a, b, way in (((0.4, 0.45), (0.65, 0.45), 'right'), ((0.65, 0.45), (0.4, 0.45), 'left'),
                          ((0.5, 0.65), (0.5, 0.4), 'up'), ((0.5, 0.35), (0.5, 0.6), 'down')):
            r = Run()
            r.hold(0.6, hand('fist', at=a))
            r.glide(0.2, 'fist', a, b)
            drop = kinds(r.hold(0.4, hand('open', at=b)), 'drop')
            self.assertEqual([x.value for x in drop], [way])

    def test_a_lost_hand_lets_go_without_throwing(self):
        r = Run()
        r.hold(0.6, hand('fist', at=(0.4, 0.45)))
        r.glide(0.2, 'fist', (0.4, 0.45), (0.65, 0.45))
        drop = kinds(r.hold(0.6), 'drop')
        self.assertEqual([a.value for a in drop], [''])
        self.assertFalse(r.e.grabbing)
        self.assertEqual(kinds(r.hold(0.1, hand('fist')), 'drag'), [])

    def test_turned_off(self):
        r = Run(gestures=[])
        r.hold(0.8, hand('fist'))
        self.assertEqual(kinds(r.glide(0.5, 'fist', (0.5, 0.5), (0.7, 0.5)), 'grab'), [])
        self.assertEqual(kinds(r.actions, 'drag'), [])


class ScrollAndSwipe(unittest.TestCase):
    def test_two_fingers_scroll_the_page_with_the_hand(self):
        r = Run()
        r.hold(0.4, hand('two', at=(0.5, 0.55)))
        acts = kinds(r.glide(0.6, 'two', (0.5, 0.55), (0.5, 0.4)), 'scroll')
        self.assertTrue(acts)
        self.assertTrue(all(a.y > 0 and a.x == 0 for a in acts))        # fingers up: on down the page
        self.assertEqual(sum(a.y for a in acts), 4)

    def test_wheel_direction_and_sideways(self):
        r = Run(natural=False)
        r.hold(0.4, hand('two', at=(0.4, 0.5)))
        acts = kinds(r.glide(0.6, 'two', (0.4, 0.5), (0.55, 0.5)), 'scroll')
        self.assertTrue(acts and all(a.x > 0 and a.y == 0 for a in acts))

    def test_a_quick_open_hand_switches_once_and_the_way_back_does_not(self):
        r = Run()
        r.hold(0.4, hand('open', at=(0.35, 0.5)))
        acts = r.glide(0.2, 'open', (0.35, 0.5), (0.65, 0.5))
        acts += r.glide(0.3, 'open', (0.65, 0.5), (0.35, 0.5))
        self.assertEqual([a.value for a in kinds(acts, 'swipe')], ['next'])
        r.hold(1.2, hand('open', at=(0.65, 0.5)))
        back = r.glide(0.2, 'open', (0.65, 0.5), (0.35, 0.5))
        self.assertEqual([a.value for a in kinds(back, 'swipe')], ['prev'])

    def test_a_slow_open_hand_does_nothing(self):
        r = Run()
        r.hold(0.4, hand('open', at=(0.35, 0.5)))
        self.assertEqual(kinds(r.glide(2.0, 'open', (0.35, 0.5), (0.65, 0.5)), 'swipe'), [])


class TwoHands(unittest.TestCase):
    def pair(self, r, shape, gap, seconds):
        return r.hold(seconds, hand(shape, at=(0.5 - gap / 2, 0.5)), hand(shape, at=(0.5 + gap / 2, 0.5)))

    def test_pointing_hands_apart_zoom_in_together_zoom_out(self):
        r = Run()
        acts = self.pair(r, 'point', 0.2, 0.5)
        for gap in (0.24, 0.3, 0.36):
            acts += self.pair(r, 'point', gap, 0.2)
        self.assertEqual({a.value for a in kinds(acts, 'zoom')}, {'in'})
        back = []
        for gap in (0.3, 0.24, 0.18):
            back += self.pair(r, 'point', gap, 0.2)
        self.assertEqual({a.value for a in kinds(back, 'zoom')}, {'out'})
        self.assertEqual(kinds(acts + back, 'click'), [])

    def test_open_palms_held_still_close_once(self):
        r = Run()
        self.assertEqual(kinds(self.pair(r, 'open', 0.3, 1.0), 'close'), [])
        self.assertEqual(len(kinds(self.pair(r, 'open', 0.3, 3.0), 'close')), 1)

    def test_moving_palms_do_not_close(self):
        r = Run()
        acts = []
        for i in range(12):
            acts += self.pair(r, 'open', 0.2 + (i % 2) * 0.2, 0.25)
        self.assertEqual(kinds(acts, 'close'), [])

    def test_a_second_idle_hand_does_not_get_in_the_way(self):
        r = Run()
        idle = hand('fist', at=(0.2, 0.7))
        r.hold(0.3, hand(tip=(0.5, 0.4)))
        for i in range(1, 13):
            r.hold(FRAME, idle, hand(tip=(0.5 + 0.01 * i, 0.4)))
        acts = r.hold(1.6, idle, hand(tip=(0.62, 0.4)))
        self.assertEqual(len(kinds(acts, 'click')), 1)
        self.assertEqual(kinds(r.actions, 'grab'), [])


class App(unittest.TestCase):
    """The parts of the app that need no display. It imports GTK, which the speech environment may not have."""

    def setUp(self):
        try:
            from sparky import mouseapp
        except (ImportError, ValueError) as e:
            self.skipTest(f'no GTK here: {e}')
        self.app = mouseapp

    def win(self, wid, x, kind='normal', focus=False, **kw):
        return {'id': str(wid), 'type': kind, 'frame': {'x': x, 'y': 0, 'w': 400, 'h': 300}, 'visible': True,
                'minimized': False, 'fullscreen': False, 'maximized': False, 'focus': focus, 'skip_taskbar': False,
                'workspace': 0, 'all_workspaces': False, 'title': str(wid), **kw}

    def test_the_topmost_movable_window_under_the_pointer(self):
        ws = [self.win(3, 0), self.win(2, 0), self.win(1, 500)]
        self.assertEqual(self.app.window_at(ws, 10, 10)['id'], '3')
        self.assertEqual(self.app.window_at(ws, 600, 10)['id'], '1')
        self.assertIsNone(self.app.window_at(ws, 1500, 10))
        self.assertIsNone(self.app.window_at([self.win(1, 0, 'dock'), self.win(2, 0)], 10, 10))

    def test_swiping_goes_round_and_back(self):
        ws = [self.win(30, 0, focus=True), self.win(10, 0), self.win(20, 0), self.win(5, 0, 'dock')]
        self.assertEqual(self.app.next_window(ws, 0, 1)['id'], '10')
        self.assertEqual(self.app.next_window(ws, 0, -1)['id'], '20')
        self.assertIsNone(self.app.next_window(ws, 1, 1))

    def test_a_click_is_always_released(self):
        desk = self.app.Desktop.__new__(self.app.Desktop)
        desk.session = mock.Mock()
        desk.session.button.side_effect = [RuntimeError('boom'), None]
        with self.assertRaises(RuntimeError):
            desk.do_click(mouse.Action('click', 1, 2))
        self.assertEqual(desk.session.button.call_args_list[-1], mock.call('left', False))

    def test_a_right_click_presses_the_right_button(self):
        desk = self.app.Desktop.__new__(self.app.Desktop)
        desk.session = mock.Mock()
        desk.do_click(mouse.Action('click', 1, 2, 'right'))
        self.assertEqual(desk.session.button.call_args_list, [mock.call('right', True), mock.call('right', False)])
        self.assertEqual(self.app.label({'mode': 'point', 'right': True}), 'right click')
        self.assertIsNone(self.app.label({'mode': 'point', 'right': False}))

    def test_ctrl_is_always_released_after_a_zoom(self):
        desk = self.app.Desktop.__new__(self.app.Desktop)
        desk.session = mock.Mock()
        desk.session.scroll.side_effect = RuntimeError('boom')
        with mock.patch.object(self.app.shell, 'windows', return_value=[]), \
                mock.patch.object(self.app.shell, 'pointer', return_value=(0, 0)), self.assertRaises(RuntimeError):
            desk.do_zoom(mouse.Action('zoom', value='in'))
        self.assertEqual(desk.session._key.call_args_list[-1], mock.call(29, False))


def window(wm_class, title='', kind='normal', frame=(0, 40, 1920, 1040), **kw):
    return {'id': '7', 'type': kind, 'wm_class': wm_class, 'title': title, 'visible': True, 'minimized': False,
            'fullscreen': False, 'maximized': False, 'focus': True, 'frame': dict(zip('xywh', frame)), **kw}


PCB = window('pcbnew', 'board — PCB Editor')
VIEWER = window('KiCad PCB Editor', '3D Viewer', frame=(320, 237, 1280, 720))
BAMBU = window('BambuStudio', 'Untitled')


class Profiles(unittest.TestCase):
    def pick(self, w, cfg=None):
        return mouseprofiles.pick(mouseprofiles.load(cfg or {}), w)

    def test_each_application_gets_its_own(self):
        for w, name in ((PCB, 'kicad-editor'), (VIEWER, 'kicad-3d'), (BAMBU, 'bambu-studio'),
                        (window('kicad', 'amp [amp/] — Schematic Editor'), 'kicad-editor'),
                        (window('eeschema', '[no symbol loaded] — Symbol Editor'), 'kicad-editor'),
                        (window('kicad', 'R_0603 — Footprint Editor'), 'kicad-editor'),
                        (window('kicad', 'amp — KiCad 10.0'), 'kicad'),
                        (window('org.gnome.TextEditor', '3D Viewer'), 'default'), (None, 'default')):
            self.assertEqual(self.pick(w).name, name, w and w['title'])

    def test_kicad_and_bambu_zoom_with_the_plain_wheel_and_others_with_ctrl(self):
        self.assertEqual([self.pick(w).zoom for w in (PCB, VIEWER, BAMBU)], [(), (), ()])
        self.assertEqual(self.pick(window('firefox', 'x')).zoom, ('ctrl',))

    def test_the_users_own_entry_comes_first_and_a_bad_one_is_left_out(self):
        cfg = {'mouse_apps': [{'wm_class': 'blender', 'drag': 'middle', 'zoom': [], 'press_at': [0.5, 0.5]},
                              {'wm_class': 'bambu', 'drag': 'window'},
                              {'wm_class': 'x', 'drag': 'sideways'}, {'wm_class': '('}, {'zoom': []},
                              {'wm_class': 'y', 'hold': ['hyper']}, {'wm_class': 'z', 'colour': 1}, 'nonsense']}
        with mock.patch('sys.stderr'):
            profiles = mouseprofiles.load(cfg)
        self.assertEqual(len(profiles), 2 + len(mouseprofiles.BUILT_IN))
        self.assertEqual(self.pick(window('blender', 'x'), {'mouse_apps': cfg['mouse_apps'][:2]}).drag, 'middle')
        self.assertEqual(self.pick(BAMBU, {'mouse_apps': cfg['mouse_apps'][:2]}).drag, 'window')


class Session:
    """Stands in for the desktop session: remembers what is held and where the pointer went."""

    def __init__(self, fail=None):
        self.buttons, self.keys, self.log, self.fail, self.closed = set(), [], [], fail, False
        self.at = (0, 0)

    def _maybe(self, what):
        if self.fail == what:
            self.fail = None
            raise RuntimeError(what)

    def move(self, x, y):
        self._maybe('move')
        self.at = x, y
        self.log.append(('move', round(x), round(y)))

    def nudge(self, dx, dy):
        self._maybe('move')
        self.at = self.at[0] + dx, self.at[1] + dy
        self.log.append(('move', round(self.at[0]), round(self.at[1])))

    def button(self, name, down):
        self.log.append(('button', name, down))
        (self.buttons.add if down else self.buttons.discard)(name)
        self._maybe('button')

    def _key(self, code, down):
        self.log.append(('key', code, down))
        if down:
            self.keys.append(code)
        elif code in self.keys:
            self.keys.remove(code)
        self._maybe('key')

    def scroll(self, dx, dy):
        self.log.append(('scroll', dx, dy, tuple(self.keys)))

    def __exit__(self, *exc):
        self.closed = True

    def held(self):
        return bool(self.buttons or self.keys)


class Holding(unittest.TestCase):
    """A fist inside an application: the engine's actions carried out on a pretend desktop."""

    def setUp(self):
        try:
            from sparky import mouseapp
        except (ImportError, ValueError) as e:
            self.skipTest(f'no GTK here: {e}')
        self.app, self.windows = mouseapp, [BAMBU]
        for name, what in (('windows', lambda: self.windows), ('activate', lambda i: None),
                           ('move_resize', lambda *a: self.moved.append(a)), ('pointer', lambda: (900, 500))):
            patch = mock.patch.object(mouseapp.shell, name, side_effect=what)
            patch.start()
            self.addCleanup(patch.stop)
        self.moved = []
        self.desk = mouseapp.Desktop.__new__(mouseapp.Desktop)
        self.desk.area, self.desk.session = (0, 32, 1920, 1048), Session()
        self.session = self.desk.session
        self.run_ = Run()

    def carry(self, actions):
        for a in actions:
            self.desk.do(a)

    def fist(self, move=True):
        """Point at the middle of the screen, make a fist and (with `move`) turn it to the right and up."""
        self.carry(self.run_.hold(0.8, hand(tip=(0.5, 0.42))))
        self.carry(self.run_.hold(0.6, hand('fist', at=(0.5, 0.5))))
        if move:
            self.carry(self.run_.glide(0.5, 'fist', (0.5, 0.5), (0.58, 0.46)))

    def test_a_resting_fist_presses_nothing(self):
        self.fist(move=False)
        self.assertFalse(self.session.held())
        self.carry(self.run_.hold(0.5, hand('open')))
        self.assertFalse([e for e in self.session.log if e[0] in ('button', 'key')])

    def test_in_bambu_the_fist_turns_the_view_with_alt_held_from_an_empty_spot(self):
        self.fist()
        self.assertEqual((self.session.buttons, self.session.keys), ({'left'}, [56]))
        pressed = self.session.log.index(('button', 'left', True))
        before = [e for e in self.session.log[:pressed] if e[0] == 'move']
        self.assertEqual(before[-1], ('move', 896, 664))                    # beside the side panel, at press_at
        self.assertLess(self.session.log.index(('key', 56, True)), pressed)  # Alt first: a model is never moved
        self.assertGreater(self.session.log[-1][1], 700)                    # and it follows the hand
        self.assertEqual(self.moved, [])                                    # the window stayed put

    def test_opening_the_hand_lets_go_and_goes_back(self):
        self.fist()
        self.carry(self.run_.hold(0.5, hand('open', at=(0.58, 0.46))))
        self.assertFalse(self.session.held())
        self.assertEqual(self.session.log[-1][0], 'move')
        self.assertAlmostEqual(self.session.log[-1][1], 960, delta=40)

    def test_every_other_way_out_lets_go(self):
        ways = {'hand lost': lambda: self.carry(self.run_.hold(0.6)),
                'another shape': lambda: self.carry(self.run_.hold(0.4, hand('two', at=(0.58, 0.46)))),
                'two pointing hands': lambda: self.carry(self.run_.hold(
                    0.4, hand('point', at=(0.3, 0.5)), hand('point', at=(0.7, 0.5)))),
                'two open hands': lambda: self.carry(self.run_.hold(
                    0.4, hand('open', at=(0.3, 0.5)), hand('open', at=(0.7, 0.5)))),
                'a stalled loop': lambda: (setattr(self.run_, 't', self.run_.t + 2),
                                           self.carry(self.run_.hold(FRAME, hand()))),
                'closing': self.desk.close, 'release': self.desk.release}
        for name, way in ways.items():
            with self.subTest(name):
                self.desk.session = self.session = Session()
                self.run_ = Run()
                self.fist()
                self.assertTrue(self.session.held())
                way()
                self.assertFalse(self.session.held())
        self.assertIsNone(self.desk.hold)

    def test_a_failure_on_the_way_in_or_out_leaves_nothing_held(self):
        for fail in ('key', 'button', 'move'):
            with self.subTest(fail):
                self.desk.session = self.session = Session()
                hold = self.app.Hold(self.session, mouseprofiles.BUILT_IN[-1], (1, 1), (5, 5), (0, 0, 10, 10))
                self.session.fail = fail
                with self.assertRaises(RuntimeError):
                    hold.drag(1, 1)
                    hold.drag(3, 3)
                hold.release()
                self.assertFalse(self.session.held())
        self.session = Session()
        hold = self.app.Hold(self.session, mouseprofiles.BUILT_IN[-1], (1, 1), (5, 5), (0, 0, 10, 10))
        hold.drag(1, 1)
        self.session.fail = 'button'
        with self.assertRaises(RuntimeError):
            hold.release()
        self.assertEqual(self.session.keys, [])             # Alt is let go even if the button's release failed

    def test_kicad_editor_pans_with_the_middle_button_where_pointed(self):
        self.windows = [PCB]
        self.fist()
        self.assertEqual((self.session.buttons, self.session.keys), ({'middle'}, []))
        pressed = self.session.log.index(('button', 'middle', True))
        x = [e for e in self.session.log[:pressed] if e[0] == 'move'][-1][1]
        self.assertAlmostEqual(x, 960, delta=40)

    def test_the_drag_stays_inside_its_window(self):
        self.windows = [VIEWER]
        self.fist()
        self.carry(self.run_.glide(1.0, 'fist', (0.58, 0.46), (0.95, 0.9)))
        x, y = self.session.log[-1][1:]
        self.assertEqual((x, y), (320 + 1280 - 12, 237 + 720 - 12))

    def test_the_title_bar_dialogs_and_other_applications_move_the_window(self):
        for w in (window('BambuStudio', 'Untitled', frame=(400, 520, 900, 500), maximized=False),
                  window('BambuStudio', 'Preferences', kind='modal_dialog'), window('gedit', 'notes')):
            with self.subTest(w['title']):
                self.windows, self.run_, self.moved = [w], Run(), []
                self.desk.session = self.session = Session()
                self.fist()
                self.assertFalse(self.session.held())
                self.assertTrue(self.moved)

    def test_zoom_holds_what_the_window_under_the_pointer_wants(self):
        for w, keys_held in ((PCB, ()), (BAMBU, ()), (window('firefox', 'x'), (29,))):
            self.windows, self.desk.session = [w], Session()
            self.desk.do(mouse.Action('zoom', value='in'))
            self.assertEqual(self.desk.session.log[-1 - len(keys_held)], ('scroll', 0, -1, keys_held))
            self.assertFalse(self.desk.session.held())

    def test_a_pointer_kicad_holds_after_zooming_is_freed_before_the_next_move(self):
        self.windows = [PCB]
        where = [(900, 500)]
        with mock.patch.object(self.app.shell, 'pointer', side_effect=lambda: where[0]):
            self.desk.do(mouse.Action('move', 10, 10))
            self.assertEqual(len(self.session.log), 1)          # nothing extra without a zoom
            self.desk.do(mouse.Action('zoom', value='in'))
            self.desk.do(mouse.Action('move', 300, 200))        # reads back (900, 500): held
            self.assertEqual([e[0] for e in self.session.log], ['move', 'scroll', 'move', 'move', 'move'])
            self.assertEqual(self.session.log[3], ('move', 300 - 1920, 200 - 1048))        # the large nudge
            self.assertEqual(self.session.log[4], ('move', 300, 200))
            self.assertFalse(self.desk.warped)
            self.desk.do(mouse.Action('zoom', value='in'))
            del self.session.log[:]
            self.desk.settle()                                  # after zooming: aside, freed, and back
            self.assertEqual(self.session.log[-1], ('move', 900, 500))
            self.assertIn(('move', 896 - 1920, 500 - 1048), self.session.log)
            self.assertFalse(self.desk.warped)

    def test_a_surprise_in_the_beat_closes_the_mouse(self):
        app = self.app.App.__new__(self.app.App)
        app.beat, app.close = mock.Mock(side_effect=KeyError('x')), mock.Mock()
        with mock.patch('traceback.print_exc'):
            self.assertFalse(app.tick())
        app.close.assert_called_once()


class Claims(unittest.TestCase):
    def test_the_mouse_claim_is_seen_and_let_go(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'claim')
            self.assertFalse(camera_claimed(path))
            f = claim_camera(path)
            self.assertTrue(camera_claimed(path))
            f.close()
            self.assertFalse(camera_claimed(path))


class CommandLine(unittest.TestCase):
    def test_closing_or_asking_never_starts_it(self):
        with mock.patch.object(mouse, 'request', return_value=None), mock.patch.object(mouse, 'spawn') as spawn:
            self.assertEqual(mouse.client('close'), (0, 'the hand mouse is not on'))
            self.assertEqual(mouse.client('status'), (0, 'the hand mouse is off'))
        spawn.assert_not_called()

    def test_open_starts_it_once(self):
        replies = [None, None, {'ok': True, 'text': 'on'}]
        with mock.patch.object(mouse, 'request', side_effect=replies), mock.patch.object(mouse, 'spawn') as spawn, \
                mock.patch.object(mouse, 'preflight', return_value=None):
            self.assertEqual(mouse.client('open'), (0, 'on'))
        spawn.assert_called_once()

    def test_the_tracker_line_carries_only_near_hands(self):
        from sparky.kbdlayout import HandGate
        from sparky.mousetrack import line
        near, far = hand(), [(x * 0.2, y * 0.2) for x, y in hand()]
        got = json.loads(line([near, far], HandGate(0.07), 1.0, ASPECT))
        self.assertEqual(len(got['hands']), 1)
        self.assertEqual(len(got['hands'][0]), 21)


if __name__ == '__main__':
    unittest.main()
