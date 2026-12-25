// Shared by GLES 3 renderers and the desktop GL figure. Include after GL.
// The driver's own disk cache still handles specialization at draw time.
#pragma once
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

enum { BROS_BINARY_LIMIT = 16 * 1024 * 1024 };
struct bros_binary {
    uint64_t key, checksum;
    uint32_t format, size;
};

static inline uint64_t bros_hash(uint64_t h, const void *data, size_t size) {
    const unsigned char *bytes = (const unsigned char *)data;
    for (size_t i = 0; i < size; ++i) h = (h ^ bytes[i]) * UINT64_C(1099511628211);
    return h;
}

static inline uint64_t bros_hash_string(uint64_t h, const char *s) {
    return bros_hash(h, s, strlen(s) + 1);
}

// No global context or program IDs. A hybrid machine, a software preview and
// two versions of a running plugin can all use the same cache concurrently.
static inline uint64_t bros_program_path(char *path, size_t cap, const char *vs,
                                         const char *const *fs, int n, const char *attribute) {
    const char *vendor = (const char *)glGetString(GL_VENDOR);
    const char *version = (const char *)glGetString(GL_VERSION);
    if (!vendor || !version) return 0;
    // The driver's own switch turns this cache off too (core/session/warm-shaders.py
    // reads the same variables).
    const int nvidia = strstr(vendor, "NVIDIA") != NULL;
    if (nvidia) {
        const char *setting = getenv("__GL_SHADER_DISK_CACHE");
        if (setting && !strcmp(setting, "0")) return 0;
    } else {
        const char *names[] = {"MESA_SHADER_CACHE_DISABLE", "MESA_GLSL_CACHE_DISABLE"};
        for (int i = 0; i < 2; ++i) {
            const char *setting = getenv(names[i]);
            if (setting && (!strcmp(setting, "1") || !strcasecmp(setting, "true") ||
                            !strcasecmp(setting, "y") || !strcasecmp(setting, "yes")))
                return 0;
        }
    }
#ifndef GL_ES_VERSION_3_0
    // Desktop GL 3.3 can still render the figure without program binaries.
    GLint major = 0, minor = 0;
    glGetIntegerv(GL_MAJOR_VERSION, &major);
    glGetIntegerv(GL_MINOR_VERSION, &minor);
    if (major < 4 || (major == 4 && minor < 1)) return 0;
#endif
    GLint formats = 0;
    glGetIntegerv(GL_NUM_PROGRAM_BINARY_FORMATS, &formats);
    if (formats < 1) return 0;
    uint64_t key = bros_hash_string(UINT64_C(14695981039346656037), vendor);
    key = bros_hash_string(key, (const char *)glGetString(GL_RENDERER));
    key = bros_hash_string(key, version);
    key = bros_hash_string(key, (const char *)glGetString(GL_SHADING_LANGUAGE_VERSION));
    key = bros_hash_string(key, attribute ? attribute : "");
    key = bros_hash_string(key, vs);
    for (int i = 0; i < n; ++i) key = bros_hash_string(key, fs[i]);

    const char *base = getenv(nvidia ? "__GL_SHADER_DISK_CACHE_PATH" : "MESA_SHADER_CACHE_DIR");
    if (!base || base[0] != '/') base = getenv("XDG_CACHE_HOME");
    const char *suffix = "";
    if (!base || base[0] != '/') {
        base = getenv("HOME");
        suffix = "/.cache";
    }
    if (!base || base[0] != '/') return 0;
    int len = snprintf(path, cap, "%s%s/hyprbro/programs-v2/%016llx.bin", base, suffix, (unsigned long long)key);
    return len > 0 && (size_t)len < cap ? key : 0;
}

static inline GLuint bros_read_program(const char *path, uint64_t key) {
    // Never wait on a pipe, follow a substituted file or pass truncated or
    // damaged bytes to the graphics driver (especially on the lock path).
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return 0;
    struct stat st;
    struct bros_binary h;
    void *bytes = NULL;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_uid == geteuid() && !(st.st_mode & 022) &&
        read(fd, &h, sizeof h) == sizeof h && h.key == key && h.size && h.size <= BROS_BINARY_LIMIT &&
        st.st_size == (off_t)(sizeof h + h.size))
        bytes = malloc(h.size);
    int valid = bytes && read(fd, bytes, h.size) == (ssize_t)h.size &&
                bros_hash(key ^ h.format, bytes, h.size) == h.checksum;
    // The warm-up prunes files unused for 30 days. Mark use at most weekly,
    // by mtime, because many Btrfs installs mount with noatime.
    if (valid && st.st_mtime < time(NULL) - 7 * 24 * 3600) (void)futimens(fd, NULL);
    close(fd);
    GLuint program = 0;
    if (valid) {
        program = glCreateProgram();
        glProgramBinary(program, h.format, bytes, (GLsizei)h.size);
        GLint ok = 0;
        glGetProgramiv(program, GL_LINK_STATUS, &ok);
        if (!ok) {
            glDeleteProgram(program);
            glGetError(); // driver rejected an older format, retry from source
            program = 0;
        }
    }
    free(bytes);
    return program;
}

static inline void bros_save_program(char *path, uint64_t key, GLuint program) {
    GLint length = 0;
    glGetProgramiv(program, GL_PROGRAM_BINARY_LENGTH, &length);
    if (length <= 0 || length > BROS_BINARY_LIMIT) return;
    for (char *p = path + 1; *p; ++p) {
        if (*p != '/') continue;
        *p = 0;
        if (access(path, F_OK)) (void)mkdir(path, 0700);
        *p = '/';
    }
    void *bytes = malloc(length);
    if (!bytes) return;
    GLenum format = 0;
    GLsizei size = 0;
    glGetProgramBinary(program, length, &size, &format, bytes);
    char temp[PATH_MAX + 8];
    if (size > 0 && size <= length) {
        snprintf(temp, sizeof temp, "%s.XXXXXX", path);
        int fd = mkstemp(temp);
        if (fd >= 0) {
            const struct bros_binary h = {key, bros_hash(key ^ format, bytes, size), format, (uint32_t)size};
            int ok = write(fd, &h, sizeof h) == sizeof h && write(fd, bytes, size) == size;
            if (close(fd) || !ok || rename(temp, path)) unlink(temp);
        }
    }
    free(bytes);
}

// Only one pre-link binding is used by these renderers, at location zero.
// Both paths return an ordinary linked program with fresh uniforms.
static inline GLuint bros_link_parts(const char *vs, const char *const *fs, int n,
                                     const char *attribute, char *log, size_t cap) {
    char path[PATH_MAX];
    uint64_t key = bros_program_path(path, sizeof path, vs, fs, n, attribute);
    GLuint program = key ? bros_read_program(path, key) : 0;
    if (program) return program;
    program = glCreateProgram();
    if (!program) return 0;
    if (key) glProgramParameteri(program, GL_PROGRAM_BINARY_RETRIEVABLE_HINT, GL_TRUE);
    for (int i = 0; i < 2; ++i) {
        GLuint shader = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
        if (!shader) {
            glDeleteProgram(program);
            return 0;
        }
        glShaderSource(shader, i ? n : 1, i ? fs : &vs, NULL);
        glCompileShader(shader);
        GLint ok = 0;
        glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
        if (!ok) {
            glGetShaderInfoLog(shader, (GLsizei)cap, NULL, log);
            glDeleteShader(shader);
            glDeleteProgram(program);
            return 0;
        }
        glAttachShader(program, shader);
        glDeleteShader(shader);
    }
    if (attribute) glBindAttribLocation(program, 0, attribute);
    glLinkProgram(program);
    GLint ok = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    if (!ok) {
        glGetProgramInfoLog(program, (GLsizei)cap, NULL, log);
        glDeleteProgram(program);
        return 0;
    }
    if (key) bros_save_program(path, key, program);
    return program;
}

static inline GLuint bros_link_program(const char *vs, const char *fs, const char *attribute,
                                       char *log, size_t cap) {
    return bros_link_parts(vs, &fs, 1, attribute, log, cap);
}
