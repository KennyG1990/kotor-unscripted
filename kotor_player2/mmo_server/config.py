"""SandboxServerConfig, its presets, and loading and saving the server config file."""
from __future__ import annotations

from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
import json
import math
from .. import diagnostics as diag_mod
from .. import games as games_mod
from .. import github_updater as updater_mod
from .. import mmo_directory as dir_mod
from .. import openrouter_setup
from .. import sandbox as sandbox_mod

from .constants import (
    DEFAULT_GALAXY_PLAYERS,
    DEFAULT_PLAYERS_PER_ZONE,
    MAX_GALAXY_PLAYERS,
    MAX_PLAYERS_PER_ZONE,
    MODEL_SLUG_RE,
)


def _clean_int(val, default: int, lo: int, hi: int) -> int:
    fallback = max(lo, min(hi, int(default)))
    if isinstance(val, bool) or val is None:
        return fallback
    if isinstance(val, int):
        n = val
    elif isinstance(val, float):
        if not math.isfinite(val):
            return fallback
        n = int(val)
    elif isinstance(val, str):
        s = val.strip()
        if not s:
            return fallback
        try:
            n = int(s)
        except ValueError:
            try:
                f = float(s)
            except (ValueError, OverflowError):
                return fallback
            if not math.isfinite(f):
                return fallback
            n = int(f)
    else:
        try:
            f = float(val)
            if not math.isfinite(f):
                return fallback
            n = int(f)
        except (TypeError, ValueError, OverflowError):
            return fallback
    return max(lo, min(hi, n))


def _clean_float(val, default: float, lo: float, hi: float, ndigits: int = 2) -> float:
    if isinstance(val, bool) or val is None:
        f = float(default)
    else:
        try:
            f = float(val)
        except (TypeError, ValueError, OverflowError):
            f = float(default)
        if not math.isfinite(f):
            f = float(default)
    return round(max(lo, min(hi, f)), ndigits)


def _clean_bool(val, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return bool(default)
    if isinstance(val, float) and not math.isfinite(val):
        return bool(default)
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ('1', 'true', 'yes', 'on', 'y'):
            return True
        if s in ('0', 'false', 'no', 'off', 'n', ''):
            return False
        return bool(default)
    return bool(val)


@dataclass
class SandboxServerConfig:
    server_name: str = 'KotOR: Unscripted Persistent Galaxy'
    port: int = 27016
    max_players: int = DEFAULT_PLAYERS_PER_ZONE
    max_galaxy_players: int = DEFAULT_GALAXY_PLAYERS
    password: str = ''
    galaxy_mode: str = 'k1'
    zone_id: str = sandbox_mod.DEFAULT_HUB_ZONE_ID
    bot_count: int = 4
    xp_multiplier: float = 1.0
    jedi_unlock_level: int = 8
    camp_respawn_sec: int = 90
    chest_respawn_sec: int = 240
    boss_respawn_sec: int = 600
    patrol_respawn_sec: int = 120
    npc_respawn_sec: int = 60
    event_interval_sec: int = 2700
    krayt_hunt_interval_sec: int = 14400
    krayt_hunt_window_sec: int = 1800
    krayt_damage_multiplier: float = 1.0
    krayt_fear_dc: int = 35
    boss_gear_checks: bool = True  # GEARCHECK-1: lethal boss checks keyed on crafted wards
    boss_hp_multiplier: float = 5.0
    boss_force_ward: bool = True
    rift_hold_sec: int = 45
    enemy_scaling_per_player: float = 0.0
    enemy_hp_multiplier: float = 1.0
    enemy_damage_multiplier: float = 1.0
    boss_damage_multiplier: float = 1.0
    credit_multiplier: float = 1.0
    loot_drop_multiplier: float = 1.0
    vendor_price_multiplier: float = 1.0
    vendor_commission_pct: int = 5
    vendor_npc_buyer_window_sec: int = 1800
    vendor_npc_daily_cap_items: int = 6
    vendor_npc_daily_cap_credits: int = 5000
    starting_level: int = 1
    starting_credits: int = 500
    death_credit_penalty_pct: int = 0
    pvp_enabled: bool = False
    admin_players: list = field(default_factory=list)
    motd: str = ''
    rcon_port: int = 0
    save_slot: int = 1000
    public_host: str = ''
    idle_shard_ttl_sec: int = 180
    day_night_cycle_sec: float = 1200.0
    initial_world_hour: float = 10.0
    npc_barks_enabled: bool = True
    authoritative_vault: bool = True
    shard_port_span: int = 16
    single_port_mux: bool = False
    enforce_raid_level_gate: bool = True
    enforce_raid_attunement: bool = True
    gear_attunement_enabled: bool = False
    species_traits: bool = False
    alignment_boons: bool = False
    society_sim_enabled: bool = False
    society_sim_binary: str = ''
    society_sim_tick_sec: float = 2.0
    auto_update_enabled: bool = False
    auto_report_crashes: bool = False
    github_repo: str = 'KennyG1990/kotor-unscripted'
    github_branch: str = 'main'
    github_remote_url: str = ''
    update_check_interval_sec: float = 120.0
    ai_provider: str = 'openrouter'
    primary_model: str = openrouter_setup.MODELS[0][0]
    fallback_models: list = field(default_factory=lambda: [
        'google/gemini-2.5-flash',
        'deepseek/deepseek-chat-v3.1',
    ])
    temperature: float = 0.7
    usd_hour_cap: float = 1.0
    max_llm_calls_per_hour: int = 60
    council_enabled: bool = True
    council_autonomy_mode: str = 'directives_only'
    council_cadence_minutes: int = 10
    council_max_llm_calls_per_hour: int = 12
    public_listing: bool = False
    directory_url: str = dir_mod.DEFAULT_DIRECTORY_URL

    def clean(self):
        self.server_name = ' '.join(str(self.server_name or 'KotOR Persistent Galaxy').split())[:48] or 'KotOR Persistent Galaxy'
        self.port = _clean_int(self.port, 27016, 1024, 65535)
        self.max_players = _clean_int(self.max_players, DEFAULT_PLAYERS_PER_ZONE, 1, MAX_PLAYERS_PER_ZONE)
        raw_galaxy = getattr(self, 'max_galaxy_players', DEFAULT_GALAXY_PLAYERS)
        if raw_galaxy in (0, '', None) or isinstance(raw_galaxy, bool):
            raw_galaxy = DEFAULT_GALAXY_PLAYERS
        self.max_galaxy_players = _clean_int(raw_galaxy, DEFAULT_GALAXY_PLAYERS, self.max_players, MAX_GALAXY_PLAYERS)
        self.password = str(self.password or '').strip()[:32]
        self.galaxy_mode = sandbox_mod.normalize_galaxy_mode(self.galaxy_mode)
        zid = str(self.zone_id or sandbox_mod.DEFAULT_HUB_ZONE_ID).strip().lower()
        if zid not in sandbox_mod.ZONE_BY_ID:
            zid = '301nar' if self.galaxy_mode == 'k2' else sandbox_mod.DEFAULT_HUB_ZONE_ID
        else:
            zspec = sandbox_mod.ZONE_BY_ID[zid]
            if self.galaxy_mode == 'k2' and zspec.game_id != 'k2':
                zid = '301nar'
            elif self.galaxy_mode == 'k1' and zspec.game_id != 'k1':
                zid = sandbox_mod.DEFAULT_HUB_ZONE_ID
        self.zone_id = zid
        self.bot_count = _clean_int(self.bot_count, 4, 0, 8)
        self.xp_multiplier = _clean_float(self.xp_multiplier, 1.0, 0.25, 5.0, 2)
        max_unlock_lvl = 50 if self.galaxy_mode in ('k2', 'combined') else 20
        self.jedi_unlock_level = _clean_int(self.jedi_unlock_level, 8, 1, max_unlock_lvl)
        self.camp_respawn_sec = _clean_int(self.camp_respawn_sec, 90, 15, 3600)
        self.chest_respawn_sec = _clean_int(self.chest_respawn_sec, 240, 20, 3600)
        self.boss_respawn_sec = _clean_int(self.boss_respawn_sec, 600, 30, 7200)
        self.patrol_respawn_sec = _clean_int(self.patrol_respawn_sec, 120, 15, 3600)
        self.npc_respawn_sec = _clean_int(self.npc_respawn_sec, 60, 10, 3600)
        raw_ev_iv = _clean_int(self.event_interval_sec, 2700, -1, 86400)
        self.event_interval_sec = 0 if raw_ev_iv <= 0 else max(60, min(86400, raw_ev_iv))
        raw_kh_iv = _clean_int(self.krayt_hunt_interval_sec, 14400, -1, 604800)
        self.krayt_hunt_interval_sec = 0 if raw_kh_iv <= 0 else max(600, raw_kh_iv)
        self.krayt_hunt_window_sec = _clean_int(self.krayt_hunt_window_sec, 1800, 300, 7200)
        self.krayt_damage_multiplier = _clean_float(self.krayt_damage_multiplier, 1.0, 0.25, 5.0, 3)
        self.krayt_fear_dc = _clean_int(self.krayt_fear_dc, 35, 10, 60)
        self.boss_gear_checks = _clean_bool(self.boss_gear_checks, True)
        self.boss_hp_multiplier = _clean_float(self.boss_hp_multiplier, 5.0, 2.0, 12.0, 2)
        self.boss_force_ward = _clean_bool(self.boss_force_ward, True)
        self.rift_hold_sec = _clean_int(self.rift_hold_sec, 45, 5, 300)
        self.enemy_scaling_per_player = _clean_float(self.enemy_scaling_per_player, 0.0, 0.0, 2.0, 2)
        self.enemy_hp_multiplier = _clean_float(self.enemy_hp_multiplier, 1.0, 0.25, 10.0, 2)
        self.enemy_damage_multiplier = _clean_float(self.enemy_damage_multiplier, 1.0, 0.25, 5.0, 2)
        self.boss_damage_multiplier = _clean_float(self.boss_damage_multiplier, 1.0, 0.25, 5.0, 2)
        self.credit_multiplier = _clean_float(self.credit_multiplier, 1.0, 0.25, 10.0, 2)
        self.loot_drop_multiplier = _clean_float(self.loot_drop_multiplier, 1.0, 0.25, 5.0, 2)
        self.vendor_price_multiplier = _clean_float(self.vendor_price_multiplier, 1.0, 0.25, 5.0, 2)
        self.vendor_commission_pct = _clean_int(self.vendor_commission_pct, 5, 0, 25)
        self.vendor_npc_buyer_window_sec = _clean_int(self.vendor_npc_buyer_window_sec, 1800, 0, 86400)
        self.vendor_npc_daily_cap_items = _clean_int(self.vendor_npc_daily_cap_items, 6, 0, 50)
        self.vendor_npc_daily_cap_credits = _clean_int(self.vendor_npc_daily_cap_credits, 5000, 0, 100000)
        max_lvl = 50 if self.galaxy_mode in ('k2', 'combined') else 20
        self.starting_level = _clean_int(self.starting_level, 1, 1, max_lvl)
        self.starting_credits = _clean_int(self.starting_credits, 500, 0, 100000)
        self.death_credit_penalty_pct = _clean_int(self.death_credit_penalty_pct, 0, 0, 50)
        self.pvp_enabled = _clean_bool(self.pvp_enabled, False)
        raw_admins = self.admin_players
        if isinstance(raw_admins, str):
            raw_admins = [x.strip() for x in raw_admins.split(',')]
        cleaned_admins = []
        for adm in raw_admins or ():
            aname = str(adm or '').strip()
            if aname and aname.lower() not in {x.lower() for x in cleaned_admins}:
                cleaned_admins.append(aname[:48])
        self.admin_players = cleaned_admins[:32]
        self.motd = ' '.join(str(self.motd or '').split())[:160]
        raw_rcon = _clean_int(self.rcon_port, 0, -1, 65535)
        self.rcon_port = 0 if raw_rcon <= 0 else max(1024, min(65535, raw_rcon))
        slot = _clean_int(self.save_slot, 1000, 0, 999999)
        self.save_slot = 1000 if slot in (0, 1) else max(2, min(999999, slot))
        self.public_host = str(self.public_host or '').strip()[:120]
        self.idle_shard_ttl_sec = _clean_int(self.idle_shard_ttl_sec, 180, 30, 3600)
        self.day_night_cycle_sec = _clean_float(self.day_night_cycle_sec, 1200.0, 10.0, 86400.0, 1)
        try:
            hr_raw = None if (isinstance(self.initial_world_hour, bool) or self.initial_world_hour is None) else float(self.initial_world_hour)
        except (TypeError, ValueError, OverflowError):
            hr_raw = None
        if hr_raw is None or not math.isfinite(hr_raw):
            self.initial_world_hour = 10.0
        else:
            self.initial_world_hour = round(hr_raw % 24.0, 2)
        self.npc_barks_enabled = _clean_bool(self.npc_barks_enabled, True)
        self.authoritative_vault = _clean_bool(self.authoritative_vault, True)
        self.shard_port_span = _clean_int(self.shard_port_span, 16, 2, 64)
        self.single_port_mux = _clean_bool(self.single_port_mux, False)
        self.enforce_raid_level_gate = _clean_bool(self.enforce_raid_level_gate, True)
        self.enforce_raid_attunement = _clean_bool(self.enforce_raid_attunement, True)
        self.gear_attunement_enabled = _clean_bool(getattr(self, 'gear_attunement_enabled', False), False)
        self.species_traits = _clean_bool(getattr(self, 'species_traits', False), False)
        self.alignment_boons = _clean_bool(getattr(self, 'alignment_boons', False), False)
        self.society_sim_enabled = _clean_bool(getattr(self, 'society_sim_enabled', False), False)
        self.society_sim_binary = str(getattr(self, 'society_sim_binary', '') or '').strip()[:260]
        self.society_sim_tick_sec = _clean_float(getattr(self, 'society_sim_tick_sec', 2.0), 2.0, 0.5, 30.0, 2)
        self.auto_update_enabled = _clean_bool(self.auto_update_enabled, False)
        self.auto_report_crashes = _clean_bool(self.auto_report_crashes, False)
        try:
            self.github_repo = updater_mod.validate_github_repo(str(self.github_repo or 'KennyG1990/kotor-unscripted'))
        except ValueError:
            self.github_repo = 'KennyG1990/kotor-unscripted'
        try:
            self.github_branch = updater_mod.validate_git_branch(str(self.github_branch or 'main'))
        except ValueError:
            self.github_branch = 'main'
        raw_remote = str(self.github_remote_url or '').strip()[:260]
        if raw_remote:
            try:
                self.github_remote_url = updater_mod.validate_git_remote_url(raw_remote, allow_local_dir=False)
            except ValueError:
                self.github_remote_url = ''
        else:
            self.github_remote_url = ''
        self.update_check_interval_sec = _clean_float(self.update_check_interval_sec, 120.0, 10.0, 86400.0, 1)
        prov = str(self.ai_provider or 'openrouter').strip().lower()
        self.ai_provider = prov if prov in ('openrouter', 'player2') else 'openrouter'
        pm = str(self.primary_model or '').strip()
        self.primary_model = pm if MODEL_SLUG_RE.fullmatch(pm) else openrouter_setup.MODELS[0][0]
        raw_fb = self.fallback_models
        if isinstance(raw_fb, str):
            raw_fb = [x.strip() for x in raw_fb.split(',')]
        cleaned_fb = []
        for item in raw_fb or ():
            slug = str(item or '').strip()
            if slug and MODEL_SLUG_RE.fullmatch(slug) and slug != self.primary_model and slug not in cleaned_fb:
                cleaned_fb.append(slug)
        self.fallback_models = cleaned_fb[:5]
        self.temperature = _clean_float(self.temperature, 0.7, 0.0, 1.5, 2)
        self.usd_hour_cap = _clean_float(self.usd_hour_cap, 1.0, 0.05, 50.0, 2)
        self.max_llm_calls_per_hour = _clean_int(self.max_llm_calls_per_hour, 60, 0, 1000)
        self.council_enabled = _clean_bool(self.council_enabled, True)
        cmode = str(self.council_autonomy_mode or 'directives_only').strip().lower()
        self.council_autonomy_mode = (
            cmode
            if cmode in ('directives_only', 'autonomous_skirmishes', 'full_autonomous')
            else 'directives_only'
        )
        self.council_cadence_minutes = _clean_int(self.council_cadence_minutes, 10, 1, 120)
        self.council_max_llm_calls_per_hour = _clean_int(self.council_max_llm_calls_per_hour, 12, 0, 120)
        self.public_listing = _clean_bool(self.public_listing, False)
        raw_dir_url = str(self.directory_url or '').strip()[:260]
        if raw_dir_url:
            try:
                self.directory_url = dir_mod.validate_directory_url(raw_dir_url)
            except ValueError:
                self.directory_url = ''
        else:
            self.directory_url = ''
        return self

SERVER_PRESETS: dict[str, dict] = {
    'standard': dict(
        xp_multiplier=1.0,
        credit_multiplier=1.0,
        loot_drop_multiplier=1.0,
        vendor_price_multiplier=1.0,
        enemy_scaling_per_player=0.0,
        enemy_hp_multiplier=1.0,
        enemy_damage_multiplier=1.0,
        boss_hp_multiplier=5.0,
        boss_damage_multiplier=1.0,
        death_credit_penalty_pct=0,
        pvp_enabled=False,
        enforce_raid_attunement=True,
    ),
    'hardcore': dict(
        xp_multiplier=1.0,
        credit_multiplier=0.85,
        loot_drop_multiplier=1.0,
        vendor_price_multiplier=1.25,
        enemy_scaling_per_player=0.35,
        enemy_hp_multiplier=1.75,
        enemy_damage_multiplier=1.5,
        boss_hp_multiplier=7.5,
        boss_damage_multiplier=1.5,
        death_credit_penalty_pct=10,
        pvp_enabled=True,
        enforce_raid_attunement=True,
    ),
    'fast-progression': dict(
        xp_multiplier=2.5,
        credit_multiplier=2.0,
        loot_drop_multiplier=2.0,
        vendor_price_multiplier=0.75,
        enemy_scaling_per_player=0.0,
        enemy_hp_multiplier=1.0,
        enemy_damage_multiplier=1.0,
        boss_hp_multiplier=4.0,
        boss_damage_multiplier=1.0,
        death_credit_penalty_pct=0,
        pvp_enabled=False,
        enforce_raid_attunement=False,
    ),
    'raid-night': dict(
        xp_multiplier=1.5,
        credit_multiplier=1.5,
        loot_drop_multiplier=2.5,
        vendor_price_multiplier=1.0,
        enemy_scaling_per_player=0.5,
        enemy_hp_multiplier=1.5,
        enemy_damage_multiplier=1.25,
        boss_hp_multiplier=8.5,
        boss_damage_multiplier=1.5,
        death_credit_penalty_pct=0,
        pvp_enabled=False,
        enforce_raid_attunement=False,
    ),
}

def apply_server_preset(cfg: SandboxServerConfig, preset_name: str) -> SandboxServerConfig:
    """Apply a named Conan-style gameplay preset (`standard`, `hardcore`, `fast-progression`, `raid-night`)."""
    key = str(preset_name or '').strip().lower()
    if key not in SERVER_PRESETS:
        raise ValueError(f"Unknown server preset {preset_name!r}; expected one of: {', '.join(sorted(SERVER_PRESETS))}.")
    for field_name, val in SERVER_PRESETS[key].items():
        setattr(cfg, field_name, val)
    return cfg.clean()

def server_config_path(root):
    server_dir, _, _ = diag_mod.resolve_sandbox_server_dir(root)
    preferred = server_dir / 'server-config.json'
    if preferred.is_file():
        return preferred
    legacy = Path(root) / 'local' / 'sandbox-server' / 'server-config.json'
    if legacy.is_file() and preferred != legacy:
        return legacy
    return preferred

def save_server_config(root, config: SandboxServerConfig):
    cfg = config.clean()
    server_dir, _, _ = diag_mod.resolve_sandbox_server_dir(root)
    path = server_dir / 'server-config.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(cfg), indent=2, allow_nan=False) + '\n', encoding='utf-8')
    return cfg, path

def load_server_config(root) -> SandboxServerConfig:
    path = server_config_path(root)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                known = {k: v for k, v in raw.items() if k in SandboxServerConfig.__dataclass_fields__}
                return SandboxServerConfig(**known).clean()
        except (OSError, ValueError, TypeError):
            pass
    return SandboxServerConfig(galaxy_mode=games_mod.default_mmo_galaxy_mode(root)).clean()
