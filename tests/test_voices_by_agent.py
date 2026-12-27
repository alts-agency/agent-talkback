"""A voice per agent folder: the server keeps each talker it hears; the console names them and gives them voices.

No test makes a sound or touches the network.
"""
import copy
import json
import unittest
from unittest import mock

from test_sources import SettingsFile, talkback
from test_pacing import SHIPPED, local_voice
import console

VOICES = ["bram", "nadine", "tabitha", "gareth", "noelle", "meredith", "sabrina", "lucian", "weston", "vincent"]
HEYGEN = {"name": "HeyGen", "model": "heygen/x", "voice": "noelle", "voices": VOICES}
A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"


ORPHEUS = {"name": "Orpheus", "model": "canopy/y", "voice": "autumn", "voices": ["autumn", "troy"]}


def choice(source="openrouter", voice_set="HeyGen", voice="bram"):
    return {"source": source, "set": voice_set, "voice": voice}


def two_providers(folder, **groq):
    """OpenRouter (HeyGen) and Groq (Orpheus), both with a key, then Phonon."""
    key = folder / "a.local"
    key.write_text("a-key", encoding="utf-8")
    first = {"id": "openrouter", "label": "OpenRouter", "engine": "openai", "base_url": "https://one.test/v1",
             "key": f"file:{key}", "set": "HeyGen", "sets": [HEYGEN]}
    second = dict({"id": "groq", "label": "Groq", "engine": "openai", "base_url": "https://two.test/v1",
                   "key": f"file:{key}", "set": "Orpheus", "sets": [ORPHEUS]}, **groq)
    return [first, second, SHIPPED["phonon"]]


def talker(talker_id=A, name="shop", folder="work/shop"):
    return {"id": talker_id, "name": name, "folder": folder}


def row(**parts):
    return dict({"name": "shop", "folder": "work/shop", "voice": None,
                 "first": "2026-11-27 01:00:00", "last": "2026-11-27 01:00:00"}, **parts)


class Pick(SettingsFile):
    def config(self, **groq):
        return self.settings({"version": talkback.SETTINGS_VERSION,
                              "sources": two_providers(self.dir, **groq)})

    def test_with_no_other_voice_it_is_the_sets_main_voice(self):
        for voices in ([], ["noelle"]):
            self.assertEqual(talkback.given_voice({}, A, "openrouter", dict(HEYGEN, voices=voices)), "noelle")

    def test_a_custom_voice_is_its_source_set_and_voice(self):
        entry, voice_set = talkback.custom_voice(self.config(), row(voice=choice("groq", "Orpheus", "troy")))
        self.assertEqual((entry["id"], voice_set["name"], voice_set["voice"], voice_set["model"]),
                         ("groq", "Orpheus", "troy", "canopy/y"))

    def test_a_choice_that_is_no_longer_there_is_no_custom_voice(self):
        settings = self.config()
        for gone in (None, choice("nope"), choice(voice_set="nope"), choice(voice="autumn")):
            self.assertIsNone(talkback.custom_voice(settings, row(voice=gone)), gone)
        self.assertIsNone(talkback.custom_voice(settings, None))
        self.assertIsNone(talkback.custom_voice(self.config(enabled=False), row(voice=choice("groq", "Orpheus", "troy"))))


SIX = dict(ORPHEUS, voices=["autumn", "diana", "hannah", "austin", "daniel", "troy"])   # autumn is the main voice
IDS = [f"00000000-0000-4000-8000-{number:012}" for number in range(14)]


def holds(voice, source="groq", voice_set="Orpheus"):
    return {source: {voice_set: voice}}


def given(talkers, talker_id=A, voice_set=SIX):
    return talkback.given_voice(talkers, talker_id, "groq", voice_set)


class Given(unittest.TestCase):
    """The rule: the voice the fewest talkers have, the set's main voice last, chance among equals."""

    def hand_out(self, ids):
        talkers = {}
        for talker_id in ids:
            talkers[talker_id] = row(given=holds(given(talkers, talker_id)))
        return [talkers[talker_id]["given"]["groq"]["Orpheus"] for talker_id in ids]

    def test_six_voices_and_fourteen_talkers_spread_evenly_the_main_voice_last(self):
        voices = self.hand_out(IDS)
        for taken in range(1, len(IDS) + 1):
            counts = [voices[:taken].count(voice) for voice in SIX["voices"]]
            self.assertLessEqual(max(counts) - min(counts), 1, voices[:taken])
            self.assertEqual(voices[:taken].count("autumn"), min(counts), voices[:taken])
        self.assertEqual((voices[5], voices[11]), ("autumn", "autumn"))

    def test_equals_are_left_to_chance_and_the_same_talker_is_answered_the_same(self):
        firsts = [given({}, talker_id) for talker_id in IDS]
        self.assertGreater(len(set(firsts)), 2)
        self.assertEqual(firsts, [given({}, talker_id) for talker_id in IDS])    # a preview does not move

    def test_a_given_voice_is_kept_however_many_share_it(self):
        talkers = {talker_id: row(given=holds("troy")) for talker_id in (A, B, IDS[0])}
        self.assertEqual(given(talkers), "troy")

    def test_a_given_voice_that_left_the_set_is_given_again_by_the_rule(self):
        others = dict(zip(IDS, SIX["voices"][1:5]))                   # every voice but autumn and troy is taken
        talkers = {key: row(given=holds(voice)) for key, voice in others.items()}
        talkers[A] = row(given=holds("gone"))
        self.assertEqual(given(talkers), "troy")

    def test_custom_voices_pointing_into_the_set_count(self):
        talkers = {key: row(voice=choice("groq", "Orpheus", voice)) for key, voice in zip(IDS, SIX["voices"][1:5])}
        self.assertEqual(given(talkers), "troy")

    def test_one_talker_with_the_same_voice_given_and_chosen_counts_once(self):
        two = dict(ORPHEUS, voices=["autumn", "diana", "troy"])
        talkers = {IDS[0]: row(voice=choice("groq", "Orpheus", "diana"), given=holds("diana")),
                   IDS[1]: row(given=holds("troy")), IDS[2]: row(given=holds("troy")),
                   IDS[3]: row(given=holds("autumn")), IDS[4]: row(given=holds("autumn"))}
        self.assertEqual(given(talkers, voice_set=two), "diana")

    def test_each_source_and_set_is_counted_by_itself(self):
        elsewhere = {key: row(given={"groq": {"Other": "troy"}, "openrouter": {"Orpheus": "troy"}},
                              voice=choice("openrouter", "Orpheus", "troy")) for key in IDS[:5]}
        self.assertEqual(sorted({given(elsewhere, talker_id) for talker_id in IDS}),
                         sorted({given({}, talker_id) for talker_id in IDS}))


class FromTheRequest(unittest.TestCase):
    def test_a_good_talker_is_kept_with_its_lengths_capped(self):
        clean = talkback.clean_talker({"id": A.upper(), "name": "n" * 200, "folder": "f" * 500, "voice": "bram"})
        self.assertEqual(clean, {"id": A, "name": "n" * talkback.MAX_NAME, "folder": "f" * 120})

    def test_anything_else_is_no_talker(self):
        for raw in (None, "shop", [], {}, {"id": "shop"}, {"id": 4}):
            self.assertIsNone(talkback.clean_talker(raw), raw)


class Table(SettingsFile):
    def rows(self):
        return talkback.Settings()["talkers"]

    def test_the_first_speech_registers_the_talker_with_the_files_name(self):
        self.settings().note_talker(talker(), "2026-11-27 01:00:00")
        self.assertEqual(self.rows(), {A: row()})

    def test_a_later_send_moves_only_last_heard(self):
        settings = self.settings()
        settings.note_talker(talker(), "2026-11-27 01:00:00")
        console_side = talkback.Settings()
        self.assertTrue(console_side.set_talker(A, voice=choice()))
        settings.note_talker(talker(name="renamed-in-file", folder="x/y"), "2026-11-28 09:00:00")
        self.assertEqual(self.rows()[A], row(voice=choice(), edited=True, last="2026-11-28 09:00:00"))

    def test_a_console_change_keeps_what_the_server_wrote_since(self):
        console_side = self.settings()
        console_side.note_talker(talker(), "2026-11-27 01:00:00")
        talkback.Settings().note_talker(talker(B, "blog"), "2026-11-27 02:00:00")
        console_side.set_talker(A, voice=choice())
        self.assertEqual(sorted(self.rows()), [A, B])
        self.assertEqual(self.rows()[A]["voice"], choice())

    def test_a_given_voice_is_kept_across_a_reload_per_source_and_set(self):
        settings = self.settings()
        settings.note_talker(talker(), "2026-11-27 01:00:00", holds("troy"))
        settings.note_talker(talker(), "2026-11-27 01:00:00", holds("weston", "openrouter", "HeyGen"))
        settings.note_talker(talker(), "2026-11-27 01:00:00", {"groq": {"Other": "diana"}})
        settings.reload()
        self.assertEqual(self.rows()[A]["given"], {"groq": {"Orpheus": "troy", "Other": "diana"},
                                                   "openrouter": {"HeyGen": "weston"}})

    def test_the_server_and_the_console_do_not_lose_each_others_changes_to_given_voices(self):
        server = self.settings()
        server.note_talker(talker(), "2026-11-27 01:00:00", holds("troy"))
        console_side = talkback.Settings()
        server.note_talker(talker(B, "blog"), "2026-11-27 02:00:00", holds("diana"))
        console_side.set_talker(A, voice=choice())                  # read before B was heard
        server.note_talker(talker(), "2026-11-27 03:00:00",          # chosen before the console wrote
                           holds("weston", "openrouter", "HeyGen"))
        self.assertEqual(self.rows()[B]["given"], holds("diana"))
        self.assertEqual((self.rows()[A]["voice"], self.rows()[A]["given"]),
                         (choice(), {**holds("troy"), **holds("weston", "openrouter", "HeyGen")}))

    def test_given_voices_that_cannot_be_read_are_left_out_of_the_row(self):
        for broken in ("troy", [], {}, {"groq": "troy"}, {"groq": {}}, {"groq": {"Orpheus": 4}},
                       {"groq": {"Orpheus": ""}}):
            self.settings({"version": talkback.SETTINGS_VERSION, "talkers": {A: row(given=broken)}})
            self.assertEqual(self.rows(), {A: row()}, broken)

    def test_setting_an_unknown_talker_says_so(self):
        self.assertFalse(self.settings().set_talker(A, voice=choice()))

    def test_the_table_stays_small_and_never_drops_one_that_was_set(self):
        settings = self.settings()
        with mock.patch.object(talkback, "MAX_TALKERS", 3):
            ids = [f"00000000-0000-4000-8000-{number:012}" for number in range(5)]
            settings.note_talker(talker(ids[0]), "2026-01-00")
            settings.set_talker(ids[0], voice=choice())
            for number in range(1, 5):
                settings.note_talker(talker(ids[number]), f"2026-01-0{number}")
        self.assertEqual(sorted(self.rows()), [ids[0], ids[3], ids[4]])

    def test_unusable_rows_are_dropped_and_old_keys_go(self):
        self.settings({"version": talkback.SETTINGS_VERSION, "project_voices": {"blog": "vincent"},
                       "projects_heard": [], "talkers": {A: row(), B: "x", "nope": row()}})
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual(saved["talkers"], {A: row()})
        self.assertNotIn("project_voices", saved)
        self.assertNotIn("projects_heard", saved)

    def migrated(self, **old):
        sources = two_providers(self.dir)
        self.settings({"version": 5, "primary": "openrouter", "sources": sources,
                       "talkers": {A: dict(row(), **old)}})
        return self.rows()[A]

    def test_a_row_marked_primary_becomes_the_old_primarys_voice(self):
        kept = self.migrated(primary=True, edited=True)
        self.assertEqual(kept, row(voice=choice(voice="noelle"), edited=True))

    def test_a_row_with_a_voice_name_becomes_that_voice_of_the_primary_set(self):
        self.assertEqual(self.migrated(voice="weston", primary=False), row(voice=choice(voice="weston")))

    def test_an_automatic_row_stays_automatic_and_a_new_choice_survives_a_load(self):
        self.assertEqual(self.migrated(primary=False), row())
        self.assertEqual(self.migrated(voice=choice("groq", "Orpheus", "troy"))["voice"],
                         choice("groq", "Orpheus", "troy"))

    def test_a_choice_missing_a_part_is_automatic(self):
        self.assertIsNone(self.migrated(voice={"source": "groq", "voice": "troy"})["voice"])

    def test_the_status_page_names_no_folder_and_no_python(self):
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "talkers": {A: row()},
                                  "pythonw": r"C:\Python\pythonw.exe"})
        view = talkback.status_view(settings)
        self.assertNotIn("talkers", view)
        self.assertNotIn("pythonw", view)

    def test_the_stored_python_is_carried_through_every_load(self):
        self.settings({"version": talkback.SETTINGS_VERSION, "pythonw": r"C:\Python\pythonw.exe"}).reload()
        self.assertEqual(talkback.Settings()["pythonw"], r"C:\Python\pythonw.exe")


class Started(SettingsFile):
    """Talkback keeps the Python it runs on, so a send from any other Python can start it."""

    def test_the_running_pythonw_is_stored(self):
        settings = self.settings()
        with mock.patch.dict("sys.modules", {"pystray": mock.Mock(), "PIL": mock.Mock()}), \
                mock.patch.object(talkback.sys, "executable", r"C:\Py\python.exe"):
            talkback.keep_pythonw(settings)
        self.assertEqual(talkback.Settings()["pythonw"], r"C:\Py\pythonw.exe")

    def test_a_python_that_cannot_show_the_tray_is_not_stored(self):
        settings = self.settings()
        with mock.patch.dict("sys.modules", {"pystray": None}):
            talkback.keep_pythonw(settings)
        self.assertEqual(settings["pythonw"], "")


class Spoken(SettingsFile):
    REPLY = "**In short:** The build is green again. **From you:** Nothing."

    def setUp(self):
        super().setUp()
        self.config = self.settings({
            "version": talkback.SETTINGS_VERSION, "sources": two_providers(self.dir),
            "talkers": {B: row(voice=choice("groq", "Orpheus", "troy"))}})

    def speak(self, who, broken=(), **extra):
        """What was asked for, in order: (address, model, voice), or Phonon's voice."""
        asked = []

        def keyed(text, entry, key, path, **kwargs):
            asked.append((entry["base_url"].split("/")[2], entry["model"], entry["voice"]))
            if asked[-1][0] in broken:
                raise RuntimeError("503")

        with mock.patch.multiple(talkback, play=lambda path, stop, volume=100: "ended", openai_to_file=keyed,
                                 audio_sessions=lambda: [], **local_voice(made=lambda _, voice: asked.append(voice))):
            talkback.Speaker(self.config).speak(self.REPLY, "test", talker=who, **extra)
        return asked

    def given(self, talker_id=A):
        return talkback.Settings()["talkers"][talker_id]["given"]

    def test_a_new_talker_speaks_automatically_and_is_registered(self):
        (asked,) = self.speak(talker())
        self.assertEqual(asked[:2], ("one.test", "heygen/x"))
        self.assertIn(asked[2], VOICES)
        self.assertNotEqual(asked[2], "noelle")
        self.assertEqual(self.given(), holds(asked[2], "openrouter", "HeyGen"))
        self.assertEqual(talkback.Settings()["talkers"][A]["voice"], None)
        self.assertEqual(talkback.active_set(talkback.Settings().source())["voice"], "noelle")

    def test_a_custom_voice_speaks_through_its_own_source_and_set(self):
        self.assertEqual(self.speak(talker(B)), [("two.test", "canopy/y", "troy")])
        self.assertEqual(talkback.Settings()["sources"][0]["id"], "openrouter")

    def test_when_its_source_fails_each_fallback_speaks_the_voice_it_gave_this_talker(self):
        asked = self.speak(talker(B), broken=("two.test", "one.test"))
        kept = self.given(B)
        self.assertEqual(sorted(kept), ["openrouter", "phonon"])   # its own source speaks the custom voice only
        self.assertEqual(asked[0], ("two.test", "canopy/y", "troy"))
        self.assertEqual((asked[1][2], asked[2]),
                         (kept["openrouter"]["HeyGen"], kept["phonon"]["Phonon 31M"]))
        self.assertNotIn("noelle", (asked[1][2],))                    # not the set's main voice, all being free
        self.assertEqual(asked[2], kept["phonon"]["Phonon 31M"])
        self.assertEqual(talkback.Settings()["talkers"][B]["voice"], choice("groq", "Orpheus", "troy"))

    def test_a_custom_voice_that_is_gone_speaks_automatically(self):
        self.config.set_talker(B, voice=choice("groq", "Orpheus", "bram"))
        (asked,) = self.speak(talker(B))
        self.assertEqual(asked[2], self.given(B)["openrouter"]["HeyGen"])

    def test_the_voice_is_kept_after_a_restart_and_when_others_take_theirs(self):
        first = self.speak(talker())
        for talker_id in IDS:
            self.speak(talker(talker_id))
        self.config = talkback.Settings()
        self.assertEqual(self.speak(talker()), first)

    def test_a_new_top_provider_gives_a_voice_of_its_own_and_the_old_one_stays_kept(self):
        first = self.speak(talker())[0][2]
        self.config.move_source("groq", -1)
        second = self.speak(talker())[0][2]
        self.assertEqual(self.given(), {**holds(first, "openrouter", "HeyGen"), **holds(second)})
        self.assertIn(second, ORPHEUS["voices"])
        self.config.move_source("groq", 1)
        self.assertEqual(self.speak(talker())[0][2], first)

    def test_a_kept_voice_that_left_the_set_is_replaced_in_the_settings(self):
        self.config.note_talker(talker(), "2026-11-27 01:00:00", holds("gone", "openrouter", "HeyGen"))
        asked = self.speak(talker())[0][2]
        self.assertIn(asked, VOICES)
        self.assertEqual(self.given(), holds(asked, "openrouter", "HeyGen"))

    def test_a_console_test_gives_no_voice(self):
        self.speak(talker(B), set_name="HeyGen", voice="weston")
        self.assertNotIn("given", talkback.Settings()["talkers"][B])

    def test_no_talker_is_the_top_voice(self):
        self.assertEqual(self.speak(None), [("one.test", "heygen/x", "noelle")])
        self.assertEqual(list(talkback.Settings()["talkers"]), [B])

    def test_a_given_voice_wins_over_a_custom_one_and_registers_nobody(self):
        self.assertEqual(self.speak(talker(B), set_name="HeyGen", voice="weston"),
                         [("one.test", "heygen/x", "weston")])
        self.assertEqual(self.speak(talker(), set_name="HeyGen", voice="weston")[0][2], "weston")
        self.assertNotIn(A, talkback.Settings()["talkers"])

    def test_each_fallback_source_speaks_in_the_voice_it_gave_this_talker(self):
        asked = self.speak(talker(), broken=("one.test", "two.test"))
        kept = self.given()
        self.assertEqual(sorted(kept), ["groq", "openrouter", "phonon"])
        self.assertEqual(asked[-1], kept["phonon"]["Phonon 31M"])
        self.assertEqual(self.speak(talker(), broken=("one.test", "two.test")), asked)

    def test_two_talkers_on_the_backup_do_not_sound_the_same(self):
        self.assertNotEqual(self.speak(talker(A), broken=("one.test",))[-1],
                            self.speak(talker(IDS[0]), broken=("one.test",))[-1])

    def test_nothing_spoken_registers_nobody(self):
        self.config["enabled"] = False
        self.speak(talker())
        self.assertNotIn(A, talkback.Settings()["talkers"])

    def test_a_talker_switched_off_reaches_no_provider_and_no_words_are_picked(self):
        self.config.set_talker(B, speaks=False)
        with mock.patch.object(talkback, "what_to_say") as picked, mock.patch.object(talkback, "log") as log,                 mock.patch.object(talkback, "key_for") as key:
            self.assertEqual(self.speak(talker(B, name="renamed-in-the-file")), [])
        picked.assert_not_called()
        key.assert_not_called()
        log.assert_called_once_with("test: not spoken (shop is off)")      # the name settings.json keeps
        saved = talkback.Settings()["talkers"][B]                           # as the next start reads it
        self.assertEqual((saved["speaks"], saved["voice"], saved["last"]),
                         (False, choice("groq", "Orpheus", "troy"), "2026-11-27 01:00:00"))

    def test_the_running_program_hears_the_switch_on_reload_and_on_again_keeps_the_voice(self):
        running = talkback.Speaker(self.config)
        talkback.Settings().set_talker(B, speaks=False)                     # the console, another process
        self.config.reload()                                                # what POST /reload does
        with mock.patch.object(talkback, "what_to_say") as picked:
            running.speak(self.REPLY, "test", talker=talker(B))
        picked.assert_not_called()
        talkback.Settings().set_talker(B, speaks=True)
        self.config.reload()
        self.assertEqual(self.speak(talker(B)), [("two.test", "canopy/y", "troy")])
        self.assertNotIn("speaks", talkback.Settings()["talkers"][B])

    def test_one_folder_off_leaves_the_others_speaking(self):
        self.config.set_talker(B, speaks=False)
        self.assertEqual(len(self.speak(talker(A))), 1)
        self.assertEqual(len(self.speak(None)), 1)

    def test_the_queue_hands_the_talker_to_the_speaker(self):
        speaker = talkback.Speaker(self.config)
        speaker.items.put({"text": self.REPLY, "source": "test", "talker": talker()})
        with mock.patch.object(speaker, "speak", side_effect=SystemExit) as speak, self.assertRaises(SystemExit):
            speaker.run()                       # SystemExit ends the endless loop after the one item
        self.assertEqual(speak.call_args.args[5], talker())


class SaysTheName(SettingsFile):
    """The talker's name, as the tab Agents holds it, is a sentence of its own before the reply."""

    REPLY = "**In short:** The build is green again. **From you:** Nothing."

    def config(self, **extra):
        return self.settings(dict({"version": talkback.SETTINGS_VERSION, "sources": two_providers(self.dir)}, **extra))

    def said(self, settings, who, **kwargs):
        texts = []
        with mock.patch.multiple(talkback, play=lambda *args: "ended", audio_sessions=lambda: [],
                                 openai_to_file=lambda text, *a, **k: texts.append(text),
                                 **local_voice(made=lambda text, _: texts.append(text))):
            talkback.Speaker(settings).speak(self.REPLY, "test", talker=who, **kwargs)
        return texts

    def plain(self):
        return talkback.what_to_say(self.REPLY)[0]

    def test_it_is_on_unless_switched_off(self):
        self.assertIs(self.config()["say_names"], True)
        self.assertIs(self.config(say_names=False)["say_names"], False)

    def test_the_name_comes_first_as_its_own_sentence(self):
        self.assertEqual(self.said(self.config(), talker()), ["shop. " + self.plain()])

    def test_the_bold_name_of_the_list_is_said_not_the_one_the_folder_sends(self):
        settings = self.config(talkers={A: row(name="Store keeper", folder="alts/margincheck")})
        self.assertEqual(self.said(settings, talker(name="BuffBuy")), ["margincheck. " + self.plain()])

    def test_a_folder_not_yet_listed_is_said_as_the_list_will_show_it(self):
        self.assertEqual(self.said(self.config(), talker(name="Robin", folder="work/web-shop")),
                         ["web-shop. " + self.plain()])

    def test_without_a_folder_the_name_sent_is_what_the_list_shows(self):
        self.assertEqual(self.said(self.config(), talker(name="Ren", folder="")), ["Ren. " + self.plain()])

    def test_the_list_and_the_voice_use_the_same_name(self):
        settings = self.config(talkers={A: row(name="x", folder="alts/margincheck"), B: row(name="Ren", folder="")})
        self.assertEqual(sorted(talkback.shown_name(item) for item in console.talker_rows(settings)),
                         ["Ren", "margincheck"])

    def test_a_name_that_ends_a_sentence_gets_no_second_stop(self):
        settings = self.config(talkers={A: row(folder="work/Yahoo!")})
        self.assertEqual(self.said(settings, talker()), ["Yahoo! " + self.plain()])

    def test_switched_off_no_name_is_said(self):
        self.assertEqual(self.said(self.config(say_names=False), talker()), [self.plain()])

    def test_no_talker_and_console_tests_say_no_name(self):
        settings = self.config()
        self.assertEqual(self.said(settings, None), [self.plain()])
        self.assertEqual(self.said(settings, talker(), set_name="HeyGen", voice="bram"), [self.plain()])
        self.assertEqual(self.said(settings, talker(), only="groq"), [self.plain()])

    def test_the_log_counts_the_reply_alone_and_never_the_name(self):
        self.said(self.config(), talker(folder="work/Unmistakable"))
        log = (self.dir / "talkback.log").read_text(encoding="utf-8")
        self.assertIn(f"{len(self.plain())} of {len(self.REPLY)} chars", log)
        self.assertNotIn("Unmistakable", log)

    def heard(self, reply, folder="alts/talkback", name="talkback", **extra):
        """The words that reach the voice for this reply, through the real queue."""
        settings, texts = self.config(**extra), []
        with mock.patch.multiple(talkback, play=lambda *args: "ended", audio_sessions=lambda: [], _com_init=lambda: None,
                                 openai_to_file=lambda text, *a, **k: texts.append(text)):
            speaker = talkback.Speaker(settings)
            speaker.items.put({"text": reply, "source": "test", "talker": talker(name=name, folder=folder)})
            queued = speaker.items.get()        # SystemExit ends the endless loop after the one item
            with mock.patch.object(speaker.items, "get", side_effect=[queued, SystemExit]), \
                    self.assertRaises(SystemExit):
                speaker.run()
        (text,) = texts
        return text

    def test_a_reply_that_begins_with_its_agents_name_gets_no_second_one(self):
        # A spaced dash is said as a comma, in every reply.
        self.assertEqual(self.heard("**In short:** Talkback - The audit is done."), "Talkback, The audit is done.")
        self.assertEqual(self.heard("**In short:** BuffBuy - The app is out.", "alts/margincheck", "BuffBuy"),
                         "BuffBuy, The app is out.")
        log = (self.dir / "talkback.log").read_text(encoding="utf-8")
        for word in ("audit", "BuffBuy", "margincheck", "The app"):
            self.assertNotIn(word, log)

    def test_a_reply_without_its_name_or_that_only_begins_a_sentence_with_it_gets_it(self):
        for said in ("The audit is done.", "Talkback now speaks on Mac.", "Talkback, as of today, speaks on Mac.",
                     "Talkback.py is fixed.", "Talkback:8080 is taken.", "Talkback-server - it runs again.",
                     "Talkbacks: two of them run.", "Talkback -now- speaks."):
            self.assertEqual(self.heard(f"**In short:** {said}"), "talkback. " + said.replace(" - ", ", "), said)

    def test_with_names_off_every_reply_is_as_it_was_written(self):
        for said in ("Talkback: The audit is done.", "The audit is done."):
            self.assertEqual(self.heard(f"**In short:** {said}", say_names=False), said)

    def test_the_ways_an_agent_writes_its_own_name(self):
        for folder, name, reply in (
                ("alts/web_shop.app", "x", "Web-Shop App: The build is green."),
                ("alts/web-shop", "x", "**web shop** \u2014 The build is green."),
                ("alts/web-shop", "x", "**In short:** `web-shop` \u2013 The build is green."),
                ("alts/web-shop", "x", "> **In short:** **WebShop.** The build is green."),
                ("alts/web-shop", "x", "Webshop -- The build is green.\n\n" + "More of it. " * 90),
                ("alts/web-shop", "x", "Web-shop -\nThe build is green."),
                ("alts/Shop - Copy", "x", "Shop - Copy - The build is green."),
                ("alts/json-api", "x", "JSON API: The build is green."),
                ("alts/c++ (new)", "x", "C++ (new): The build is green."),
                ("alts/cafe\u0301", "x", "Caf\u00c9 : The build is green."),
                ("", "Ren", "Ren. The build is green.")):
            text = self.heard(reply, folder, name)
            self.assertEqual(text, talkback.what_to_say(reply)[0], reply)

    def test_a_dash_inside_the_bold_or_italics_counts(self):
        for lead in ("**Talkback -**", "**Talkback \u2014**", "**Talkback \u2013**", "*Talkback -*", "Talkback **-**",
                     "__Talkback -__"):
            self.assertEqual(self.heard(f"**In short:** {lead} The audit is done."), "Talkback, The audit is done.", lead)
        self.assertEqual(self.heard("**Talkback --** The audit is done."), "Talkback -- The audit is done.")

    def test_at_the_length_limit_the_words_that_are_said_are_the_ones_judged(self):
        for head, short, long in (
                ("# Talkback: report - now\n\nThe audit - is done.\n\n", "Talkback: report, now",
                 "talkback. The audit, is done."),
                ("# Weekly report\n\nTalkback - The audit is done.\n\n", "talkback. Weekly report",
                 "Talkback, The audit is done.")):
            for length in range(talkback.MAX_CHARS - 3, talkback.MAX_CHARS + 5):
                text = self.heard(head + "x" * (length - len(head)))
                self.assertEqual(text.split("\n")[0], short if length <= talkback.MAX_CHARS else long, length)

    def test_a_name_that_speech_respells_counts_in_any_capitals(self):
        for folder, written in (("F2F", "f2f"), ("f2f", "F2F"), ("F2F-json", "f2f-JSON"), ("JSON_tools", "json tools"),
                                ("json_tools", "JSON-tools"), ("pr-api", "PR api")):
            reply = f"**In short:** {written}: The audit is done."
            self.assertEqual(self.heard(reply, "alts/" + folder), talkback.what_to_say(reply)[0], folder)

    def test_a_name_from_its_row_counts_and_one_of_only_dots_does_not(self):
        rows = {A: row(name="Store keeper", folder="alts/margincheck")}
        self.assertEqual(self.heard("Storekeeper: The app is out.", talkers=rows), "Storekeeper: The app is out.")
        self.assertEqual(self.heard("... The app is out.", "", "..."), "... ... The app is out.")


class ConsoleSaves(SettingsFile):
    """The console holds settings.json as it read it; the program may have given a voice since."""

    def setUp(self):
        super().setUp()
        loaded = self.settings({"version": talkback.SETTINGS_VERSION,
                                "sources": two_providers(self.dir), "talkers": {B: row(folder="work/blog")}})
        self.app = mock.Mock(settings=loaded)                       # the real methods, no window
        self.app.save_and_reload = lambda: console.Console.save_and_reload(self.app)
        self.app._save_and_reload = lambda *args: console.Console._save_and_reload(self.app, *args)
        talkback.Settings().note_talker(talker(), "2026-11-27 01:00:00", holds("troy"))   # the program, since
        talkback.Settings().note_talker(talker(B), "2026-11-27 02:00:00", holds("diana"))
        patch = mock.patch.multiple(console, reload_running=mock.Mock(return_value=False), threading=mock.Mock())
        patch.start()
        self.addCleanup(patch.stop)

    def saved(self):
        """The file as the next reader finds it, once the program's rows are checked to be in it."""
        settings = talkback.Settings()
        self.assertEqual({key: kept.get("given") for key, kept in settings["talkers"].items()},
                         {A: holds("troy"), B: holds("diana")})
        return settings

    def choose(self, source_id, set_name, voice):
        dialog = mock.Mock(app=self.app, entry=self.app.settings.source(source_id))
        console.VoiceDialog.choose(dialog, {"set": set_name, "voice": voice})
        self.assertEqual(talkback.active_set(dialog.entry)["voice"], voice)    # what the open dialog marks next

    def provider(self, entry, name):
        fields = {"name": name, "endpoint": "https://three.test/v1"}
        if entry is None:                       # Add provider has these fields; Edit provider has key rows instead
            fields.update(key="", model="m/z", limit="")
        dialog = mock.Mock(app=self.app, entry=entry, work=copy.deepcopy(entry), text=lambda key: fields[key])
        dialog._new_spec = lambda title: console.ProviderDialog._new_spec(dialog, title)
        dialog.chosen_voice = lambda: ("zed", ["zed"])         # what Add provider's voice part gives
        dialog.typed_keys = lambda: [(1, "")]                  # Edit provider with its saved key left alone
        console.ProviderDialog.save(dialog)
        return dialog

    def test_moving_a_provider_up(self):
        self.app.provider_lines = {}
        console.Console.move_provider(self.app, "groq", -1)
        self.assertEqual(self.saved()["sources"][0]["id"], "groq")

    def test_picking_a_voice_keeps_the_order(self):
        self.choose("groq", "Orpheus", "troy")
        settings = self.saved()
        self.assertEqual((settings["sources"][0]["id"], talkback.active_set(settings.source("groq"))["voice"]),
                         ("openrouter", "troy"))

    def test_picking_a_phonon_voice(self):
        self.choose("phonon", "Phonon 31M", "Tilly")
        self.assertEqual(talkback.active_set(self.saved().source("phonon"))["voice"], "Tilly")

    def test_editing_a_provider(self):
        self.provider(self.app.settings.source("groq"), "Renamed").message.assert_not_called()
        self.assertEqual(self.saved().source("groq")["label"], "Renamed")

    def test_the_first_key_of_a_provider_moves_it_to_the_top_and_a_later_one_does_not(self):
        groq = self.app.settings.source("groq")
        groq["key"] = "file:secrets/groq.local"                     # no key file yet
        self.app.settings.save()
        typed = [(1, "made-up-key")]

        def save():
            dialog = mock.Mock(app=self.app, entry=self.app.settings.source("groq"),
                               work=copy.deepcopy(self.app.settings.source("groq")),
                               text=lambda key: {"name": "Groq", "endpoint": "https://two.test/v1"}[key])
            dialog.typed_keys = lambda: typed
            console.ProviderDialog.save(dialog)
            dialog.message.assert_not_called()
            return [entry["id"] for entry in talkback.Settings()["sources"]]

        self.assertEqual(save(), ["groq", "openrouter", "phonon"])
        self.app.settings.move_source("groq", 1)
        typed = [(1, ""), (2, "another-made-up-key")]
        self.assertEqual(save(), ["openrouter", "groq", "phonon"])

    def test_adding_a_provider(self):
        self.provider(None, "Third").message.assert_not_called()
        self.assertIn("Third", [entry["label"] for entry in self.saved()["sources"]])

    def test_the_agent_name_switch(self):
        console.Console.toggle_names(self.app, False)
        self.assertFalse(self.saved()["say_names"])

    def test_the_speaking_switch(self):
        console.Console.toggle_speaking(self.app, False)
        self.assertFalse(self.saved()["enabled"])

    def test_the_hold_switch(self):
        self.app.hold_switch.faded = False
        console.Console.toggle_hold(self.app, True)
        self.assertTrue(self.saved()["hold"])

    def test_both_sliders(self):
        console.Console.set_volume(self.app, 50)
        talkback.Settings().note_talker(talker(), "2026-11-27 03:00:00", {"groq": {"Other": "austin"}})
        console.Console.set_lower_others(self.app, 70)
        settings = talkback.Settings()
        self.assertEqual((settings["volume"], settings["lower_others"]), (50, 70))
        self.assertEqual(settings["talkers"][A]["given"], {"groq": {"Orpheus": "troy", "Other": "austin"}})


class ConsoleRows(SettingsFile):
    """What the list on the tab Agents shows."""

    def config(self, talkers):
        return self.settings({"version": talkback.SETTINGS_VERSION,
                              "sources": two_providers(self.dir), "talkers": talkers})

    def test_the_last_heard_is_first_each_with_the_voice_of_now(self):
        rows = console.talker_rows(self.config({
            A: row(last="2026-11-27 01:00:00"),
            B: row(folder="work/blog", voice=choice("groq", "Orpheus", "troy"), last="2026-11-27 03:00:00")}))
        self.assertEqual([(r["id"], r["folder"], r["on"]) for r in rows],
                         [(B, "work/blog", True), (A, "work/shop", False)])
        self.assertEqual(rows[0]["label"], "troy (Orpheus | Groq)")

    def test_an_automatic_row_shows_the_voice_it_was_given(self):
        only = console.talker_rows(self.config({A: row(given=holds("weston", "openrouter", "HeyGen"))}))[0]
        self.assertEqual((only["label"], only["choice"]), ("weston (HeyGen | OpenRouter)", choice(voice="weston")))

    def test_a_row_with_no_voice_yet_shows_the_one_it_then_speaks_in_and_showing_gives_none(self):
        settings = self.config({A: row(), B: row(given=holds("bram", "openrouter", "HeyGen"))})
        shown = {r["id"]: r["choice"]["voice"] for r in console.talker_rows(settings)}
        self.assertNotIn(shown[A], ("bram", "noelle"))
        self.assertNotIn("given", talkback.Settings()["talkers"][A])
        with mock.patch.multiple(talkback, play=lambda *args: "ended", openai_to_file=mock.DEFAULT) as fake:
            talkback.Speaker(settings).speak(Spoken.REPLY, "test", talker=talker())
        fake["openai_to_file"].assert_called_once()
        self.assertEqual(fake["openai_to_file"].call_args.args[1]["voice"], shown[A])

    def test_a_choice_that_is_gone_shows_what_speaks_and_names_what_was_lost(self):
        only = console.talker_rows(self.config({A: row(voice=choice(voice="autumn"))}))[0]
        automatic = console.automatic_choice(self.config({A: row()}), A)["voice"]
        self.assertEqual((only["on"], only["label"], only["lacking"]),
                         (True, f"{automatic} (HeyGen | OpenRouter)", "autumn"))

    def test_a_row_says_whether_its_folder_speaks_and_keeps_its_voice_when_it_does_not(self):
        rows = console.talker_rows(self.config({
            A: row(last="2026-11-27 01:00:00"),
            B: row(speaks=False, voice=choice("groq", "Orpheus", "troy"), last="2026-11-27 03:00:00")}))
        self.assertEqual([(r["id"], r["speaks"], r["on"]) for r in rows], [(B, False, True), (A, True, False)])
        self.assertEqual(rows[0]["choice"]["voice"], "troy")

    def test_a_talker_with_no_folder_shows_its_name(self):
        self.assertEqual(console.talker_rows(self.config({A: row(folder="")}))[0]["folder"], "shop")

    def test_switching_on_starts_from_the_voice_it_has_been_speaking_in(self):
        settings = self.config({A: row(given=holds("lucian", "openrouter", "HeyGen"))})
        self.assertEqual(console.automatic_choice(settings, A), choice(voice="lucian"))


class MiddleCut(unittest.TestCase):
    def test_short_text_is_unchanged(self):
        self.assertEqual(console.middle_cut("alts", 20, len), "alts")

    def test_long_text_is_cut_in_the_middle_to_fit(self):
        text = "abcdefghijklmnop"
        width = 10
        cut = console.middle_cut(text, width, len)
        self.assertEqual(len(cut), width)
        self.assertIn("\u2026", cut)

    def test_the_head_is_at_most_one_character_longer_than_the_tail(self):
        text = "abcdefghijklmnopqrstuvwxyz"
        cut = console.middle_cut(text, 15, len)
        head, tail = cut.split("\u2026", 1)
        self.assertLessEqual(len(head) - len(tail), 1)


if __name__ == "__main__":
    unittest.main()
