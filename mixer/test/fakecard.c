/* A pretend sound card for the private test graph: a device with jacks, and one silent node for each of its ends.
 * Lines on stdin plug and unplug it ("ROUTE yes|no|unknown"), so no test needs real hardware.
 *
 *   fakecard NAME DESCRIPTION BUS FORM  node:DEVICE:in|out:PRIORITY:NAME:DESCRIPTION ...
 *                                       route:INDEX:in|out:DEVICE:PRIORITY:yes|no|unknown:NAME:DESCRIPTION ...
 *
 * A route called HDMI is a display's; described as anything but "HDMI ...", that is the display's own name. A phone
 * (FORM phone) can play here, and a "USB Display Adapter" is a DisplayLink dock.
 */
#include <pipewire/pipewire.h>
#include <spa/monitor/device.h>
#include <spa/monitor/utils.h>
#include <spa/param/audio/raw.h>
#include <spa/param/props.h>
#include <spa/param/route.h>
#include <spa/param/profile.h>
#include <spa/param/param.h>
#include <spa/pod/builder.h>
#include <spa/pod/iter.h>
#include <spa/pod/parser.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MANY 16
enum { ENUM_PROFILE, PROFILE, ENUM_ROUTE, ROUTE, PARAMS };

struct route { int index, output, device, priority; enum spa_param_availability there; char *name, *text; };
struct node { int device, output; char *priority, *name, *text; struct pw_proxy *proxy; };

static struct card {
    struct spa_device device;
    struct spa_hook_list hooks;
    struct spa_param_info params[PARAMS];
    struct route routes[MANY];
    struct node nodes[MANY];
    int route_count, node_count, active[MANY], keep[MANY];
    bool mute[MANY];
    float volume[MANY];
    char **argv;
    struct pw_main_loop *loop;
    struct pw_core *core;
    struct pw_proxy *proxy;
    struct spa_hook proxy_hook;
    char line[256];
    size_t length;
} card;

static const char *vendor(void) { return strstr(card.argv[2], "USB Display Adapter") ? "0x17e9" : "0x1234"; }

static void announce(uint64_t mask, int all)
{
    struct spa_dict_item items[] = {
        SPA_DICT_ITEM_INIT(PW_KEY_DEVICE_NAME, card.argv[1]), SPA_DICT_ITEM_INIT(PW_KEY_DEVICE_DESCRIPTION, card.argv[2]),
        SPA_DICT_ITEM_INIT(PW_KEY_DEVICE_BUS, card.argv[3]), SPA_DICT_ITEM_INIT(PW_KEY_DEVICE_FORM_FACTOR, card.argv[4]),
        SPA_DICT_ITEM_INIT(PW_KEY_DEVICE_API, strcmp(card.argv[3], "bluetooth") ? "alsa" : "bluez5"),
        SPA_DICT_ITEM_INIT(PW_KEY_MEDIA_CLASS, "Audio/Device"), SPA_DICT_ITEM_INIT(PW_KEY_DEVICE_VENDOR_ID, vendor()),
    };
    struct spa_dict dict = SPA_DICT_INIT_ARRAY(items);
    struct spa_device_info info = SPA_DEVICE_INFO_INIT();
    info.change_mask = SPA_DEVICE_CHANGE_MASK_PARAMS | (all ? SPA_DEVICE_CHANGE_MASK_PROPS : 0);
    info.props = &dict;
    info.params = card.params;
    info.n_params = PARAMS;
    for (int i = 0; i < PARAMS; i++)
        if (mask & (1u << i))
            card.params[i].flags ^= SPA_PARAM_INFO_SERIAL;
    spa_device_emit_info(&card.hooks, &info);
}

static int add_listener(void *object, struct spa_hook *listener, const struct spa_device_events *events, void *data)
{
    struct spa_hook_list save;
    spa_hook_list_isolate(&card.hooks, &save, listener, events, data);
    announce(0, 1);
    spa_hook_list_join(&card.hooks, &save);
    return 0;
}

static int sync_device(void *object, int seq)
{
    spa_device_emit_result(&card.hooks, seq, 0, 0, NULL);
    return 0;
}

static struct spa_pod *profile(struct spa_pod_builder *b, uint32_t id)
{
    struct spa_pod_frame object, classes, one;
    spa_pod_builder_push_object(b, &object, SPA_TYPE_OBJECT_ParamProfile, id);
    spa_pod_builder_add(b, SPA_PARAM_PROFILE_index, SPA_POD_Int(1), SPA_PARAM_PROFILE_name, SPA_POD_String(strcmp(card.argv[4], "phone") ? "everything" : "audio-gateway"),
        SPA_PARAM_PROFILE_description, SPA_POD_String("Everything"), SPA_PARAM_PROFILE_priority, SPA_POD_Int(100),
        SPA_PARAM_PROFILE_available, SPA_POD_Id(SPA_PARAM_AVAILABILITY_yes), 0);
    spa_pod_builder_prop(b, SPA_PARAM_PROFILE_classes, 0);
    spa_pod_builder_push_struct(b, &classes);
    spa_pod_builder_int(b, 2);
    for (int output = 0; output < 2; output++) {
        int ids[MANY], count = 0;
        for (int i = 0; i < card.node_count; i++)
            if (card.nodes[i].output == output)
                ids[count++] = card.nodes[i].device;
        spa_pod_builder_push_struct(b, &one);
        spa_pod_builder_string(b, output ? "Audio/Sink" : "Audio/Source");
        spa_pod_builder_int(b, count);
        spa_pod_builder_string(b, "card.profile.devices");
        spa_pod_builder_array(b, sizeof(int), SPA_TYPE_Int, count, ids);
        spa_pod_builder_pop(b, &one);
    }
    spa_pod_builder_pop(b, &classes);
    return spa_pod_builder_pop(b, &object);
}

static struct spa_pod *route(struct spa_pod_builder *b, uint32_t id, struct route *r)
{
    struct spa_pod_frame object, info;
    int one = 1;
    float volume[2] = { card.volume[r->device], card.volume[r->device] };
    uint32_t map[2] = { SPA_AUDIO_CHANNEL_FL, SPA_AUDIO_CHANNEL_FR };
    spa_pod_builder_push_object(b, &object, SPA_TYPE_OBJECT_ParamRoute, id);
    spa_pod_builder_add(b, SPA_PARAM_ROUTE_index, SPA_POD_Int(r->index),
        SPA_PARAM_ROUTE_direction, SPA_POD_Id(r->output ? SPA_DIRECTION_OUTPUT : SPA_DIRECTION_INPUT),
        SPA_PARAM_ROUTE_name, SPA_POD_String(r->name), SPA_PARAM_ROUTE_description, SPA_POD_String(r->text),
        SPA_PARAM_ROUTE_priority, SPA_POD_Int(r->priority), SPA_PARAM_ROUTE_available, SPA_POD_Id(r->there), 0);
    spa_pod_builder_prop(b, SPA_PARAM_ROUTE_info, 0);
    spa_pod_builder_push_struct(b, &info);
    bool hdmi = strstr(r->name, "HDMI"), named = hdmi && strncmp(r->text, "HDMI", 4);
    spa_pod_builder_int(b, 1 + named);
    if (named) {
        spa_pod_builder_string(b, "device.product.name");
        spa_pod_builder_string(b, r->text);
    }
    spa_pod_builder_string(b, "port.type");
    spa_pod_builder_string(b, hdmi ? "hdmi" : strcasestr(r->name, "headphone") && r->output ? "headphones" : r->output ? "speaker" : "mic");
    spa_pod_builder_pop(b, &info);
    spa_pod_builder_add(b, SPA_PARAM_ROUTE_profiles, SPA_POD_Array(sizeof(int), SPA_TYPE_Int, 1, &one),
        SPA_PARAM_ROUTE_devices, SPA_POD_Array(sizeof(int), SPA_TYPE_Int, 1, &r->device), 0);
    if (id == SPA_PARAM_Route) {
        spa_pod_builder_add(b, SPA_PARAM_ROUTE_device, SPA_POD_Int(r->device), SPA_PARAM_ROUTE_profile, SPA_POD_Int(1),
            SPA_PARAM_ROUTE_save, SPA_POD_Bool(card.keep[r->device]), 0);
        spa_pod_builder_prop(b, SPA_PARAM_ROUTE_props, 0);
        spa_pod_builder_add_object(b, SPA_TYPE_OBJECT_Props, id, SPA_PROP_mute, SPA_POD_Bool(card.mute[r->device]),
            SPA_PROP_channelVolumes, SPA_POD_Array(sizeof(float), SPA_TYPE_Float, 2, volume),
            SPA_PROP_channelMap, SPA_POD_Array(sizeof(uint32_t), SPA_TYPE_Id, 2, map));
    }
    return spa_pod_builder_pop(b, &object);
}

static int enum_params(void *object, int seq, uint32_t id, uint32_t start, uint32_t num, const struct spa_pod *filter)
{
    uint8_t memory[4096];
    uint32_t sent = 0;
    for (uint32_t index = start; sent < num; index++) {
        struct spa_pod_builder b = SPA_POD_BUILDER_INIT(memory, sizeof(memory));
        struct spa_result_device_params result = { .id = id, .index = index, .next = index + 1 };
        if (id == SPA_PARAM_EnumProfile || id == SPA_PARAM_Profile) {
            if (index > 0)
                return 0;
            result.param = profile(&b, id);
        } else if (id == SPA_PARAM_EnumRoute) {
            if (index >= (uint32_t)card.route_count)
                return 0;
            result.param = route(&b, id, &card.routes[index]);
        } else if (id == SPA_PARAM_Route) {
            if (index >= (uint32_t)card.node_count)
                return 0;
            int active = card.active[card.nodes[index].device];
            if (active < 0)
                continue;
            result.param = route(&b, id, &card.routes[active]);
        } else
            return -ENOENT;
        spa_device_emit_result(&card.hooks, seq, 0, SPA_RESULT_TYPE_DEVICE_PARAMS, &result);
        sent++;
    }
    return 0;
}

static int set_param(void *object, uint32_t id, uint32_t flags, const struct spa_pod *param)
{
    int index, device;
    bool keep = false;
    const struct spa_pod *props = NULL, *volumes = NULL;
    if (id == SPA_PARAM_Route && param && spa_pod_parse_object(param, SPA_TYPE_OBJECT_ParamRoute, NULL,
            SPA_PARAM_ROUTE_index, SPA_POD_Int(&index), SPA_PARAM_ROUTE_device, SPA_POD_Int(&device),
            SPA_PARAM_ROUTE_save, SPA_POD_OPT_Bool(&keep), SPA_PARAM_ROUTE_props, SPA_POD_OPT_Pod(&props)) >= 0
            && device >= 0 && device < MANY) {
        for (int i = 0; i < card.route_count; i++)
            if (card.routes[i].index == index)
                card.active[device] = i, card.keep[device] = keep;
        if (props && spa_pod_parse_object(props, SPA_TYPE_OBJECT_Props, NULL, SPA_PROP_mute, SPA_POD_OPT_Bool(&card.mute[device]),
                SPA_PROP_channelVolumes, SPA_POD_OPT_Pod(&volumes)) >= 0 && volumes && spa_pod_is_array(volumes)) {
            uint32_t count = 0;
            float *values = spa_pod_get_array(volumes, &count);
            if (count)
                card.volume[device] = values[0];
        }
        announce(1u << ROUTE, 0);
    }
    return 0;
}

static const struct spa_device_methods methods = {
    SPA_VERSION_DEVICE_METHODS, .add_listener = add_listener, .sync = sync_device,
    .enum_params = enum_params, .set_param = set_param,
};

static void bound(void *data, uint32_t id)
{
    char device[16], number[16];
    snprintf(device, sizeof(device), "%u", id);
    for (int i = 0; i < card.node_count; i++) {
        struct node *n = &card.nodes[i];
        snprintf(number, sizeof(number), "%d", n->device);
        struct pw_properties *props = pw_properties_new("factory.name", "support.null-audio-sink",
            PW_KEY_NODE_NAME, n->name, PW_KEY_NODE_DESCRIPTION, n->text, PW_KEY_DEVICE_ID, device,
            PW_KEY_MEDIA_CLASS, n->output ? "Audio/Sink" : "Audio/Source", "card.profile.device", number,
            "audio.position", "[ FL FR ]", PW_KEY_PRIORITY_SESSION, n->priority, "device.bus", card.argv[3],
            PW_KEY_DEVICE_API, strcmp(card.argv[3], "bluetooth") ? "alsa" : "bluez5", NULL);
        n->proxy = pw_core_create_object(card.core, "adapter", PW_TYPE_INTERFACE_Node, PW_VERSION_NODE, &props->dict, 0);
        pw_properties_free(props);
    }
    printf("ready\n");
    fflush(stdout);
}

static const struct pw_proxy_events proxy_events = { PW_VERSION_PROXY_EVENTS, .bound = bound };

static enum spa_param_availability there(const char *word)
{
    return !strcmp(word, "yes") ? SPA_PARAM_AVAILABILITY_yes : !strcmp(word, "no") ? SPA_PARAM_AVAILABILITY_no
        : SPA_PARAM_AVAILABILITY_unknown;
}

static void obey(char *line)
{
    char *word = strrchr(line, ' ');
    if (!word)
        return;
    *word++ = 0;
    for (int i = 0; i < card.route_count; i++)
        if (!strcmp(card.routes[i].name, line))
            card.routes[i].there = there(word);
    announce(1u << ENUM_ROUTE | 1u << ROUTE, 0);
}

static void read_line(void *data, int fd, uint32_t mask)
{
    char c;
    if (read(fd, &c, 1) != 1) {
        pw_main_loop_quit(card.loop);
        return;
    }
    if (c != '\n' && card.length < sizeof(card.line) - 1) {
        card.line[card.length++] = c;
        return;
    }
    card.line[card.length] = 0;
    card.length = 0;
    obey(card.line);
}

int main(int argc, char **argv)
{
    static const uint32_t ids[PARAMS] = { SPA_PARAM_EnumProfile, SPA_PARAM_Profile, SPA_PARAM_EnumRoute, SPA_PARAM_Route };
    pw_init(&argc, &argv);
    if (argc < 5)
        return 2;
    card.argv = argv;
    for (int i = 0; i < PARAMS; i++)
        card.params[i] = SPA_PARAM_INFO(ids[i], i == ROUTE || i == PROFILE ? SPA_PARAM_INFO_READWRITE : SPA_PARAM_INFO_READ);
    for (int i = 0; i < MANY; i++)
        card.active[i] = -1, card.volume[i] = 1.0f;
    for (int i = 5; i < argc; i++) {
        char *part[8] = { 0 }, *rest = strdup(argv[i]);
        for (int k = 0; k < 8 && rest; k++)
            part[k] = strsep(&rest, ":");
        if (!strcmp(part[0], "node"))
            card.nodes[card.node_count++] = (struct node){ .device = atoi(part[1]), .output = !strcmp(part[2], "out"),
                .priority = part[3], .name = part[4], .text = part[5] };
        else
            card.routes[card.route_count++] = (struct route){ .index = atoi(part[1]), .output = !strcmp(part[2], "out"),
                .device = atoi(part[3]), .priority = atoi(part[4]), .there = there(part[5]), .name = part[6], .text = part[7] };
    }
    spa_hook_list_init(&card.hooks);
    card.device.iface = SPA_INTERFACE_INIT(SPA_TYPE_INTERFACE_Device, SPA_VERSION_DEVICE, &methods, &card);
    card.loop = pw_main_loop_new(NULL);
    struct pw_context *context = pw_context_new(pw_main_loop_get_loop(card.loop), NULL, 0);
    card.core = pw_context_connect(context, NULL, 0);
    if (!card.core)
        return 1;
    struct pw_properties *props = pw_properties_new(PW_KEY_DEVICE_NAME, argv[1], PW_KEY_DEVICE_DESCRIPTION, argv[2],
        PW_KEY_DEVICE_BUS, argv[3], PW_KEY_DEVICE_FORM_FACTOR, argv[4], PW_KEY_MEDIA_CLASS, "Audio/Device",
        PW_KEY_DEVICE_API, strcmp(argv[3], "bluetooth") ? "alsa" : "bluez5", PW_KEY_DEVICE_VENDOR_ID, vendor(), NULL);
    card.proxy = pw_core_export(card.core, SPA_TYPE_INTERFACE_Device, &props->dict, &card.device, 0);
    if (!card.proxy)
        return 1;
    pw_proxy_add_listener(card.proxy, &card.proxy_hook, &proxy_events, NULL);
    pw_loop_add_io(pw_main_loop_get_loop(card.loop), 0, SPA_IO_IN | SPA_IO_HUP, false, read_line, NULL);
    pw_main_loop_run(card.loop);
    return 0;
}
