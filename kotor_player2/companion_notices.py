"""Screen notices for a companion. The controller owns scheduling and per-player state."""
from . import talk as talking
from .companion_rules import NOTICES_KEPT, NOTICE_SECONDS, THINKING_NOTICE_SECONDS


def _maybe_notice(self,context,now):
    """Tell the player, in the game's own notice, when something between the two has changed: trust, regard,
        what is owed, a score held (the forces must show in the game). Held while a menu or a conversation is up,
        and while the last notice is still showing; what changed meanwhile is then told in one."""
    show=getattr(self.bridge,'hint',None)
    if show is None or self.state['mode']=='off':
        return
    profile=self.profile.snapshot()
    seen=self._bond_now(profile)
    if self.bond_shown is None or not profile.get('notices',True) or type(seen['trust']) is not int or type(seen['regard']) is not int:
        self.bond_shown,self.to_tell=seen,[]    # nothing is told of what changed while notices were off
        return
    if not context.get('actions_allowed') or now<self.notice_after:
        return
    if seen!=self.bond_shown:
        self.to_tell=(self.to_tell+talking.notice(profile['name'],self.bond_shown,seen))[-NOTICES_KEPT:]
        self.bond_shown=seen
    if self.to_tell and show(self.to_tell.pop(0),NOTICE_SECONDS):
        self.notice_after=now+NOTICE_SECONDS


def _tell(self,text):
    """A notice for the player's screen, shown when its turn comes (_maybe_notice)."""
    self.to_tell=(self.to_tell+[text])[-NOTICES_KEPT:]


def _maybe_hint(self,context,now):
    """Show the player once, as the game's own notice, how to talk to them (the owner, 2026-11-14: "I don't
        actually know how to open a conversation with this npc"). The game says it, not the companion."""
    if self.hinted or self.state['mode']=='off' or not context.get('connected') or not context.get('actions_allowed'):
        return
    name=self.profile.snapshot().get('name')
    show=getattr(self.bridge,'hint',None)
    if not name or show is None:
        return
    self.hinted=True    # once, whether or not this engine could show it
    if show(talking.how_to_talk(name),14):
        self.notice_after=now+14
        self._set(last_action='Showed the player how to talk to them.')


def _maybe_thinking_notice(self, now):
    """Show a short HUD hint once if an interactive reply waits longer than THINKING_NOTICE_SECONDS."""
    if not self.pending or self.pending[0].done() or self._thinking_noticed:
        return
    message = self.pending[2]
    if not isinstance(message, str) or message.startswith('['):
        return
    if self.state.get('mode') != 'player2' or not self.state.get('connected'):
        return
    if now - self.last_think < THINKING_NOTICE_SECONDS:
        return
    self._thinking_noticed = True
    show = getattr(self.bridge, 'hint', None)
    if show is not None:
        name = (self.profile.snapshot().get('name') or 'Your companion').strip() or 'Your companion'
        try:
            show(f'{name} is thinking...', 4)
        except Exception:
            pass


def _maybe_outage(self,now):
    """Tell the player, as the game's own notice, when the model service is not answering and what to do, and
        when it answers again (outage.py)."""
    if self.state['mode']!='player2' or not getattr(self.bridge,'host',None):
        return
    line=self.outage.line(now)
    show=getattr(self.bridge,'hint',None)
    if not line or show is None or not self._notice_seen():
        return
    if show(line,16):
        self.outage.shown(line,now)
        self.notice_after=max(getattr(self,'notice_after',0),now+16)
        self._set(last_action='Told the player: '+line)


def _notice_seen(self):
    """Whether a notice shown now would be seen: the game is being played, not paused, in a conversation or a
        film, which cover the notice bar (seen in a hidden game, 2026-11-22). Read from the last look when the companion
        is in the game, else asked of the host."""
    context=self.state.get('context') or {}
    if getattr(self.bridge,'guest',None) and 'actions_allowed' in context:
        return bool(context['actions_allowed'])
    try:
        host=self.bridge.host.state('dumpstate 1')
    except (RuntimeError,AttributeError,ValueError,TypeError):
        return False
    return (host.get('screen')=='in_game' and not host.get('paused') and not host.get('conversation')
            and not host.get('movie'))
