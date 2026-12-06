"""Generate the 10 launch theme packs (theme.json, WebP parallax layers, Lottie JSONs)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

THEMES_DIR = Path(__file__).resolve().parent


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _lottie_pulse(name: str, rgb: tuple[int, int, int], burst: bool = False) -> dict[str, Any]:
    r, g, b = [round(c / 255.0, 3) for c in rgb]
    end_scale = [155, 155, 100] if burst else [125, 125, 100]
    return {
        "v": "5.7.4",
        "fr": 30,
        "ip": 0,
        "op": 45,
        "w": 200,
        "h": 200,
        "nm": name,
        "ddd": 0,
        "assets": [],
        "layers": [
            {
                "ddd": 0,
                "ind": 1,
                "ty": 4,
                "nm": "spark",
                "sr": 1,
                "ks": {
                    "o": {
                        "a": 1,
                        "k": [
                            {"t": 0, "s": [0]},
                            {"t": 10, "s": [95]},
                            {"t": 45, "s": [0]},
                        ],
                    },
                    "r": {"a": 0, "k": 0},
                    "p": {"a": 0, "k": [100, 100, 0]},
                    "a": {"a": 0, "k": [0, 0, 0]},
                    "s": {
                        "a": 1,
                        "k": [
                            {"t": 0, "s": [40, 40, 100]},
                            {"t": 20, "s": end_scale},
                            {"t": 45, "s": [100, 100, 100]},
                        ],
                    },
                },
                "shapes": [
                    {
                        "ty": "el",
                        "p": {"a": 0, "k": [0, 0]},
                        "s": {"a": 0, "k": [64, 64]},
                        "nm": "ring",
                    },
                    {
                        "ty": "st",
                        "c": {"a": 0, "k": [r, g, b, 1]},
                        "o": {"a": 0, "k": 100},
                        "w": {"a": 0, "k": 6},
                    },
                ],
                "ip": 0,
                "op": 45,
                "st": 0,
            }
        ],
    }


def _generate_layers(pack_dir: Path, theme: dict[str, Any]) -> None:
    layers_dir = pack_dir / "layers"
    effects_dir = pack_dir / "effects"
    layers_dir.mkdir(parents=True, exist_ok=True)
    effects_dir.mkdir(parents=True, exist_ok=True)

    bg_rgb = _hex_to_rgb(theme["colors"]["bg"])
    mid_rgb = _hex_to_rgb(theme["colors"]["surface"])
    acc_rgb = _hex_to_rgb(theme["colors"]["accent"])
    sec_rgb = _hex_to_rgb(theme["colors"]["accent_secondary"])

    # 1. Sky / backdrop layer (640x220)
    sky = Image.new("RGB", (640, 220), bg_rgb)
    draw = ImageDraw.Draw(sky)
    for y in range(220):
        t = y / 220.0
        col = tuple(int(bg_rgb[i] * (1 - 0.35 * t) + mid_rgb[i] * (0.35 * t)) for i in range(3))
        draw.line([(0, y), (640, y)], fill=col)
    draw.ellipse((490, 22, 560, 92), fill=acc_rgb)
    sky.save(layers_dir / "bg_sky.webp", format="WEBP", quality=80)

    # 2. Midground silhouette layer (640x220, RGBA)
    mid = Image.new("RGBA", (640, 220), (0, 0, 0, 0))
    md = ImageDraw.Draw(mid)
    for x in range(0, 640, 80):
        h = 65 + ((x * 17) % 55)
        md.rectangle((x + 6, 195 - h, x + 68, 195), fill=(*mid_rgb, 215))
        md.rectangle((x + 14, 205 - h, x + 28, 220 - h), fill=(*sec_rgb, 180))
    mid.save(layers_dir / "bg_mid.webp", format="WEBP", quality=80)

    # 3. Foreground track / ground layer (640x220, RGBA)
    fg = Image.new("RGBA", (640, 220), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg)
    fd.rectangle((0, 178, 640, 220), fill=(*mid_rgb, 245))
    fd.line([(0, 178), (640, 178)], fill=(*acc_rgb, 255), width=3)
    for x in range(16, 640, 48):
        fd.rectangle((x, 196, x + 24, 202), fill=(*sec_rgb, 200))
    fg.save(layers_dir / "bg_fg.webp", format="WEBP", quality=80)

    # 4. Theme-specific hero sprite (160x96, RGBA)
    hero = Image.new("RGBA", (160, 96), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hero)
    shape = theme.get("hero_shape", "car")
    white = (248, 250, 252, 255)
    dark = (15, 23, 42, 255)

    if shape == "rocket":
        hd.polygon([(80, 8), (112, 48), (104, 78), (56, 78), (48, 48)], fill=(*acc_rgb, 255))
        hd.polygon([(48, 56), (30, 80), (56, 76)], fill=(*sec_rgb, 255))
        hd.polygon([(112, 56), (130, 80), (104, 76)], fill=(*sec_rgb, 255))
        hd.ellipse((68, 30, 92, 54), fill=dark, outline=white, width=3)
        hd.polygon([(68, 78), (80, 94), (92, 78)], fill=(*sec_rgb, 255))
    elif shape == "train":
        hd.rounded_rectangle((16, 22, 138, 70), radius=10, fill=(*acc_rgb, 255))
        hd.rectangle((24, 30, 56, 48), fill=white)
        hd.rectangle((66, 30, 98, 48), fill=white)
        hd.rectangle((108, 30, 128, 48), fill=(*sec_rgb, 255))
        for wx in (34, 72, 112):
            hd.ellipse((wx, 64, wx + 22, 86), fill=dark, outline=white, width=3)
    elif shape == "camera":
        hd.rounded_rectangle((28, 28, 132, 80), radius=12, fill=(*acc_rgb, 255))
        hd.rectangle((48, 16, 94, 30), fill=(*sec_rgb, 255))
        hd.ellipse((58, 34, 102, 78), fill=dark, outline=white, width=4)
        hd.ellipse((70, 46, 90, 66), fill=(*sec_rgb, 255))
    elif shape == "arcade":
        hd.rounded_rectangle((24, 24, 136, 78), radius=24, fill=(*acc_rgb, 255))
        hd.rectangle((46, 42, 62, 58), fill=white)
        hd.rectangle((40, 48, 68, 52), fill=white)
        hd.ellipse((96, 38, 110, 52), fill=(*sec_rgb, 255))
        hd.ellipse((110, 50, 124, 64), fill=white)
    elif shape == "laptop":
        hd.rounded_rectangle((34, 14, 126, 66), radius=8, fill=(*acc_rgb, 255))
        hd.rectangle((42, 22, 118, 58), fill=dark)
        hd.polygon([(20, 68), (140, 68), (148, 82), (12, 82)], fill=(*sec_rgb, 255))
    elif shape == "pan":
        hd.ellipse((24, 30, 108, 74), fill=(*acc_rgb, 255), outline=white, width=3)
        hd.rounded_rectangle((104, 46, 146, 56), radius=4, fill=(*sec_rgb, 255))
        hd.ellipse((46, 16, 86, 36), fill=white)
    elif shape == "ball":
        hd.ellipse((48, 16, 112, 80), fill=(*acc_rgb, 255), outline=white, width=4)
        hd.line([(48, 48), (112, 48)], fill=dark, width=3)
        hd.line([(80, 16), (80, 80)], fill=(*sec_rgb, 255), width=3)
    elif shape == "synth":
        hd.rounded_rectangle((20, 24, 140, 76), radius=10, fill=(*acc_rgb, 255))
        for kx in range(30, 130, 16):
            hd.rectangle((kx, 48, kx + 10, 70), fill=white)
        hd.ellipse((30, 30, 46, 44), fill=(*sec_rgb, 255))
        hd.ellipse((112, 30, 128, 44), fill=(*sec_rgb, 255))
    elif shape == "leaf":
        hd.polygon([(36, 72), (80, 14), (126, 46), (84, 80)], fill=(*acc_rgb, 255))
        hd.line([(34, 76), (104, 34)], fill=white, width=4)
        hd.ellipse((100, 16, 120, 36), fill=(*sec_rgb, 255))
    else:  # car
        hd.rounded_rectangle((18, 28, 142, 70), radius=14, fill=(*acc_rgb, 255))
        hd.rounded_rectangle((42, 14, 112, 42), radius=10, fill=(*sec_rgb, 255))
        hd.ellipse((32, 60, 60, 88), fill=dark, outline=white, width=3)
        hd.ellipse((100, 60, 128, 88), fill=dark, outline=white, width=3)
    hero.save(layers_dir / "hero.webp", format="WEBP", quality=85)

    # 5. Lottie JSON effects
    (effects_dir / "closer.json").write_text(
        json.dumps(_lottie_pulse(f"{theme['id']}-closer", acc_rgb)), encoding="utf-8"
    )
    (effects_dir / "stuck.json").write_text(
        json.dumps(_lottie_pulse(f"{theme['id']}-stuck", sec_rgb)), encoding="utf-8"
    )
    (effects_dir / "solved.json").write_text(
        json.dumps(_lottie_pulse(f"{theme['id']}-solved", (34, 197, 94), burst=True)),
        encoding="utf-8",
    )


LAUNCH_PACKS: list[dict[str, Any]] = [
    {
        "id": "cars",
        "name": "Cars & Garage",
        "tier": "A",
        "tagline": "Test track laps, pit-lane spots, and dashboard gauges",
        "hero_shape": "car",
        "colors": {
            "bg": "#0f172a",
            "surface": "#1e293b",
            "accent": "#38bdf8",
            "accent_secondary": "#f59e0b",
            "text": "#f8fafc",
        },
        "analogy_map": {
            "indexing": "numbered garage parking spots (indexing)",
            "loop": "racing laps around the test track (loop)",
            "variable": "a labeled dashboard fuel gauge (variable)",
            "scope": "inside the engine bay vs. the whole pit lane (scope)",
            "condition": "a pit-lane traffic light gate (condition)",
            "function": "a reusable pit-stop service routine (function)",
            "list": "a row of numbered pit stalls (list)",
            "string": "characters stamped onto a license plate (string)",
        },
        "concept_skins": {
            "index": "Parking Spots",
            "loop": "Track Laps",
            "variable": "Dashboard Gauge",
            "scope": "Garage Bay",
            "condition": "Traffic Light",
        },
    },
    {
        "id": "world-travel",
        "name": "World Travel",
        "tier": "A",
        "tagline": "Rail platforms, passport stamps, and scenic routes",
        "hero_shape": "train",
        "colors": {
            "bg": "#0b192c",
            "surface": "#182b49",
            "accent": "#2dd4bf",
            "accent_secondary": "#fbbf24",
            "text": "#f8fafc",
        },
        "country_skins": ["India", "Japan", "Italy", "Brazil", "Egypt"],
        "analogy_map": {
            "indexing": "numbered train platform gates (indexing)",
            "loop": "stops along an express rail route (loop)",
            "variable": "a luggage tag holding one travel item (variable)",
            "scope": "local station rules vs. international customs (scope)",
            "condition": "a border checkpoint signal (condition)",
            "function": "a repeatable itinerary booking step (function)",
            "list": "a sequence of boarding gates in order (list)",
            "string": "letters printed on a boarding pass (string)",
        },
        "concept_skins": {
            "index": "Platform Gates",
            "loop": "Route Stops",
            "variable": "Luggage Tag",
            "scope": "Customs Zone",
            "condition": "Signal Gate",
        },
    },
    {
        "id": "film-set",
        "name": "Film Set",
        "tier": "A",
        "tagline": "Clapperboards, camera reels, and studio cues",
        "hero_shape": "camera",
        "colors": {
            "bg": "#18181b",
            "surface": "#27272a",
            "accent": "#fb7185",
            "accent_secondary": "#facc15",
            "text": "#fafafa",
        },
        "analogy_map": {
            "indexing": "numbered storyboard frames (indexing)",
            "loop": "camera takes repeated until the scene wraps (loop)",
            "variable": "a clapperboard slate holding the current scene number (variable)",
            "scope": "props inside Soundstage A vs. the studio lot (scope)",
            "condition": "the director calling Action or Cut (condition)",
            "function": "a reusable lighting rig preset (function)",
            "list": "a strip of numbered film frames (list)",
            "string": "lines printed on an actor's cue card (string)",
        },
        "concept_skins": {
            "index": "Storyboard Frames",
            "loop": "Camera Takes",
            "variable": "Clapper Slate",
            "scope": "Soundstage",
            "condition": "Cue Light",
        },
    },
    {
        "id": "games",
        "name": "Games",
        "tier": "A",
        "tagline": "Inventory slots, quest loops, and dungeon checkpoints",
        "hero_shape": "arcade",
        "colors": {
            "bg": "#130f26",
            "surface": "#231b42",
            "accent": "#a78bfa",
            "accent_secondary": "#34d399",
            "text": "#f5f3ff",
        },
        "analogy_map": {
            "indexing": "numbered inventory backpack slots (indexing)",
            "loop": "rounds in a wave-based quest (loop)",
            "variable": "a player HUD counter like HP or coins (variable)",
            "scope": "items locked inside a dungeon room vs. world inventory (scope)",
            "condition": "a locked portal checking whether you hold the key (condition)",
            "function": "a reusable character ability combo (function)",
            "list": "a hotbar of equipped gear slots (list)",
            "string": "text inside a quest dialogue scroll (string)",
        },
        "concept_skins": {
            "index": "Inventory Slots",
            "loop": "Quest Rounds",
            "variable": "HUD Counter",
            "scope": "Dungeon Room",
            "condition": "Portal Gate",
        },
    },
    {
        "id": "tech-company",
        "name": "Tech Company",
        "tier": "B",
        "tagline": "Deploy pipelines, sprint boards, and server racks",
        "hero_shape": "laptop",
        "colors": {
            "bg": "#0c1424",
            "surface": "#17253d",
            "accent": "#60a5fa",
            "accent_secondary": "#34d399",
            "text": "#f8fafc",
        },
        "analogy_map": {
            "indexing": "numbered server rack bays (indexing)",
            "loop": "automated CI build checks running over commits (loop)",
            "variable": "an environment config slot (variable)",
            "scope": "a microservice's private memory vs. shared config (scope)",
            "condition": "a feature-flag gate before rollout (condition)",
            "function": "a reusable API helper endpoint (function)",
            "list": "an ordered sprint backlog queue (list)",
            "string": "characters in a JSON log line (string)",
        },
        "concept_skins": {
            "index": "Server Rack Bays",
            "loop": "CI Pipeline Runs",
            "variable": "Config Slot",
            "scope": "Service Boundary",
            "condition": "Feature Flag",
        },
    },
    {
        "id": "food",
        "name": "Food & Kitchen",
        "tier": "B",
        "tagline": "Prep shelves, recipe steps, and timer checks",
        "hero_shape": "pan",
        "colors": {
            "bg": "#1c140f",
            "surface": "#2f2119",
            "accent": "#fb923c",
            "accent_secondary": "#facc15",
            "text": "#fff7ed",
        },
        "analogy_map": {
            "indexing": "numbered spice jars on a rack (indexing)",
            "loop": "repeating prep steps for every plate on the counter (loop)",
            "variable": "a labeled mixing bowl holding one ingredient (variable)",
            "scope": "ingredients at one chef's station vs. the main pantry (scope)",
            "condition": "a thermometer check before pulling from the oven (condition)",
            "function": "a reusable sauce-making recipe card (function)",
            "list": "a row of numbered prep bowls (list)",
            "string": "letters written on an order ticket (string)",
        },
        "concept_skins": {
            "index": "Spice Rack",
            "loop": "Prep Rounds",
            "variable": "Mixing Bowl",
            "scope": "Chef Station",
            "condition": "Oven Check",
        },
    },
    {
        "id": "space",
        "name": "Space Mission",
        "tier": "B",
        "tagline": "Launch pads, orbital passes, and telemetry bays",
        "hero_shape": "rocket",
        "colors": {
            "bg": "#060b19",
            "surface": "#111c36",
            "accent": "#38bdf8",
            "accent_secondary": "#c084fc",
            "text": "#f8fafc",
        },
        "analogy_map": {
            "indexing": "numbered launch pads on the spaceport grid (indexing)",
            "loop": "telemetry orbits around a planet (loop)",
            "variable": "a mission telemetry dial (variable)",
            "scope": "crew cabin airlocks vs. mission-wide telemetry (scope)",
            "condition": "a launch-readiness go/no-go check (condition)",
            "function": "a reusable thruster burn sequence (function)",
            "list": "an ordered manifest of cargo pods (list)",
            "string": "characters in a radio transmission packet (string)",
        },
        "concept_skins": {
            "index": "Launch Pads",
            "loop": "Orbital Passes",
            "variable": "Telemetry Dial",
            "scope": "Airlock Zone",
            "condition": "Go/No-Go Light",
        },
    },
    {
        "id": "sports",
        "name": "Sports Arena",
        "tier": "B",
        "tagline": "Track lanes, scoreboard drills, and generic stadium play",
        "hero_shape": "ball",
        "colors": {
            "bg": "#0d1b16",
            "surface": "#162d24",
            "accent": "#4ade80",
            "accent_secondary": "#fbbf24",
            "text": "#f0fdf4",
        },
        "analogy_map": {
            "indexing": "numbered track lanes starting from lane 0 (indexing)",
            "loop": "drills repeated for each lap around the field (loop)",
            "variable": "a scoreboard tile tracking current points (variable)",
            "scope": "on-field huddle calls vs. stadium scoreboard rules (scope)",
            "condition": "a referee whistle check for in-bounds play (condition)",
            "function": "a practiced set-play drill (function)",
            "list": "a lineup of numbered jersey slots (list)",
            "string": "letters stitched across a banner (string)",
        },
        "concept_skins": {
            "index": "Track Lanes",
            "loop": "Stadium Laps",
            "variable": "Scoreboard Tile",
            "scope": "Field Zone",
            "condition": "Whistle Check",
        },
    },
    {
        "id": "music-studio",
        "name": "Music Studio",
        "tier": "B",
        "tagline": "Mixer channels, beat loops, and synth patches",
        "hero_shape": "synth",
        "colors": {
            "bg": "#190f24",
            "surface": "#2b193d",
            "accent": "#e879f9",
            "accent_secondary": "#38bdf8",
            "text": "#fdf4ff",
        },
        "analogy_map": {
            "indexing": "numbered mixer console channels (indexing)",
            "loop": "bars repeating in a drum machine measure (loop)",
            "variable": "a labeled fader knob holding a volume level (variable)",
            "scope": "effects inside one isolation booth vs. master mix (scope)",
            "condition": "a noise-gate threshold switch (condition)",
            "function": "a reusable synth patch preset (function)",
            "list": "a sequence of beat pads on a drum grid (list)",
            "string": "lyric syllables in a chorus line (string)",
        },
        "concept_skins": {
            "index": "Mixer Channels",
            "loop": "Measure Bars",
            "variable": "Fader Knob",
            "scope": "Sound Booth",
            "condition": "Noise Gate",
        },
    },
    {
        "id": "nature",
        "name": "Nature Trail",
        "tier": "B",
        "tagline": "Trail markers, seasonal cycles, and forest lookouts",
        "hero_shape": "leaf",
        "colors": {
            "bg": "#0b1914",
            "surface": "#142b22",
            "accent": "#22c55e",
            "accent_secondary": "#38bdf8",
            "text": "#ecfdf5",
        },
        "analogy_map": {
            "indexing": "numbered wooden trail mileposts (indexing)",
            "loop": "steps along every marker on a loop trail (loop)",
            "variable": "a field notebook slot holding one measurement (variable)",
            "scope": "conditions inside a sheltered grove vs. the whole valley (scope)",
            "condition": "a trailhead weather sign before crossing a ridge (condition)",
            "function": "a reusable compass bearing check (function)",
            "list": "an ordered row of stepping stones across a stream (list)",
            "string": "letters carved on a wooden signpost (string)",
        },
        "concept_skins": {
            "index": "Trail Mileposts",
            "loop": "Loop Markers",
            "variable": "Field Note",
            "scope": "Forest Grove",
            "condition": "Trail Sign",
        },
    },
]


def build_all() -> None:
    """Write all 10 theme packs into themes/<id>/."""
    for pack in LAUNCH_PACKS:
        pack_dir = THEMES_DIR / pack["id"]
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / "theme.json").write_text(json.dumps(pack, indent=2), encoding="utf-8")
        _generate_layers(pack_dir, pack)
    print(f"Generated {len(LAUNCH_PACKS)} launch theme packs in {THEMES_DIR}")


if __name__ == "__main__":
    build_all()
