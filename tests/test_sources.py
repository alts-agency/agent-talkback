"""The source list: what it accepts, what it drops, and which source speaks.

    python -m unittest discover -s tests -v

No test makes a sound or touches the network.
"""
import base64
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import talkback  # noqa: E402
from helpers import _reset_pacing_state, _strip_for_speech  # noqa: E402
from test_pacing import SHIPPED, local_voice  # noqa: E402

V1 = {"enabled": True, "heygen_voice": "weston",
      "openrouter_key_file": r"C:\keys\openrouter.local",
      "groq_voice": None, "groq_key_file": r"C:\keys\groq.local",
      "microsoft_voice": "en-US-GuyNeural", "microsoft_rate": "+14%", "port": 47800}

# A row as a file saved before version 7 holds it.
OLD_ROW = {"id": "microsoft", "label": "Free (for Windows)", "engine": "microsoft", "rate": "+14%", "enabled": True,
           "set": "Microsoft Edge", "sets": [{"name": "Microsoft Edge", "voice": "en-US-GuyNeural",
                                              "voices": ["en-US-GuyNeural", "en-US-AriaNeural"]}]}


class SettingsFile(unittest.TestCase):
    """A Settings that reads and writes inside a temporary folder."""

    def setUp(self):
        self.original = (talkback.SETTINGS, talkback.LOG, talkback.SECRETS, talkback.HERE)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        talkback.SETTINGS = self.dir / "settings.json"
        talkback.LOG = self.dir / "talkback.log"
        talkback.SECRETS = self.dir / "secrets"
        talkback.HERE = self.dir  # a key beside the program stays inside the temporary folder
        _reset_pacing_state()
        self.addCleanup(self.restore)

    def restore(self):
        talkback.SETTINGS, talkback.LOG, talkback.SECRETS, talkback.HERE = self.original

    def settings(self, data=None):
        if data is not None:
            talkback.SETTINGS.write_text(json.dumps(data), encoding="utf-8")
        return talkback.Settings()


LOCAL = {"name": "Phonon 31M", "voice": "Zoey"}


def source(**parts):
    """A source for the tests: one voice set unless the test says otherwise."""
    return {"id": "x", "engine": "local", "sets": [dict(LOCAL, **parts)]}


class SourceList(unittest.TestCase):
    def test_the_shipped_order_is_phonon_openrouter_groq_gemini(self):
        sources, problems = talkback.clean_sources(talkback.SOURCES)
        self.assertEqual([source["id"] for source in sources], ["phonon", "openrouter", "groq", "gemini"])
        self.assertEqual([source["label"] for source in sources],
                         ["Phonon (on your PC)", "OpenRouter", "Groq", "Gemini"])
        self.assertEqual(problems, [])

    def test_gemini_ships_two_sets_of_thirty_voices(self):
        gemini = next(source for source in talkback.clean_sources(talkback.SOURCES)[0] if source["id"] == "gemini")
        self.assertEqual((gemini["engine"], gemini["key"], gemini["base_url"]),
                         ("gemini", "file:secrets/gemini.local", "https://generativelanguage.googleapis.com/v1beta"))
        self.assertEqual([(item["name"], item["model"], item["voice"]) for item in gemini["sets"]],
                         [("Flash", "gemini-3.8-flash-tts", "Kore"),
                          ("Flash-Lite", "gemini-3.8-flash-lite-tts", "Kore")])
        for item in gemini["sets"]:
            self.assertEqual(len(set(item["voices"])), 30)

    def test_the_shipped_three_layers_are_provider_set_voice(self):
        sources, _ = talkback.clean_sources(talkback.SOURCES)
        self.assertEqual([source["set"] for source in sources], ["Phonon 31M", "HeyGen", "Orpheus", "Flash"])
        self.assertEqual([talkback.active_set(source)["voice"] for source in sources],
                         ["Zoey", "bram", "autumn", "Kore"])
        self.assertEqual(talkback.active_set(sources[2])["model"], "canopylabs/orpheus-v1-english")

    def test_the_public_cap_is_seven(self):
        self.assertEqual(talkback.MAX_SOURCES, 7)

    def test_the_settings_page_names_the_caps_and_how_many_sources_ship(self):
        page = " ".join((ROOT / "docs" / "settings.md").read_text(encoding="utf-8").split())
        self.assertIn(f"Talkback reads at most {talkback.MAX_SOURCES} sources and {talkback.MAX_SETS} voice sets per "
                      "source.", page)
        self.assertIn(f"The shipped sources take {len(talkback.SOURCES)} of the {talkback.MAX_SOURCES}.", page)

    def test_the_cap_keeps_the_first_seven_and_says_how_to_raise_it(self):
        many = [{"id": f"s{n}", "engine": "local", "sets": [LOCAL]} for n in range(9)]
        sources, problems = talkback.clean_sources(many)
        self.assertEqual([source["id"] for source in sources], [f"s{n}" for n in range(7)])
        self.assertTrue(any("MAX_SOURCES" in problem for problem in problems))

    def test_bad_entries_are_dropped_with_a_reason(self):
        raw = [
            {"id": "ok", "engine": "local", "sets": [LOCAL]},
            {"id": "Bad Id", "engine": "local", "sets": [LOCAL]},
            {"id": "noengine", "engine": "elevenlabs", "sets": [LOCAL]},
            {"id": "nosets", "engine": "local"},
            {"id": "novoice", "engine": "local", "sets": [{"name": "Phonon 31M"}]},
            {"id": "nokey", "engine": "openai", "base_url": "https://e.test/v1",
             "sets": [{"name": "m", "model": "m", "voice": "v"}]},
            {"id": "dupe", "engine": "local", "sets": [LOCAL]},
            {"id": "dupe", "engine": "local", "sets": [LOCAL]},
        ]
        sources, problems = talkback.clean_sources(raw)
        self.assertEqual([source["id"] for source in sources], ["ok", "dupe"])
        # bad id, unknown engine, no sets, no voice, no key, duplicate id
        self.assertEqual(len(problems), 6)

    def test_a_key_must_be_a_reference_not_the_key_itself(self):
        entry, problems = talkback.clean_source({"id": "x", "engine": "openai", "base_url": "https://e.test/v1",
                                                 "sets": [{"name": "m", "model": "m", "voice": "v"}],
                                                 "key": "sk-live-abc"})
        self.assertIsNone(entry)
        self.assertIn("env:", " ".join(problems))

    def test_a_request_limit_is_kept_only_when_it_could_work(self):
        base = {"id": "x", "engine": "openai", "base_url": "https://e.test/v1", "key": "file:k.local",
                "sets": [{"name": "m", "model": "m", "voice": "v"}]}
        kept, _ = talkback.clean_source({**base, "sets": [dict(base["sets"][0], request_limit=200)]})
        dropped, _ = talkback.clean_source({**base, "sets": [dict(base["sets"][0], request_limit=12)]})
        self.assertEqual(kept["sets"][0]["request_limit"], 200)
        self.assertNotIn("request_limit", dropped["sets"][0])

    def test_one_source_holds_several_sets_each_with_its_own_model_and_limit(self):
        entry, problems = talkback.clean_source({
            "id": "openrouter", "engine": "openai", "base_url": "https://openrouter.ai/api/v1",
            "key": "file:k.local", "set": "Orpheus",
            "sets": [{"name": "HeyGen", "model": "heygen/x", "voice": "weston"},
                     {"name": "Orpheus", "model": "canopylabs/y", "voice": "autumn", "request_limit": 200}]})
        self.assertEqual(problems, [])
        self.assertEqual(entry["set"], "Orpheus")
        self.assertEqual([item["model"] for item in entry["sets"]], ["canopylabs/y", "heygen/x"])    # in use first

    def test_an_unknown_active_set_falls_back_to_the_first(self):
        entry, _ = talkback.clean_source({**source(), "set": "Nope"})
        self.assertEqual(entry["set"], "Phonon 31M")

    def test_a_set_is_dropped_with_its_reason_but_the_source_survives(self):
        entry, problems = talkback.clean_source({"id": "x", "engine": "local",
                                                 "sets": [LOCAL, {"name": "Broken"}]})
        self.assertEqual(len(entry["sets"]), 1)
        self.assertTrue(any("Broken" in problem for problem in problems))

    def test_the_set_cap_is_eight(self):
        self.assertEqual(talkback.MAX_SETS, 8)
        sets = [{"name": f"set{n}", "voice": "v"} for n in range(10)]
        entry, problems = talkback.clean_source({"id": "x", "engine": "local", "sets": sets})
        self.assertEqual(len(entry["sets"]), talkback.MAX_SETS)
        self.assertTrue(any("MAX_SETS" in problem for problem in problems))


class Keys(unittest.TestCase):
    def test_a_key_can_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {"TALKBACK_TEST_KEY": "  from-env  "}):
            self.assertEqual(talkback.key_for({"key": "env:TALKBACK_TEST_KEY"}), "from-env")

    def test_a_key_can_come_from_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "k.local"
            path.write_text("from-file\n", encoding="utf-8")
            self.assertEqual(talkback.key_for({"key": f"file:{path}"}), "from-file")

    def test_a_missing_key_is_not_an_error(self):
        self.assertEqual(talkback.key_for({"key": "file:nowhere-at-all.local"}), "")
        self.assertFalse(talkback.can_speak({"engine": "openai", "key": "file:nowhere-at-all.local"}))
        self.assertTrue(talkback.can_speak({"engine": "local", "voice": "x"}))


class SettingsUpgrade(SettingsFile):
    def test_version_1_keeps_the_chosen_voice_and_key_file(self):
        settings = self.settings(V1)
        self.assertEqual(settings["version"], talkback.SETTINGS_VERSION)
        openrouter = settings.source("openrouter")
        self.assertEqual(openrouter["set"], "HeyGen")
        self.assertEqual(talkback.active_set(openrouter)["voice"], "weston")
        self.assertEqual(openrouter["key"], "file:" + V1["openrouter_key_file"])
        self.assertEqual(settings["sources"][-1]["id"], "phonon")
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], talkback.SETTINGS_VERSION)
        self.assertNotIn("heygen_voice", saved)

    def test_a_version_2_source_becomes_one_voice_set(self):
        version_2 = {"version": 2, "primary": "groq", "sources": [
            {"id": "groq", "label": "Groq \u00b7 Orpheus", "engine": "openai",
             "base_url": "https://api.groq.com/openai/v1", "model": "canopylabs/orpheus-v1-english",
             "voice": "diana", "voices": ["diana"], "key": "file:g.local", "request_limit": 200},
            {"id": "microsoft", "label": "Microsoft \u00b7 Guy", "engine": "microsoft",
             "voice": "en-US-AriaNeural", "voices": ["en-US-AriaNeural"], "rate": "+10%"}]}
        settings = self.settings(version_2)
        groq = settings.source("groq")
        self.assertEqual(groq["set"], "Orpheus")
        self.assertEqual(talkback.active_set(groq)["voice"], "diana")
        self.assertEqual(talkback.active_set(groq)["request_limit"], 200)
        self.assertEqual([row["id"] for row in settings["sources"]], ["groq", "gemini", "phonon"])

    def test_a_flat_row_is_read_as_one_voice_set_whatever_the_version_says(self):
        flat = {"version": 3, "primary": "groq", "sources": [
            {"id": "groq", "label": "Groq \u00b7 Orpheus", "engine": "openai",
             "base_url": "https://api.groq.com/openai/v1", "model": "canopylabs/orpheus-v1-english", "voice": "diana", "key": "file:g.local", "enabled": True}]}
        settings = self.settings(flat)
        self.assertEqual(settings.source("groq")["set"], "Orpheus")
        self.assertEqual(talkback.active_set(settings.source("groq"))["voice"], "diana")
        self.assertEqual(settings.problems.count("no sources in settings.json; the built-in ones are in use"), 0)

    def test_a_corrupt_file_falls_back_to_the_built_in_sources(self):
        talkback.SETTINGS.write_text("{not json", encoding="utf-8")
        settings = talkback.Settings()
        self.assertTrue(settings.problems)
        self.assertEqual([s["id"] for s in settings["sources"]], ["phonon", "openrouter", "groq", "gemini"])

    def test_an_unusable_port_falls_back(self):
        settings = self.settings({"version": 2, "port": 99999, "sources": talkback.SOURCES})
        self.assertEqual(settings["port"], 47800)

    def test_volume_and_lower_others_default_and_clamp(self):
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": talkback.SOURCES})
        self.assertEqual(settings["volume"], 100)
        self.assertEqual(settings["lower_others"], 30)
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "volume": 80, "lower_others": 40,
                                  "sources": talkback.SOURCES})
        self.assertEqual(settings["volume"], 80)
        self.assertEqual(settings["lower_others"], 40)
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "volume": "loud", "lower_others": None,
                                  "sources": talkback.SOURCES})
        self.assertEqual(settings["volume"], 100)
        self.assertEqual(settings["lower_others"], 30)
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "volume": 200, "lower_others": -5,
                                  "sources": talkback.SOURCES})
        self.assertEqual(settings["volume"], 100)
        self.assertEqual(settings["lower_others"], 0)

    def test_speaking_starts_as_it_was_left(self):
        settings = self.settings({"version": 2, "enabled": False, "sources": talkback.SOURCES})
        self.assertFalse(settings["enabled"])
        settings = self.settings({"version": 3, "enabled": False, "sources": talkback.SOURCES})
        self.assertFalse(settings["enabled"])
        settings = self.settings({"version": 3, "sources": talkback.SOURCES})
        self.assertTrue(settings["enabled"])


class WhichSourceSpeaks(SettingsFile):
    def test_picking_a_voice_makes_it_speak_first_and_saves_it(self):
        settings = self.settings()
        settings.pick_voice("groq", "Orpheus", "diana")
        self.assertEqual(talkback.active_set(settings.source("groq"))["voice"], "diana")
        self.assertEqual(talkback.speech_order(settings)[0]["id"], "groq")
        saved = json.loads(talkback.SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual(saved["sources"][0]["id"], "groq")

    def test_the_rest_keep_list_order_behind_the_picked_source(self):
        settings = self.settings()
        settings.pick_voice("gemini", "Flash", "Puck")
        self.assertEqual([s["id"] for s in talkback.speech_order(settings)],
                         ["gemini", "phonon", "openrouter", "groq"])

    def test_a_new_install_tries_the_shipped_list_from_the_top(self):
        settings = self.settings()
        self.assertEqual([s["id"] for s in talkback.speech_order(settings)],
                         ["phonon", "openrouter", "groq", "gemini"])

    def test_choosing_a_providers_voice_leaves_the_order(self):
        settings = self.settings()
        settings.set_voice("phonon", "Phonon 31M", "Tilly")
        self.assertEqual(settings["sources"][0]["id"], "phonon")
        self.assertEqual(talkback.active_set(settings.source("phonon"))["voice"], "Tilly")

    def test_picking_a_voice_in_another_set_moves_that_set_into_use(self):
        two_sets = {"id": "openrouter", "engine": "openai", "base_url": "https://openrouter.ai/api/v1",
                    "key": "file:nowhere.local", "set": "HeyGen",
                    "sets": [{"name": "HeyGen", "model": "heygen/x", "voice": "weston"},
                             {"name": "Orpheus", "model": "canopylabs/y", "voice": "autumn"}]}
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": [two_sets]})
        settings.pick_voice("openrouter", "Orpheus", "daniel")
        entry = settings.source("openrouter")
        self.assertEqual(entry["set"], "Orpheus")
        self.assertEqual(talkback.active_set(entry)["voice"], "daniel")
        self.assertEqual([item["name"] for item in entry["sets"]], ["Orpheus", "HeyGen"])  # in use: listed first
        self.assertEqual(entry["sets"][1]["voice"], "weston")  # the other set is untouched

    def test_disabled_sources_are_not_tried(self):
        raw = [{"id": "phonon", "engine": "local", "sets": [LOCAL]},
               {"id": "parked", "engine": "local", "sets": [LOCAL], "enabled": False}]
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": raw})
        self.assertEqual([s["id"] for s in talkback.speech_order(settings)], ["phonon"])

    def test_a_source_without_a_key_stays_in_the_menu_but_is_marked(self):
        settings = self.settings()
        rows = talkback.voice_menu(settings)
        self.assertEqual([row["id"] for row in rows], ["phonon", "openrouter", "groq", "gemini"])
        self.assertEqual(rows[0]["label"], "Phonon (on your PC)")
        self.assertTrue(rows[1]["label"].endswith("(no key)"))

    def test_the_tray_offers_the_voice_in_use_even_if_it_is_not_listed(self):
        settings = self.settings()
        talkback.active_set(settings.source("openrouter"))["voice"] = "some-new-voice"
        self.assertIn("some-new-voice", talkback.voice_menu(settings)[1]["sets"][0]["voices"])


try:
    import pystray  # noqa: F401
    HAVE_TRAY = True
except Exception:  # no pystray here (or no display): the data-level tests still run
    HAVE_TRAY = False


@unittest.skipUnless(HAVE_TRAY, "pystray is not installed here")
class TrayMenu(SettingsFile):
    def actions(self, picked=None):
        def noop(icon, item):
            pass

        def pick(source_id, set_name, voice):
            def choose(icon, item):
                (picked if picked is not None else []).append((source_id, set_name, voice))
            return choose

        def volume(level):
            def choose(icon, item):
                pass
            return choose

        return {"nothing": noop, "on": noop, "off": noop, "toggle": noop, "click": noop, "hold": noop,
                "pick": pick, "volume": volume, "open": noop, "reload": noop, "stop": noop, "quit": noop}

    def item(self, menu, text):
        """A menu item by its words, so a test names what it clicks instead of counting separators."""
        return next(item for item in menu.items if item.text == text)

    def test_the_menu_is_segmented_and_the_tick_says_whether_it_speaks(self):
        settings = self.settings()
        menu = talkback.tray_menu(settings, self.actions())
        self.assertEqual([item.text for item in menu.items],
                         ["Toggle", "Agent Talkback", "Hold replies", "Running", "- - - -", "Voice", "Volume",
                          "Open console", "- - - -", "Skip current", "Reload settings", "- - - -", "Quit"])
        self.assertTrue(self.item(menu, "Agent Talkback").checked)     # a tick while it is speaking
        self.assertFalse(self.item(menu, "Running").enabled)           # the status line is a label, not a command
        hold = self.item(menu, "Hold replies")
        self.assertEqual((hold.checked, hold.enabled), (False, True))
        settings["hold"] = True
        self.assertTrue(self.item(talkback.tray_menu(settings, self.actions()), "Hold replies").checked)

        settings["enabled"] = False
        menu = talkback.tray_menu(settings, self.actions())             # the words are made as the menu opens
        self.assertFalse(self.item(menu, "Agent Talkback").checked)
        self.assertIn("Not running", [item.text for item in menu.items])
        hold = self.item(menu, "Hold replies")
        self.assertEqual((hold.checked, hold.enabled), (False, False))

    def test_the_voice_menu_holds_every_provider(self):
        settings = self.settings()
        menu = talkback.tray_menu(settings, self.actions())
        voice = self.item(menu, "Voice").submenu
        self.assertEqual([item.text for item in voice.items],
                         [row["label"] for row in talkback.voice_menu(settings)])
        self.assertIn("Phonon (on your PC)", [item.text for item in voice.items])

    def test_the_provider_that_speaks_is_ticked_all_the_way_down(self):
        settings = self.settings()
        menu = talkback.tray_menu(settings, self.actions())
        voice = self.item(menu, "Voice").submenu
        rows = talkback.voice_menu(settings)
        first, other = rows[0], rows[1]                      # no keys here, so Phonon is the one that speaks
        self.assertTrue(self.item(voice, first["label"]).checked)
        self.assertFalse(self.item(voice, other["label"]).checked)
        other_menu = self.item(voice, other["label"])
        self.assertEqual([item.text for item in other_menu.submenu.items],
                         [voice_set["name"] for voice_set in other["sets"]])
        self.assertEqual([item.text for item in other_menu.submenu.items[0].submenu.items],
                         other["sets"][0]["voices"])

    def test_the_volume_menu_ticks_the_nearest_preset(self):
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "volume": 48, "sources": talkback.SOURCES})
        menu = talkback.tray_menu(settings, self.actions())
        volume = self.item(menu, "Volume").submenu
        checked = [item.text for item in volume.items if item.checked]
        self.assertEqual(checked, ["50%"])

    def test_a_voice_is_picked_with_its_set(self):
        settings = self.settings()
        picked = []
        menu = talkback.tray_menu(settings, self.actions(picked))
        rows = talkback.voice_menu(settings)
        provider = self.item(self.item(menu, "Voice").submenu, rows[1]["label"])
        first_set = provider.submenu.items[0]
        first_set.submenu.items[0](None)  # a menu item is called with the icon
        self.assertEqual(picked, [(rows[1]["id"], first_set.text, rows[1]["sets"][0]["voices"][0])])


class Speaking(SettingsFile):
    """The layering itself, with the audio stubbed: no sound, no network."""

    REPLY = "**In short:** The build is green again. **From you:** Nothing."

    def speak(self, settings, only="", **patches):
        speaker = talkback.Speaker(settings)
        stubs = {"play": lambda path, stop, volume=100: "ended", "audio_sessions": lambda: [],
                 "local_tts": mock.Mock(side_effect=ImportError("no model in a test"))}
        stubs.update(patches)
        with mock.patch.multiple(talkback, **stubs):
            speaker.speak(self.REPLY, "test", only)
        return speaker

    def test_a_source_without_a_key_is_skipped_and_phonon_speaks(self):
        spoken = []
        sources = [SHIPPED["openrouter"], SHIPPED["phonon"]]
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": sources})
        self.speak(settings, **local_voice(made=lambda _, voice: spoken.append(voice)))
        self.assertEqual(spoken, ["Zoey"])
        log = (self.dir / "talkback.log").read_text(encoding="utf-8")
        self.assertIn("skipped openrouter (no key)", log)
        self.assertIn("phonon/Phonon 31M Zoey", log)

    def test_a_test_line_speaks_with_the_named_source_only(self):
        spoken = []
        self.speak(self.settings(), only="phonon", **local_voice(made=lambda _, voice: spoken.append(voice)))
        self.assertEqual(spoken, ["Zoey"])

    def test_a_keyed_provider_above_phonon_speaks_before_it(self):
        key = self.dir / "groq.local"
        key.write_text("a-key", encoding="utf-8")
        sources = [SHIPPED["openrouter"], dict(SHIPPED["groq"], key=f"file:{key}"), SHIPPED["phonon"]]
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": sources})
        spoken = []
        self.speak(settings,
                   openai_to_file=lambda text, entry, key_value, path, **kwargs: spoken.append(entry["model"]))
        self.assertEqual(spoken, ["canopylabs/orpheus-v1-english"])

    def test_a_source_with_a_key_speaks_before_phonon(self):
        key = self.dir / "openrouter.local"
        key.write_text("a-key", encoding="utf-8")
        sources = [dict(SHIPPED["openrouter"], key=f"file:{key}"), SHIPPED["phonon"]]
        settings = self.settings({"version": talkback.SETTINGS_VERSION, "sources": sources})
        spoken = []
        self.speak(settings,
                   openai_to_file=lambda text, entry, key_value, path, **kwargs: spoken.append((entry["model"], key_value)),
                   local_tts=lambda: self.fail("Phonon should not speak when OpenRouter works"))
        self.assertEqual(spoken, [("heygen/heygen-voice-1-turbo:free", "a-key")])

    def two_sets(self):
        key = self.dir / "openrouter.local"
        key.write_text("a-key", encoding="utf-8")
        return {"id": "openrouter", "label": "OpenRouter", "engine": "openai",
                "base_url": "https://openrouter.ai/api/v1", "key": f"file:{key}", "set": "HeyGen",
                "sets": [{"name": "HeyGen", "model": "heygen/x", "voice": "weston"},
                         {"name": "Orpheus", "model": "canopylabs/y", "voice": "autumn",
                          "request_limit": 200}]}

    def test_the_limit_of_another_set_is_not_applied(self):
        settings = self.settings({"version": talkback.SETTINGS_VERSION,
                                  "sources": [self.two_sets(), SHIPPED["phonon"]]})
        seen = {}
        self.speak(settings, openai_to_file=lambda text, entry, key_value, path, **kwargs: seen.update(entry),
                   local_tts=lambda: self.fail("Phonon should not speak"))
        self.assertEqual((seen["model"], seen["voice"]), ("heygen/x", "weston"))
        self.assertNotIn("request_limit", seen)

    def test_the_limit_of_the_set_in_use_is_applied(self):
        source = self.two_sets()
        source["set"] = "Orpheus"
        settings = self.settings({"version": talkback.SETTINGS_VERSION,
                                  "sources": [source, SHIPPED["phonon"]]})
        seen = {}
        self.speak(settings, openai_to_file=lambda text, entry, key_value, path, **kwargs: seen.update(entry),
                   local_tts=lambda: self.fail("Phonon should not speak"))
        self.assertEqual((seen["model"], seen["voice"], seen["request_limit"]),
                         ("canopylabs/y", "autumn", 200))

    def test_a_failing_source_falls_through_to_the_next(self):
        key = self.dir / "openrouter.local"
        key.write_text("a-key", encoding="utf-8")
        sources = [dict(SHIPPED["openrouter"], key=f"file:{key}"), SHIPPED["phonon"]]
        settings = self.settings({"version": 2, "sources": sources, "primary": "openrouter"})

        def broken(*args):
            raise RuntimeError("503 from the endpoint")

        spoken = []
        self.speak(settings, openai_to_file=broken, **local_voice(made=lambda _, voice: spoken.append(voice)))
        self.assertEqual(spoken, ["Zoey"])
        log = (self.dir / "talkback.log").read_text(encoding="utf-8")
        self.assertIn("openrouter/HeyGen did not speak", log)


class SpeechRequests(SettingsFile):
    def openai(self, **set_keys):
        return {"id": "openrouter", "engine": "openai", "base_url": "https://example.test/v1",
                "key": "env:NOWHERE", "set": "HeyGen",
                "sets": [{"name": "HeyGen", "model": "heygen/x", "voice": "nadine", **set_keys}]}

    def test_a_request_asks_for_wav_unless_the_set_says_otherwise(self):
        entry = talkback.request_entry(self.openai(), talkback.active_set(self.openai()))
        self.assertEqual(talkback._speech_request(entry, "hello")[1]["response_format"], "wav")
        entry = talkback.request_entry(self.openai(format="pcm"), talkback.active_set(self.openai(format="pcm")))
        self.assertEqual(talkback._speech_request(entry, "hello")[1]["response_format"], "pcm")

    def test_the_format_belongs_to_the_set_and_is_checked(self):
        source, _ = talkback.clean_source(self.openai(format="pcm"))
        self.assertEqual(talkback.active_set(source)["format"], "pcm")
        source, problems = talkback.clean_source(self.openai(format="mp3"))
        self.assertIsNone(source)
        self.assertEqual(problems, ["openrouter: HeyGen: format must be one of wav, pcm"])

    def test_a_refused_format_is_asked_again_the_other_way(self):
        asked = []

        class Answer:
            headers = {"Content-Type": "audio/pcm;rate=24000;channels=1"}

            def __init__(self, body):
                self.body = body

            def read(self):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def endpoint(request, **options):
            asked.append(json.loads(request.data)["response_format"])
            if asked[-1] == "wav":  # what HeyGen Voice answers: it speaks pcm only
                raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(
                    b'{"error": {"message": "HeyGen Voice only supports response_format pcm"}}'))
            return Answer(b"\x00\x00" * 240)

        entry = talkback.request_entry(self.openai(), talkback.active_set(self.openai()))
        path = self.dir / "speech.wav"
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=endpoint):
            talkback.openai_to_file("hello", entry, "a-key", str(path))
        self.assertEqual(asked, ["wav", "pcm"])
        with wave.open(str(path)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels()), (24000, 1))
            self.assertEqual(wav.getnframes(), 240)

    def test_any_other_error_is_not_retried(self):
        def broken(request, **options):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b"no"))

        entry = talkback.request_entry(self.openai(), talkback.active_set(self.openai()))
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=broken) as urlopen:
            with self.assertRaises(urllib.error.HTTPError):
                talkback.openai_to_file("hello", entry, "a-key", str(self.dir / "speech.wav"))
        self.assertEqual(urlopen.call_count, 1)


class Cartesia(unittest.TestCase):
    ENTRY = {"engine": "cartesia", "base_url": "https://api.cartesia.ai/tts/sse", "model": "sonic-3.6",
             "voice": "Daniel"}
    ID = "33333333-3333-4333-8333-333333333333"

    def test_the_engine_is_a_source_like_any_keyed_one(self):
        entry, problems = talkback.clean_source({
            "id": "cartesia", "engine": "cartesia", "base_url": "https://api.cartesia.ai", "key": "file:k.local",
            "sets": [{"name": "Default", "voice": "Daniel", "model": "sonic-3.6"}]})
        self.assertEqual((entry["engine"], problems), ("cartesia", []))

    def test_the_request_goes_to_tts_bytes_whatever_path_the_address_has(self):
        with mock.patch.object(talkback, "cartesia_voice_id", return_value=self.ID):
            url, payload = talkback._cartesia_request(self.ENTRY, "Hello there.", "k")
        self.assertEqual(url, "https://api.cartesia.ai/tts/bytes")
        self.assertEqual((payload["model_id"], payload["transcript"], payload["voice"]),
                         ("sonic-3.6", "Hello there.", {"id": self.ID}))
        self.assertEqual(payload["output_format"]["container"], "wav")

    def test_a_voice_id_passes_through_and_a_name_is_looked_up_once(self):
        self.assertEqual(talkback.cartesia_voice_id(dict(self.ENTRY, voice=self.ID), "k"), self.ID)
        body = json.dumps({"data": [{"id": "other", "name": "Daniela"}, {"id": self.ID, "name": "Daniel"}]}).encode()
        talkback._CARTESIA_VOICES.clear()
        with mock.patch("urllib.request.OpenerDirector.open") as opened:
            opened.return_value.__enter__.return_value.read.return_value = body
            first = talkback.cartesia_voice_id(self.ENTRY, "k")
            second = talkback.cartesia_voice_id(self.ENTRY, "k")
        self.assertEqual((first, second, opened.call_count), (self.ID, self.ID, 1))
        talkback._CARTESIA_VOICES.clear()


class Gemini(SettingsFile):
    ENTRY = {"engine": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
             "model": "gemini-3.8-flash-tts", "voice": "Kore"}

    @staticmethod
    def clip(frames):
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(24000)
            wav.writeframes(b"\0\0" * frames)
        return {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(out.getvalue()).decode()}

    def spoken(self, answer, asked=None):
        """openai_to_file against a stubbed answer; returns the WAV's (rate, frames)."""
        def opened(opener, request, *args, **options):
            if asked is not None:
                asked.append(request)
            reply = io.BytesIO(json.dumps(answer).encode())
            reply.headers = {"Content-Type": "application/json"}
            return reply

        path = self.dir / "speech.wav"
        with mock.patch("urllib.request.OpenerDirector.open", autospec=True, side_effect=opened):
            talkback.openai_to_file("Hello there.", self.ENTRY, "made-up-key", str(path))
        with wave.open(str(path)) as wav:
            return wav.getframerate(), wav.getnframes()

    def test_the_engine_is_a_source_like_any_keyed_one(self):
        entry, problems = talkback.clean_source({
            "id": "gemini", "engine": "gemini", "base_url": self.ENTRY["base_url"], "key": "file:k.local",
            "sets": [{"name": "Flash", "voice": "Kore", "model": "gemini-3.8-flash-tts"}]})
        self.assertEqual((entry["engine"], problems), ("gemini", []))

    def test_the_request_is_an_interaction_with_the_key_in_its_own_header_only(self):
        asked = []
        self.spoken({"steps": [{"type": "model_output", "content": [self.clip(10)]}]}, asked)
        [request] = asked
        self.assertEqual((request.get_method(), request.full_url),
                         ("POST", "https://generativelanguage.googleapis.com/v1beta/interactions"))
        self.assertEqual(json.loads(request.data), {
            "model": "gemini-3.8-flash-tts",
            "input": [{"type": "user_input", "content": [{"type": "text", "text": "Hello there."}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": "Kore"}]}})
        headers = {name.lower(): value for name, value in request.header_items()}
        self.assertEqual(headers.pop("x-goog-api-key"), "made-up-key")
        self.assertNotIn("made-up-key", " ".join(headers.values()) + request.full_url + request.data.decode())

    def test_the_last_audio_item_of_the_model_output_is_the_audio(self):
        answer = {"steps": [
            {"type": "thought", "content": [self.clip(1)]},
            {"type": "model_output", "content": [self.clip(10), {"type": "text", "text": "x"}]},
            {"type": "model_output", "content": [self.clip(240)]}]}
        self.assertEqual(self.spoken(answer), (24000, 240))

    def test_an_answer_with_no_audio_item_is_talkbacks_own_error(self):
        for answer in ({}, {"steps": []},
                       {"steps": [{"type": "model_output", "content": [{"type": "text", "text": "Hello there."}]}]}):
            with self.subTest(answer=answer), self.assertRaises(talkback.TalkbackError) as refused:
                self.spoken(answer)
            self.assertEqual(str(refused.exception), "Gemini answered with no audio")


class GeminiReachesAnExistingInstall(SettingsFile):
    """A version 3 file lists its own sources, so a new built-in one only reaches it through the upgrade."""

    @staticmethod
    def old(*sources):
        sources = sources or [SHIPPED["openrouter"], SHIPPED["groq"], OLD_ROW]
        return {"version": 3, "primary": "groq", "sources": json.loads(json.dumps(sources))}

    @staticmethod
    def ids(settings):
        return [entry["id"] for entry in settings["sources"]]

    def test_it_is_added_once_before_the_old_free_voice_and_the_old_primary_goes_first(self):
        settings = self.settings(self.old())
        self.assertEqual(self.ids(settings), ["groq", "openrouter", "gemini", "phonon"])
        self.assertEqual(settings["version"], talkback.SETTINGS_VERSION)
        self.assertEqual(self.ids(talkback.Settings()), self.ids(settings))

    def test_a_removed_gemini_stays_removed_after_the_upgrade(self):
        settings = self.settings(self.old())
        settings["sources"] = [entry for entry in settings["sources"] if entry["id"] not in ("gemini", "phonon")]
        self.assertNotIn("gemini", self.ids(talkback.Settings()))

    def test_a_gemini_the_user_already_has_is_left_alone(self):
        mine = dict(SHIPPED["openrouter"], id="gemini", label="Mine")
        settings = self.settings(self.old(mine, OLD_ROW))
        self.assertEqual([entry["label"] for entry in settings["sources"]], ["Mine", "Phonon (on your PC)"])

    def test_a_full_list_loses_nothing_to_make_room(self):
        full = [dict(SHIPPED["openrouter"], id=f"s{n}") for n in range(talkback.MAX_SOURCES)]
        self.assertEqual(self.ids(self.settings(self.old(*full[:6]))), [*(f"s{n}" for n in range(6)), "phonon"])

    def test_a_list_that_filled_the_old_cap_of_five_gets_it(self):
        five = [dict(SHIPPED["openrouter"], id=f"s{n}") for n in range(5)]
        self.assertEqual(self.ids(self.settings(self.old(*five))), ["s0", "s1", "s2", "s3", "s4", "gemini", "phonon"])

    def test_a_version_2_file_gets_it_too(self):
        settings = self.settings(dict(self.old(), version=2))
        self.assertIn("gemini", self.ids(settings))


class Prices(unittest.TestCase):
    def test_a_price_is_said_after_its_number(self):
        self.assertEqual(_strip_for_speech("It costs \u20ac5 today."), "It costs 5 euros today.")
        self.assertEqual(_strip_for_speech("That was $1,200."), "That was 1,200 dollars.")

    def test_a_price_written_after_the_number_still_reads(self):
        self.assertEqual(_strip_for_speech("Billed 5\u20ac monthly."), "Billed 5 euros monthly.")

    def test_a_percentage_still_reads(self):
        self.assertEqual(_strip_for_speech("Up 14% this week."), "Up 14 percent this week.")


if __name__ == "__main__":
    unittest.main()
