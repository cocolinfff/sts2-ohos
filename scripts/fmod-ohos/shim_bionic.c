/* Minimal bionic libc ABI shim for the Android FMOD binaries on OHOS musl.
 * Only the symbols libfmod/libfmodstudio import are implemented. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <sys/select.h>

int *__errno(void) { return __errno_location(); }

void android_set_abort_message(const char *msg) {
    if (msg) fprintf(stderr, "android abort: %s\n", msg);
}

int __system_property_get(const char *name, char *value) {
    const char *v = "";
    if (name && strcmp(name, "ro.build.version.sdk") == 0) v = "21"; /* force OpenSL ES */
    else if (name && strcmp(name, "ro.product.model") == 0) v = "OHOS";
    else if (name && strcmp(name, "ro.product.manufacturer") == 0) v = "Huawei";
    else if (name && strcmp(name, "ro.build.version.release") == 0) v = "5.0";
    strcpy(value, v);
    return (int)strlen(v);
}

int gettid(void) { return (int)syscall(SYS_gettid); }

void __assert2(const char *file, int line, const char *func, const char *expr) {
    fprintf(stderr, "assert failed: %s:%d %s: %s\n", file, line, func ? func : "?", expr);
    abort();
}

/* bionic fortify wrappers */
int __open_2(const char *path, int flags) { return open(path, flags); }
ssize_t __read_chk(int fd, void *buf, size_t count, size_t buflen) {
    if (count > buflen) abort();
    return read(fd, buf, count);
}
int __FD_SET_chk(int fd, fd_set *set) { FD_SET(fd, set); return 0; }
void *__memcpy_chk(void *dst, const void *src, size_t len, size_t dstlen) {
    if (len > dstlen) abort();
    return memcpy(dst, src, len);
}
void *__memset_chk(void *dst, int c, size_t len, size_t dstlen) {
    if (len > dstlen) abort();
    return memset(dst, c, len);
}
char *__strncpy_chk2(char *dst, const char *src, size_t n, size_t dstlen, size_t srclen) {
    (void)srclen;
    if (n > dstlen) abort();
    return strncpy(dst, src, n);
}
char *__strcpy_chk(char *dst, const char *src, size_t dstlen) {
    if (strlen(src) + 1 > dstlen) abort();
    return strcpy(dst, src);
}
char *__strcat_chk(char *dst, const char *src, size_t dstlen) {
    if (strlen(dst) + strlen(src) + 1 > dstlen) abort();
    return strcat(dst, src);
}
int __snprintf_chk(char *dst, size_t n, int flag, size_t dstlen, const char *fmt, ...) {
    (void)flag;
    if (n > dstlen) abort();
    va_list ap; va_start(ap, fmt);
    int r = vsnprintf(dst, n, fmt, ap);
    va_end(ap); return r;
}
int __vsnprintf_chk(char *dst, size_t n, int flag, size_t dstlen, const char *fmt, va_list ap) {
    (void)flag;
    if (n > dstlen) abort();
    return vsnprintf(dst, n, fmt, ap);
}
int __sprintf_chk(char *dst, int flag, size_t dstlen, const char *fmt, ...) {
    (void)flag;
    va_list ap; va_start(ap, fmt);
    int r = vsnprintf(dst, dstlen, fmt, ap);
    va_end(ap); return r;
}
size_t __fwrite_chk(const void *ptr, size_t size, size_t nmemb, FILE *stream, size_t dstlen) {
    (void)dstlen;
    return fwrite(ptr, size, nmemb, stream);
}

/* bionic exposes stdin/stdout/stderr as FILE __sF[3]; __sF[2] is stderr.
 * libfmod only uses it for error logging. Give it a 3*152-byte Bionic-sized
 * buffer and copy musl's stderr FILE into slot 2 so fprintf gets sane fields. */
char __sF[3 * 152];
__attribute__((constructor)) static void init_sF(void) {
    memcpy(__sF + 2 * 152, stderr, 152);
}
