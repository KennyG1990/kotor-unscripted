"""Spoken voice (TTS) and microphone speech (STT) through the local Player2 app (Roadmap Row 12).

Nothing here touches the game engine or blocks `Controller.tick()`:
- Companion lines are spoken aloud via `POST /v1/tts/speak` (`play_in_app=True` in play, with an `AdvancedVoice`
  delivery note combining the character's vocal style and per-line mood/delivery), cast to a consistent English voice
  matching the companion's gender and accent while avoiding voices already held by other companions.
- Skipping a line, closing the conversation screen, stepping away, or opening the microphone immediately calls
  `POST /v1/tts/stop`.
- Player speech is captured via `POST /v1/stt/start` (with Star Wars and party `keyterms`) and `POST /v1/stt/stop`,
  available both on the game's own conversation screen (`[Speak or type something else]`) and in the web panel.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .registration import valid_game_id

SPEAK_OR_TYPE = '[Speak or type something else]'
SPEAK_OR_TYPE_SAID = 'Hear me out.'
SEND_SPOKEN = '[Send what I said]'
SEND_SPOKEN_SAID = 'Listen to what I just said.'
SPEAK_AGAIN = '[Speak again]'
SPEAK_AGAIN_SAID = 'Let me say that again.'
TYPE_INSTEAD = 'Type instead.'
BACK_LINE = 'Back to talking.'
LEAVE_LINE = "That's all for now."

STT_TIMEOUT = 30.0
DELIVERY_LENGTH = 90
SPOKEN_LIMIT = 900
INSTRUCTIONS_LIMIT = 320

DELIVERY_RULE = (
    '- "delivery": how you say this line aloud in three to six words (tone, pace, warmth or edge), '
    'such as "dry and quiet, clipped".\n'
)

MOOD_DELIVERY = dict(
    warmed='warm, unguarded',
    pleased='lightly pleased, easy',
    uneasy='guarded, slightly uneasy',
    stung='clipped, stung, held back',
)

ENGLISH_LANGUAGES = ('american_english', 'british_english', 'en_US', 'en_GB')
BRITISH_LANGUAGES = ('british_english', 'en_GB')
AMERICAN_LANGUAGES = ('american_english', 'en_US')

CORE_ACCENT_CUES = (
    'corellia', 'coruscant', 'alderaan', 'onderon', 'serenno', 'kuat', 'dantooine',
    'taris upper', 'noble', 'aristocrat', 'officer', 'diplomat', 'scholar',
    'clipped', 'crisp', 'cultured', 'formal', 'precise', 'british',
)
RIM_ACCENT_CUES = (
    'nar shaddaa', 'tatooine', 'ord mantell', 'telos', 'sleheyron', 'kashyyyk', 'anchorhead',
    'drawl', 'rough', 'gravel', 'raspy', 'street', 'frontier', 'smuggler', 'salvager',
)

STAR_WARS_KEYTERMS = (
    'Taris', 'Dantooine', 'Tatooine', 'Kashyyyk', 'Manaan', 'Korriban',
    'Ebon Hawk', 'Endar Spire', 'Leviathan', 'Star Forge',
    'Bastila', 'Carth', 'Canderous', 'Mission', 'Zaalbar', 'Juhani', 'Jolee', 'HK-47', 'T3-M4',
    'Malak', 'Revan', 'Trask', 'Pazaak', 'Jedi', 'Sith', 'Republic', 'Mandalorian',
    'Czerka', 'Rakghoul', 'Sand People', 'Selkath', 'Wookiee', 'Swoop',
    'Vibroblade', 'Lightsaber', 'Kolto', 'Medpac',
)


class VoiceError(RuntimeError):
    """Raised when a local Player2 TTS or STT call fails."""


def local_api_base():
    """Root local Player2 v1 URL (`http://127.0.0.1:<port>/v1`), independent of AI config profile prefixes."""
    port_file = Path(os.environ.get('APPDATA', '')) / 'game.player2.client/api.port'
    try:
        port = int(port_file.read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        port = 4315
    if not 1 <= port <= 65535:
        port = 4315
    return f'http://127.0.0.1:{port}/v1'


def clean_voice_entry(value):
    """Validate and normalize a single voice record `{id, name, gender, language}`."""
    if not isinstance(value, dict):
        return None
    vid = str(value.get('id') or '').strip()[:80]
    name = ' '.join(str(value.get('name') or '').split())[:60]
    if not vid or not name:
        return None
    gender = str(value.get('gender') or 'other').strip().lower()[:16]
    if gender not in ('male', 'female', 'other'):
        gender = 'other'
    language = str(value.get('language') or '').strip()[:32]
    return dict(id=vid, name=name, gender=gender, language=language)


def clean_voices(raw):
    """Normalize `GET /v1/tts/voices` payload into a clean list of voice dicts."""
    items = raw.get('voices') if isinstance(raw, dict) else raw
    out, seen = [], set()
    for item in items if isinstance(items, list) else ():
        clean = clean_voice_entry(item)
        if clean and clean['id'] not in seen:
            seen.add(clean['id'])
            out.append(clean)
    return out


def voice_language_code(language):
    """Map `/v1/tts/voices` language tag to `SingleTextToSpeechRequest.voice_language` enum (`en_US`/`en_GB`)."""
    if language in BRITISH_LANGUAGES:
        return 'en_GB'
    if language in AMERICAN_LANGUAGES:
        return 'en_US'
    return None


def preferred_language(profile):
    """Choose `'british_english'` or `'american_english'` from homeworld and voice cues on the sheet."""
    sheet = profile.get('sheet') if isinstance(profile, dict) else None
    ident = sheet.get('identity') if isinstance(sheet, dict) else None
    if not isinstance(ident, dict):
        return 'american_english'
    blob = ' '.join(str(ident.get(k) or '') for k in ('homeworld', 'occupation', 'voice')).lower()
    core = sum(1 for cue in CORE_ACCENT_CUES if cue in blob)
    rim = sum(1 for cue in RIM_ACCENT_CUES if cue in blob)
    return 'british_english' if core > rim else 'american_english'


def pick_voice(voices, profile, *, used_ids=()):
    """Deterministically cast a voice for `profile` from `voices`, avoiding `used_ids` where possible."""
    pool = clean_voices(voices)
    if not pool:
        return None
    profile = profile if isinstance(profile, dict) else {}
    manual_id = str(profile.get('voice_id') or '').strip()
    if manual_id:
        chosen = next((v for v in pool if v['id'] == manual_id), None)
        if chosen is not None:
            return dict(chosen)
    kept = clean_voice_entry(profile.get('voice_tts'))
    used = {str(x).strip() for x in (used_ids or ()) if x}
    if kept:
        match = next((v for v in pool if v['id'] == kept['id']), None)
        if match is not None and match['id'] not in used:
            return dict(match)
    english = [v for v in pool if v['language'] in ENGLISH_LANGUAGES] or pool
    gender = str(((profile.get('build') or {}).get('gender')) or '').lower()
    by_gender = [v for v in english if v['gender'] == gender] if gender in ('male', 'female') else []
    gender_pool = by_gender or english
    want_brit = preferred_language(profile) == 'british_english'
    target_langs = BRITISH_LANGUAGES if want_brit else AMERICAN_LANGUAGES
    accent_pool = [v for v in gender_pool if v['language'] in target_langs]
    unused_accent = [v for v in accent_pool if v['id'] not in used]
    unused_gender = [v for v in gender_pool if v['id'] not in used]
    unused_english = [v for v in english if v['id'] not in used]
    candidates = unused_accent or unused_gender or accent_pool or gender_pool or unused_english or pool
    ident = ((profile.get('sheet') or {}).get('identity') or {}) if isinstance(profile.get('sheet'), dict) else {}
    seed_key = '|'.join((
        str(ident.get('name') or profile.get('name') or ''),
        gender,
        str(ident.get('homeworld') or ''),
        str(ident.get('voice') or ''),
    ))
    idx = int.from_bytes(hashlib.sha256(seed_key.encode('utf-8')).digest()[:8], 'big') % len(candidates)
    return dict(candidates[idx])


def delivery_wanted(profile, *, live=False):
    """Whether `decision_schema` should ask the model for a short `delivery` note on this turn."""
    if not isinstance(profile, dict) or not profile.get('tts'):
        return False
    return bool(live or profile.get('_voice_delivery'))


def take_delivery(value):
    """Pop and sanitize optional `delivery` before `validate_decision` runs; never raises."""
    raw = value.pop('delivery', None) if isinstance(value, dict) else None
    if not isinstance(raw, str):
        return ''
    text = ' '.join(raw.split()).strip(' "\'()[]')[:DELIVERY_LENGTH]
    if text.lower() in ('null', 'none', 'n/a', 'normal', 'default'):
        return ''
    return text


def spoken_text(text):
    """Extract the companion's spoken dialogue, skipping UI/narration screens wrapped in parentheses or brackets."""
    if not isinstance(text, str):
        return ''
    clean = ' '.join(text.split()).strip()
    if not clean:
        return ''
    if (clean.startswith('(') and clean.endswith(')')) or (clean.startswith('[') and clean.endswith(']')):
        return ''
    clean = re.sub(r'\s*\[[^\]]{1,200}\]\s*', ' ', clean)
    clean = re.sub(r'\s*\([^)]{12,260}\)\s*$', '', clean)
    clean = ' '.join(clean.split()).strip()
    if len(clean) <= SPOKEN_LIMIT:
        return clean
    cut = clean[:SPOKEN_LIMIT]
    stop = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
    return (cut[:stop + 1] if stop >= SPOKEN_LIMIT // 3 else cut.rstrip())


def compose_instructions(profile, delivery='', inner=None):
    """Compose `AdvancedVoice.instructions` from the character's sheet voice and this line's delivery/mood."""
    parts = []
    sheet = profile.get('sheet') if isinstance(profile, dict) else None
    ident = sheet.get('identity') if isinstance(sheet, dict) else None
    sheet_voice = ' '.join(str((ident or {}).get('voice') or '').split()).strip(' .')
    if sheet_voice:
        parts.append(sheet_voice[:200])
    line_note = take_delivery(dict(delivery=delivery))
    if not line_note and isinstance(inner, dict):
        line_note = MOOD_DELIVERY.get(inner.get('landed') or '', '')
    if line_note:
        parts.append('This line: ' + line_note)
    joined = '. '.join(parts).strip()
    return (joined + '.' if joined and not joined.endswith('.') else joined)[:INSTRUCTIONS_LIMIT]


def hold_seconds(text, base_read, *, tts_active=False):
    """Give spoken replies enough hold time on the conversation screen to finish synthesis and playback."""
    if not tts_active:
        return base_read
    words = spoken_text(text)
    if not words:
        return base_read
    return min(45, max(int(base_read), round(3.0 + len(words) / 11.0)))


def keyterms_for(profile, *, partner='', context=None):
    """Build up to 50 character and Star Wars `keyterms` for `POST /v1/stt/start`."""
    terms, seen, chars = [], set(), 0

    def add(raw):
        nonlocal chars
        word = ' '.join(str(raw or '').split()).strip()
        if not word or len(word) > 64 or len(terms) >= 50:
            return
        low = word.lower()
        if low in seen or chars + len(word) > 1100:
            return
        seen.add(low)
        terms.append(word)
        chars += len(word) + 1

    if isinstance(profile, dict):
        add(profile.get('name'))
        sheet = profile.get('sheet')
        if isinstance(sheet, dict) and isinstance(sheet.get('identity'), dict):
            add(sheet['identity'].get('homeworld'))
    add(partner)
    if isinstance(context, dict):
        leader = context.get('leader')
        if isinstance(leader, dict):
            add(leader.get('name'))
        for member in context.get('party_with_you') or ():
            add(member.get('name') if isinstance(member, dict) else member)
        for near in (context.get('nearby') or ())[:8]:
            if isinstance(near, dict) and near.get('type', 'creature') == 'creature':
                add(near.get('name'))
    for term in STAR_WARS_KEYTERMS:
        add(term)
    return terms


def listening_exchange(name, player_tag='', *, error='', hold=60):
    """Conversation-screen spec while recording microphone speech (or showing why the mic could not open)."""
    wire, rows = [], []
    if error:
        line = f'(Microphone unavailable: {error[:160]} You can try again or type instead.)'
        wire.append(dict(label=SPEAK_AGAIN, line=SPEAK_AGAIN_SAID))
        rows.append(dict(kind='stt_listen'))
    else:
        line = f'(Listening through your microphone. Speak to {name}, then choose {SEND_SPOKEN}.)'
        wire.append(dict(label=SEND_SPOKEN, line=SEND_SPOKEN_SAID))
        rows.append(dict(kind='stt_send'))
    wire.append(dict(label=TYPE_INSTEAD, line='', end=True))
    rows.append(dict(kind='type'))
    wire.append(dict(label=BACK_LINE, line=BACK_LINE))
    rows.append(dict(kind='back'))
    wire.append(dict(label=LEAVE_LINE, line=LEAVE_LINE, end=True))
    rows.append(dict(kind='leave'))
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=1, mouth=0.1, options=wire), rows


def retry_listening_exchange(name, player_tag='', *, error='', hold=45):
    """Conversation-screen spec when microphone capture ended with no heard words."""
    reason = f' ({error[:140]})' if error else ''
    line = f'(Nothing came through the microphone for {name}.{reason} Speak again, or type instead.)'
    wire = [
        dict(label=SPEAK_AGAIN, line=SPEAK_AGAIN_SAID),
        dict(label=TYPE_INSTEAD, line='', end=True),
        dict(label=BACK_LINE, line=BACK_LINE),
        dict(label=LEAVE_LINE, line=LEAVE_LINE, end=True),
    ]
    rows = [
        dict(kind='stt_listen'),
        dict(kind='type'),
        dict(kind='back'),
        dict(kind='leave'),
    ]
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=1, mouth=0.1, options=wire), rows


def transcribing_exchange(name, player_tag=''):
    """Short holding screen while `POST /v1/stt/stop` transcribes the player's spoken words."""
    line = f'(Hearing what you said to {name}...)'
    wire = [dict(label='Never mind.', line='Never mind.', end=True)]
    rows = [dict(kind='leave')]
    return dict(line=line, playerTag=player_tag or '', hold=45, read=1, mouth=0.1, options=wire), rows


def _extract_error(error):
    if isinstance(error, HTTPError):
        body = ''
        try:
            raw = error.read(2048).decode('utf-8', 'replace')
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and isinstance(parsed.get('message'), str) and parsed['message'].strip():
                body = parsed['message'].strip()
            elif isinstance(parsed, dict) and isinstance(parsed.get('error'), str) and parsed['error'].strip():
                body = parsed['error'].strip()
            else:
                body = ' '.join(raw.split())[:140]
        except Exception:
            body = ''
        if error.code == 401:
            return 'Sign in to the Player2 app.'
        if error.code == 402:
            return 'Player2 reports insufficient credits.'
        if body:
            return body
        return f'Player2 HTTP {error.code}.'
    if isinstance(error, (URLError, TimeoutError, OSError)):
        return 'Player2 app is not reachable. Start it and sign in.'
    return str(error)[:160] or 'Voice service unavailable.'


class VoiceClient:
    """Thin HTTP client for Player2's local `/v1/tts/*` and `/v1/stt/*` endpoints."""

    def __init__(self, *, opener=None, base_url=None):
        self.opener = opener or build_opener(ProxyHandler({}))
        self._base_url = base_url.rstrip('/') if isinstance(base_url, str) and base_url.strip() else None

    def base_url(self):
        return self._base_url or local_api_base()

    @staticmethod
    def _checked_id(game_client_id):
        gid = valid_game_id(game_client_id)
        if not gid:
            raise VoiceError("Enter this KotOR project's Player2 Game Client ID first.")
        return gid

    def list_voices(self, game_client_id):
        gid = self._checked_id(game_client_id)
        req = Request(
            self.base_url() + '/tts/voices',
            headers={'player2-game-key': gid},
            method='GET',
        )
        try:
            with self.opener.open(req, timeout=6) as resp:
                data = json.loads(resp.read(256 * 1024))
            return clean_voices(data)
        except Exception as error:
            raise VoiceError(_extract_error(error)) from error

    def speak(self, game_client_id, text, *, voice_id='', gender=None, language=None,
              instructions='', speed=1.0, play_in_app=True):
        gid = self._checked_id(game_client_id)
        clean = spoken_text(text)
        if not clean:
            return ''
        payload = dict(
            text=clean,
            play_in_app=bool(play_in_app),
            speed=max(0.25, min(4.0, float(speed))),
            audio_format='mp3',
            voice_ids=[str(voice_id)] if voice_id else None,
            voice_gender=gender if gender in ('male', 'female', 'other') else None,
            voice_language=voice_language_code(language),
            advanced_voice=dict(instructions=str(instructions)[:INSTRUCTIONS_LIMIT]) if instructions else None,
        )
        req = Request(
            self.base_url() + '/tts/speak',
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'player2-game-key': gid,
                'player2-resource': 'companion-tts',
            },
            method='POST',
        )
        try:
            with self.opener.open(req, timeout=20) as resp:
                raw = resp.read(8 * 1024 * 1024)
            if not raw:
                return ''
            data = json.loads(raw)
            return str(data.get('data') or '') if isinstance(data, dict) else ''
        except Exception as error:
            raise VoiceError(_extract_error(error)) from error

    def stop_speaking(self, game_client_id):
        gid = self._checked_id(game_client_id)
        req = Request(
            self.base_url() + '/tts/stop',
            data=b'',
            headers={'player2-game-key': gid},
            method='POST',
        )
        try:
            with self.opener.open(req, timeout=4) as resp:
                resp.read(4096)
            return True
        except Exception as error:
            raise VoiceError(_extract_error(error)) from error

    def start_stt(self, game_client_id, *, keyterms=(), timeout=STT_TIMEOUT):
        gid = self._checked_id(game_client_id)
        payload = dict(
            timeout=max(3.0, min(60.0, float(timeout))),
            keyterms=[str(t)[:64] for t in (keyterms or ())[:50] if str(t).strip()],
        )
        req = Request(
            self.base_url() + '/stt/start',
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'player2-game-key': gid,
                'player2-resource': 'companion-stt',
            },
            method='POST',
        )
        try:
            with self.opener.open(req, timeout=8) as resp:
                raw = resp.read(64 * 1024)
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and isinstance(parsed.get('message'), str) and parsed['message'].strip():
                    raise VoiceError(parsed['message'].strip())
        except VoiceError:
            raise
        except Exception as error:
            raise VoiceError(_extract_error(error)) from error

    def stop_stt(self, game_client_id):
        gid = self._checked_id(game_client_id)
        req = Request(
            self.base_url() + '/stt/stop',
            data=b'',
            headers={
                'player2-game-key': gid,
                'player2-resource': 'companion-stt',
            },
            method='POST',
        )
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw = resp.read(256 * 1024)
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict) and isinstance(parsed.get('text'), str):
                return ' '.join(parsed['text'].split()).strip()
            if isinstance(parsed, dict) and isinstance(parsed.get('message'), str) and parsed['message'].strip():
                raise VoiceError(parsed['message'].strip())
            return ''
        except VoiceError:
            raise
        except Exception as error:
            raise VoiceError(_extract_error(error)) from error


class VoiceRuntime:
    """Off-loop coordinator for non-blocking companion TTS and microphone STT."""

    def __init__(self, *, client=None, enabled=True, play_in_app=True):
        self.client = client or VoiceClient()
        self.enabled = bool(enabled)
        self.play_in_app = bool(play_in_app)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='player2-voice')
        self._lock = threading.Lock()
        self._closed = False
        # UI state changes when work is queued. Only the voice worker can
        # confirm that a request actually started, under its original ID.
        self._playing_id = ''
        self._recording_id = ''
        self._voices = []
        self._voices_fetched = False
        self._voices_fetching = False
        self._tts_seq = 0
        self._tts_active = False
        self._stt_seq = 0
        self._stt_state = ''          # '', 'starting', 'listening', 'stopping'
        self._stt_source = ''         # 'talk' | 'panel'
        self._stt_events = queue.Queue()
        self._transcript_seq = 0
        self.last_transcript = dict(seq=0, text='', error='', sent=False)
        self.last_spoken = None

    def ensure_voices(self, game_client_id):
        """Fetch the voice catalog once in the background so panel dropdowns and auto-casting never block."""
        if not self.enabled or not game_client_id:
            return
        with self._lock:
            if self._closed or self._voices_fetched or self._voices_fetching:
                return
            self._voices_fetching = True

        def fetch():
            try:
                got = self.client.list_voices(game_client_id)
            except Exception:
                got = []
            with self._lock:
                self._voices_fetching = False
                if got:
                    self._voices = got
                    self._voices_fetched = True

        try:
            self.executor.submit(fetch)
        except RuntimeError:
            with self._lock:
                self._voices_fetching = False

    def voices(self):
        with self._lock:
            return list(self._voices)

    def panel_state(self, profile):
        game_id = (profile or {}).get('game_client_id') or ''
        if game_id:
            self.ensure_voices(game_id)
        kept = clean_voice_entry((profile or {}).get('voice_tts'))
        with self._lock:
            return dict(
                tts=bool((profile or {}).get('tts', True)),
                stt=bool((profile or {}).get('stt', False)),
                voice_id=str((profile or {}).get('voice_id') or ''),
                cast_voice=kept,
                voices=list(self._voices),
                recording=self._stt_state,
                transcript=dict(self.last_transcript),
            )

    def can_speak(self, profile):
        return bool(self.enabled and isinstance(profile, dict) and profile.get('tts', True) and profile.get('game_client_id'))

    def speak_line(self, profile_store, text, *, delivery='', inner=None, used_ids=()):
        """Queue non-blocking TTS playback for a companion line."""
        profile = profile_store.snapshot() if hasattr(profile_store, 'snapshot') else dict(profile_store or {})
        if not self.can_speak(profile):
            return False
        clean = spoken_text(text)
        if not clean:
            return False
        game_id = profile['game_client_id']
        instructions = compose_instructions(profile, delivery=delivery, inner=inner)
        used = tuple(used_ids or ())
        with self._lock:
            if self._closed or self._stt_state in ('starting', 'listening'):
                return False
            self._tts_seq += 1
            seq = self._tts_seq
            self._tts_active = True

        def run():
            with self._lock:
                if self._closed or seq != self._tts_seq:
                    return
                voices = list(self._voices)
            if not voices:
                try:
                    voices = self.client.list_voices(game_id)
                except Exception:
                    voices = []
                if voices:
                    with self._lock:
                        self._voices = list(voices)
                        self._voices_fetched = True
            with self._lock:
                if self._closed or seq != self._tts_seq:
                    return
            chosen = pick_voice(voices, profile, used_ids=used) if voices else clean_voice_entry(profile.get('voice_tts'))
            if chosen and hasattr(profile_store, 'set_voice_tts') and chosen != clean_voice_entry(profile.get('voice_tts')):
                try:
                    profile_store.set_voice_tts(chosen)
                except Exception:
                    pass
            gender = (chosen or {}).get('gender') or ((profile.get('build') or {}).get('gender'))
            language = (chosen or {}).get('language') or preferred_language(profile)
            voice_id = (chosen or {}).get('id') or str(profile.get('voice_id') or '')
            with self._lock:
                if self._closed or seq != self._tts_seq:
                    return
            try:
                audio = self.client.speak(
                    game_id,
                    clean,
                    voice_id=voice_id,
                    gender=gender,
                    language=language,
                    instructions=instructions,
                    play_in_app=self.play_in_app,
                )
                with self._lock:
                    self._playing_id = game_id
                    closed = self._closed
                if closed:
                    self._end_playback()
                    return
                with self._lock:
                    self.last_spoken = dict(
                        text=clean,
                        voice_id=voice_id,
                        voice_name=(chosen or {}).get('name') or '',
                        instructions=instructions,
                        audio_len=len(audio or ''),
                    )
            except Exception:
                with self._lock:
                    if seq == self._tts_seq:
                        self._tts_active = False

        try:
            self.executor.submit(run)
            return True
        except RuntimeError:
            return False

    def _take_playback(self):
        with self._lock:
            game_id, self._playing_id = self._playing_id, ''
            return game_id

    def _take_recording(self):
        with self._lock:
            game_id, self._recording_id = self._recording_id, ''
            return game_id

    def _end_playback(self):
        game_id = self._take_playback()
        if game_id:
            self._safe_stop_tts(game_id)

    def _end_recording(self):
        game_id = self._take_recording()
        if game_id:
            self._safe_cancel_stt(game_id)

    def stop_speaking(self, game_client_id=''):
        """Cancel queued TTS and immediately stop active playback in the Player2 app."""
        if not self.enabled:
            return
        with self._lock:
            self._tts_seq += 1
            was_active = self._tts_active
            self._tts_active = False
            closed = self._closed
        if not was_active or closed or not game_client_id:
            return
        try:
            self.executor.submit(self._end_playback)
        except RuntimeError:
            pass

    def _safe_stop_tts(self, game_client_id):
        try:
            self.client.stop_speaking(game_client_id)
        except Exception:
            pass

    def start_listening(self, game_client_id, profile, *, source='panel', partner='', context=None):
        """Start Player2 microphone capture asynchronously (`source` is `'talk'` or `'panel'`)."""
        if not self.enabled:
            err = 'Voice service is disabled in this session.'
            self._stt_events.put(dict(kind='start_failed', source=source, error=err))
            return False
        if not game_client_id:
            err = "Enter this KotOR project's Player2 Game Client ID first."
            self._stt_events.put(dict(kind='start_failed', source=source, error=err))
            return False
        terms = keyterms_for(profile, partner=partner, context=context)
        with self._lock:
            if self._closed or self._stt_state in ('starting', 'listening'):
                return False
            self._tts_seq += 1
            was_tts = self._tts_active
            self._tts_active = False
            self._stt_seq += 1
            seq = self._stt_seq
            self._stt_state = 'starting'
            self._stt_source = source

        def run():
            if was_tts:
                self._end_playback()
            with self._lock:
                if self._closed or seq != self._stt_seq:
                    return
            try:
                self.client.start_stt(game_client_id, keyterms=terms, timeout=STT_TIMEOUT)
            except Exception as error:
                msg = str(error)[:180]
                with self._lock:
                    if not self._closed and seq == self._stt_seq:
                        finishing = self._stt_state == 'stopping'
                        self._stt_state = ''
                        self._stt_source = ''
                        if finishing:
                            self._stt_events.put(dict(kind='stopped', seq=seq, source=source,
                                                      send=False, text='', error=msg))
                        else:
                            self._stt_events.put(dict(kind='start_failed', seq=seq, source=source, error=msg))
                return
            with self._lock:
                self._recording_id = game_client_id
                closed = self._closed
                if not closed and seq == self._stt_seq and self._stt_state == 'starting':
                    self._stt_state = 'listening'
                    self._stt_events.put(dict(kind='started', seq=seq, source=source))
            if closed:
                self._end_recording()

        try:
            self.executor.submit(run)
            return True
        except RuntimeError:
            with self._lock:
                self._stt_state = ''
                self._stt_source = ''
            return False

    def finish_listening(self, game_client_id, *, send=True):
        """Stop microphone recording and queue the recognized text for `poll_events()`."""
        if not self.enabled or not game_client_id:
            return False
        with self._lock:
            if self._closed or self._stt_state not in ('starting', 'listening'):
                return False
            seq = self._stt_seq
            source = self._stt_source or 'panel'
            self._stt_state = 'stopping'

        def run():
            recording_id = self._take_recording()
            if not recording_id:
                return
            try:
                text = self.client.stop_stt(recording_id)
                err = ''
            except Exception as error:
                text = ''
                err = str(error)[:180]
            with self._lock:
                if not self._closed and seq == self._stt_seq:
                    self._stt_state = ''
                    self._stt_source = ''
                    self._stt_events.put(dict(kind='stopped', seq=seq, source=source, send=bool(send), text=text, error=err))

        try:
            self.executor.submit(run)
            return True
        except RuntimeError:
            with self._lock:
                self._stt_state = ''
                self._stt_source = ''
            return False

    def cancel_listening(self, game_client_id=''):
        """Abort an active microphone session and discard any transcript."""
        if not self.enabled:
            return
        with self._lock:
            was_listening = bool(self._stt_state)
            self._stt_seq += 1
            self._stt_state = ''
            self._stt_source = ''
            closed = self._closed
        if was_listening and not closed and game_client_id:
            try:
                self.executor.submit(self._end_recording)
            except RuntimeError:
                pass

    def _safe_cancel_stt(self, game_client_id):
        try:
            self.client.stop_stt(game_client_id)
        except Exception:
            pass

    def record_panel_transcript(self, text='', *, error='', sent=False):
        with self._lock:
            self._transcript_seq += 1
            self.last_transcript = dict(seq=self._transcript_seq, text=str(text or ''), error=str(error or ''), sent=bool(sent))
            return dict(self.last_transcript)

    def poll_events(self):
        """Drain completed STT lifecycle events for handling on `Controller.tick()`."""
        events = []
        with self._lock:
            while True:
                try:
                    events.append(self._stt_events.get_nowait())
                except queue.Empty:
                    break
            return [] if self._closed else events

    def begin_close(self):
        """Reject new work and late results before the game disconnects."""
        with self._lock:
            if self._closed:
                return
            self._tts_seq += 1
            self._stt_seq += 1
            self._tts_active = False
            self._stt_state = ''
            self._stt_source = ''
            self._closed = True
        self.executor.shutdown(wait=False, cancel_futures=True)

    def close_active_async(self):
        """Start confirmed stops even when the controller cannot leave tick()."""
        self.begin_close()
        with self._lock:
            if not self._recording_id and not self._playing_id:
                return None
        worker = threading.Thread(target=self.close, name='companion-audio-stop', daemon=True)
        worker.start()
        return worker

    def close(self, game_client_id=''):
        self.begin_close()
        self._end_recording()
        self._end_playback()
