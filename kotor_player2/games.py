"""Multi-game profile definitions for the unified KotOR: Unscripted Setup & Launcher.

Decided 2026-11-25: one unified setup + pre-launch verifier + daily launcher for Knights of the Old
Republic ('k1', active today) structured around game profiles so Knights of the Old Republic II: The Sith Lords ('k2')
slots into the exact same launcher later without rewriting setup or verification.
"""
import os
from pathlib import Path

from . import install

GAME_PROFILES = {
    'k1': dict(
        id='k1',
        title='Star Wars: Knights of the Old Republic',
        short_title='KotOR I',
        subtitle='Unscripted AI Companion Campaign',
        era_badge='3956 BBY • ACTIVE',
        enabled=True,
        status='active',
        steam_app=install.STEAM_APP,
        gog_id=install.GOG_ID,
        steam_folder='swkotor',
        exe='swkotor.exe',
        install_subdir='test-install',
        alt_subdirs=('games/k1',),
        engine_flag='--hud k1',
        estimated_gb=3.3,
        headroom_gb=2.0,
        summary=(
            'Step aboard the Endar Spire and Ebon Hawk with a living, unscripted companion generated fresh each '
            'playthrough — complete with spoken voice, microphone speech, native inventory/character sheets, '
            'slow-burn Force awakening, whispered NPC reactions, personal datapads, and wagered sparring.'
        ),
    ),
    'k2': dict(
        id='k2',
        title='Star Wars: KotOR II — The Sith Lords',
        short_title='KotOR II',
        subtitle='The Sith Lords • PokeMMO Combined Epoch & Campaign',
        era_badge='3951 BBY • ACTIVE',
        enabled=True,
        status='active',
        steam_app='208580',
        gog_id='1421404581',
        steam_folder='Knights of the Old Republic II',
        exe='swkotor2.exe',
        install_subdir='games/k2',
        alt_subdirs=(),
        engine_flag='--hud k2',
        estimated_gb=4.2,
        headroom_gb=2.0,
        summary=(
            'Required for Combined K1 + K2 PokeMMO Galaxy mode and KotOR II Dedicated Shards: fly the Ebon Hawk '
            'between Taris/Korriban/Dantooine and Nar Shaddaa/Telos/Dxun in one open client using KotOR II mechanics.'
        ),
    ),
}


def profile_for(game_id='k1'):
    """Return a copy of the game profile dict for `game_id` (raises KeyError if unknown)."""
    if game_id not in GAME_PROFILES:
        raise KeyError(f'Unknown game profile: {game_id!r}')
    return dict(GAME_PROFILES[game_id])


def find_child_ci(folder, name: str) -> Path | None:
    """Case-insensitive child lookup so Windows retail copies work on Linux filesystems."""
    base = Path(folder)
    direct = base / name
    if direct.exists():
        return direct
    if not base.is_dir():
        return None
    want = str(name).lower()
    try:
        for entry in base.iterdir():
            if entry.name.lower() == want:
                return entry
    except OSError:
        return None
    return None


def check_game_source(game_id, folder):
    """Return None when `folder` is a valid retail installation for `game_id`, else a plain-English reason."""
    spec = profile_for(game_id)
    folder = Path(folder)
    if game_id == 'k1':
        if not folder.is_dir():
            return install.check_install(folder)
        if all(find_child_ci(folder, n) and find_child_ci(folder, n).is_file() for n in install.NEEDED) and all(
            find_child_ci(folder, n) and find_child_ci(folder, n).is_dir() for n in install.NEEDED_FOLDERS
        ):
            if os.name == 'nt':
                return install.check_install(folder)
            if find_child_ci(folder, 'swkotor2.exe') and not find_child_ci(folder, 'swkotor.exe'):
                return 'That is KotOR II. Select KotOR II in the sidebar instead.'
            return None
        return install.check_install(folder)
    if not folder.is_dir():
        return 'That folder does not exist.'
    missing = [name for name in install.NEEDED if not (find_child_ci(folder, name) and find_child_ci(folder, name).is_file())]
    missing += [name + '/' for name in install.NEEDED_FOLDERS if not (find_child_ci(folder, name) and find_child_ci(folder, name).is_dir())]
    if missing:
        return f'That is not a {spec["short_title"]} folder (missing: ' + ', '.join(missing) + ').'
    has_k1_exe = bool(find_child_ci(folder, 'swkotor.exe') and find_child_ci(folder, 'swkotor.exe').is_file())
    has_k2_exe = bool(find_child_ci(folder, 'swkotor2.exe') and find_child_ci(folder, 'swkotor2.exe').is_file())
    if has_k1_exe and not has_k2_exe:
        return 'That is the first Knights of the Old Republic. Select KotOR I in the sidebar instead.'
    return None


def candidates_for(game_id='k1', env=None, registry=install._registry):
    """Candidate retail installation folders for `game_id`, read-only and deduplicated."""
    if game_id == 'k1':
        return install.candidates(env=env, registry=registry)
    spec = profile_for(game_id)
    env = os.environ if env is None else env
    places = []
    steam = (registry(r'Software\Valve\Steam', 'SteamPath')
             or registry(r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'))
    if steam:
        for library in install.steam_libraries(steam):
            places.append(library / 'steamapps' / 'common' / spec['steam_folder'])
    gog = (registry(rf'SOFTWARE\WOW6432Node\GOG.com\Games\{spec["gog_id"]}', 'path')
           or registry(rf'SOFTWARE\GOG.com\Games\{spec["gog_id"]}', 'path'))
    if gog:
        places.append(Path(gog))
    for base in (env.get('ProgramFiles(x86)'), env.get('ProgramFiles')):
        if base:
            places += [
                Path(base) / 'Steam' / 'steamapps' / 'common' / spec['steam_folder'],
                Path(base) / 'GOG Galaxy' / 'Games' / 'Star Wars - KotOR II',
                Path(base) / 'LucasArts' / 'SWKotOR2',
            ]
    seen, unique = set(), []
    for place in places:
        key = str(place).lower()
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def find_retail_install(game_id='k1', env=None, registry=install._registry):
    """Return the first valid retail installation path on this PC for `game_id`, or None."""
    return next((p for p in candidates_for(game_id, env=env, registry=registry)
                 if check_game_source(game_id, p) is None), None)


def copied_game_dir(root, game_id='k1'):
    """Return `(path, valid)` for the mod's isolated game-data copy under `root`."""
    root = Path(root)
    spec = profile_for(game_id)
    primary = root / spec['install_subdir']
    if primary.exists() and check_game_source(game_id, primary) is None:
        return primary, True
    for alt in spec.get('alt_subdirs', ()):
        candidate = root / alt
        if candidate.exists() and check_game_source(game_id, candidate) is None:
            return candidate, True
    return primary, False


def validate_galaxy_installs(root, galaxy_mode='k1'):
    """Validate isolated local game copies required for `galaxy_mode` ('k1', 'k2', or 'combined').

    Returns `(ok: bool, error_message: str, paths: {'k1': Path | None, 'k2': Path | None})`.
    """
    root = Path(root)
    mode = str(galaxy_mode or 'k1').strip().lower()
    if mode not in ('k1', 'k2', 'combined'):
        return False, f'Unknown galaxy mode: {galaxy_mode!r}', {}
    k1_dir, k1_ok = copied_game_dir(root, 'k1')
    k2_dir, k2_ok = copied_game_dir(root, 'k2')
    need_k1 = mode in ('k1', 'combined')
    need_k2 = mode in ('k2', 'combined')
    missing = []
    if need_k1 and not k1_ok:
        missing.append('KotOR I (test-install)')
    if need_k2 and not k2_ok:
        missing.append('KotOR II (games/k2)')
    if missing:
        return (
            False,
            f'{mode.title()} galaxy mode requires isolated game data for: ' + ', '.join(missing)
            + '. Copy them in Launcher Step 2 or run `python tools/setup_game.py --game '
            + ('both' if mode == 'combined' else mode) + '`.',
            {'k1': k1_dir if k1_ok else None, 'k2': k2_dir if k2_ok else None},
        )
    return True, '', {'k1': k1_dir if k1_ok else None, 'k2': k2_dir if k2_ok else None}


def is_valid_k2_install(path) -> bool:
    """Return True when `path` is a usable KotOR II install (chitin.key + swkotor2.exe)."""
    if not path:
        return False
    folder = Path(path)
    key = find_child_ci(folder, 'chitin.key')
    exe = find_child_ci(folder, 'swkotor2.exe')
    return bool(key and key.is_file() and exe and exe.is_file())


def default_mmo_galaxy_mode(root) -> str:
    """Default MMO galaxy ruleset: 'combined' (full K2 spells/feats/UI across K1+K2) when K2 is installed."""
    ok, _, _ = validate_galaxy_installs(root, 'combined')
    return 'combined' if ok else 'k1'


def catalog_snapshot(root, *, env=None, registry=install._registry):
    """Summary of all supported game profiles and their local installation state for the launcher sidebar."""
    out = []
    for gid in ('k1', 'k2'):
        spec = profile_for(gid)
        copied_dir, is_copied = copied_game_dir(root, gid)
        retail = find_retail_install(gid, env=env, registry=registry)
        out.append(dict(
            id=spec['id'],
            title=spec['title'],
            short_title=spec['short_title'],
            subtitle=spec['subtitle'],
            era_badge=spec['era_badge'],
            enabled=spec['enabled'],
            status=spec['status'],
            summary=spec['summary'],
            estimated_gb=spec['estimated_gb'],
            headroom_gb=spec['headroom_gb'],
            copied=bool(is_copied),
            copied_dir=str(copied_dir),
            retail_detected=str(retail) if retail else None,
        ))
    return out
