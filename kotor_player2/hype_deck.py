"""16-Slide Convention Hype Deck (`kotor_player2/hype_deck.py`).

Design (2026-11-25): 10–20 slow-cycling slides with smooth transitions and theme-appropriate stage-hype text,
in the voice of a presenter at a gaming convention, pairing custom Old Republic painterly concept art with verified real OpenGL gameplay screenshots so
new players immediately see what they are stepping into while unpacking or preparing to launch.
"""
from pathlib import Path

SLIDES_DIR = Path(__file__).resolve().parent / 'media' / 'slides'

HYPE_SLIDES = (
    dict(
        index=1,
        file='slide-01-hero-ramp.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • WELCOME ABOARD',
        kicker='ZERO SCRIPTED LINES • INFINITE REPLAYABILITY',
        headline='Are You Ready to Get Lost in a Brand-New Star Wars Adventure Every Single Playthrough?',
        pitch=(
            'Step down the Ebon Hawk ramp beside a companion nobody in the galaxy has ever met before — rolled fresh '
            'with their own history, temper, voice, secrets, and moral code, reacting live to everything you say and do!'
        ),
    ),
    dict(
        index=2,
        file='slide-02-taris-alley.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • LIVING PERSONALITY',
        kicker='NOT AN ECHO • NOT A YES-MAN',
        headline='Meet a Travelling Partner Who Actually Pushes Back, Remembers Your Lies, and Holds a Grudge!',
        pitch=(
            'Promise them a share of the credits and pocket it? Claim something happened that the game knows never did? '
            'They track the truth across planets, argue their own alignment, and call you out to your face.'
        ),
    ),
    dict(
        index=3,
        file='slide-03-voice-convo.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • CINEMATIC DIALOGUE',
        kicker='FULL SPOKEN VOICE & REAL PERSUADE CHECKS',
        headline="Hear Every Unscripted Line Spoken Aloud Inside KotOR's Native Conversation Camera!",
        pitch=(
            'Every companion casts a distinct voice with per-line emotional delivery — and when you clash over a hard '
            'call on Taris or Manaan, put your real Persuade skill on the line to challenge their convictions!'
        ),
    ),
    dict(
        index=4,
        file='slide-04-mic-stt.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • MICROPHONE SPEECH',
        kicker='HANDS-FREE STAR WARS ROLEPLAY',
        headline='Put Down the Keyboard — Speak Into Your Own Microphone and Talk to Them Face-to-Face!',
        pitch=(
            'Trigger [Speak or type something else] right on the dialogue screen, talk naturally in your own words, '
            'and watch your companion weigh your tone, check their memories, and answer in real time.'
        ),
    ),
    dict(
        index=5,
        file='slide-05-cantina-whisper.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • QUEST INTERJECTIONS',
        kicker='SHARP EYES BEHIND YOUR SHOULDER',
        headline='Even During Canon NPC Quest Dialogues, Your Companion Leans In With Live Whispers!',
        pitch=(
            'While Carth, Bastila, or a shady cantina broker is talking, your unscripted partner listens to every word '
            '— dropping terse, in-character warnings and reactions without ever hijacking the camera.'
        ),
    ),
    dict(
        index=6,
        file='slide-06-world-ping.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • TACTICAL CO-OP AGENCY',
        kicker='MINES, SLICING, STEALTH & WORKBENCHES',
        headline='Ping Deadly Traps in 3D Space and Chain Real Multi-Step Orders Down Any Corridor!',
        pitch=(
            'They spot frag mines before you step on them, pop shields and Force Valor outside boss doors, cloak up '
            'to slice terminals, upgrade blasters at workbenches, and shop with their own personal credit purse.'
        ),
    ),
    dict(
        index=7,
        file='slide-07-equipment-ui.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • NATIVE MENUS',
        kicker='SEAMLESS VANILLA INVENTORY & EQUIPMENT',
        headline="Swap Portraits on KotOR's Real Equipment Screen — Just Don't Raid Their Gear Unasked!",
        pitch=(
            'Inspect their loadout and pass upgraded weapons back and forth in native KotOR menus. Tell them they '
            'dress themselves and then strip their armor anyway? Get ready to hear about it the second you close the menu!'
        ),
    ),
    dict(
        index=8,
        file='slide-08-force-awakening-art.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • HIDDEN FORCE ROLL',
        kicker='KOTOR II-STYLE SLOW-BURN DISCOVERY',
        headline='What If the Scoundrel Beside You Has Been Quietly Force-Sensitive Their Entire Life?',
        pitch=(
            "Every new companion secretly rolls for the Force — and if you ask them cold, they won't even know! "
            'Follow vague instinct clues across half a dozen conversations until the Force snaps awake!'
        ),
    ),
    dict(
        index=9,
        file='slide-09-jedi-trial-ui.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • PRACTICAL TRIAL',
        kicker='6-CONVERSATION MYSTERY -> LIVE BREAKTHROUGH',
        headline='Unlock Hidden Autobiography Chapters and Awaken Their First Force Power Mid-Duel!',
        pitch=(
            'Fill the 3-tier discovery arc to uncover the moments the Force answered them in the past — then cross '
            'blades or guide their focus until Force Push, Cure, or Dark Side Shock erupts on the spot!'
        ),
    ),
    dict(
        index=10,
        file='slide-10-char-light.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • 3D CHARACTER SHEET',
        kicker='JEDI GUARDIAN, CONSULAR OR SENTINEL',
        headline="Inspect Their Full 3D Character Portrait Bathed in Live Light Side Force Mist!",
        pitch=(
            'Once awakened, pick their Jedi tradition — or let them choose their own! Flip to their portrait on '
            'vanilla character.gui to inspect real attributes, saves, Force points, and 3D alignment aura.'
        ),
    ),
    dict(
        index=11,
        file='slide-11-char-dark.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • DARK SIDE PATH',
        kicker='EVERY CHOICE SHAPES WHO THEY BECOME',
        headline='Or Pull Them Toward Dark Side Fire — If They Do Not Fight You Every Step of the Way!',
        pitch=(
            'Walk a ruthless path, train a hardened survivor in Dark Side powers, and watch crimson Sith flames rise '
            'around their 3D character sheet as your shared story hurtles toward the Star Forge.'
        ),
    ),
    dict(
        index=12,
        file='slide-12-lounge-pazaak-art.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • SHIPBOARD DOWNTIME',
        kicker='NIGHTS ABOARD THE EBON HAWK',
        headline='Pull Up a Chair in the Ship Lounge for Credit-Staked Pazaak and Unfiltered Banter!',
        pitch=(
            'Between hyperspace jumps, deal a hand of Pazaak with a partner who sweats a risky hit at 18, celebrates '
            'a natural 20, and remembers who cleaned out whose credit pouch on the last planet.'
        ),
    ),
    dict(
        index=13,
        file='slide-13-pazaak-ui.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • AUTHENTIC PAZAAK',
        kicker='REAL STAKES • REAL PERSONALITY',
        headline="Play Inside KotOR's Real Pazaak Board Against an AI Partner Playing Their Own Purse!",
        pitch=(
            'Wager real credits or play a friendly round to unwind after a brutal mission — every reaction comes '
            'straight from their temperament, current mood, and how much they trust you.'
        ),
    ),
    dict(
        index=14,
        file='slide-14-sparring-wager-art.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • WAGERED SPARRING',
        kicker='PUT REPUBLIC CREDITS ON THE CRATE',
        headline='Square Off in Safe Hubs for Credit-Wagered Sparring Bouts and Mid-Fight Coaching!',
        pitch=(
            'Stack 25 or 50 credits on the match in cantinas or aboard the Hawk! Trade real blows, hear live corner '
            'callouts when health drops, and watch them adapt future level-ups from how you beat them.'
        ),
    ),
    dict(
        index=15,
        file='slide-15-datapad-art.jpg',
        kind='art',
        badge='ORIGINAL CONCEPT ART • WRITTEN KEEPSAKES',
        kicker='NOTES LEFT WHILE THE CREW SLEEPS',
        headline='Check Your Pack After Major Story Moments to Find Personal Datapads Written Just for You!',
        pitch=(
            'Survive Taris bombardment, escape the Leviathan, unlock the Force, or part ways at a frontier cantina '
            'and discover a heartfelt, signed note written in their unmistakable voice.'
        ),
    ),
    dict(
        index=16,
        file='slide-16-datapad-ui.jpg',
        kind='gameplay',
        badge='LIVE IN-GAME SCREENSHOT • PERMANENT .SAV ITEMS',
        kicker='STORED FOREVER IN YOUR SAVEGAME',
        headline='Every Companion Letter Is a Real Physical KotOR Datapad Saved Right Inside Your Pack!',
        pitch=(
            'Read their words anytime under Quest Items — and if you part ways in a cantina to recruit someone new, '
            'their farewell datapad stays with you while their full story joins your Past Companions Gallery.'
        ),
    ),
)


def slides_payload(url_prefix='/slides/'):
    """Return JSON-serializable slide metadata with resolved URL paths."""
    prefix = url_prefix if url_prefix.endswith('/') else (url_prefix + '/')
    return [
        dict(slide, url=prefix + slide['file'])
        for slide in HYPE_SLIDES
    ]


def verify_slide_assets(slides_dir=SLIDES_DIR):
    """Return list of missing slide filenames (empty list when all 16 assets exist and are non-empty)."""
    folder = Path(slides_dir)
    missing = []
    for slide in HYPE_SLIDES:
        path = folder / slide['file']
        if not path.is_file() or path.stat().st_size < 1024:
            missing.append(slide['file'])
    return missing
