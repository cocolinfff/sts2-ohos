/* OpenSL ES tracing shim for the Android FMOD core library.
 *
 * FMOD's Android build resolves OpenSL ES with dlopen() + dlsym() at runtime.
 * OpenHarmony ships its own libOpenSLES.so, so the library itself is fine — but
 * FMOD only reports a bare FMOD_RESULT when initialisation fails.  This shim is
 * dropped into the HAP lib dir under the same name (the app lib dir is searched
 * before /system/lib64), forwards everything to the real implementation and
 * logs each call with its result.
 *
 * The SL_IID_* interface ids are data, so they are re-exported as zero-filled
 * pointers defined in assembly (the C headers declare them const, which we
 * cannot rebind at load time) and filled in from the real library in a
 * constructor.  Callers compare pointer identity, so they must be the real
 * values, not copies.
 */
#include <dlfcn.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <hilog/log.h>

#undef LOG_DOMAIN
#undef LOG_TAG
#define LOG_DOMAIN 0x0000
#define LOG_TAG "HstsOpenSL"
#define REAL_PATH "/system/lib64/libOpenSLES.so"

static void *g_real;

static void logf_(const char *fmt, ...)
{
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    OH_LOG_Print(LOG_APP, LOG_INFO, LOG_DOMAIN, LOG_TAG, "%{public}s", buf);
}

/* Writable storage for the re-exported interface ids. */
extern void *SL_IID_ENGINE;
extern void *SL_IID_PLAY;
extern void *SL_IID_RECORD;
extern void *SL_IID_BUFFERQUEUE;
extern void *SL_IID_OH_BUFFERQUEUE;
extern void *SL_IID_VOLUME;
extern void *SL_IID_OUTPUTMIX;
extern void *SL_IID_NULL;
/* Android-only ids that FMOD dlsym()s unconditionally; OHOS has no equivalent,
 * so the queue id maps to SL_IID_BUFFERQUEUE and the "configuration" id maps to
 * SL_IID_NULL (a valid, unsupported-by-players interface). */
extern void *SL_IID_ANDROIDSIMPLEBUFFERQUEUE;
extern void *SL_IID_ANDROIDCONFIGURATION;

__asm__(
    ".data\n"
    ".globl SL_IID_ENGINE\n.align 3\nSL_IID_ENGINE: .quad 0\n"
    ".globl SL_IID_PLAY\n.align 3\nSL_IID_PLAY: .quad 0\n"
    ".globl SL_IID_RECORD\n.align 3\nSL_IID_RECORD: .quad 0\n"
    ".globl SL_IID_BUFFERQUEUE\n.align 3\nSL_IID_BUFFERQUEUE: .quad 0\n"
    ".globl SL_IID_OH_BUFFERQUEUE\n.align 3\nSL_IID_OH_BUFFERQUEUE: .quad 0\n"
    ".globl SL_IID_VOLUME\n.align 3\nSL_IID_VOLUME: .quad 0\n"
    ".globl SL_IID_OUTPUTMIX\n.align 3\nSL_IID_OUTPUTMIX: .quad 0\n"
    ".globl SL_IID_NULL\n.align 3\nSL_IID_NULL: .quad 0\n"
    ".globl SL_IID_ANDROIDSIMPLEBUFFERQUEUE\n.align 3\nSL_IID_ANDROIDSIMPLEBUFFERQUEUE: .quad 0\n"
    ".globl SL_IID_ANDROIDCONFIGURATION\n.align 3\nSL_IID_ANDROIDCONFIGURATION: .quad 0\n");

__attribute__((constructor)) static void shim_init(void)
{
    g_real = dlopen(REAL_PATH, RTLD_NOW | RTLD_GLOBAL);
    logf_("real libOpenSLES=%p (%s)", g_real, g_real ? "ok" : dlerror());
    if (!g_real) return;
    SL_IID_ENGINE = dlsym(g_real, "SL_IID_ENGINE");
    SL_IID_PLAY = dlsym(g_real, "SL_IID_PLAY");
    SL_IID_RECORD = dlsym(g_real, "SL_IID_RECORD");
    SL_IID_BUFFERQUEUE = dlsym(g_real, "SL_IID_BUFFERQUEUE");
    SL_IID_OH_BUFFERQUEUE = dlsym(g_real, "SL_IID_OH_BUFFERQUEUE");
    SL_IID_VOLUME = dlsym(g_real, "SL_IID_VOLUME");
    SL_IID_OUTPUTMIX = dlsym(g_real, "SL_IID_OUTPUTMIX");
    SL_IID_NULL = dlsym(g_real, "SL_IID_NULL");
    SL_IID_ANDROIDSIMPLEBUFFERQUEUE = dlsym(g_real, "SL_IID_BUFFERQUEUE");
    SL_IID_ANDROIDCONFIGURATION = dlsym(g_real, "SL_IID_NULL");
    logf_("iids engine=%p play=%p bq=%p ohbq=%p", SL_IID_ENGINE, SL_IID_PLAY,
          SL_IID_BUFFERQUEUE, SL_IID_OH_BUFFERQUEUE);
}

typedef int32_t SLresult;
typedef void *SLObjectItf;

__attribute__((visibility("default")))
SLresult slCreateEngine(SLObjectItf *pEngine, uint32_t numOptions,
                        const void *pEngineOptions, uint32_t numInterfaces,
                        const void *const *pInterfaceIds, const uint8_t *pInterfaceRequired)
{
    typedef SLresult (*fn_t)(SLObjectItf *, uint32_t, const void *, uint32_t,
                             const void *const *, const uint8_t *);
    fn_t fn = (fn_t)dlsym(g_real, "slCreateEngine");
    if (!fn) {
        logf_("slCreateEngine missing in real lib");
        return -1;
    }
    SLresult r = fn(pEngine, numOptions, pEngineOptions, numInterfaces,
                    pInterfaceIds, pInterfaceRequired);
    logf_("slCreateEngine(opts=%u,ifaces=%u) -> %d", numOptions, numInterfaces, r);
    for (uint32_t i = 0; i < numInterfaces; i++) {
        void *id = (void *)pInterfaceIds[i];
        logf_("  iface[%u]=%p engine=%d play=%d bq=%d ohbq=%d", i, id,
              id == SL_IID_ENGINE, id == SL_IID_PLAY, id == SL_IID_BUFFERQUEUE,
              id == SL_IID_OH_BUFFERQUEUE);
    }
    return r;
}
