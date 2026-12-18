"""Offline tests. All text is synthetic; the network is never touched."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from jarvis_voice import backends, config, hook
from jarvis_voice.speechify import speechify

SYNTHETIC_REPLY = (
    "## Done\n"
    "I've **tidied** the `Downloads` folder.\n\n"
    "- Moved 12 files to /Users/test/Archive/2026\n"
    "- See [the report](https://example.com/report)\n\n"
    "```python\nprint('hello')\n```\n"
)


class TempHome(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"JARVIS_VOICE_HOME": self._tmp.name})
        self._env.start()
        # Any accidental network call fails loudly.
        self._net = mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("network used in test")
        )
        self._net.start()

    def tearDown(self) -> None:
        self._net.stop()
        self._env.stop()
        self._tmp.cleanup()


class SpeechifyTests(unittest.TestCase):
    def test_markdown_becomes_plain_speech(self) -> None:
        out = speechify(SYNTHETIC_REPLY)
        self.assertNotIn("#", out)
        self.assertNotIn("**", out)
        self.assertNotIn("```", out)
        self.assertNotIn("https://", out)
        self.assertNotIn("/Users/test", out)
        self.assertIn("tidied the Downloads folder.", out)
        self.assertIn("the report", out)
        self.assertIn("the file path on screen", out)
        self.assertIn("I've left the code on screen, sir.", out)

    def test_empty_and_whitespace_say_nothing(self) -> None:
        self.assertEqual(speechify(""), "")
        self.assertEqual(speechify("   \n "), "")

    def test_truncates_at_sentence_boundary(self) -> None:
        text = " ".join(f"Sentence number {i} is here." for i in range(50))
        out = speechify(text, max_chars=120)
        self.assertLessEqual(len(out), 120)
        self.assertTrue(out.endswith("The rest is on screen, sir."))
        self.assertIn("Sentence number 0 is here.", out)

    def test_long_inline_code_is_replaced(self) -> None:
        out = speechify("Run `git rebase --onto main feature-branch` now.")
        self.assertIn("that snippet", out)

    def test_address_can_be_blank(self) -> None:
        out = speechify("```\nx\n```", address="")
        self.assertEqual(out, "I've left the code on screen.")


class ConfigTests(TempHome):
    def test_defaults_without_file(self) -> None:
        cfg = config.load()
        self.assertEqual(cfg.backend, "auto")
        self.assertFalse(cfg.hook.allow_cloud)

    def test_file_overrides_and_int_to_float(self) -> None:
        Path(self._tmp.name, "jarvis-voice.toml").write_text(
            '[voice]\nbackend = "say"\n[elevenlabs]\nspeed = 1\n[say]\nrate = 200\n'
        )
        cfg = config.load()
        self.assertEqual(cfg.backend, "say")
        self.assertEqual(cfg.elevenlabs.speed, 1.0)
        self.assertEqual(cfg.say.rate, 200)

    def test_rejects_bad_values(self) -> None:
        for raw in (
            {"voice": {"backend": "robot"}},
            {"say": {"rate": "fast"}},
            {"say": {"pitch": 3}},
            {"hook": {"max_chars": 5}},
        ):
            with self.subTest(raw=raw), self.assertRaises(config.ConfigError):
                config.parse(raw)


class ChooseBackendTests(TempHome):
    def setUp(self) -> None:
        super().setUp()
        # Decide each case explicitly instead of depending on what's installed.
        patcher = mock.patch.object(backends, "neural_available", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_hook_never_uses_cloud_without_consent(self) -> None:
        cfg = config.parse({"voice": {"backend": "elevenlabs"}, "elevenlabs": {"voice_id": "v"}})
        with mock.patch.object(backends, "elevenlabs_api_key", return_value="k"):
            chosen = backends.choose(cfg, allow_cloud=False)
        self.assertIsInstance(chosen, backends.SayBackend)

    def test_cloud_with_consent_key_and_voice(self) -> None:
        cfg = config.parse({"elevenlabs": {"voice_id": "v"}})
        with mock.patch.object(backends, "elevenlabs_api_key", return_value="k"):
            chosen = backends.choose(cfg, allow_cloud=True)
        self.assertIsInstance(chosen, backends.FallbackBackend)

    def test_missing_key_falls_back_to_say(self) -> None:
        cfg = config.parse({"elevenlabs": {"voice_id": "v"}})
        with mock.patch.object(backends, "elevenlabs_api_key", return_value=None):
            chosen = backends.choose(cfg, allow_cloud=True)
        self.assertIsInstance(chosen, backends.SayBackend)

    def test_none_backend(self) -> None:
        chosen = backends.choose(config.parse({"voice": {"backend": "none"}}), allow_cloud=True)
        self.assertIsInstance(chosen, backends.NoneBackend)

    def test_neural_is_local_voice_when_installed(self) -> None:
        with mock.patch.object(backends, "neural_available", return_value=True):
            chosen = backends.choose(config.Config(), allow_cloud=False)
        self.assertIsInstance(chosen, backends.FallbackBackend)
        self.assertIsInstance(chosen.primary, backends.NeuralBackend)
        self.assertIsInstance(chosen.secondary, backends.SayBackend)

    def test_neural_never_replaced_by_cloud_without_consent(self) -> None:
        cfg = config.parse({"voice": {"backend": "elevenlabs"}, "elevenlabs": {"voice_id": "v"}})
        with mock.patch.object(backends, "neural_available", return_value=True), \
                mock.patch.object(backends, "elevenlabs_api_key", return_value="k"):
            chosen = backends.choose(cfg, allow_cloud=False)
        self.assertIsInstance(chosen.primary, backends.NeuralBackend)

    def test_cloud_falls_back_to_neural(self) -> None:
        cfg = config.parse({"elevenlabs": {"voice_id": "v"}})
        with mock.patch.object(backends, "neural_available", return_value=True), \
                mock.patch.object(backends, "elevenlabs_api_key", return_value="k"):
            chosen = backends.choose(cfg, allow_cloud=True)
        self.assertIsInstance(chosen.primary, backends.ElevenLabsBackend)
        self.assertIsInstance(chosen.secondary.primary, backends.NeuralBackend)

    def test_neural_selected_but_missing_uses_say(self) -> None:
        chosen = backends.choose(config.parse({"voice": {"backend": "neural"}}), allow_cloud=False)
        self.assertIsInstance(chosen, backends.SayBackend)

    def test_say_backend_ignores_neural(self) -> None:
        with mock.patch.object(backends, "neural_available", return_value=True):
            chosen = backends.choose(config.parse({"voice": {"backend": "say"}}), allow_cloud=True)
        self.assertIsInstance(chosen, backends.SayBackend)


class NeuralBackendTests(TempHome):
    def test_helper_failure_raises_speech_error(self) -> None:
        failed = mock.Mock(returncode=1, stderr="boom")
        with mock.patch.object(backends, "neural_available", return_value=True), \
                mock.patch.object(backends.subprocess, "run", return_value=failed):
            with self.assertRaises(backends.SpeechError):
                backends.NeuralBackend(config.NeuralSettings()).synthesize("Test, sir.")

    def test_not_installed_raises_speech_error(self) -> None:
        with mock.patch.object(backends, "neural_available", return_value=False):
            with self.assertRaises(backends.SpeechError):
                backends.NeuralBackend(config.NeuralSettings()).synthesize("Test, sir.")

    def test_text_goes_to_stdin_not_argv(self) -> None:
        seen: dict[str, object] = {}

        def fake_run(argv: list[str], **kwargs: object) -> mock.Mock:
            seen["argv"], seen["input"] = argv, kwargs.get("input")
            out = argv[argv.index("--out") + 1]
            open(out, "wb").close()
            return mock.Mock(returncode=0, stderr="")

        with mock.patch.object(backends, "neural_available", return_value=True), \
                mock.patch.object(backends.subprocess, "run", side_effect=fake_run):
            backends.NeuralBackend(config.NeuralSettings(voice="bm_lewis")).synthesize("Secret text, sir.")
        self.assertEqual(seen["input"], "Secret text, sir.")
        self.assertNotIn("Secret text, sir.", " ".join(seen["argv"]))
        self.assertIn("bm_lewis", seen["argv"])

    def _fake_warm(self, n: int):
        def fake(request: dict, timeout: float) -> mock.Mock:
            from pathlib import Path
            d = Path(request["stream_dir"])
            for i in range(n):
                (d / f"{i:03d}.wav").write_bytes(b"RIFF")
            (d / "done").touch()
            return mock.Mock()
        return fake

    def test_streaming_plays_every_chunk_in_order(self) -> None:
        played: list[str] = []
        def fake_play(argv: list[str], wait: bool) -> int:
            played.append(argv[-1].rsplit("/", 1)[-1]); return 0
        with mock.patch.object(backends, "neural_available", return_value=True), \
                mock.patch.object(backends, "_warm_voice_request", side_effect=self._fake_warm(3)), \
                mock.patch.object(backends, "_play", side_effect=fake_play):
            backends.NeuralBackend(config.NeuralSettings()).speak("One. Two. Three.")
        self.assertEqual(played, ["000.wav", "001.wav", "002.wav"])

    def test_streaming_stops_when_player_is_stopped(self) -> None:
        played: list[str] = []
        def fake_play(argv: list[str], wait: bool) -> int:
            played.append(argv[-1]); return -15   # killed by Stop
        with mock.patch.object(backends, "neural_available", return_value=True), \
                mock.patch.object(backends, "_warm_voice_request", side_effect=self._fake_warm(3)), \
                mock.patch.object(backends, "_play", side_effect=fake_play):
            backends.NeuralBackend(config.NeuralSettings()).speak("One. Two. Three.")
        self.assertEqual(len(played), 1)
        self.assertTrue((config.state_dir() / "stream" / "cancel").exists())

    def test_voice_choice_overrides_config_and_resets(self) -> None:
        settings = config.NeuralSettings(voice="bm_george")
        self.assertEqual(backends.chosen_neural_voice(settings), "bm_george")
        backends.set_neural_voice("bm_daniel")
        self.assertEqual(backends.chosen_neural_voice(settings), "bm_daniel")
        backends.set_neural_voice(None)
        self.assertEqual(backends.chosen_neural_voice(settings), "bm_george")

    def test_unknown_voice_rejected(self) -> None:
        with self.assertRaises(ValueError):
            backends.set_neural_voice("not_a_voice")

    def test_neural_config_parses(self) -> None:
        cfg = config.parse({"voice": {"backend": "neural"}, "neural": {"voice": "bm_fable", "speed": 1}})
        self.assertEqual(cfg.backend, "neural")
        self.assertEqual(cfg.neural.voice, "bm_fable")
        self.assertEqual(cfg.neural.speed, 1.0)


class ElevenLabsRequestTests(TempHome):
    def test_request_shape(self) -> None:
        captured: dict[str, object] = {}

        class FakeResponse(io.BytesIO):
            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *exc: object) -> None:
                return None

        def fake_urlopen(request: object, timeout: float) -> FakeResponse:
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse(b"ID3fake-mp3")

        settings = config.ElevenLabsSettings(voice_id="voice/1", timeout_seconds=7.0)
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            audio = backends.ElevenLabsBackend(settings, "test-key").synthesize("Good evening.")

        req = captured["request"]
        assert isinstance(req, backends.urllib.request.Request)
        self.assertEqual(audio, b"ID3fake-mp3")
        self.assertEqual(captured["timeout"], 7.0)
        self.assertIn("/v1/text-to-speech/voice%2F1?output_format=mp3_44100_128", req.full_url)
        self.assertEqual(req.get_header("Xi-api-key"), "test-key")
        assert isinstance(req.data, bytes)
        body = json.loads(req.data)
        self.assertEqual(body["text"], "Good evening.")
        self.assertEqual(body["voice_settings"]["stability"], 0.55)

    def test_http_error_becomes_speech_error_and_falls_back(self) -> None:
        err = urllib.error.HTTPError("u", 401, "no", {}, None)  # type: ignore[arg-type]
        el = backends.ElevenLabsBackend(config.ElevenLabsSettings(voice_id="v"), "k")
        spare = backends.NoneBackend(spoken=[])
        with mock.patch("urllib.request.urlopen", side_effect=err):
            backends.FallbackBackend(el, spare).speak("Systems nominal.")
        self.assertEqual(spare.spoken, ["Systems nominal."])

    def test_missing_voice_id(self) -> None:
        with self.assertRaises(backends.SpeechError):
            backends.ElevenLabsBackend(config.ElevenLabsSettings(), "k").synthesize("x")


class HiggsBackendTests(TempHome):
    LONG = "Good evening, sir. The build has finished and every check passed. I have put the report on screen."

    def setUp(self) -> None:
        super().setUp()
        # Sentence-by-sentence unless a test builds the stream player in.
        patcher = mock.patch.object(backends, "stream_player_available", return_value=False)
        self.stream_player = patcher.start()
        self.addCleanup(patcher.stop)

    def test_request_shape(self) -> None:
        captured: dict[str, object] = {}

        class FakeResponse(io.BytesIO):
            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *exc: object) -> None:
                return None

        def fake_urlopen(request: object, timeout: float) -> FakeResponse:
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse(b"RIFFfake-wav")

        settings = config.HiggsSettings(base_url="https://tts.example/v1/", timeout_seconds=7.0)
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            audio = backends.HiggsBackend(settings, "test-key").synthesize("Good evening.")

        req = captured["request"]
        assert isinstance(req, backends.urllib.request.Request)
        self.assertEqual(audio, b"RIFFfake-wav")
        self.assertEqual(captured["timeout"], 7.0)
        self.assertEqual(req.full_url, "https://tts.example/v1/audio/speech")
        self.assertEqual(req.get_header("Authorization"), "Bearer test-key")
        assert isinstance(req.data, bytes)
        self.assertEqual(
            json.loads(req.data),
            {"model": "higgs-tts-3.1", "input": "Good evening.", "voice": "mary", "response_format": "wav"},
        )

    def test_http_error_falls_back_to_local_voice(self) -> None:
        err = urllib.error.HTTPError("u", 401, "no", {}, None)  # type: ignore[arg-type]
        higgs = backends.HiggsBackend(config.HiggsSettings(), "k")
        spare = backends.NoneBackend(spoken=[])
        with mock.patch("urllib.request.urlopen", side_effect=err):
            backends.FallbackBackend(higgs, spare).speak("Systems nominal.")
        self.assertEqual(spare.spoken, ["Systems nominal."])

    def test_opening_piece_is_short_and_the_rest_is_grouped(self) -> None:
        self.assertEqual(backends.speech_pieces("Done."), ["Done."])
        self.assertEqual(
            backends.speech_pieces(self.LONG),
            [
                "Good evening, sir. The build has finished and every check passed.",
                "I have put the report on screen.",
            ],
        )
        long_tail = backends.speech_pieces("A sentence that is over forty characters long. " + "More words here. " * 30)
        self.assertTrue(all(len(piece) <= 300 for piece in long_tail))

    def test_pieces_play_in_order(self) -> None:
        played: list[bytes] = []
        def fake_play(argv: list[str], wait: bool) -> int:
            played.append(Path(argv[-1]).read_bytes()); return 0
        higgs = backends.HiggsBackend(config.HiggsSettings(), "k")
        with mock.patch.object(higgs, "synthesize", side_effect=lambda text: text.encode()), \
                mock.patch.object(backends, "_play", side_effect=fake_play):
            higgs.speak(self.LONG)
        self.assertEqual(b" ".join(played).decode(), self.LONG)
        self.assertEqual(len(played), 2)

    def test_stop_ends_speech_after_the_current_piece(self) -> None:
        played: list[str] = []
        def fake_play(argv: list[str], wait: bool) -> int:
            played.append(argv[-1]); return -15   # killed by Stop
        higgs = backends.HiggsBackend(config.HiggsSettings(), "k")
        with mock.patch.object(higgs, "synthesize", return_value=b"RIFF"), \
                mock.patch.object(backends, "_play", side_effect=fake_play):
            higgs.speak(self.LONG)
        self.assertEqual(len(played), 1)

    def test_failure_mid_reply_hands_the_rest_to_the_local_voice(self) -> None:
        def synthesize(text: str) -> bytes:
            if text.startswith("I have put"):
                raise backends.SpeechError("Higgs TTS HTTP 503")
            return b"RIFF"
        played: list[str] = []
        def fake_play(argv: list[str], wait: bool) -> int:
            played.append(argv[-1]); return 0
        higgs = backends.HiggsBackend(config.HiggsSettings(), "k")
        spare = backends.NoneBackend(spoken=[])
        with mock.patch.object(higgs, "synthesize", side_effect=synthesize), \
                mock.patch.object(backends, "_play", side_effect=fake_play):
            backends.FallbackBackend(higgs, spare).speak(self.LONG)
        self.assertEqual(len(played), 1)
        self.assertEqual(spare.spoken, ["I have put the report on screen."])

    class _Stream:
        """A streamed HTTP response: read1() hands out the chunks, then b""."""

        def __init__(self, chunks: list[bytes], fail_after: int | None = None) -> None:
            self.chunks, self.fail_after, self.served = list(chunks), fail_after, 0

        def __enter__(self) -> "HiggsBackendTests._Stream":
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read1(self, size: int) -> bytes:
            if self.fail_after is not None and self.served >= self.fail_after:
                raise TimeoutError("timed out")
            self.served += 1
            return self.chunks.pop(0) if self.chunks else b""

    def _player(self, broken: bool = False) -> mock.Mock:
        player = mock.Mock()
        player.written = []
        def write(chunk: bytes) -> None:
            if broken:
                raise BrokenPipeError
            player.written.append(chunk)
        player.stdin.write.side_effect = write
        return player

    def test_stream_plays_audio_as_it_arrives(self) -> None:
        self.stream_player.return_value = True
        captured: dict[str, object] = {}
        def fake_urlopen(request: object, timeout: float) -> "HiggsBackendTests._Stream":
            captured["request"] = request
            return self._Stream([b"aa", b"bb", b"cc"])
        player = self._player()
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                mock.patch.object(backends, "_start_stream_player", return_value=player):
            backends.HiggsBackend(config.HiggsSettings(), "k").speak(self.LONG)
        req = captured["request"]
        assert isinstance(req, backends.urllib.request.Request) and isinstance(req.data, bytes)
        self.assertEqual(
            json.loads(req.data),
            {"model": "higgs-tts-3.1", "input": self.LONG, "voice": "mary", "response_format": "pcm", "stream": True},
        )
        self.assertEqual(player.written, [b"aa", b"bb", b"cc"])
        player.stdin.close.assert_called_once()
        player.wait.assert_called_once()
        player.terminate.assert_not_called()

    def test_stream_failure_before_any_audio_falls_back(self) -> None:
        self.stream_player.return_value = True
        err = urllib.error.HTTPError("u", 503, "no", {}, None)  # type: ignore[arg-type]
        player = self._player()
        spare = backends.NoneBackend(spoken=[])
        with mock.patch("urllib.request.urlopen", side_effect=err), \
                mock.patch.object(backends, "_start_stream_player", return_value=player):
            backends.FallbackBackend(backends.HiggsBackend(config.HiggsSettings(), "k"), spare).speak(self.LONG)
        self.assertEqual(spare.spoken, [self.LONG])
        player.terminate.assert_called_once()

    def test_stream_cut_off_mid_reply_is_not_said_again(self) -> None:
        self.stream_player.return_value = True
        player = self._player()
        spare = backends.NoneBackend(spoken=[])
        with mock.patch("urllib.request.urlopen", return_value=self._Stream([b"aa", b"bb"], fail_after=1)), \
                mock.patch.object(backends, "_start_stream_player", return_value=player):
            backends.FallbackBackend(backends.HiggsBackend(config.HiggsSettings(), "k"), spare).speak(self.LONG)
        self.assertEqual(player.written, [b"aa"])
        self.assertEqual(spare.spoken, [])

    def test_stream_stops_quietly_when_the_player_is_stopped(self) -> None:
        self.stream_player.return_value = True
        player = self._player(broken=True)
        spare = backends.NoneBackend(spoken=[])
        with mock.patch("urllib.request.urlopen", return_value=self._Stream([b"aa", b"bb"])), \
                mock.patch.object(backends, "_start_stream_player", return_value=player):
            backends.FallbackBackend(backends.HiggsBackend(config.HiggsSettings(), "k"), spare).speak(self.LONG)
        self.assertEqual(spare.spoken, [])

    def test_stream_can_be_turned_off(self) -> None:
        self.stream_player.return_value = True
        higgs = backends.HiggsBackend(config.parse({"higgs": {"stream": False}}).higgs, "k")
        with mock.patch.object(higgs, "synthesize", return_value=b"RIFF") as synthesize, \
                mock.patch.object(backends, "_play", return_value=0), \
                mock.patch.object(backends, "_start_stream_player") as start:
            higgs.speak(self.LONG)
        self.assertEqual(synthesize.call_count, 2)
        start.assert_not_called()

    def test_chosen_only_when_the_config_names_it(self) -> None:
        with mock.patch.object(backends, "neural_available", return_value=False), \
                mock.patch.object(backends, "boson_api_key", return_value="k"):
            named = backends.choose(config.parse({"voice": {"backend": "higgs"}}), allow_cloud=False)
            auto = backends.choose(config.parse({}), allow_cloud=True)
        assert isinstance(named, backends.FallbackBackend)
        self.assertIsInstance(named.primary, backends.HiggsBackend)
        self.assertIsInstance(auto, backends.SayBackend)

    def test_missing_key_uses_the_local_voice(self) -> None:
        with mock.patch.object(backends, "neural_available", return_value=False), \
                mock.patch.object(backends, "boson_api_key", return_value=None):
            chosen = backends.choose(config.parse({"voice": {"backend": "higgs"}}), allow_cloud=False)
        self.assertIsInstance(chosen, backends.SayBackend)

    def test_higgs_config_parses(self) -> None:
        cfg = config.parse({"voice": {"backend": "higgs"}, "higgs": {"voice": "jonah", "timeout_seconds": 5}})
        self.assertEqual((cfg.backend, cfg.higgs.voice, cfg.higgs.timeout_seconds), ("higgs", "jonah", 5.0))
        with self.assertRaises(config.ConfigError):
            config.parse({"higgs": {"speed": 1.0}})


def _payload(**overrides: object) -> str:
    data: dict[str, object] = {
        "session_id": "s-1",
        "turn_id": "t-1",
        "hook_event_name": "Stop",
        "stop_hook_active": False,
        "last_assistant_message": "All systems are operational.",
    }
    data.update(overrides)
    return json.dumps(data)


class HookTests(TempHome):
    def test_speaks_synthetic_reply(self) -> None:
        spare = backends.NoneBackend(spoken=[])
        said = hook.handle(_payload(), config.Config(), backend=spare)
        self.assertEqual(said, "All systems are operational.")
        self.assertEqual(spare.spoken, ["All systems are operational."])

    def test_null_message_says_nothing(self) -> None:
        spare = backends.NoneBackend(spoken=[])
        self.assertIsNone(hook.handle(_payload(last_assistant_message=None), config.Config(), backend=spare))
        self.assertEqual(spare.spoken, [])

    def test_muted_says_nothing(self) -> None:
        hook.set_muted(True)
        spare = backends.NoneBackend(spoken=[])
        self.assertIsNone(hook.handle(_payload(), config.Config(), backend=spare))
        hook.set_muted(False)
        self.assertEqual(hook.handle(_payload(), config.Config(), backend=spare), "All systems are operational.")

    def test_other_events_ignored(self) -> None:
        spare = backends.NoneBackend(spoken=[])
        self.assertIsNone(hook.handle(_payload(hook_event_name="PreToolUse"), config.Config(), backend=spare))

    def test_probe_logs_metadata_not_text(self) -> None:
        self.assertIsNone(hook.handle(_payload(), config.Config(), probe=True))
        line = (config.state_dir() / "probe.jsonl").read_text().strip()
        record = json.loads(line)
        self.assertEqual(record["event"], "Stop")
        self.assertEqual(record["message_chars"], len("All systems are operational."))
        self.assertNotIn("operational", line)
        self.assertNotIn("s-1", line)

    def test_run_always_prints_json_and_exits_zero(self) -> None:
        for raw in ("not json", "[]", _payload(last_assistant_message=5)):
            out = io.StringIO()
            with self.subTest(raw=raw):
                code = hook.run(io.StringIO(raw), out, config.Config)
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out.getvalue()), {})

    def test_run_survives_config_error(self) -> None:
        def broken() -> config.Config:
            raise config.ConfigError("bad")

        out = io.StringIO()
        self.assertEqual(hook.run(io.StringIO(_payload()), out, broken), 0)
        self.assertEqual(out.getvalue().strip(), "{}")


class StopPlaybackTests(TempHome):
    def test_does_not_kill_unrelated_process(self) -> None:
        (config.state_dir() / "player.pid").write_text(str(os.getpid()))
        with mock.patch("os.kill") as kill:
            self.assertFalse(backends.stop_playback())
        kill.assert_not_called()

    def test_no_pid_file(self) -> None:
        self.assertFalse(backends.stop_playback())


if __name__ == "__main__":
    unittest.main()
