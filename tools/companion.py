"""Open the optional text-only Player2 companion controller."""
import argparse
import json
from pathlib import Path
import sys
import threading
import time
import webbrowser

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kotor_player2.controller import Controller
from kotor_player2.player2 import Player2Client, Player2Error, shipped_game_id
from kotor_player2.profile import ProfileStore
from kotor_player2.server import make_server


def take_shipped_id(profile, root=ROOT):
    """Use the package registration for this session without replacing saved preferences."""
    profile.bind_registration(shipped_game_id(root))
    return profile.snapshot().get('game_client_id') or ''


def say_if_unreachable(game_id, root=ROOT, client=Player2Client, *, controller=None):
    """Before the game starts: one line in this window when the model service can't be reached, so the player knows
    why their companion would be quiet. The game is started either way. Returns the line, or None."""
    try:
        if controller is None:
            client(game_id, root=root).health()
        else:
            controller._request_health(game_id, time.monotonic()).result()
        return None
    except Player2Error as error:
        line = ('Note: ' + str(error) + ' Your companion needs the Player2 app running and signed in, or OpenRouter '
                '(double-click "Set up OpenRouter.cmd"). The game starts anyway.')
        print(line, flush=True)
        return line


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--play',action='store_true',help='start the game and bring the companion in with it: no '
                        'browser is opened, a new companion is chosen in the game, and it all ends when the game is closed')
    args=parser.parse_args()
    private=ROOT/'local/player2'
    private.mkdir(parents=True,exist_ok=True)
    profile=ProfileStore(private/'profile.json')
    game_id=take_shipped_id(profile, ROOT)
    controller=Controller(ROOT,profile)
    server=make_server(controller,args.port)
    url='http://127.0.0.1:'+str(server.server_port)+'/'
    (private/'server.json').write_text(json.dumps(dict(url=url,pid=__import__('os').getpid()),indent=2))
    if args.play:
        # The owner's ruling (2026-11-13): the companion starts with the game, and the panel is for whoever goes
        # looking for it. The game is started here; they are chosen in it if there is nobody yet, and walk in.
        if game_id:
            say_if_unreachable(game_id, ROOT, controller=controller)
        controller.bridge.launch_host(for_companion=True)
        controller._handle('mode','player2')
        controller._handle('make_in_game',True)
        controller.start()
        print('The game is starting. The panel, for whoever wants it: '+url,flush=True)
        threading.Thread(target=server.serve_forever,kwargs=dict(poll_interval=0.3),daemon=True).start()
        try:
            while controller.bridge.host_proc is not None and controller.bridge.host_proc.poll() is None:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            server.server_close()
            controller.stop()
        return
    controller.start()
    print('Companion text panel: '+url,flush=True)
    print('No guest or host is changed until Connect character is selected.',flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        controller.stop()


if __name__=='__main__':
    main()
