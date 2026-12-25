import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "service.soloist", "resources", "lib"))

URL = "rtp://127.0.0.1:23433"


class _Tag:
    def __getattr__(self, name):
        return lambda *args: None


class _ListItem:
    def __init__(self, path=""):
        pass

    def setProperties(self, properties):
        pass

    def setArt(self, art):
        pass

    def getMusicInfoTag(self):
        return _Tag()


class _KodiPlayer:
    """Stands in for xbmc.Player: `playing` is the file Kodi plays, or None."""

    playing = None

    def __init__(self):
        self.stopped = 0
        self.started = []

    def isPlaying(self):
        return self.playing is not None

    def getPlayingFile(self):
        return self.playing

    def play(self, url, item):
        self.started.append(url)

    def stop(self):
        self.stopped += 1


class _Addon:
    def getAddonInfo(self, key):
        return "service.soloist"

    def getSetting(self, key):
        return ""


def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    sys.modules[name] = module


# Kodi's Python API only exists inside Kodi.
_module(
    "xbmc", Player=_KodiPlayer, LOGINFO=1, LOGDEBUG=0,
    log=lambda message, level=1: None,
    executebuiltin=lambda command, wait=False: None,
    executeJSONRPC=lambda request: '{"result": []}',
    getCondVisibility=lambda condition: False,
)
_module("xbmcgui", ListItem=_ListItem)
_module("xbmcaddon", Addon=_Addon)

import player


def _player(playing):
    p = player.Player(URL, lambda command, **fields: None)
    p.playing = playing
    return p


def test_idle_stops_our_stream():
    p = _player(URL)

    p.on_status("idle")

    assert p.stopped == 1


def test_idle_after_a_release_leaves_kodi_to_the_client():
    p = _player(URL)

    p.on_release()
    p.on_status("paused")
    p.on_status("idle")

    assert p.stopped == 0


def test_playback_after_a_release_is_mirrored_again():
    p = _player(None)
    p.on_release()
    p.on_status("idle")

    p.on_status("playing")
    p.playing = URL
    p.on_status("idle")

    assert p.started == [URL]
    assert p.stopped == 1


FILM = "/media/film.mkv"


class _Order(player.Player):
    """Records stop and play in order; Kodi closes a video a few polls after stop()."""

    def __init__(self, commands, polls=2):
        super().__init__(URL, lambda command, **fields: commands.append(command))
        self.calls, self.left = [], polls

    def stop(self):
        self.calls.append("stop")

    def isPlaying(self):
        if "stop" in self.calls and self.playing is not None and self.left is not None:
            self.left -= 1
            if self.left <= 0:
                self.playing = None
        return super().isPlaying()

    def play(self, url, item):
        self.calls.append(("play", self.playing))

    def updateInfoTag(self, item):
        pass


def _has_video(monkeypatch, value=True):
    monkeypatch.setattr(player.xbmc, "getCondVisibility",
                        lambda condition: value and condition == "Player.HasVideo")
    monkeypatch.setattr(player.xbmc, "sleep", lambda ms: None, raising=False)


def test_a_video_is_closed_before_our_stream_starts(monkeypatch):
    """Replaced without a stop, Kodi kept the last picture and reported video instead of music."""
    _has_video(monkeypatch)
    p = _Order([])
    p.playing = FILM

    p.on_status("playing")

    assert p.calls == ["stop", ("play", None)]


def test_music_is_replaced_without_a_stop(monkeypatch):
    """A stop would close the visualisation."""
    _has_video(monkeypatch, False)
    p = _Order([])
    p.playing = "/media/song.mp3"

    p.on_status("playing")

    assert p.calls == [("play", "/media/song.mp3")]


def test_a_video_that_does_not_close_does_not_block_the_music(monkeypatch):
    _has_video(monkeypatch)
    monkeypatch.setattr(player, "_CLOSE_SECONDS", 0.05, raising=False)
    p = _Order([], polls=None)
    p.playing = FILM

    p.on_status("playing")

    assert p.calls == ["stop", ("play", FILM)]


def test_the_late_stop_callback_of_the_video_changes_nothing(monkeypatch):
    """Kodi delivers it after play(): no pause for Spotify, no second start."""
    _has_video(monkeypatch)
    commands = []
    p = _Order(commands)
    p.playing = FILM
    p._ours = True  # the video's onAVStarted has not been delivered yet

    p.on_status("buffering")
    p.onPlayBackStopped()
    p.on_status("playing")

    assert p.calls == ["stop", ("play", None)] and commands == []


def test_a_stop_on_the_remote_still_pauses_spotify(monkeypatch):
    _has_video(monkeypatch)
    commands = []
    p = _Order(commands)
    p.playing = FILM
    p.on_status("playing")  # Kodi sends no callback for the video this time
    p.playing, p.left = URL, None
    p.onAVStarted()
    assert commands == []

    p.playing = None
    p.onPlayBackStopped()

    assert commands == ["pause"]
