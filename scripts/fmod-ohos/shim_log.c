/* Android liblog ABI shim for OHOS. libfmod.so NEEDs liblog.so and only uses
 * __android_log_write/print for diagnostics. */
#include <stdarg.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <hilog/log.h>

#define DOMAIN 0x3200

static LogLevel level_of(int prio) {
    switch (prio) {
        case 2: return LOG_ERROR;   /* ANDROID_LOG_VERBOSE=2 */
        case 3: return LOG_INFO;    /* DEBUG */
        case 4: return LOG_INFO;    /* INFO */
        case 5: return LOG_WARN;    /* WARN */
        case 6: return LOG_ERROR;   /* ERROR */
        case 7: return LOG_FATAL;   /* FATAL */
        default: return LOG_INFO;
    }
}

int __android_log_write(int prio, const char *tag, const char *text) {
    OH_LOG_Print(LOG_APP, level_of(prio), DOMAIN, tag ? tag : "fmod", "%{public}s", text ? text : "");
    return 0;
}

int __android_log_print(int prio, const char *tag, const char *fmt, ...) {
    char buf[2048];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    return __android_log_write(prio, tag, buf);
}

int __android_log_vprint(int prio, const char *tag, const char *fmt, va_list ap) {
    char buf[2048];
    vsnprintf(buf, sizeof(buf), fmt, ap);
    return __android_log_write(prio, tag, buf);
}

int __android_log_buf_write(int bufid, int prio, const char *tag, const char *text) {
    (void)bufid;
    return __android_log_write(prio, tag, text);
}

int __android_log_is_loggable(int prio, const char *tag, int default_prio) {
    (void)prio; (void)tag; (void)default_prio;
    return 1;
}

void __android_log_assert(const char *cond, const char *tag, const char *fmt, ...) {
    char buf[2048];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    __android_log_write(7, tag, buf);
    (void)cond;
    abort();
}
