// customize.c - `bouncer customize`: the lock screen's page for HyprBro Customize (Top Shelf's settings GUI,
// page contract 1) and a thumbnail for every choice, rendered with the real renderer.
//   bouncer customize --page FILE.json [--thumbs DIR] [--images-at DIR]
// --thumbs renders the thumbnails into DIR (JPEG, 320x180); the page points at them in --images-at (default
// DIR) - the install hook renders into a scratch dir and installs both with bro_put. Every label is in the
// bro voice, every help line says plainly what it does. The page writes through `bro lock set` (the deck,
// machine-wide) and its "try" opens `bro lock preview` with that one option, live.
// SPDX-License-Identifier: MIT
#include "locker.h"

#include <json-c/json.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

struct cz_choice {
    const char *value, *label, *help;
};
struct cz_option {
    const char *key, *label, *help, *type, *def;
    int preview;         // CZ_STILL or CZ_NO_STILL
    bool boolean_choices;
    const struct cz_choice *ch;
    int nch;
    const char *detail;   // sample value or reason
    double min, max, step;
};
struct cz_section {
    const char *title;
    const struct cz_option *opt;
    int nopt;
};

#define N(a) ((int)(sizeof(a) / sizeof((a)[0])))

enum { CZ_NO_STILL, CZ_STILL };

static const struct cz_choice C_PRESET[] = {
    {"neon", "Neon glass", "scanline bands, neon clock, a live scene, the CRT tube"},
    {"golden-era", "Golden era", "the iOS 6 homage: glossy bars, thin clock, the classic knob"},
    {"terminal", "Terminal", "phosphor monospace, full CRT, smoke behind"},
    {"minimal", "Minimal", "just the clock and the slider over your wallpaper"},
};
static const struct cz_choice C_BG[] = {
    {"auto", "Rig's call", "a live scene when the rig can take it, your wallpaper when it can't"},
    {"monolith", "Monolith", "the boot ring as a neon-glass ring over a wet mirror floor"},
    {"plasma", "Plasma", "neon fluid that follows the pointer"},
    {"rainglass", "Rain glass", "city lights through a rainy window at night"},
    {"oilslick", "Oil slick", "thin-film rainbows on dark liquid"},
    {"nightmarket", "Night market", "tube signs reflected in a rain-soaked shopping street"},
    {"prism", "Prism", "light through a turning crystal, the deck's spectrum on the floor"},
    {"shadows", "Shadows", "neon rays through layers of smoke"},
    {"bokeh", "Bokeh", "soft lights drifting in and out of focus"},
    {"lavalamp", "Lava lamp", "pools of neon rising through dark glass"},
    {"wallpaper", "Your wallpaper", "the wallpaper with your blur and dim settings"},
    {"motif", "Deck motif", "the deck’s mark on a dark palette backdrop"},
};
static const struct cz_choice C_PRISM[] = {
    {"crystal", "Crystal", "the original glass cut"},
    {"d20", "Engraved d20", "a numbered glass icosahedron with double inlaid edges"},
    {"d6", "Engraved d6", "a square cut with inlaid edges"},
    {"d8", "Engraved d8", "an octahedral cut with inlaid edges"},
};
static const struct cz_choice C_AMB[] = {
    {"auto", "Match", "the main scene's companion"},
    {"shadows", "Shadows", "swirling smoke pierced by neon god rays"},
    {"bokeh", "Bokeh", "twinkling out-of-focus lights"},
    {"lavalamp", "Lava lamp", "dark fluid with neon blobs merging and splitting"},
    {"mirror", "Mirror", "the main scene again"},
    {"static", "Still", "one frame, no motion"},
    {"off", "Dark", "a plain dark background"},
};
static const struct cz_choice C_CRT[] = {
    {"off", "Off", "a clean flat panel"},
    {"subtle", "A hint", "you notice it on the second look"},
    {"medium", "Tube", "edges fringe, scanlines show, a rare flicker (the default)"},
    {"full", "Full tube", "curved glass, phosphor mask, a rolling hum bar"},
};
static const struct cz_choice C_BANDS[] = {
    {"scanlines", "Scanlines", "dark bands of neon-blue scanlines"},
    {"glass", "Smoked glass", "dark glass with a rainbow edge"},
    {"classic", "Golden era", "the iOS 6 glossy bars"},
    {"none", "None", "nothing framing the clock and the slider"},
};
static const struct cz_choice C_CLOCK[] = {
    {"neon", "Neon", "glowing glyphs in the deck's colors"},
    {"classic", "Classic", "thin and white, iOS 6 style"},
    {"glitch", "Glitch", "live seconds that glitch on every tick (opt-in)"},
};
static const struct cz_choice C_EMBLEM[] = {
    {"lock", "Neon lock", "a neon-glass padlock"},
    {"key", "Bone key", "a holographic bone key that shifts with the pointer"},
    {"none", "None", "no emblem"},
};
static const struct cz_choice C_GEMS[] = {
    {"gems", "Gems", "a faceted gem springs in for every character"},
    {"diamonds", "Diamonds", "diamond-cut glyphs"},
    {"dots", "Dots", "plain dots"},
};
static const struct cz_choice C_SLIDER[] = {
    {"neon", "Neon", "the chamfered neon slider"},
    {"classic", "Classic", "the iOS 6 knob"},
};
static const struct cz_choice C_FONTS[] = {
    {"chakra-petch", "Chakra Petch", "chamfered, like the HUD (the default)"},
    {"orbitron", "Orbitron", "wide and geometric"},
    {"michroma", "Michroma", "wide, extended"},
    {"share-tech-mono", "Share Tech Mono", "terminal monospace"},
};
static const struct cz_choice C_CASE[] = {
    {"upper", "Spaced caps", "labels in the date line's capitals"},
    {"as-written", "As written", "lowercase stays lowercase"},
};
static const struct cz_choice C_SLIDE_EFFECT[] = {
    {"none", "Off", "the usual slider"},
    {"zalgo", "Zalgo", "glitches on purpose"},
};
static const struct cz_choice C_COPY[] = {
    {"bro", "Bro", "\"let yourself in\" ... \"welcome home, bro\""},
    {"plain", "Plain", "\"Password\", \"Wrong password\": nothing in character"},
};
static const struct cz_choice C_SLIDE[] = {
    {"slide", "Slide to unlock", "the classic"},
    {"third-eye", "Third eye", "third eye to unlock"},
    {"warrant", "Get a warrant", "get a warrant"},
};

static const struct cz_choice C_TRANSITION[] = {
    {"crt", "Tube TV (CRT)", "The lock screen closes down to a line."},
    {"glass", "Glass", "The desktop fades through smoked glass."},
    {"none", "Instant", "The screen locks without a transition."},
};
static const struct cz_choice C_FORMAT[] = {
    {"auto", "System", "Follow your locale."},
    {"12h", "12-hour", "Show AM or PM."},
    {"24h", "24-hour", "Show hours from 00 to 23."},
};
static const struct cz_choice C_CLOCK_POSITION[] = {
    {"top", "Top", "Keep the time near the top edge."},
    {"center", "Center", "Bring the time down into the scene."},
};
static const struct cz_choice C_MEDIA[] = {
    {"center", "Center", "Show now playing in the middle."},
    {"bottom", "Bottom", "Set now playing just above the slider."},
    {"off", "Off", "Hide now playing."},
};
static const struct cz_choice C_BATTERY[] = {
    {"top-right", "Top right", "Show battery in the right corner."},
    {"top-left", "Top left", "Show battery in the left corner."},
    {"off", "Off", "Hide battery."},
};
static const struct cz_choice C_NOTIF[] = {
    {"top", "Below clock", "Center the count under the clock."},
    {"top-left", "Top left", "Place the count in the left corner."},
    {"off", "Off", "Hide the count."},
};
static const struct cz_choice C_GLINT[] = {
    {"off", "Off", "Nothing new while locked."},
    {"glint", "Glint", "A brief light beside the count as one arrives. Never the contents."},
    {"urgent", "Glint + urgent", "Also a red facet for critical ones until you unlock."},
};
static const struct cz_choice C_QUALITY[] = {
    {"auto", "Automatic", "Let BrOS choose for your rig and power level."},
    {"low", "Low", "Render the scene at a lower resolution."},
    {"medium", "Medium", "Balance sharpness and GPU use."},
    {"high", "High", "Render at the scene’s highest quality."},
    {"static", "Still", "Draw one frame and stop."},
};
static const struct cz_choice C_OTHERS[] = {
    {"clock", "Clock only", "Put the time and date on the companion scene."},
    {"full", "Full lock screen", "Show the complete lock screen on every display."},
    {"blank", "Blank", "Keep the other displays dark."},
};
static const struct cz_choice C_ON[] = {
    {"true", "On", ""},
    {"false", "Off", ""},
};

static const struct cz_option O_VIBE[] = {
    {"preset", "Vibe", "Start with a whole look. The controls on the other tabs can adjust it.", "choice", "neon", CZ_STILL, 0, C_PRESET, N(C_PRESET), NULL, 0, 0, 0},
    {"style", "Transition", "The animation when the screen locks or unlocks.", "choice", "crt", CZ_STILL, 0, C_TRANSITION, N(C_TRANSITION), NULL, 0, 0, 0},
};
static const struct cz_option O_SCENES[] = {
    {"background", "Scene", "The main display's backdrop for the current deck.", "choice", "auto", CZ_STILL, 0, C_BG, N(C_BG), NULL, 0, 0, 0},
    {"prism_shape", "Prism shape", "The cut that catches the beam in Prism.", "choice", "crystal", CZ_STILL, 0, C_PRISM, N(C_PRISM), NULL, 0, 0, 0},
    {"nightmarket_walk", "Night Market dolly", "Move the camera slowly down the alley, past shops and cross streets, on a ten-minute circuit.", "choice", "false", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
    {"nightmarket_props", "Night Market props", "Add delivery crates, bollards and other street details.", "choice", "false", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
};
static const struct cz_option O_BACKDROP[] = {
    {"wallpaper", "Your own image", "Choose an image, then select Your wallpaper in Scenes to show it.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"background_blur", "Image blur", "How soft the wallpaper looks behind the lock screen.", "slider", "1", CZ_STILL, 0, NULL, 0, "2.5", 0, 3, 0.1},
    {"background_dim", "Image brightness", "Lower this to dim the image.", "slider", "0.88", CZ_STILL, 0, NULL, 0, "0.5", 0, 1, 0.02},
    {"background_quality", "Scene quality", "The resolution and motion of live scenes.", "choice", "auto", CZ_STILL, 0, C_QUALITY, N(C_QUALITY), NULL, 0, 0, 0},
    {"background_fps", "Scene frame cap", "The most frames a scene can draw each second.", "slider", "30", CZ_NO_STILL, 0, NULL, 0, "Frame cadence needs a moving preview.", 5, 60, 1},
};
static const struct cz_option O_CLOCK[] = {
    {"clock_style", "Clock style", "How the time is drawn.", "choice", "neon", CZ_STILL, 0, C_CLOCK, N(C_CLOCK), NULL, 0, 0, 0},
    {"clock_format", "Clock format", "Follow your locale or pick a format.", "choice", "auto", CZ_STILL, 0, C_FORMAT, N(C_FORMAT), NULL, 0, 0, 0},
    {"date", "Date", "Show the date below the time.", "choice", "true", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
    {"seconds", "Seconds", "Show seconds on the neon and classic clocks when effects are at Full Send.", "choice", "false", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
    {"clock_position", "Clock position", "Place the time near the top or lower in the scene.", "choice", "top", CZ_STILL, 0, C_CLOCK_POSITION, N(C_CLOCK_POSITION), NULL, 0, 0, 0},
    {"font_clock", "Clock font", "The font family for the clock and status numerals.", "text", "Chakra Petch", CZ_STILL, 0, NULL, 0, "Orbitron", 0, 0, 0},
};
static const struct cz_option O_MEDIA[] = {
    {"media", "Now playing placement", "Show the current track and artist while music plays.", "choice", "center", CZ_STILL, 0, C_MEDIA, N(C_MEDIA), NULL, 0, 0, 0},
    {"artwork", "Album artwork", "Show the album image alongside the track.", "choice", "true", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
    {"media_controls", "Transport controls", "Allow pause, play and skip while locked.", "choice", "true", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
    {"fetch_art", "Fetch album artwork", "Allow artwork to load from the player’s remote URL.", "choice", "true", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
};
static const struct cz_option O_STATUS[] = {
    {"battery", "Battery", "Choose a corner for the battery indicator.", "choice", "top-right", CZ_STILL, 0, C_BATTERY, N(C_BATTERY), NULL, 0, 0, 0},
    {"notifications", "Notification count", "Show the number of notifications.", "choice", "top", CZ_STILL, 0, C_NOTIF, N(C_NOTIF), NULL, 0, 0, 0},
    {"notify_glint", "Arrival glint", "Light up when a notification arrives while locked. Approximate: it also sees ones Do Not Disturb holds.", "choice", "off", CZ_STILL, 0, C_GLINT, N(C_GLINT), NULL, 0, 0, 0},
};
static const struct cz_option O_HUD[] = {
    {"bands", "Bands", "The frame around the clock and slider.", "choice", "scanlines", CZ_STILL, 0, C_BANDS, N(C_BANDS), NULL, 0, 0, 0},
    {"emblem", "Emblem", "The badge above the clock.", "choice", "lock", CZ_STILL, 0, C_EMBLEM, N(C_EMBLEM), NULL, 0, 0, 0},
    {"gems", "Password glyphs", "How typed characters are masked.", "choice", "gems", CZ_STILL, 0, C_GEMS, N(C_GEMS), NULL, 0, 0, 0},
    {"slider", "Slider", "The handle you drag to unlock.", "choice", "neon", CZ_STILL, 0, C_SLIDER, N(C_SLIDER), NULL, 0, 0, 0},
    {"colors", "Lock screen colors", "Enter a JSON object with accent, accent2, bg or a rainbow list of two to eight hex colors.", "text", "", CZ_STILL, 0, NULL, 0, "{\"accent\":\"#ffba63\",\"accent2\":\"#fa627e\"}", 0, 0, 0},
};
static const struct cz_option O_WORDS[] = {
    {"copy", "Voice", "How the lock screen talks to you.", "choice", "bro", CZ_STILL, 0, C_COPY, N(C_COPY), NULL, 0, 0, 0},
    {"slide_text", "Slider words", "Pick a preset or write your own.", "text", "slide", CZ_STILL, 0, C_SLIDE, N(C_SLIDE), "slide to unlock", 0, 0, 0},
    {"text.success", "Success line", "The line that appears as the desktop comes back.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_prompt", "Password prompt", "The main line in the password field.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_subtext", "Password hint", "The hint below the password field.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_checking", "Checking password", "Shown while your password is being checked.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_empty", "Empty password", "Shown when you submit the empty field.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_wrong", "Wrong password", "Shown after a wrong password.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_tries", "Attempts remaining", "Use {tries} for the number of attempts left.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_cooldown", "Cooldown", "Use {time} for the remaining wait.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"text_caps", "Caps Lock warning", "Shown when Caps Lock is on in the password field.", "text", "", CZ_STILL, 0, NULL, 0, NULL, 0, 0, 0},
    {"font_ui", "Interface font", "The font family for labels, the slider and password prompts.", "text", "Inter", CZ_STILL, 0, NULL, 0, "Share Tech Mono", 0, 0, 0},
    {"fonts", "Font pair", "Choose matching clock and interface fonts.", "choice", "chakra-petch", CZ_STILL, 0, C_FONTS, N(C_FONTS), NULL, 0, 0, 0},
    {"label_case", "Label case", "Applies to the date, slider words and password lines.", "choice", "upper", CZ_STILL, 0, C_CASE, N(C_CASE), NULL, 0, 0, 0},
    {"slide_effect", "Slider glitch", "An opt-in glitch animation for the slider words.", "choice", "none", CZ_STILL, 0, C_SLIDE_EFFECT, N(C_SLIDE_EFFECT), NULL, 0, 0, 0},
};
static const struct cz_option O_MONITORS[] = {
    {"others", "Other screens", "Choose how much to show on secondary displays.", "choice", "clock", CZ_STILL, 0, C_OTHERS, N(C_OTHERS), NULL, 0, 0, 0},
    {"ambient", "Companion scene", "The backdrop on secondary displays.", "choice", "auto", CZ_STILL, 0, C_AMB, N(C_AMB), NULL, 0, 0, 0},
    {"main_output", "Main display", "Enter a connector name such as eDP-1. Clear it to use the focused display.", "text", "", CZ_NO_STILL, 0, NULL, 0, "A connector name routes the same lock screen to a different physical display.", 0, 0, 0},
};
static const struct cz_option O_CRT[] = {
    {"crt", "CRT level", "Tube presets draw scanlines, glow and color fringes around the lock screen.", "choice", "medium", CZ_STILL, 0, C_CRT, N(C_CRT), NULL, 0, 0, 0},
    {"crt_kicks", "Input kicks", "A pulse of color on key presses and after a wrong password.", "choice", "true", CZ_STILL, 1, NULL, 0, NULL, 0, 0, 0},
};
static const struct cz_option O_TUNE[] = {
    {"crt_aberration", "Color fringing", "Separate the color channels near the edges.", "slider", "0.62", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_scanlines", "Scanlines", "Strength of the horizontal scan pattern.", "slider", "0.46", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_mask", "Phosphor mask", "Strength of the fine RGB phosphor pattern.", "slider", "0.2", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_curvature", "Curvature", "Bow the image like a glass tube.", "slider", "0", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_vignette", "Vignette", "Darken the corners of the tube.", "slider", "0.45", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_flicker", "Flicker", "Strength of the occasional brightness dip.", "slider", "0.15", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_humbar", "Hum bar", "Strength of the soft band that rolls over the tube.", "slider", "0", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
    {"crt_bloom", "Bloom", "How far bright areas glow.", "slider", "0.46", CZ_STILL, 0, NULL, 0, "1", 0, 1, 0.05},
};
static const struct cz_option O_TIMING[] = {
    {"shimmer_seconds", "Slider shimmer timeout", "How long the slider shimmers after input.", "slider", "20", CZ_NO_STILL, 0, NULL, 0, "An idle timeout needs a moving preview.", 0, 3600, 1},
    {"password_seconds", "Password field timeout", "How long the password field stays open without input.", "slider", "30", CZ_NO_STILL, 0, NULL, 0, "An idle timeout needs a moving preview.", 5, 3600, 1},
};
// Where the page's live lock screen looks for an option: the center, as parts of the screen, and how much closer.
// Without a line here the whole screen shows.
static const struct { const char *key; double x, y, zoom; } LOOKS[] = {
    {"clock_style", .5, .12, 1.9}, {"clock_format", .5, .12, 1.9}, {"date", .5, .12, 1.9}, {"seconds", .5, .12, 1.9},
    {"font_clock", .5, .12, 1.9}, {"emblem", .5, .04, 2.4}, {"notify_glint", .5, .16, 2.2},
    {"artwork", .5, .5, 2}, {"media_controls", .5, .5, 2}, {"fetch_art", .5, .5, 2},
    {"gems", .5, .95, 2.2}, {"slider", .5, .95, 2.2}, {"slide_text", .5, .95, 2.2}, {"slide_effect", .5, .95, 2.2},
    {"text_prompt", .5, .95, 2.2}, {"text_subtext", .5, .95, 2.2}, {"text_checking", .5, .95, 2.2},
    {"text_empty", .5, .95, 2.2}, {"text_wrong", .5, .95, 2.2}, {"text_tries", .5, .95, 2.2},
    {"text_cooldown", .5, .95, 2.2}, {"text_caps", .5, .95, 2.2}, {"font_ui", .5, .95, 2.2},
    {"crt_aberration", .1, .1, 2.2}, {"crt_scanlines", .5, .12, 2.2}, {"crt_mask", .5, .12, 2.2},
};
static json_object *look_json(const char *key) {
    for (int i = 0; i < N(LOOKS); i++) {
        if (strcmp(LOOKS[i].key, key)) continue;
        json_object *look = json_object_new_array();
        const double at[3] = {LOOKS[i].x, LOOKS[i].y, LOOKS[i].zoom};
        for (int k = 0; k < 3; k++) {
            char number[16];
            snprintf(number, sizeof number, "%g", at[k]);
            json_object_array_add(look, json_object_new_double_s(at[k], number));
        }
        return look;
    }
    return NULL;
}
static const struct cz_section SECTIONS[] = {
    {"Vibe", O_VIBE, N(O_VIBE)},
    {"Scenes", O_SCENES, N(O_SCENES)},
    {"Clock", O_CLOCK, N(O_CLOCK)},
    {"Now playing", O_MEDIA, N(O_MEDIA)},
    {"Status", O_STATUS, N(O_STATUS)},
    {"Text", O_WORDS, N(O_WORDS)},
    {"Backdrop", O_BACKDROP, N(O_BACKDROP)},
    {"Other monitors", O_MONITORS, N(O_MONITORS)},
    {"Frame and slider", O_HUD, N(O_HUD)},
    {"Tube", O_CRT, N(O_CRT)},
    {"Tube fine tuning", O_TUNE, N(O_TUNE)},
    {"Timeouts", O_TIMING, N(O_TIMING)},
};

// Which choice a setting belongs to: Studio keeps it in front while that is picked and tucks it away while it is not.
static const struct {
    const char *key, *on, *values[4];
} BELONGS[] = {
    {"prism_shape", "background", {"prism"}},
    {"nightmarket_walk", "background", {"nightmarket"}},
    {"nightmarket_props", "background", {"nightmarket"}},
    {"wallpaper", "background", {"wallpaper", "auto"}},
    {"background_blur", "background", {"wallpaper", "auto"}},
    {"background_dim", "background", {"wallpaper", "auto"}},
    {"crt_", "crt", {"subtle", "medium", "full"}},  // every tube setting
};

static void belongs_json(json_object *option, const char *key) {
    for (int i = 0; i < N(BELONGS); i++) {
        size_t n = strlen(BELONGS[i].key);
        if (BELONGS[i].key[n - 1] == '_' ? strncmp(key, BELONGS[i].key, n) : strcmp(key, BELONGS[i].key)) continue;
        json_object *rule = json_object_new_object(), *values = json_object_new_array();
        json_object_object_add(rule, "key", json_object_new_string(BELONGS[i].on));
        for (int v = 0; v < 4 && BELONGS[i].values[v]; v++)
            json_object_array_add(values, json_object_new_string(BELONGS[i].values[v]));
        json_object_object_add(rule, "values", values);
        json_object_object_add(option, "for", rule);
        return;
    }
}

static void thumb_name(char *buf, size_t n, const char *key, const char *value, bool idle) {
    snprintf(buf, n, "%s-%s%s.jpg", key, value ? value : "sample", idle ? "-idle" : "");
    for (char *p = buf; *p; p++)
        if (*p == '/' || *p == ' ') *p = '_';
}

static json_object *jstr(const char *s) { return json_object_new_string(s ? s : ""); }

static json_object *argv_json(const char *const *a) {
    json_object *arr = json_object_new_array();
    for (; *a; a++) json_object_array_add(arr, jstr(*a));
    return arr;
}

static json_object *output_field(const char *name, const char *label, const struct cz_choice *choices, int count) {
    json_object *field = json_object_new_object();
    json_object_object_add(field, "name", jstr(name));
    json_object_object_add(field, "label", jstr(label));
    json_object *values = json_object_new_array();
    for (int i = 0; i < count; i++) json_object_array_add(values, jstr(choices[i].value));
    json_object_object_add(field, "choices", values);
    return field;
}

static json_object *output_option(void) {
    json_object *opt = json_object_new_object();
    json_object_object_add(opt, "key", jstr("outputs"));
    json_object_object_add(opt, "read_key", jstr("output_overrides"));
    json_object_object_add(opt, "label", jstr("Per-display scenes"));
    json_object_object_add(opt, "help", jstr("Add the exact connector name. Ambient can override the scene on a secondary "
                                            "display. Clear a field to inherit the deck setting."));
    json_object_object_add(opt, "type", jstr("map"));
    json_object_object_add(opt, "map_target", jstr("output"));
    json_object_object_add(opt, "placeholder", jstr("Connector name, e.g. DP-1.2"));
    json_object_object_add(opt, "default", json_object_new_object());
    json_object_object_add(opt, "try", json_object_new_boolean(false));
    json_object_object_add(opt, "preview", jstr("none: The lock screen applies these choices to the named display."));
    json_object_object_add(opt, "set", argv_json((const char *const[]){"bro", "lock", "set", "{key}", "{json}", NULL}));
    json_object_object_add(opt, "unset", argv_json((const char *const[]){"bro", "lock", "unset", "{key}", NULL}));
    json_object *fields = json_object_new_array();
    json_object_array_add(fields, output_field("background", "Scene", C_BG, N(C_BG)));
    json_object_array_add(fields, output_field("ambient", "Ambient", C_AMB, N(C_AMB)));
    json_object_object_add(opt, "fields", fields);
    return opt;
}

static json_object *preview_json(const char *dir, const char *key, const char *value) {
    char name[96], path[PATH_MAX];
    thumb_name(name, sizeof name, key, value, false);
    snprintf(path, sizeof path, "%s/%s", dir, name);
    json_object *preview = json_object_new_object();
    json_object_object_add(preview, "image", jstr(path));
    if (value) {
        thumb_name(name, sizeof name, key, value, true);
        snprintf(path, sizeof path, "%s/%s", dir, name);
        json_object_object_add(preview, "idle", jstr(path));
        if (!strcmp(key, "style") && (!strcmp(value, "crt") || !strcmp(value, "glass"))) {
            snprintf(path, sizeof path, "%s/style-%s.webp", dir, value);
            json_object_object_add(preview, "loop", jstr(path));
        }
        if (!strcmp(key, "ambient") || !strcmp(key, "others")) {
            bool static_loop = !strcmp(value, "off") || !strcmp(value, "static") || !strcmp(value, "blank");
            snprintf(path, sizeof path, "%s/%s-%s.%s", dir, key, value, static_loop ? "webm" : "webp");
            json_object_object_add(preview, "loop", jstr(path));
        }
    }
    return preview;
}

static bool write_page(const char *path, const char *images_at) {
    json_object *pg = json_object_new_object();
    json_object_object_add(pg, "contract", json_object_new_int(1));
    json_object_object_add(pg, "id", jstr("bouncer"));
    json_object_object_add(pg, "title", jstr("Lock screen"));
    json_object_object_add(pg, "subtitle", jstr("Bouncer: what you see when the machine is locked"));
    json_object_object_add(pg, "icon", jstr("lock"));
    json_object_object_add(pg, "order", json_object_new_int(30));
    json_object *st = json_object_new_object();
    json_object_object_add(st, "deck_key", jstr("bouncer"));
    json_object_object_add(st, "get", argv_json((const char *const[]){"bro", "lock", "outputs", NULL}));
    // a pick shows itself live: one floating `bro lock preview` window that re-reads the deck on every change
    json_object_object_add(st, "set", argv_json((const char *const[]){"bro", "lock", "set", "{key}", "{json}", NULL}));
    json_object_object_add(st, "unset", argv_json((const char *const[]){"bro", "lock", "unset", "{key}", NULL}));
    json_object_object_add(pg, "store", st);
    // The "try it" button opens a lock screen window with the selected value.
    json_object_object_add(pg, "try", argv_json((const char *const[]){"bro", "lock", "preview", "--{key}", "{value}", NULL}));
    // Studio shows the lock screen itself in the page, following the option in hand.
    json_object_object_add(pg, "guest", argv_json((const char *const[]){"bro", "lock", "preview", "--follow", NULL}));
    json_object *secs = json_object_new_array();
    for (int s = 0; s < N(SECTIONS); s++) {
        json_object *sec = json_object_new_object();
        json_object_object_add(sec, "title", jstr(SECTIONS[s].title));
        if (SECTIONS[s].opt == O_TUNE) json_object_object_add(sec, "collapsed", json_object_new_boolean(true));
        json_object *opts = json_object_new_array();
        for (int i = 0; i < SECTIONS[s].nopt; i++) {
            const struct cz_option *o = &SECTIONS[s].opt[i];
            json_object *jo = json_object_new_object();
            json_object_object_add(jo, "key", jstr(o->key));
            belongs_json(jo, o->key);
            json_object_object_add(jo, "label", jstr(o->label));
            json_object_object_add(jo, "help", jstr(o->help));
            json_object_object_add(jo, "type", jstr(o->type));
            bool boolean = o->boolean_choices;
            const struct cz_choice *choices = boolean ? C_ON : o->ch;
            int nchoices = boolean ? N(C_ON) : o->nch;
            json_object *def = boolean ? json_object_new_boolean(!strcmp(o->def, "true")) :
                               o->step > 0 ? json_object_new_double(atof(o->def)) : jstr(o->def);
            json_object_object_add(jo, "default", def);
            if (o->step > 0) {
                json_object_object_add(jo, "min", json_object_new_double(o->min));
                json_object_object_add(jo, "max", json_object_new_double(o->max));
                json_object_object_add(jo, "step", json_object_new_double(o->step));
            }
            json_object *look = look_json(o->key);
            if (look) json_object_object_add(jo, "look", look);
            if (!strncmp(o->key, "text", 4)) json_object_object_add(jo, "placeholder", jstr("The voice's own line"));
            if (!strcmp(o->key, "text.success")) json_object_object_add(jo, "read_key", jstr("text_success"));
            if (!strcmp(o->key, "background")) {
                json_object_object_add(jo, "scope", jstr("deck"));
                json_object_object_add(jo, "notice_from", jstr("scene_notice"));
                json_object_object_add(jo, "set", argv_json((const char *const[]){"bro", "lock", "set", "--current", "{key}", "{json}", NULL}));
                json_object_object_add(jo, "unset", argv_json((const char *const[]){"bro", "lock", "unset", "--current", "{key}", NULL}));
            }
            if (!strcmp(o->key, "wallpaper")) json_object_object_add(jo, "picker", jstr("image"));
            if (!strcmp(o->key, "main_output")) json_object_object_add(jo, "placeholder", jstr("Focused display"));
            if (!strcmp(o->key, "colors")) {
                json_object_object_add(jo, "json_input", json_object_new_boolean(true));
                json_object_object_add(jo, "placeholder", jstr(o->detail));
            }
            if ((!strcmp(o->type, "text") && !strncmp(o->key, "text", 4)) || !strcmp(o->key, "slide_text"))
                json_object_object_add(jo, "max_bytes", json_object_new_int(TEXT_MAX - 1));
            if (!o->preview) json_object_object_add(jo, "try", json_object_new_boolean(false));
            if (!nchoices || !strcmp(o->type, "text")) {
                json_object *preview = NULL;
                if (o->preview) {
                    preview = preview_json(images_at, o->key, NULL);
                    if (o->step > 0) {
                        const char *subject = !strncmp(o->key, "crt_", 4) ? "--crt" : "--background";
                        const char *scene = !strncmp(o->key, "crt_", 4) ? "full" : "wallpaper";
                        json_object_object_add(preview, "argv", argv_json((const char *const[]){
                            "{root}/bouncer/bin/bro-lock", "preview", "--shot", "{output}",
                            "--size", "640x360", "--preview-state", "idle",
                            subject, scene, "--{key}", "{value}", NULL}));
                    }
                } else if (o->step > 0) {
                    char picture[192];
                    snprintf(picture, sizeof picture, "{root}/bouncer/customize/previews/%s-sample.webp", o->key);
                    preview = json_object_new_object();
                    json_object_object_add(preview, "image", jstr(picture));
                    json_object_object_add(preview, "argv", argv_json((const char *const[]){
                        "python3", "-I", "{root}/bouncer/customize/timing-preview.py",
                        "{key}", "{value}", "{output}", NULL}));
                } else if (!strcmp(o->key, "main_output")) {
                    preview = json_object_new_object();
                    json_object_object_add(preview, "image",
                        jstr("{root}/bouncer/customize/previews/main_output-sample.webp"));
                } else {
                    char reason[192];
                    snprintf(reason, sizeof reason, "none: %s", o->detail);
                    preview = jstr(reason);
                }
                json_object_object_add(jo, "preview", preview);
            }
            if (nchoices) {
                json_object *chs = json_object_new_array();
                for (int c = 0; c < nchoices; c++) {
                    const struct cz_choice *ch = &choices[c];
                    json_object *jc = json_object_new_object();
                    json_object_object_add(jc, "value", boolean ? json_object_new_boolean(!strcmp(ch->value, "true")) : jstr(ch->value));
                    json_object_object_add(jc, "label", jstr(ch->label));
                    json_object_object_add(jc, "help", jstr(ch->help));
                    // glitches on purpose (house rule 9): Top Shelf draws the opt-in tag, never the BrOS star
                    if (!strcmp(ch->value, "glitch") || !strcmp(ch->value, "zalgo"))
                        json_object_object_add(jc, "opt_in", json_object_new_boolean(1));
                    json_object_object_add(jc, "preview", preview_json(images_at, o->key, ch->value));
                    json_object_array_add(chs, jc);
                }
                json_object_object_add(jo, "choices", chs);
            }
            json_object_array_add(opts, jo);
        }
        if (SECTIONS[s].opt == O_MONITORS) json_object_array_add(opts, output_option());
        json_object_object_add(sec, "options", opts);
        json_object_array_add(secs, sec);
    }
    json_object_object_add(pg, "sections", secs);
    const char *txt = json_object_to_json_string_ext(pg, JSON_C_TO_STRING_PRETTY | JSON_C_TO_STRING_NOSLASHESCAPE);
    FILE *f = fopen(path, "w");
    bool ok = f && fputs(txt, f) >= 0 && fputc('\n', f) != EOF;
    if (f && fclose(f) != 0) ok = false;
    json_object_put(pg);
    if (!ok) fprintf(stderr, "customize: cannot write %s\n", path);
    return ok;
}

int customize_main(int argc, char **argv) {
    const char *page = NULL, *thumbs = NULL, *images_at = NULL;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--page") && i + 1 < argc) page = argv[++i];
        else if (!strcmp(argv[i], "--thumbs") && i + 1 < argc) thumbs = argv[++i];
        else if (!strcmp(argv[i], "--images-at") && i + 1 < argc) images_at = argv[++i];
        else {
            fprintf(stderr, "usage: bouncer customize --page FILE.json [--thumbs DIR] [--images-at DIR]\n");
            return EXIT_USAGE;
        }
    }
    if (!page && !thumbs) {
        fprintf(stderr, "usage: bouncer customize --page FILE.json [--thumbs DIR] [--images-at DIR]\n");
        return EXIT_USAGE;
    }
    int rc = 0;
    if (thumbs) {
        mkdir(thumbs, 0755);
        struct thumb_job jobs[320];
        int n = 0;
        for (int s = 0; s < N(SECTIONS); s++)
            for (int i = 0; i < SECTIONS[s].nopt; i++) {
                const struct cz_option *o = &SECTIONS[s].opt[i];
                if (!o->preview) continue;
                const struct cz_choice *choices = o->boolean_choices ? C_ON : o->ch;
                int nchoices = o->boolean_choices ? N(C_ON) : o->nch;
                bool sample = !nchoices || !strcmp(o->type, "text");
                for (int c = 0; c < nchoices + sample; c++) {
                    const char *value = c < nchoices ? choices[c].value : NULL;
                    for (int idle = 0; idle <= (value != NULL); idle++) {
                        if (n >= N(jobs)) {
                            fprintf(stderr, "customize: too many thumbnail jobs\n");
                            return 1;
                        }
                        struct thumb_job *j = &jobs[n++];
                        thumb_name(j->file, sizeof j->file, o->key, value, idle);
                        j->key = o->key;
                        j->value = value ? value : o->detail;
                        j->idle = idle;
                    }
                }
            }
        rc = rendertest_thumbs(thumbs, jobs, n);
    }
    if (page && rc == 0 && !write_page(page, images_at ? images_at : thumbs ? thumbs : ".")) rc = 1;
    return rc;
}
