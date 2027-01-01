"""The on-screen radio without a window, a camera or sound: stations, controls, commands and placing."""
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sparky import kbd, radio      # noqa: E402


class Player:
    def __init__(self):
        self.calls, self.level, self.title = [], None, ''

    def play(self, url):
        self.calls.append(url)

    def stop(self):
        self.calls.append('stop')

    def volume(self, value):
        self.level = value


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.config = os.path.join(self.dir.name, 'config.toml')
        self.state = os.path.join(self.dir.name, 'radio.json')
        self.said = []
        self.player = Player()
        self.radio = self.make()

    def make(self):
        return radio.Radio(self.player, self.said.append, config=self.config, state=self.state)

    def write(self, text):
        with open(self.config, 'w') as f:
            f.write(text)


class Stations(Case):
    def test_built_in_stations_fill_the_presets_and_include_chill_and_rock(self):
        self.assertEqual(len(radio.STATIONS), radio.PRESETS)
        for country in radio.COUNTRIES:
            bank = radio.stations_from({}, country)
            self.assertEqual(len(bank), radio.PRESETS, country)
            self.assertEqual(len({s['url'] for s in bank}), radio.PRESETS, country)
            for s in bank:
                self.assertTrue(radio.spoken(s, ['sparky']), s['name'])
        self.assertEqual(radio.STATIONS[0]['url'], 'http://live-bauerse-fm.sharp-stream.com/nrj_instreamtest_se_mp3')
        kinds = ' '.join(s['kind'] for s in radio.STATIONS)
        self.assertIn('chill', kinds)
        self.assertIn('rock', kinds)

    def test_found_by_number_name_label_or_kind(self):
        find = lambda w: radio.STATIONS[radio.find_station(radio.STATIONS, w)]['name']
        for wanted, name in (('2', 'Rockklassiker'), ('NRJ', 'NRJ Stockholm'), ('energy nrj', None),
                             ('p3', 'Sveriges Radio P3'), ('P 4', 'P4 Stockholm'), ('something chill', 'Groove Salad'),
                             ('the rock station', 'Rockklassiker'), ('80s', 'Underground 80s'),
                             ('groove salad', 'Groove Salad'), ('news', 'P4 Stockholm')):
            if name:
                self.assertEqual(find(wanted), name, wanted)
        self.assertIsNone(radio.find_station(radio.STATIONS, 'jazz'))
        self.assertIsNone(radio.find_station(radio.STATIONS, '9'))

    def test_the_config_file_replaces_the_list_and_is_read_again(self):
        self.write('radio_stations = [ { name = "One", url = "http://a/1" }, { name = "no url" } ]\n')
        self.radio.command('status')
        self.assertEqual([s['name'] for s in self.radio.stations], ['One'])
        self.write('radio_stations = [ { name = "Zero", url = "http://a/0" }, { name = "One", url = "http://a/1" } ]\n')
        self.radio.command('status')
        self.assertEqual(self.radio.station['name'], 'One')         # still the same station

    def test_a_broken_config_file_falls_back(self):
        self.write('radio_stations = [ oops')
        self.assertEqual(len(radio.stations_from(radio.load_config(self.config))), len(radio.STATIONS))

    def test_the_wake_word_is_never_spoken(self):
        for name in ('Sparky FM', 'Radio Spar Key', 'The Sparks'):
            self.assertEqual(radio.spoken({'name': name}, ['sparky']), '', name)
        self.assertEqual(radio.spoken({'name': 'Jarvis FM'}, ['jarvis']), '')
        for s in radio.STATIONS:
            self.assertTrue(radio.spoken(s, ['sparky']))


class Commands(Case):
    def test_play_stop_and_switch_keep_one_state(self):
        ok, text = self.radio.command('open')
        self.assertTrue(ok)
        self.assertEqual(self.player.calls, [radio.STATIONS[0]['url']])
        self.assertEqual(self.said, [])                             # no announcement: nothing changed
        self.radio.command('next')
        self.assertEqual(self.said, ['Rockklassiker'])
        self.radio.command('stop')
        self.assertEqual(self.player.calls[-1], 'stop')
        self.assertFalse(self.radio.playing)
        self.assertIn('stopped on Rockklassiker', self.radio.command('status')[1])
        self.radio.command('toggle')
        self.assertTrue(self.radio.playing)
        self.radio.command('prev')
        self.radio.command('prev')                                  # round the end
        self.assertEqual(self.radio.station['name'], 'Underground 80s')

    def test_an_unknown_station_changes_nothing(self):
        ok, text = self.radio.command('play', 'polka')
        self.assertFalse(ok)
        self.assertIn('NRJ Stockholm', text)
        self.assertEqual(self.player.calls, [])
        self.assertFalse(self.radio.command('station')[0])

    def test_volume(self):
        self.radio.command('volume', 'up')
        self.assertEqual(self.player.level, 70)
        self.radio.command('volume', '200')
        self.assertEqual(self.player.level, 100)
        self.radio.command('volume', '35%')
        self.assertEqual(self.radio.volume, 35)
        self.assertFalse(self.radio.command('volume', 'loudish')[0])

    def test_station_volume_and_place_are_remembered(self):
        self.radio.command('play', 'chill', place='top-right')
        self.radio.command('volume', '40')
        again = self.make()
        self.assertEqual((again.station['name'], again.volume, again.place), ('Groove Salad', 40, 'top-right'))
        self.assertFalse(again.playing)

    def test_places(self):
        self.assertEqual(self.radio.command('place', 'top left')[0], True)
        self.assertEqual(self.radio.place, 'top-left')
        self.radio.command('place', 'right-bottom')
        self.assertEqual(self.radio.place, 'bottom-right')
        self.radio.command('place', 'center')
        self.assertEqual(self.radio.place, 'middle')
        self.assertFalse(self.radio.command('place', 'ceiling')[0])
        self.assertFalse(self.radio.command('open', place='ceiling')[0])

    def test_close_stops_the_music(self):
        self.radio.command('open')
        self.radio.command('close')
        self.assertTrue(self.radio.closed)
        self.assertEqual(self.player.calls[-1], 'stop')


class Songs(Case):
    def test_status_says_what_is_on_while_playing(self):
        self.radio.command('open')
        self.assertNotIn('on air', self.radio.command('status')[1])     # no metadata: just the station
        self.player.title = 'Dire Straits - Brothers In Arms'
        self.assertIn('now on air: "Dire Straits - Brothers In Arms"', self.radio.command('status')[1])
        self.assertNotIn('Brothers', self.radio.command('play')[1])
        self.radio.command('stop')
        self.assertNotIn('Brothers', self.radio.command('status')[1])

    def test_a_song_is_never_spoken(self):
        self.player.title = 'Dire Straits - Brothers In Arms'
        self.radio.command('open')
        self.radio.command('next')
        self.assertEqual(self.said, ['Rockklassiker'])

    def test_titles_that_say_nothing_are_dropped(self):
        for raw in ('', '-', ' - ', None, '205086230', 'BBC World Service Online', 'bbc world service'):
            self.assertEqual(radio.clean_title(raw, {'name': 'BBC World Service'}), '', raw)
        self.assertEqual(radio.clean_title('1999'), '1999')
        self.assertEqual(radio.clean_title('  Japan - Quiet\r\n Life '), 'Japan - Quiet Life')
        self.assertEqual(radio.clean_title('P4 Extra - '), 'P4 Extra')

    def test_hebrew_in_either_encoding(self):
        song = 'עידן רייכל - ממעמקים'
        self.assertEqual(radio.clean_title(song), song)
        self.assertEqual(radio.clean_title(song.encode('cp1255').decode('latin-1')), song)
        for latin in ('Håkan Hellström - Känn ingen sorg', 'José Padilla - Bosaxi', 'é à'):
            self.assertEqual(radio.clean_title(latin), latin)


class Countries(Case):
    def test_each_flag_selects_its_own_bank(self):
        for c in ('israel', 'uk', 'uk', 'sweden'):                  # pressing the lit flag changes nothing
            self.radio.press(f'country:{c}')
            self.assertEqual(self.radio.country, c)
        self.assertEqual(self.player.calls, [])                     # stopped stays stopped
        self.assertEqual(self.said, [])

    def test_music_that_is_on_goes_on_and_each_bank_keeps_its_station(self):
        self.radio.command('play', '2')
        self.radio.command('country', 'british')
        self.assertEqual((self.radio.country, self.radio.station['name']), ('uk', 'Capital FM'))
        self.assertEqual(self.player.calls[-1], radio.STATIONS_UK[0]['url'])
        self.assertEqual(self.said[-1], 'Capital FM')
        self.radio.press('preset:2')
        self.radio.command('country', 'sweden')
        self.assertEqual(self.radio.station['name'], 'Rockklassiker')
        self.radio.command('country', 'uk')
        self.assertEqual(self.radio.station['name'], 'LBC')

    def test_the_bank_is_remembered_and_old_memory_means_sweden(self):
        radio.save_state({'station': 'Groove Salad', 'volume': 50, 'place': 'top'}, self.state)
        old = self.make()
        self.assertEqual((old.country, old.station['name']), ('sweden', 'Groove Salad'))
        old.command('country', 'israel')
        old.command('play', '4')
        again = self.make()
        self.assertEqual((again.country, again.station['name']), ('israel', 'Kan Gimel'))
        again.command('country', 'sweden')
        self.assertEqual(again.station['name'], 'Groove Salad')

    def test_stations_are_found_across_banks(self):
        for wanted, country, name in (('capital', 'uk', 'Capital FM'), ('radio x', 'uk', 'Radio X'),
                                      ('galatz', 'israel', 'Galei Tzahal'), ('galgalatz', 'israel', 'Galgalatz'),
                                      ('rock', 'israel', 'Kan 88'), ('p3', 'sweden', 'Sveriges Radio P3'),
                                      ('chill', 'sweden', 'Groove Salad'), ('british radio', 'uk', 'Radio X'),
                                      ('chill', 'uk', 'Smooth Chill')):
            self.assertTrue(self.radio.command('play', wanted)[0], wanted)
            self.assertEqual((self.radio.country, self.radio.station['name']), (country, name), wanted)
            self.assertTrue(self.radio.playing)

    def test_an_unknown_country_changes_nothing(self):
        self.assertFalse(self.radio.command('country', 'france')[0])
        self.assertEqual(self.radio.country, 'sweden')

    def test_each_bank_can_be_set_in_the_config(self):
        self.write('radio_stations = [ { name = "Home", url = "http://a/1" } ]\n'
                   'radio_stations_uk = [ { name = "Away", url = "http://a/2" } ]\n')
        self.radio.command('status')
        self.assertEqual([s['name'] for s in self.radio.stations], ['Home'])
        self.radio.command('country', 'uk')
        self.assertEqual([s['name'] for s in self.radio.stations], ['Away'])
        self.radio.command('country', 'israel')
        self.assertEqual(self.radio.station['name'], 'Galgalatz')

    def test_listing_names_every_bank(self):
        text = self.radio.command('list')[1]
        for words in ('Sweden presets', '1. NRJ Stockholm', 'UK: Capital FM', 'Israel: Galgalatz'):
            self.assertIn(words, text)


class Controls(Case):
    def test_the_flags_are_big_enough_and_apart_from_the_other_buttons(self):
        flags = [f'country:{c}' for c in radio.COUNTRIES]
        for name in flags:
            x, y, w, h = radio.CONTROLS[name]
            self.assertGreaterEqual(min(w, h), 60, name)
            for other, (ox, oy, ow, oh) in radio.CONTROLS.items():
                if other != name:
                    self.assertTrue(x + w + 8 <= ox or ox + ow + 8 <= x or y + h + 8 <= oy or oy + oh + 8 <= y,
                                    (name, other))

    def hold(self, engine, control, seconds, start=10.0):
        x, y, w, h = radio.CONTROLS[control]
        point = ((x + w / 2) / radio.WIDTH, (y + h / 2) / radio.HEIGHT)
        pressed = []
        for i in range(int(seconds * 30) + 1):
            _, actions = engine.update([point], start + i / 30)
            pressed += [a.value for a in actions]
        return pressed

    def test_holding_a_fingertip_presses_once(self):
        for control in radio.CONTROLS:
            got = self.hold(radio.engine(dwell=0.8), control, 3.0)
            if control in radio.REPEATING:
                self.assertGreater(len(got), 2, control)
                self.assertEqual(set(got), {control})
            else:
                self.assertEqual(got, [control], control)
        self.assertEqual(self.hold(radio.engine(dwell=0.8), 'close', 0.5), [])

    def test_controls_are_on_the_set_and_do_not_overlap(self):
        boxes = list(radio.CONTROLS.values())
        for i, (x, y, w, h) in enumerate(boxes):
            self.assertTrue(x >= 0 and y >= 0 and x + w <= radio.WIDTH and y + h <= radio.HEIGHT)
            for a, b, c, d in boxes[i + 1:]:
                self.assertFalse(x < a + c and a < x + w and y < b + d and b < y + h)

    def test_what_each_control_does(self):
        self.radio.press('preset:4')
        self.assertEqual(self.radio.station['name'], 'Groove Salad')
        self.assertEqual(self.said, ['Groove Salad'])
        self.radio.press('next')
        self.radio.press('prev')
        self.radio.press('volup')
        self.radio.press('voldown')
        self.radio.press('voldown')
        self.assertEqual(self.radio.volume, 50)
        self.radio.press('play')
        self.assertFalse(self.radio.playing)
        self.radio.press('close')
        self.assertTrue(self.radio.closed)

    def test_a_preset_without_a_station_does_nothing(self):
        self.write('radio_stations = [ { name = "One", url = "http://a/1" } ]\n')
        self.radio.press('preset:3')
        self.assertEqual(self.player.calls, [])


class Placing(unittest.TestCase):
    AREA = (67, 32, 1853, 1048)

    def test_every_place_is_on_the_screen_and_where_it_says(self):
        ax, ay, aw, ah = self.AREA
        for place in radio.PLACES:
            x, y, w, h = radio.geometry(place, self.AREA, 780)
            self.assertEqual((w, h), (780, 434))
            self.assertTrue(x >= ax and y >= ay and x + w <= ax + aw and y + h <= ay + ah, place)
        self.assertEqual(radio.geometry('top-left', self.AREA, 780)[:2], (83, 48))
        self.assertEqual(radio.geometry('bottom-right', self.AREA, 780)[:2], (1124, 630))
        self.assertEqual(radio.geometry('middle', self.AREA, 780)[:2], (604, 339))

    def test_it_shrinks_to_fit_a_small_screen(self):
        x, y, w, h = radio.geometry('middle', (0, 0, 640, 480), 780)
        self.assertTrue(w <= 608 and h <= 448)
        self.assertAlmostEqual(w / h, radio.WIDTH / radio.HEIGHT, delta=0.01)


class CommandLine(Case):
    def test_asking_about_a_radio_that_is_off_does_not_start_it(self):
        with mock.patch.object(radio, 'request', return_value=None), mock.patch.object(radio, 'spawn') as spawn, \
                mock.patch.object(radio, 'stop_old_unit'):
            for action in ('status', 'list', 'stop', 'close'):
                self.assertEqual(radio.client(action)[0], 0)
            spawn.assert_not_called()

    def test_a_bare_station_name_means_play_it(self):
        with mock.patch.object(radio, 'request', return_value={'ok': True, 'text': 'fine'}) as request:
            radio.client('rock')
        self.assertEqual(request.call_args[0][0], {'cmd': 'play', 'what': 'rock', 'place': None})

    def test_workers_may_look_but_not_play(self):
        def run(*args):
            env = {**os.environ, 'SPARKY_JOB': '1', 'XDG_RUNTIME_DIR': self.dir.name,
                   'XDG_STATE_HOME': self.dir.name, 'XDG_CONFIG_HOME': self.dir.name}
            return subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'sparky'), 'radio', *args],
                                  capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(run('play').returncode, 2)
        self.assertEqual(run().returncode, 2)
        self.assertEqual(run('list').returncode, 0)

    def test_the_assistant_is_told_how(self):
        with open(os.path.join(ROOT, 'sparky', 'persona.md')) as f:
            persona = f.read()
        for words in ('`sparky radio`', 'sparky radio close', 'sparky radio stop', 'sparky radio country', '--place top-left', 'start the radio'):
            self.assertIn(words.lower(), persona.lower())

    def test_the_example_config_is_valid(self):
        with open(os.path.join(ROOT, 'config.example.toml')) as f:
            lines = [ln[2:] for ln in f.read().splitlines() if ln.startswith('# radio_')]
        cfg = tomllib.loads('\n'.join(ln.split('   #')[0] for ln in lines))
        self.assertEqual(cfg['radio_stations'], [])


class PlayerMessages(unittest.TestCase):
    """The radio's player under the system Python, which has GStreamer; in a process of its own."""

    # playbin makes the audio sink and only later gives it a parent. Until then it is a "floating" object, and
    # Python code that so much as looks at it takes it over and frees it under playbin: a segfault.
    PROBE = """
import ctypes
from sparky import radioapp
from sparky.radioapp import GLib, Gst

gst, gobject = ctypes.CDLL('libgstreamer-1.0.so.0'), ctypes.CDLL('libgobject-2.0.so.0')
gst.gst_element_factory_make.restype = ctypes.c_void_p
gst.gst_element_factory_make.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
gst.gst_element_set_bus.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gst.gst_element_set_state.argtypes = [ctypes.c_void_p, ctypes.c_int]
gobject.g_object_is_floating.argtypes = [ctypes.c_void_p]

player = radioapp.Player()
sink = gst.gst_element_factory_make(b'fakesink', None)
gst.gst_element_set_bus(sink, hash(player.bin.get_bus()))       # hash() of a GObject is its address
gst.gst_element_set_state(sink, int(Gst.State.READY))           # posts "state changed", from the sink
while GLib.MainContext.default().iteration(False):
    pass
print('floating' if gobject.g_object_is_floating(sink) else 'taken')
"""

    def test_a_message_from_a_sink_still_being_set_up_leaves_it_alone(self):
        python = '/usr/bin/python3'
        env = {**os.environ, 'SPARKY_RADIO_SILENT': '1'}
        has = 'import gi, cairo; gi.require_version("Gst", "1.0"); gi.require_version("Gtk", "3.0")'
        if not os.path.exists(python) or subprocess.run([python, '-c', has], capture_output=True).returncode:
            self.skipTest('no system Python with GTK and GStreamer')
        got = subprocess.run([python, '-c', self.PROBE], cwd=radio.ROOT, env=env, capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(got.stdout.strip(), 'floating', got.stderr)


class CameraSharing(unittest.TestCase):
    def test_the_radio_sees_the_keyboard_claim_the_camera(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'camera.lock')
            self.assertFalse(kbd.camera_claimed(path))
            claim = kbd.claim_camera(path)
            self.assertTrue(kbd.camera_claimed(path))
            claim.close()
            self.assertFalse(kbd.camera_claimed(path))


if __name__ == '__main__':
    unittest.main()
