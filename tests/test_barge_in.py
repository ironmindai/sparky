"""Talking over Sparky, with barge_in on and off: no audio, no models, no daemon process."""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sparky import daemon      # noqa: E402


class Voice:
    """Speaking until stopped."""
    def __init__(self):
        self.speaking = self.pending = self.audible = True
        self.paused = False
        self.did = []

    def pause(self):
        self.paused = True
        self.did.append('pause')

    def resume(self):
        self.paused = False

    def stop(self):
        self.speaking = self.pending = self.audible = self.paused = False
        self.did.append('stop')

    def finish(self):
        self.speaking = self.pending = self.audible = False

    def play(self, pcm):
        pass

    def chime(self, name):
        pass

    def say(self, text):
        pass


class Brain:
    def __init__(self):
        self.busy, self.session, self.context = False, None, None
        self.asked, self.interrupted = [], 0

    async def ask(self, text):
        self.asked.append(text)

    async def interrupt(self):
        self.interrupted += 1
        self.busy = False


class Case(unittest.IsolatedAsyncioTestCase):
    barge_in = False

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in (('DATA', tmp.name), ('CONFIG_DIR', tmp.name), ('WAKE_DATA', tmp.name)):
            patch = mock.patch.object(daemon, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.s = s = daemon.Sparky(dict(daemon.DEFAULTS, barge_in=self.barge_in, chimes=False))
        s.brain, s.voice = Brain(), Voice()
        s.reply_text = 'Here is the torque table for the wheel bolts on that car.'

    async def say(self, text, level=900, detector=False, ends_first=False):
        """Someone says `text` while Sparky is talking."""
        await self.s.on_hearing(True)
        if detector:
            self.s.keyword('stop', 0.95)
        if ends_first:                       # Sparky finishes its sentence before they finish theirs
            self.s.voice.finish()
            self.s.expects_answer = True     # as after any reply, with followup = "always"
            await self.s.on_speaking(False)
        await self.s.on_hearing(False)
        await self.s.on_utterance(text, 1.0, 0.1, {'level': level, 'gate': 150, 'finished': time.monotonic()})

    def assertTalkingOn(self):
        self.assertEqual(self.s.voice.did, [], 'the speech was touched')
        self.assertTrue(self.s.voice.speaking)
        self.assertEqual(self.s.brain.asked, [])

    def assertStopped(self):
        self.assertIn('stop', self.s.voice.did)
        self.assertEqual(self.s.brain.asked, [])


class BargeInOff(Case):
    async def test_noise_remarks_and_sentences_leave_it_talking(self):
        for text in ('', 'Yeah.', 'stuff', 'Thank you.', 'okay', 'thanks', 'could you pass me the wrench over there',
                     'go on', 'that will do', 'new session', "don't stop", 'hang on'):
            with self.subTest(text=text):
                await self.say(text)
                self.assertTalkingOn()

    async def test_an_open_follow_up_window_changes_nothing(self):
        self.s.attentive_until = time.monotonic() + 60
        await self.say('pass me the ten millimetre socket')
        self.assertTalkingOn()

    async def test_stop_by_its_words_alone(self):
        for text in ('Stop.', 'stop it', 'uh stop', 'no no stop', 'cancel', 'be quiet'):
            with self.subTest(text=text):
                self.s.voice = Voice()
                await self.say(text)
                self.assertStopped()

    async def test_the_detector_does_not_pause_and_the_words_confirm_it(self):
        await self.say('something about the road', detector=True)
        self.assertTalkingOn()
        await self.say('torque table for stop', detector=True)    # our own words mixed in with theirs
        self.assertEqual(self.s.voice.did, ['stop'])

    async def test_the_detector_vouches_for_an_okay(self):
        await self.say('Okay.', detector=True)
        self.assertStopped()

    async def test_our_own_stop_coming_back_is_not_a_stop(self):
        self.s.reply_text = 'Press stop on the lift before you go under it.'
        await self.say('press stop on the lift', detector=True)
        self.assertTalkingOn()

    async def test_the_name_still_cuts_in(self):
        await self.say('Sparky, what about tomorrow')
        self.assertIn('stop', self.s.voice.did)
        self.assertEqual(self.s.brain.asked, ['what about tomorrow'])

    async def test_the_name_drops_a_reply_still_being_written(self):
        self.s.brain.busy = True
        await self.say('Sparky, what about tomorrow')
        self.assertEqual(self.s.brain.interrupted, 1)

    async def test_stop_reaches_a_running_job_while_talking_or_silent(self):
        for speaking in (True, False):
            with self.subTest(speaking=speaking):
                self.s.voice, self.s.brain = Voice(), Brain()
                if not speaking:
                    self.s.voice.finish()
                self.s.brain.busy = True
                await self.say('stop')
                self.assertEqual(self.s.brain.interrupted, 1)

    async def test_an_early_answer_is_still_taken(self):
        await self.say('the second one please', ends_first=True)
        self.assertEqual(self.s.brain.asked, ['the second one please'])

    async def test_faint_sound_or_our_own_voice_after_the_end_is_not_an_answer(self):
        for text, level in (('clunk went the thing', 200), ('torque table for the wheel bolts', 900)):
            with self.subTest(text=text):
                self.s.voice = Voice()
                await self.say(text, level=level, ends_first=True)
                self.assertEqual(self.s.brain.asked, [])


class StopWhileTalking(Case):
    """A "stop" read from the last moment of sound, before the utterance has ended."""

    async def test_it_halts_at_once_and_the_utterance_is_then_dropped(self):
        for text, detector in (('Stop.', False), ('Stop. Stop.', False), ('hey stop it', False),
                               ('the wheel stop', True), ('Stopped.', True)):
            with self.subTest(text=text):
                self.s.voice = Voice()
                await self.s.on_hearing(True)
                await self.s.on_stop_words(text, detector)
                self.assertStopped()
                await self.s.on_hearing(False)
                await self.s.on_utterance('torque table stop', 1.0, 0.1,
                                          {'level': 900, 'gate': 150, 'finished': time.monotonic()})
                self.assertEqual(self.s.brain.asked, [])

    async def test_chatter_about_stopping_does_not(self):
        for text, detector in (('We should stop.', True), ("don't stop", True), ('bus stop', True), ('Stopped.', False),
                               ('stop by the shop', True), ('the wheel stop', False), ('non-stop', True), ('okay', True)):
            with self.subTest(text=text):
                await self.s.on_stop_words(text, detector)
                self.assertTalkingOn()

    async def test_our_own_stop_coming_back_does_not(self):
        self.s.reply_text = 'Press stop on the lift before you go under it.'
        await self.s.on_stop_words('press stop on the', True)
        self.assertTalkingOn()

    async def test_not_with_barge_in_on(self):
        self.s.cfg['barge_in'] = True
        await self.s.on_stop_words('stop', True)
        self.assertTalkingOn()


class Listening(Case):
    """The face may only look like it is listening when what it hears is meant for Sparky."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.s.voice.finish()

    async def test_a_noise_shows_nothing(self):
        await self.s.set_state()
        for step in (lambda: self.s.on_hearing(True), lambda: self.s.on_processing(True),
                     lambda: self.s.on_hearing(False), lambda: self.s.on_utterance('', 1.0, 0.1)):
            await step()
            self.assertEqual(self.s.state, 'idle')

    async def test_the_name_detector_starts_it(self):
        await self.s.on_hearing(True)
        self.s.wake_heard(0.99)
        await asyncio.sleep(0)
        self.assertEqual(self.s.state, 'hearing')

    async def test_a_leftover_detector_hit_does_not_colour_the_next_noise(self):
        self.s.woke_early, self.s.woke_at = True, time.monotonic() - 30
        await self.s.on_hearing(True)
        self.assertEqual(self.s.state, 'idle')

    async def test_just_the_name_keeps_listening_until_the_window_closes(self):
        await self.s.on_hearing(True)
        await self.s.on_hearing(False)
        await self.s.on_utterance('Sparky.', 1.0, 0.1, {'level': 900, 'gate': 150, 'finished': time.monotonic()})
        self.assertEqual(self.s.state, 'hearing')
        self.s.attentive_until = 0
        await self.s.set_state()
        self.assertEqual(self.s.state, 'idle')


class BargeInOn(Case):
    barge_in = True

    async def test_speech_pauses_it_as_before(self):
        await self.say('stuff')
        self.assertEqual(self.s.voice.did, ['pause'])
        self.assertTrue(self.s.soft_hold)

    async def test_a_sentence_takes_over_as_before(self):
        await self.say('what is the torque on a hub nut')
        self.assertEqual(self.s.brain.asked, ['what is the torque on a hub nut'])


class Processing(Case):
    async def test_the_state_between_the_end_of_speech_and_the_words(self):
        s = self.s
        s.voice.finish()
        s.attentive_until = time.monotonic() + 60
        await s.on_hearing(True)
        self.assertEqual(s.state, 'hearing')
        await s.on_processing(True)
        self.assertEqual(s.state, 'processing')
        await s.on_processing(False)         # they went on after a pause
        self.assertEqual(s.state, 'hearing')
        await s.on_processing(True)
        await s.on_hearing(False)
        self.assertEqual(s.state, 'processing')
        s.attentive_until = 0
        await s.on_utterance('', 1.0, 0.1)
        self.assertEqual(s.state, 'idle')

    async def test_talking_over_keeps_the_speaking_face(self):
        await self.s.on_hearing(True)
        await self.s.on_processing(True)
        self.assertEqual(self.s.state, 'speaking')


if __name__ == '__main__':
    unittest.main()
