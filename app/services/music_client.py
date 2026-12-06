"""Talks to the family's music server (Navidrome, Subsonic API) for workout music.

Each person signs in once with their own Navidrome account; Home Hub keeps the password
encrypted and makes every request from the server, so the password never reaches a browser.
Playlists Mavae makes are named "Curated by Mavae · …", the same as in the MILLITOP TV app.
"""
from __future__ import annotations

import hashlib
import random
import re
import secrets

import requests

TIMEOUT = 12
CLIENT = 'HomeHub'
API = '1.16.1'
CURATED = 'Curated by Mavae'

# Workout type -> genres that fit (matched loosely against the server's own genre names).
ENERGY = {
    'strength': ['hip-hop', 'hip hop', 'rap', 'rock', 'metal', 'trap', 'hard rock', 'alternative', 'punk', 'electronic', 'edm'],
    'hiit': ['edm', 'electronic', 'dance', 'drum', 'dubstep', 'hip-hop', 'rap', 'trap', 'rock', 'metal', 'house'],
    'cardio': ['pop', 'dance', 'edm', 'electronic', 'house', 'hip-hop', 'disco', 'latin', 'reggaeton'],
    'running': ['pop', 'dance', 'edm', 'electronic', 'house', 'drum', 'hip-hop', 'rock', 'indie'],
    'cycling': ['dance', 'edm', 'electronic', 'house', 'pop', 'trance', 'techno'],
    'walking': ['pop', 'indie', 'rock', 'soul', 'funk', 'country', 'r&b', 'reggae'],
    'sport': ['hip-hop', 'rap', 'rock', 'edm', 'electronic', 'pop', 'trap'],
    'yoga': ['ambient', 'chill', 'acoustic', 'lo-fi', 'lofi', 'classical', 'new age', 'folk', 'jazz', 'piano'],
    'mobility': ['chill', 'acoustic', 'lo-fi', 'lofi', 'soul', 'r&b', 'jazz', 'ambient', 'indie'],
}
KIND_WORDS = [('leg', 'strength'), ('upper', 'strength'), ('lift', 'strength'), ('strength', 'strength'), ('weights', 'strength'),
              ('hiit', 'hiit'), ('interval', 'hiit'), ('circuit', 'hiit'), ('run', 'running'), ('jog', 'running'), ('5k', 'running'),
              ('bike', 'cycling'), ('cycl', 'cycling'), ('spin', 'cycling'), ('walk', 'walking'), ('yoga', 'yoga'), ('stretch', 'mobility'),
              ('cool', 'mobility'), ('mobility', 'mobility'), ('cardio', 'cardio'), ('soccer', 'sport'), ('basketball', 'sport'), ('practice', 'sport')]


class MusicError(Exception):
    pass


def clean_url(url: str) -> str:
    url = (url or '').strip().rstrip('/')
    if url and not re.match(r'^https?://', url):
        url = 'http://' + url
    if not re.match(r'^https?://[A-Za-z0-9.\-]+(:\d+)?(/[\w\-./]*)?$', url):
        raise MusicError('The music server address should look like http://192.168.1.36:4533')
    return url


class Client:
    def __init__(self, url: str, username: str, password: str, http=requests):
        self.url, self.username, self.password, self.http = clean_url(url), username, password, http

    def _params(self, extra: dict | None = None) -> dict:
        salt = secrets.token_hex(6)
        p = {'u': self.username, 't': hashlib.md5((self.password + salt).encode()).hexdigest(), 's': salt,
             'v': API, 'c': CLIENT, 'f': 'json'}
        p.update(extra or {})
        return p

    def call(self, method: str, **params) -> dict:
        try:
            r = self.http.get(f'{self.url}/rest/{method}', params=self._params(params), timeout=TIMEOUT)
            data = (r.json() or {}).get('subsonic-response') or {}
        except requests.RequestException:
            raise MusicError("Couldn't reach the music server. Is it running?")
        except ValueError:
            raise MusicError("That address answered, but it isn't a music server.")
        if data.get('status') != 'ok':
            err = data.get('error') or {}
            if err.get('code') in (40, 41, 44):
                raise MusicError('The music server says that username or password is wrong.')
            raise MusicError(err.get('message') or 'The music server said no.')
        return data

    def url_for(self, method: str, **params) -> tuple[str, dict]:
        """For streaming and cover art (Home Hub proxies these; the browser never sees the password)."""
        return f'{self.url}/rest/{method}', self._params(params)

    # ---- reading
    def ping(self) -> bool:
        self.call('ping')
        return True

    def search(self, q: str, n: int = 25) -> dict:
        r = self.call('search3', query=q, songCount=n, albumCount=8, artistCount=6).get('searchResult3') or {}
        return {'songs': [song(s) for s in r.get('song') or []], 'albums': [album(a) for a in r.get('album') or []],
                'artists': [{'id': a.get('id'), 'name': a.get('name')} for a in r.get('artist') or []]}

    def playlists(self) -> list[dict]:
        rows = (self.call('getPlaylists').get('playlists') or {}).get('playlist') or []
        return [{'id': p.get('id'), 'name': p.get('name') or '', 'songs': p.get('songCount') or 0, 'seconds': p.get('duration') or 0,
                 'cover': p.get('coverArt') or '', 'mavae': str(p.get('name') or '').startswith(CURATED)} for p in rows]

    def playlist(self, pid: str) -> dict:
        p = self.call('getPlaylist', id=pid).get('playlist') or {}
        return {'id': p.get('id'), 'name': p.get('name') or '', 'songs': [song(s) for s in p.get('entry') or []]}

    def album_songs(self, aid: str) -> list[dict]:
        return [song(s) for s in (self.call('getAlbum', id=aid).get('album') or {}).get('song') or []]

    def genres(self) -> list[dict]:
        return [{'name': g.get('value') or g.get('name') or '', 'songs': g.get('songCount') or 0}
                for g in (self.call('getGenres').get('genres') or {}).get('genre') or []]

    def random_songs(self, n: int = 50, genre: str | None = None) -> list[dict]:
        params = {'size': n} | ({'genre': genre} if genre else {})
        return [song(s) for s in (self.call('getRandomSongs', **params).get('randomSongs') or {}).get('song') or []]

    def starred(self) -> list[dict]:
        return [song(s) for s in (self.call('getStarred2').get('starred2') or {}).get('song') or []]

    # ---- writing
    def save_playlist(self, name: str, song_ids: list[str], pid: str | None = None) -> str:
        """Creates a playlist (or replaces the songs of `pid`). Returns its id."""
        params: dict = {'songId': song_ids[:500]}
        if pid:
            params['playlistId'] = pid
        else:
            params['name'] = name[:120]
        data = self.call('createPlaylist', **params)
        new_id = (data.get('playlist') or {}).get('id') or pid
        if pid and name:
            self.call('updatePlaylist', playlistId=pid, name=name[:120])
        if not new_id:   # very old servers answer without the playlist: find it by name
            new_id = next((p['id'] for p in self.playlists() if p['name'] == name), None)
        return str(new_id or '')

    def delete_playlist(self, pid: str) -> None:
        self.call('deletePlaylist', id=pid)


def song(s: dict) -> dict:
    return {'id': str(s.get('id') or ''), 'title': s.get('title') or '', 'artist': s.get('artist') or s.get('displayArtist') or '',
            'album': s.get('album') or '', 'genre': s.get('genre') or '', 'seconds': int(s.get('duration') or 0),
            'bpm': int(s.get('bpm') or 0) or None, 'cover': str(s.get('coverArt') or s.get('albumId') or ''), 'year': s.get('year')}


def album(a: dict) -> dict:
    return {'id': str(a.get('id') or ''), 'name': a.get('name') or a.get('title') or '', 'artist': a.get('artist') or '',
            'cover': str(a.get('coverArt') or a.get('id') or ''), 'songs': a.get('songCount') or 0}


# ---------------------------------------------------------------- Mavae's workout mixes
def kind_from_text(text: str, default: str = 'strength') -> str:
    t = (text or '').lower()
    return next((k for w, k in KIND_WORDS if w in t), default)


def _matching_genres(server_genres: list[dict], kind: str, vibe: str) -> list[str]:
    wanted = ENERGY.get(kind, ENERGY['cardio'])
    vibe = (vibe or '').lower()
    names = [g['name'] for g in server_genres if g['songs']]
    picked = [n for n in names if n and n.lower() in vibe]                       # "some rock" -> Rock first
    for w in wanted:
        picked += [n for n in names if w in n.lower() and n not in picked]
    return picked[:6]


def arrange(songs: list[dict], kind: str) -> list[dict]:
    """Warm-up → peak → cool-down when songs carry BPM; otherwise keep the shuffle."""
    with_bpm = [s for s in songs if s.get('bpm')]
    if len(with_bpm) < len(songs) * 0.6 or kind in ('yoga', 'mobility'):
        return songs
    ordered = sorted(songs, key=lambda s: s.get('bpm') or 120)
    n = len(ordered)
    warm, rest = ordered[: max(1, n // 6)], ordered[max(1, n // 6):]
    cool = list(reversed(rest[: max(1, n // 8)]))
    peak = rest[max(1, n // 8):]
    random.shuffle(peak)
    return warm + peak + cool


def curate(client: Client, *, kind: str, minutes: int, vibe: str = '', rng: random.Random | None = None) -> list[dict]:
    """A mix from the person's own library that fits the workout and lasts as long as it does."""
    rng = rng or random.Random()
    pool: dict[str, dict] = {}

    def add(items, limit=None):
        for s in items[:limit]:
            if s['id'] and s['seconds'] and 60 <= s['seconds'] <= 720:
                pool.setdefault(s['id'], s)
    if vibe.strip():
        try:
            add(client.search(vibe, 40)['songs'])
        except MusicError:
            pass
    genres = []
    try:
        genres = _matching_genres(client.genres(), kind, vibe)
    except MusicError:
        pass
    for g in genres[:4]:
        add(client.random_songs(40, g))
    try:
        wanted = [w for w in ENERGY.get(kind, [])]
        fav = [s for s in client.starred() if not genres or any(w in (s['genre'] or '').lower() for w in wanted)]
        add(fav, 25)
    except MusicError:
        pass
    if len(pool) < 10:
        add(client.random_songs(60))
    songs = list(pool.values())
    rng.shuffle(songs)
    target = max(10, minutes) * 60 + 300
    out, total, artists = [], 0, {}
    for s in songs:                                                  # no more than 3 songs per artist
        if artists.get(s['artist'], 0) >= 3:
            continue
        out.append(s)
        artists[s['artist']] = artists.get(s['artist'], 0) + 1
        total += s['seconds']
        if total >= target or len(out) >= 60:
            break
    return arrange(out, kind)
