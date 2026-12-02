// OpenHarmony app-sandbox compatibility shim for the NativeAOT payload.
//
// Linked into every AOT .so with -Wl,--wrap=syscall,--wrap=abort (see
// scripts/clang-shims/clang). Three device-verified facts drove this file:
//
// 1. seccomp. The OHOS sandbox traps get_mempolicy(2) and membarrier(2) with
//    SIGSYS. NativeAOT's GC probes both during initialization; an unhandled
//    trap kills the process before any managed code runs. get_mempolicy is
//    answered ENOSYS (the GC's NUMASupportInitialize treats that as "no NUMA"
//    and skips the /sys/devices/system/node scan, which the sandbox denies).
//    membarrier/mbind/set_mempolicy/move_pages succeed as no-ops: the device is
//    single-node UMA and arm64 memory ordering does not depend on them.
//
// 2. GC virtual reservation. The region GC reserves max(256 GB,
//    2*physical_mem) of virtual address space at startup. The OHOS sandbox
//    rejects that mmap with ENOMEM. The host sets DOTNET_GCHeapHardLimit /
//    DOTNET_GCRegionRange (hex, no 0x prefix) before the first managed call;
//    this file only has to keep the probes from trapping.
//
// 3. Fail-fast diagnostics. --wrap=abort dumps the real caller chain to
//    stderr (redirected to <files>/stderr.log by libentry). musl's signal
//    trampoline is not unwindable, so a plain x29 walk is used; NativeAOT
//    keeps frame pointers on arm64.
//
// Unrelated syscalls are forwarded to the real libc entry point.

#include <dlfcn.h>
#include <errno.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

extern "C" long __real_syscall(long n, ...);
extern "C" void __real_abort(void);

static void shim_log(long nr) {
    static int logged = 0;
    if (logged >= 64) {
        return;
    }
    logged++;
    char buf[96];
    int n = snprintf(buf, sizeof(buf), "[syscall-shim] emulated syscall %ld\n", nr);
    if (n > 0) {
        ssize_t w = write(2, buf, (size_t)n);
        (void)w;
    }
}

extern "C" long __wrap_syscall(long n, ...) {
    va_list ap;
    va_start(ap, n);
    long a = va_arg(ap, long);
    long b = va_arg(ap, long);
    long c = va_arg(ap, long);
    long d = va_arg(ap, long);
    long e = va_arg(ap, long);
    long f = va_arg(ap, long);
    va_end(ap);

    switch (n) {
    case SYS_get_mempolicy:
        // NUMASupportInitialize: ENOSYS => skip sysfs, treat as no NUMA.
        shim_log(n);
        errno = ENOSYS;
        return -1;
    case SYS_set_mempolicy:
    case SYS_mbind:
    case SYS_move_pages:
    case SYS_membarrier:
        shim_log(n);
        return 0;
    default:
        break;
    }
    return __real_syscall(n, a, b, c, d, e, f);
}

extern "C" void __wrap_abort(void) {
    uintptr_t fp = reinterpret_cast<uintptr_t>(__builtin_frame_address(0));
    dprintf(2, "[abort-shim] abort() called, fp=%p\n", reinterpret_cast<void *>(fp));
    for (int i = 0; i < 40; i++) {
        if (fp < 0x1000 || (fp & 7) != 0) {
            break;
        }
        const uintptr_t *rec = reinterpret_cast<const uintptr_t *>(fp);
        uintptr_t next = rec[0];
        uintptr_t lr = rec[1];
        if (lr == 0) {
            break;
        }
        Dl_info info{};
        if (dladdr(reinterpret_cast<void *>(lr), &info) && info.dli_fname) {
            const char *base = strrchr(info.dli_fname, '/');
            base = base ? base + 1 : info.dli_fname;
            unsigned long off = static_cast<unsigned long>(lr) -
                                reinterpret_cast<unsigned long>(info.dli_fbase);
            dprintf(2, "  #%02d %s+0x%lx\n", i, base, off);
        } else {
            dprintf(2, "  #%02d 0x%lx (no module)\n", i,
                    static_cast<unsigned long>(lr));
        }
        if (next <= fp) {
            break;
        }
        fp = next;
    }
    __real_abort();
}
