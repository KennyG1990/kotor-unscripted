"""Companion voice. Methods share the active Controller instance."""
from . import retire
from . import voice as voices
from . import talk as talking


def _used_voice_ids(self):
    """Voice IDs already claimed by a peer companion in `Company` or recently archived in `past-gallery.json`."""
    used=set()
    if self.company is not None:
        for peer in self.company.controllers():
            if peer is self:
                continue
            p_snap=peer.profile.snapshot()
            vid=str(((p_snap.get('voice_tts') or {}).get('id')) or p_snap.get('voice_id') or '').strip()
            if vid:
                used.add(vid)
    for entry in retire.load_gallery(self.profile.path.parent):
        vid=str(entry.get('voice_tts_id') or '').strip()
        if vid:
            used.add(vid)
    return tuple(sorted(used))


def _speak_aloud(self,text,*,delivery='',inner=None):
    """Queue non-blocking TTS playback for a companion line when spoken voice is on."""
    self.voice.speak_line(self.profile,text,delivery=delivery,inner=inner,used_ids=self._used_voice_ids())


def _stop_voice(self):
    """Stop active TTS playback and cancel any open microphone recording."""
    gid=self.profile.snapshot().get('game_client_id') or ''
    self.voice.stop_speaking(gid)
    self.voice.cancel_listening(gid)


def _show_talk_spec(self,spec,rows,phase='listening'):
    try:
        state=self.bridge.talk_open(talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self.talk=None
        self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+').')
        return False
    self.talk=dict(phase=phase,rows=rows,opened=state.get('opened'))
    return True


def _start_talk_stt(self):
    """Open the in-game microphone listening screen and begin Player2 STT recording."""
    prof=self.profile.snapshot()
    stats=(self.bridge.player_stats() if hasattr(self.bridge,'player_stats') else None) or {}
    spec,rows=voices.listening_exchange(prof['name'],stats.get('tag',''))
    if not self._show_talk_spec(spec,rows,phase='listening'):
        return
    self.voice.start_listening(prof.get('game_client_id') or '',prof,source='talk',
                               partner=self._partner_name(),context=self.state.get('context'))


def _finish_talk_stt(self):
    """Stop microphone recording on the conversation screen and transcribe the player's spoken line."""
    prof=self.profile.snapshot()
    stats=(self.bridge.player_stats() if hasattr(self.bridge,'player_stats') else None) or {}
    spec,rows=voices.transcribing_exchange(prof['name'],stats.get('tag',''))
    self._show_talk_spec(spec,rows,phase='transcribing')
    if not self.voice.finish_listening(prof.get('game_client_id') or '',send=True):
        spec,rows=voices.retry_listening_exchange(prof['name'],stats.get('tag',''))
        self._show_talk_spec(spec,rows,phase='listening')


def _poll_voice(self):
    """Apply completed asynchronous STT events on the main controller thread."""
    for event in self.voice.poll_events():
        kind,source=event.get('kind'),event.get('source')
        prof=self.profile.snapshot()
        stats=(self.bridge.player_stats() if hasattr(self.bridge,'player_stats') else None) or {}
        if kind=='start_failed':
            err=event.get('error') or 'Microphone unavailable.'
            if source=='talk':
                if self.talk and self.talk.get('phase')=='listening':
                    spec,rows=voices.listening_exchange(prof['name'],stats.get('tag',''),error=err)
                    self._show_talk_spec(spec,rows,phase='listening')
            else:
                self.voice.record_panel_transcript('',error=err,sent=False)
                self._set(last_action='Microphone unavailable: '+err[:120])
        elif kind=='stopped':
            text=(event.get('text') or '').strip()
            err=event.get('error') or ''
            if source=='talk':
                if not self.talk or self.talk.get('phase') not in ('listening','transcribing'):
                    continue
                if text:
                    if not self.pending and self.state['mode']=='player2':
                        self.talk=dict(phase='answering',turned=self._show_turning())
                        self._chat(text,talk=dict(note='',pick=False))
                    else:
                        self.talk=dict(phase='typing',box=True)
                        self.unanswered.append(text)
                else:
                    spec,rows=voices.retry_listening_exchange(prof['name'],stats.get('tag',''),error=err)
                    self._show_talk_spec(spec,rows,phase='listening')
            else:
                if text and event.get('send',True) and self.state['mode']=='player2' and not self.pending:
                    self._chat(text)
                    self.voice.record_panel_transcript(text,sent=True)
                else:
                    msg=err or ('' if text else 'Nothing was heard on the microphone.')
                    self.voice.record_panel_transcript(text,error=msg,sent=False)
                    if msg and not text:
                        self._set(last_action=msg)
