// One isolated Python worker per open shelf. No shell, network requests or hashing on the UI thread.
// SPDX-License-Identifier: MIT
#include "cartridge.h"
#include <json-c/json.h>
#include <string.h>

static void fail(Shelf *s) {
    s->stage = CART_ERROR;
    s->retry = false;
    s->error = "The game list stopped responding. Reopen Cartridges to try again.";
}

bool cartridge_open(Shelf *s, const char *worker) {
    *s = (Shelf){0};
    const char *args[] = {"/usr/bin/python3", "-IB", worker, NULL};
    s->worker = SDL_CreateProcess(args, true);
    if (!s->worker) fail(s);
    return s->worker != NULL;
}

void cartridge_close(Shelf *s) {
    if (s->worker) {
        SDL_KillProcess(s->worker, true);
        SDL_WaitProcess(s->worker, true, NULL);
        SDL_DestroyProcess(s->worker);
    }
    *s = (Shelf){0};
}

static void send_command(Shelf *s, const char *op, const char *key, const char *value) {
    if (!s->worker) return;
    json_object *msg = json_object_new_object();
    json_object_object_add(msg, "op", json_object_new_string(op));
    if (key) json_object_object_add(msg, key, json_object_new_string(value));
    const char *line = json_object_to_json_string_ext(msg, JSON_C_TO_STRING_PLAIN);
    SDL_IOStream *in = SDL_GetProcessInput(s->worker);
    if (SDL_WriteIO(in, line, strlen(line)) != strlen(line) || SDL_WriteIO(in, "\n", 1) != 1)
        fail(s);
    json_object_put(msg);
}

void cartridge_drop(Shelf *s, const char *path) {
    if (path && path[0] == '/') send_command(s, "drop", "path", path);
}
void cartridge_count(Shelf *s) { send_command(s, "count", NULL, NULL); }
void cartridge_scan(Shelf *s) {
    if (s->stage != CART_BROWSE) return;
    s->counted = false;
    send_command(s, "scan", NULL, NULL);
    cartridge_count(s);
}
void cartridge_play(Shelf *s) {
    if (!s->count) return;
    Cartridge *item = &s->items[s->selected];
    // Discovery can update the shelf while a transfer is in progress. A retry
    // must never authorize a different title or turn a local Play into a fetch.
    if (s->stage != CART_BROWSE &&
        !(s->stage == CART_ERROR && s->retry && !item->local && !strcmp(item->id, s->requested))) return;
    s->retry = false;
    s->error = NULL;
    s->progress[0] = 0;
    SDL_strlcpy(s->requested, item->local ? "" : item->id, sizeof s->requested);
    s->stage = item->local ? CART_PREPARE : CART_DOWNLOAD;
    s->percent = 0;
    send_command(s, item->local ? "play" : "download", "id", item->id);
}

static const char *str(json_object *obj, const char *key) {
    const char *v = json_object_get_string(json_object_object_get(obj, key));
    return v ? v : "";
}

#define READ_FIELD(dest, obj, key) SDL_strlcpy(dest, str(obj, key), sizeof(dest))
static void message(Shelf *s, json_object *msg) {
    const char *type = str(msg, "event");
    if (!strcmp(type, "rows")) {
        char previous[64];
        SDL_strlcpy(previous, s->items[s->selected].id, sizeof previous);
        s->selected = s->count = 0;
        json_object *details = json_object_object_get(msg, "details");
        json_object *list = json_object_object_get(msg, "ready");
        if (!json_object_is_type(list, json_type_array)) { fail(s); return; }
        for (size_t i = 0; i < json_object_array_length(list); i++) {
            if (s->count >= 32) { fail(s); return; }
            const char *id = json_object_get_string(json_object_array_get_idx(list, i));
            if (!id) { fail(s); return; }
            json_object *d = json_object_object_get(details, id);
            if (!d) { fail(s); return; }
            if (!strcmp(id, previous)) s->selected = s->count;
            Cartridge *c = &s->items[s->count++];
            SDL_strlcpy(c->id, id, sizeof c->id);
            READ_FIELD(c->title,d,"title"); READ_FIELD(c->author,d,"author");
            READ_FIELD(c->line,d,"line"); READ_FIELD(c->version,d,"version");
            READ_FIELD(c->size,d,"size");
            c->local = json_object_get_boolean(json_object_object_get(d, "local"));
        }
        READ_FIELD(s->summary,msg,"summary");
        s->saved = json_object_get_boolean(json_object_object_get(msg, "saved"));
        s->listed = true;
    } else if (!strcmp(type,"counted")) {
        s->counted = true;
    } else if (!strcmp(type,"waiting")) {
        s->stage = CART_WAIT;
        READ_FIELD(s->need,msg,"need");
        json_object *list = json_object_object_get(msg,"found");
        const char *found = json_object_is_type(list,json_type_array) && json_object_array_length(list)
            ? json_object_get_string(json_object_array_get_idx(list,0)) : NULL;
        SDL_strlcpy(s->found,found ? found : "",sizeof s->found);
    } else if (!strcmp(type,"prepare")) {
        s->stage = CART_PREPARE;
    } else if (!strcmp(type,"download")) {
        s->stage = CART_DOWNLOAD;
        int64_t n = json_object_get_int64(json_object_object_get(msg,"size"));
        int64_t done = json_object_get_int64(json_object_object_get(msg,"done"));
        if (n <= 0 || done < 0 || done > n) { fail(s); return; }
        s->percent = (int)(100.0*done/n);
        double unit = n < 1000000 && !(n % 1024) ? 1024.0 : 1e6;
        SDL_snprintf(s->progress, sizeof s->progress, "%.2f of %.2f %s  ·  %d%%",
                     done/unit, n/unit, unit == 1024 ? "KB" : "MB", s->percent);
    } else if (!strcmp(type,"error")) {
        const char *reason = str(msg, "reason");
        const Cartridge *item = &s->items[s->selected];
        s->retry = s->count && *s->requested && !item->local && !strcmp(item->id, s->requested);
        s->stage = CART_ERROR;
        if (!strcmp(reason,"timeout")) s->error = "The author’s site took too long to respond.";
        else if (!strcmp(reason,"interrupted")) s->error = "The connection closed before the download finished.";
        else if (!strcmp(reason,"connection")) s->error = "Couldn’t finish the download. Check your connection.";
        else if (!strcmp(reason,"author")) s->error = "The author’s download site didn’t send the game.";
        else if (!strcmp(reason,"space")) s->error = "Free up some disk space for this game.";
        else if (!strcmp(reason,"verify")) s->error = s->retry ?
            "The download didn’t match the verified game file." : "Check that the original game files are still available and unchanged.";
        else s->error = "Arcade couldn’t read or save the game files.";
    } else if (!strcmp(type,"launch")) {
        READ_FIELD(s->game,msg,"game"); READ_FIELD(s->save,msg,"save");
        READ_FIELD(s->hash,msg,"sha256");
        s->stage = CART_LAUNCH;
    } else fail(s);
}

void cartridge_poll(Shelf *s) {
    if (!s->worker || s->stage == CART_ERROR || s->stage == CART_LAUNCH) return;
    SDL_IOStream *out = SDL_GetProcessOutput(s->worker);
    size_t n = SDL_ReadIO(out, s->input+s->used, sizeof(s->input)-s->used);
    if (!n && SDL_GetIOStatus(out) != SDL_IO_STATUS_NOT_READY) { fail(s); return; }
    s->used += n;
    char *end;
    while ((end = memchr(s->input, '\n', s->used))) {
        *end = 0;
        json_object *msg = json_tokener_parse(s->input);
        if (!msg) { fail(s); return; }
        message(s,msg);
        json_object_put(msg);
        size_t consumed = end+1-s->input;
        s->used -= consumed;
        memmove(s->input,end+1,s->used);
    }
    if (s->used == sizeof(s->input)) fail(s);
}
