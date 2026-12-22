"""The speaking order is the provider list: its upgrade from a saved `primary`, the moves, and the table's rows.

No test makes a sound or touches the network.
"""
import json
import unittest
from unittest import mock

from test_sources import OLD_ROW, SettingsFile, talkback
import console
from test_pacing import SHIPPED  # noqa: E402

A = "11111111-1111-4111-8111-111111111111"


def keyed(source_id, **parts):
    return dict({"id": source_id, "label": source_id.title(), "engine": "openai",
                 "base_url": f"https://{source_id}.test/v1", "key": f"file:secrets/{source_id}.local", "set": "One",
                 "sets": [{"name": "One", "model": "m/one", "voice": "ann", "voices": ["ann", "bo"]}]}, **parts)


PHONON = SHIPPED["phonon"]


def shaped_like_max(primary="openrouter", version=5, talkers=None):
    """A version 5 or 6 file: five sources, the old free voice in the middle, folders with custom and given voices."""
    sources = [keyed("openrouter"), keyed("groq"), keyed("gemini"), dict(OLD_ROW), keyed("cartesia")]
    data = {"version": version, "enabled": True, "port": 47999, "sources": sources, "talkers": talkers or {},
            "waiting_sound": False}
    if primary is not None:
        data["primary"] = primary
    return data


class Order(SettingsFile):
    def ids(self, settings):
        return [entry["id"] for entry in settings["sources"]]

    def saved(self):
        return json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))

    def with_keys(self, *ids):
        talkback.SECRETS.mkdir(exist_ok=True)
        for source_id in ids:
            (talkback.SECRETS / f"{source_id}.local").write_text("made-up-key\n", encoding="utf-8")


class Upgrade(Order):
    def test_the_waiting_sound_stays_off(self):
        self.assertFalse(self.settings(shaped_like_max())["waiting_sound"])
        self.assertFalse(self.saved()["waiting_sound"])

    def test_the_old_primary_goes_first_and_phonon_takes_the_place_of_the_free_voice_last(self):
        settings = self.settings(shaped_like_max("openrouter"))
        self.assertEqual(self.ids(settings), ["openrouter", "groq", "gemini", "cartesia", "phonon"])
        self.assertEqual(self.saved()["version"], 7)
        self.assertNotIn("primary", self.saved())

    def test_a_primary_further_down_the_list_moves_to_the_top(self):
        settings = self.settings(shaped_like_max("gemini"))
        self.assertEqual(self.ids(settings), ["gemini", "openrouter", "groq", "cartesia", "phonon"])

    def test_the_old_free_voice_as_primary_hands_the_top_to_phonon(self):
        settings = self.settings(shaped_like_max("microsoft"))
        self.assertEqual(self.ids(settings), ["openrouter", "groq", "gemini", "cartesia", "phonon"])

    def test_a_primary_that_cannot_speak_leaves_the_others_as_they_stood(self):
        for primary in (None, "gone", 7):
            settings = self.settings(shaped_like_max(primary))
            self.assertEqual(self.ids(settings), ["openrouter", "groq", "gemini", "cartesia", "phonon"], primary)
        parked = shaped_like_max("openrouter")
        parked["sources"][0] = keyed("openrouter", enabled=False)
        self.assertEqual(self.ids(self.settings(parked))[:2], ["groq", "openrouter"])

    def test_custom_and_given_voices_come_through_unchanged(self):
        row = {"name": "shop", "folder": "work/shop", "voice": {"source": "gemini", "set": "One", "voice": "bo"},
               "given": {"groq": {"One": "ann"}}, "first": "2026-11-27 01:00:00", "last": "2026-11-27 01:00:00",
               "edited": True}
        settings = self.settings(shaped_like_max(talkers={A: row}))
        self.assertEqual(settings["talkers"], {A: row})

    def test_a_row_from_before_choices_named_a_source_takes_the_old_primary(self):
        old = {"name": "shop", "folder": "work/shop", "voice": "bo"}
        settings = self.settings(shaped_like_max("gemini", talkers={A: old}))
        self.assertEqual(settings["talkers"][A]["voice"], {"source": "gemini", "set": "One", "voice": "bo"})

    def test_a_version_1_file_gets_its_order_from_the_voice_it_chose(self):
        settings = self.settings({"enabled": True, "groq_voice": "diana"})
        self.assertEqual(self.ids(settings), ["groq", "openrouter", "gemini", "phonon"])

    def test_the_model_in_use_is_listed_first(self):
        two = keyed("openrouter", set="Two", sets=[{"name": "One", "model": "m/one", "voice": "ann"},
                                                  {"name": "Two", "model": "m/two", "voice": "bo"}])
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": [two]})
        self.assertEqual([item["name"] for item in settings["sources"][0]["sets"]], ["Two", "One"])
        settings.set_voice("openrouter", "One", "ann")
        self.assertEqual([item["name"] for item in settings["sources"][0]["sets"]], ["One", "Two"])
        self.assertEqual(settings["sources"][0]["set"], "One")

    def test_a_new_install_has_phonon_first(self):
        settings = self.settings()
        self.assertEqual(self.ids(settings), ["phonon", "openrouter", "groq", "gemini"])
        self.assertNotIn("primary", self.saved())

    def test_a_broken_source_list_never_stops_the_upgrade(self):
        for sources in (None, "x", [None, 3], []):
            data = {"version": 5, "primary": "groq", "sources": sources}
            self.assertTrue(self.settings(data)["sources"])


def version_6(sources, talkers=None):
    """A settings.json as version 6 wrote it (docs/ARCHITECTURE.md, "Databases")."""
    return {"version": 6, "enabled": True, "port": 47999, "volume": 80, "lower_others": 40, "waiting_sound": True,
            "say_names": False, "pythonw": r"C:\Python312\pythonw.exe", "sources": sources,
            "talkers": talkers or {}}


class Version7(Order):
    """Phonon takes the place of the Microsoft Edge voice."""

    def folder(self, **parts):
        return dict({"name": "shop", "folder": "work/shop", "voice": None, "first": "2026-12-01 01:00:00",
                     "last": "2026-12-01 01:00:00"}, **parts)

    def test_phonon_stands_where_the_old_voice_stood_on_or_off_as_it_was(self):
        for on in (True, False):
            rows = [keyed("openrouter"), dict(OLD_ROW, enabled=on), keyed("groq", enabled=False)]
            settings = self.settings(version_6(rows))
            self.assertEqual(self.ids(settings), ["openrouter", "phonon", "groq"])
            self.assertEqual([entry["enabled"] for entry in settings["sources"]], [True, on, False])
            self.assertEqual(settings.source("phonon")["engine"], "local")

    def test_the_other_sources_their_keys_and_the_settings_stay(self):
        rows = [keyed("openrouter"), dict(OLD_ROW), keyed("cartesia", key="env:CARTESIA_KEY")]
        settings = self.settings(version_6(rows))
        self.assertEqual([entry.get("key") for entry in settings["sources"]],
                         ["file:secrets/openrouter.local", None, "env:CARTESIA_KEY"])
        saved = self.saved()
        self.assertEqual((saved["version"], saved["port"], saved["volume"], saved["lower_others"], saved["say_names"]),
                         (7, 47999, 80, 40, False))
        self.assertEqual(saved["pythonw"], r"C:\Python312\pythonw.exe")
        self.assertNotIn("microsoft", json.dumps(saved).lower())
        self.assertEqual(self.ids(talkback.Settings()), self.ids(settings))

    def test_given_voices_of_the_old_voice_are_dropped_and_a_choice_of_it_is_automatic(self):
        given = {"groq": {"One": "ann"}, "microsoft": {"Microsoft Edge": "en-US-AriaNeural"}}
        old = {"source": "microsoft", "set": "Microsoft Edge", "voice": "en-US-AriaNeural"}
        kept = {"source": "groq", "set": "One", "voice": "bo"}
        other = "22222222-2222-4222-8222-222222222222"
        settings = self.settings(version_6([keyed("groq"), dict(OLD_ROW)],
                                           {A: self.folder(voice=old, given=given), other: self.folder(voice=kept)}))
        self.assertEqual((settings["talkers"][A]["voice"], settings["talkers"][A]["given"]),
                         (None, {"groq": {"One": "ann"}}))
        self.assertEqual(settings["talkers"][other]["voice"], kept)

    def test_a_list_without_the_old_voice_gets_phonon_last(self):
        settings = self.settings(version_6([keyed("openrouter"), keyed("groq")]))
        self.assertEqual(self.ids(settings), ["openrouter", "groq", "phonon"])
        self.assertTrue(settings.source("phonon")["enabled"])

    def test_a_list_that_has_phonon_gets_no_second_one(self):
        settings = self.settings(version_6([dict(PHONON, enabled=False), keyed("groq"), dict(OLD_ROW)]))
        self.assertEqual(self.ids(settings), ["phonon", "groq"])
        self.assertFalse(settings.source("phonon")["enabled"])

    def test_a_full_list_keeps_everything_and_phonon_still_comes_in(self):
        mine = [keyed(f"k{number}") for number in range(6)]
        settings = self.settings(version_6(mine))
        self.assertEqual(self.ids(settings), [*(f"k{number}" for number in range(6)), "phonon"])
        self.assertFalse(any("MAX_SOURCES" in problem for problem in settings.problems))


class Speaking(Order):
    def test_replies_are_tried_in_list_order_without_the_parked_ones(self):
        data = shaped_like_max(None, version=6)
        data["sources"][1] = keyed("groq", enabled=False)
        self.assertEqual([entry["id"] for entry in talkback.speech_order(self.settings(data))],
                         ["openrouter", "gemini", "phonon", "cartesia"])

    def test_the_source_that_speaks_first_is_the_first_with_what_it_needs(self):
        settings = self.settings(shaped_like_max(None, version=6))
        self.assertEqual(settings.source()["id"], "phonon")         # no keys yet
        self.with_keys("gemini")
        self.assertEqual(settings.source()["id"], "gemini")

    def test_a_tray_pick_moves_the_provider_to_the_top_with_that_voice(self):
        data = shaped_like_max(None, version=6)
        data["sources"][2] = keyed("gemini", enabled=False)
        settings = self.settings(data)
        settings.pick_voice("gemini", "One", "bo")
        self.assertEqual(self.ids(settings), ["gemini", "openrouter", "groq", "phonon", "cartesia"])
        entry = settings["sources"][0]
        self.assertEqual((entry["enabled"], talkback.active_set(entry)["voice"]), (True, "bo"))
        self.assertEqual(self.ids(talkback.Settings()), self.ids(settings))

    def test_a_move_swaps_neighbours_and_stops_at_the_ends(self):
        settings = self.settings(shaped_like_max(None, version=6))
        self.assertTrue(settings.move_source("groq", -1))
        self.assertEqual(self.ids(talkback.Settings())[:2], ["groq", "openrouter"])
        self.assertFalse(settings.move_source("groq", -1))
        self.assertFalse(settings.move_source("cartesia", 1))
        self.assertFalse(settings.move_source("gone", 1))
        self.assertTrue(settings.move_source("phonon", -1))       # Phonon moves like any other
        self.assertTrue(settings.move_source("phonon", 1))
        self.assertTrue(settings.move_source("phonon", 1))
        self.assertEqual(self.ids(talkback.Settings())[-2:], ["cartesia", "phonon"])


class Table(Order):
    def test_the_rows_are_the_list_phonon_among_them(self):
        settings = self.settings(shaped_like_max(None, version=6))
        self.assertEqual([entry["id"] for entry in console.provider_rows(settings)], self.ids(settings))
        phonon = settings.source("phonon")
        self.assertEqual((console.model_words(phonon), console.key_words(phonon)), ("Phonon 31M", "Free"))

    def test_only_the_arrow_that_leads_nowhere_is_greyed(self):
        self.assertEqual([console.arrow_states(3, index) for index in range(3)],
                         [(False, True), (True, True), (True, False)])
        self.assertEqual(console.arrow_states(1, 0), (False, False))

    def test_a_new_provider_with_a_key_speaks_first_and_one_without_waits_at_the_end(self):
        rows = [keyed("openrouter"), PHONON]
        added = lambda speaks: [e["id"] for e in console.with_new(rows, keyed("new"), speaks)]
        self.assertEqual(added(True), ["new", "openrouter", "phonon"])
        self.assertEqual(added(False), ["openrouter", "phonon", "new"])

    def test_a_provider_without_a_key_says_so_after_its_name(self):
        self.with_keys("groq")
        self.assertEqual(console.name_words(keyed("groq")), "Groq")
        self.assertEqual(console.name_words(keyed("gemini")), "Gemini (no key)")
        self.assertEqual(console.name_words(PHONON), "Phonon (on your PC)")
        self.assertEqual((console.key_words(keyed("gemini")), console.key_words(keyed("groq"))), ("", "Set"))
        self.assertEqual((console.edit_words(keyed("gemini")), console.edit_words(keyed("groq"))), ("Add key", "Edit"))

    def test_the_switch_turns_phonon_off_and_on_where_it_stands(self):
        app = mock.Mock(settings=self.settings(shaped_like_max(None, version=6)), provider_lines={})
        with mock.patch.object(console, "threading", mock.Mock()):
            console.Console.switch_source(app, "phonon", False)
        saved = talkback.Settings()
        self.assertEqual((self.ids(saved)[3], saved.source("phonon")["enabled"]), ("phonon", False))
        self.assertNotIn("phonon", [entry["id"] for entry in talkback.speech_order(saved)])
        with mock.patch.object(console, "threading", mock.Mock()):
            console.Console.switch_source(app, "phonon", True)
        self.assertTrue(talkback.Settings().source("phonon")["enabled"])

    def test_a_slide_goes_from_here_to_there_and_ends_there(self):
        self.assertEqual(console.slid(0, 44, 0.0), 0)
        self.assertEqual(console.slid(0, 44, 1.0), 44)
        self.assertEqual(console.slid(44, 0, 7.0), 0)
        self.assertTrue(22 < console.slid(0, 44, 0.5) < 44)         # eased out: past half way at half time

    def test_an_arrow_writes_the_new_order_and_redraws_the_table(self):
        app = mock.Mock(settings=self.settings(shaped_like_max(None, version=6)), provider_lines={})
        with mock.patch.object(console, "threading", mock.Mock()):
            console.Console.move_provider(app, "groq", -1)
        self.assertEqual(self.ids(talkback.Settings())[:2], ["groq", "openrouter"])
        app._provider_table.assert_called_once_with()
        app.save_and_reload.assert_not_called()                     # it would block, and rebuild the table


if __name__ == "__main__":
    unittest.main()
