"""Drive a hidden benchmark client back to the world without accepting a menu."""


class WorldArrival:
    """One instance per client and destination, including the initial join."""

    def __init__(self, module, game):
        self.module = module.lower()
        self.game = game.lower()
        self.dismissed = False

    def ready(self, channel, status, world):
        slot = status.get('slot') or {}
        if not (
            str(world.get('module') or '').strip().lower() == self.module
            and str(world.get('game_id') or '').strip().lower() == self.game
            and status.get('state') == 'joined'
            and status.get('loaded')
            and (status.get('sheet') or {}).get('valid')
            and slot.get('status') == 'guest'
            and int(slot.get('id') or 0) > 0
        ):
            return False
        screen = world.get('screen')
        if screen == 'in_game_menu' and not self.dismissed:
            self.dismissed = True
            channel.cmd('closescreen')
        # A command acknowledgment alone says nothing about the next frame.
        return screen == 'in_game'
