// Blockintosh Native: let Minecraft for iOS quit.
//
// When the game exits on macOS (Cmd+Q, a quit request from the launcher, SIGTERM), exit() runs its static
// destructors; one locks a mutex that is already destroyed ("mutex lock failed: Invalid argument"), the uncaught
// exception reaches the game's crash handler, and that handler loops through std::terminate and abort forever, so
// the process never ends. By the time exit() is called the game has already done its own quitting (the app
// delegate's termination, its saves), so this replaces exit() with flushing standard I/O and _exit(): the process
// ends with the same status and skips only those destructors.
//
// Before that, UIKit waits for the app's background tasks to end, for up to 35 seconds. PearRuntime replaces the public
// methods that begin and end them with ones that do nothing, but UIKit begins its own through a private method and ends
// them through the public one: they never ended, and every quit took the 35 seconds with the window already gone. This
// puts UIKit's own methods back, so a quit waits for the game's real tasks (its saves) and no longer.
//
// From inside a world the game then waits for itself. In the background it saves the world and pauses its server's
// thread; its -applicationWillTerminate: waits for that thread to end, which a paused one doesn't, until UIKit's watchdog
// calls exit() 4.9 seconds later. This ends the process as the watchdog would, once the server's and the database's
// threads have been idle and no file of the worlds has changed for a second. When it can't tell, the watchdog does it.
//
// On by default; BOM_STUCK_QUIT=0 leaves that to the watchdog, BOM_CLEAN_EXIT=0 keeps the system exit() and BOM_BACKGROUND_TASKS=0 PearRuntime's methods, for comparison.
//
// With BOM_DIAGNOSTICS=1 it first logs the status and who called exit(), and the game's own crash handlers (Sentry's
// Mach exception ports and signal handlers) aren't installed: they end the process without a trace, and without them
// macOS writes its usual crash report to ~/Library/Logs/DiagnosticReports. It also logs _exit(), and the signals that end
// a process without a crash report (SIGPIPE and the like), with the stack they arrived on, before they end it.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <execinfo.h>
#include <fcntl.h>
#include <fts.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <atomic>
#include <string>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#import "PearRuntime.h"

static bool BOMDiagnosing(void) {
    const char *setting = getenv("BOM_DIAGNOSTICS");
    return setting && strcmp(setting, "0") != 0;
}

static bool BOMCrashSignal(int number) {
    return number == SIGSEGV || number == SIGBUS || number == SIGILL || number == SIGTRAP || number == SIGABRT ||
           number == SIGFPE || number == SIGSYS;
}

static int BOMSigaction(int number, const struct sigaction *action, struct sigaction *old) {
    // Reading the current handler, and putting the default back, stay as they are.
    if (action && BOMCrashSignal(number) && action->sa_handler != SIG_DFL && BOMDiagnosing()) {
        PearLog(@"[Blockintosh][diag] left signal %d to macOS", number);
        return sigaction(number, NULL, old);
    }
    return sigaction(number, action, old);
}

static kern_return_t BOMSetExceptionPorts(task_t task, exception_mask_t mask, mach_port_t port, exception_behavior_t behavior,
                                          thread_state_flavor_t flavor) {
    if (task == mach_task_self() && port != MACH_PORT_NULL && BOMDiagnosing()) {
        PearLog(@"[Blockintosh][diag] left exceptions 0x%x to macOS", mask);
        return KERN_SUCCESS;
    }
    return task_set_exception_ports(task, mask, port, behavior, flavor);
}

__attribute__((noreturn)) static void BOMCleanExit(int status) {
    const char *setting = getenv("BOM_CLEAN_EXIT");
    // exit() called from inside this library is the system's own: interposing does not apply to the interposer.
    if (setting && strcmp(setting, "0") == 0) exit(status);
    if (BOMDiagnosing()) PearLog(@"[Blockintosh][diag] exit(%d) called from:\n%@", status,
                                 [NSThread.callStackSymbols componentsJoinedByString:@"\n"]);
    fflush(NULL);
    _exit(status);
}

__attribute__((noreturn)) static void BOMDirectExit(int status) {
    if (BOMDiagnosing()) PearLog(@"[Blockintosh][diag] _exit(%d) called from:\n%@", status,
                                 [NSThread.callStackSymbols componentsJoinedByString:@"\n"]);
    _exit(status);
}

static int gSignalLog = -1;
static const int kQuietSignals[] = {SIGHUP, SIGINT, SIGPIPE, SIGALRM, SIGTERM, SIGXCPU, SIGXFSZ, SIGVTALRM, SIGPROF, SIGUSR1, SIGUSR2};

/// Only async-signal-safe calls here. Then the signal does what it would have done.
static void BOMQuietSignal(int number, siginfo_t *info, __unused void *context) {
    char line[96];
    int length = snprintf(line, sizeof line, "[Blockintosh][diag] signal %d from pid %d, on this stack:\n", number, info ? info->si_pid : 0);
    write(gSignalLog, line, (size_t)length);
    void *frames[64];
    backtrace_symbols_fd(frames, backtrace(frames, 64), gSignalLog);
    signal(number, SIG_DFL);
    raise(number);
}

__attribute__((constructor)) static void BOMWatchSignals(void) {
    if (!BOMDiagnosing()) return;
    void *warm[4];
    backtrace(warm, 4);   // its first call loads a library, which a signal handler can't
    // After the game has set its own: only signals nothing handles are watched.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 4 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        const char *path = getenv("PEAR_LOG_FILE");
        gSignalLog = path ? open(path, O_WRONLY | O_APPEND | O_CREAT, 0644) : STDERR_FILENO;
        NSMutableArray *watched = [NSMutableArray array];
        for (size_t index = 0; index < sizeof kQuietSignals / sizeof *kQuietSignals; index++) {
            struct sigaction current;
            if (sigaction(kQuietSignals[index], NULL, &current) || current.sa_handler != SIG_DFL) continue;
            struct sigaction action = {};
            action.sa_sigaction = BOMQuietSignal;
            action.sa_flags = SA_SIGINFO;
            sigaction(kQuietSignals[index], &action, NULL);
            [watched addObject:@(kQuietSignals[index])];
        }
        PearLog(@"[Blockintosh][diag] signals that would end the game silently: %@", [watched componentsJoinedByString:@" "]);
    });
}

__attribute__((used)) static struct {
    const void *replacement;
    const void *replacee;
} kBOMInterposeExit[] __attribute__((section("__DATA,__interpose"))) = {
    {(const void *)(uintptr_t)&BOMCleanExit, (const void *)(uintptr_t)&exit},
    {(const void *)(uintptr_t)&BOMDirectExit, (const void *)(uintptr_t)&_exit},
    {(const void *)(uintptr_t)&BOMSigaction, (const void *)(uintptr_t)&sigaction},
    {(const void *)(uintptr_t)&BOMSetExceptionPorts, (const void *)(uintptr_t)&task_set_exception_ports},
};

#pragma mark Background tasks

static const int kTaskMethods = 3;
static SEL gTaskSelectors[kTaskMethods];
static IMP gTaskMethods[kTaskMethods];

static void BOMRestoreBackgroundTasks(void) {
    for (int index = 0; index < kTaskMethods; index++) {
        Method method = class_getInstanceMethod(UIApplication.class, gTaskSelectors[index]);
        if (method && gTaskMethods[index]) method_setImplementation(method, gTaskMethods[index]);
    }
}

/// Runs before PearRuntime's own constructors: this library's objects are linked in name order, blockintosh first.
__attribute__((constructor)) static void BOMKeepBackgroundTasks(void) {
    const char *setting = getenv("BOM_BACKGROUND_TASKS");
    if (setting && strcmp(setting, "0") == 0) return;
    gTaskSelectors[0] = @selector(beginBackgroundTaskWithExpirationHandler:);
    gTaskSelectors[1] = @selector(beginBackgroundTaskWithName:expirationHandler:);
    gTaskSelectors[2] = @selector(endBackgroundTask:);
    for (int index = 0; index < kTaskMethods; index++) {
        gTaskMethods[index] = class_getMethodImplementation(UIApplication.class, gTaskSelectors[index]);
        // A method from anywhere but UIKit is already a replacement: leave them all as they are.
        Dl_info image;
        if (!dladdr((const void *)gTaskMethods[index], &image) || !strstr(image.dli_fname, "/UIKitCore")) {
            PearLog(@"[Blockintosh][exit] UIKit's background tasks were already replaced");
            return;
        }
    }
    // PearRuntime replaces them as it loads, and again 2, 4 and 6 seconds later.
    dispatch_async(dispatch_get_main_queue(), ^{ BOMRestoreBackgroundTasks(); });
    for (int again = 1; again <= 3; again++)
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (again * 2000 + 100) * NSEC_PER_MSEC), dispatch_get_main_queue(),
                       ^{ BOMRestoreBackgroundTasks(); });
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:nil
                                                usingBlock:^(__unused NSNotification *note) { BOMRestoreBackgroundTasks(); }];
}

#pragma mark A quit that waits for the paused server

static const int kQuietTenths = 10;   // how long nothing may happen, in tenths of a second

/// The processor time the threads that save worlds have used, in nanoseconds; -1 without a server's thread.
static int64_t BOMSavingTime(void) {
    thread_act_array_t threads = NULL;
    mach_msg_type_number_t count = 0;
    if (task_threads(mach_task_self(), &threads, &count) != KERN_SUCCESS) return -1;
    int64_t time = 0;
    BOOL server = NO, known = YES;
    for (mach_msg_type_number_t index = 0; index < count; index++) {
        thread_extended_info_data_t info;
        mach_msg_type_number_t size = THREAD_EXTENDED_INFO_COUNT;
        if (thread_info(threads[index], THREAD_EXTENDED_INFO, (thread_info_t)&info, &size) == KERN_SUCCESS) {
            BOOL isServer = strncmp(info.pth_name, "MC_SERVER", 9) == 0;
            if (isServer || strncmp(info.pth_name, "LevelDB", 7) == 0 || strncmp(info.pth_name, "IO Thread", 9) == 0) {
                time += info.pth_user_time + info.pth_system_time;
                if (info.pth_run_state != TH_STATE_WAITING) known = NO;   // at work, or in a disk write
            }
            server = server || isServer;
        }
        mach_port_deallocate(mach_task_self(), threads[index]);
    }
    vm_deallocate(mach_task_self(), (vm_address_t)threads, count * sizeof *threads);
    return server ? (known ? time : -2) : -1;
}

/// A number that changes when any file in a folder is written, made, renamed or removed; 0 when it can't be read.
static uint64_t BOMFolderState(const char *folder) {
    char *paths[] = {(char *)folder, NULL};
    FTS *walk = fts_open(paths, FTS_PHYSICAL | FTS_NOCHDIR, NULL);
    if (!walk) return 0;
    uint64_t state = 1469598103934665603ULL;
    BOOL read = NO;
    auto mix = [&](uint64_t value) { state = (state ^ value) * 1099511628211ULL; };
    while (FTSENT *entry = fts_read(walk)) {
        if (entry->fts_info == FTS_ERR || entry->fts_info == FTS_DNR || entry->fts_info == FTS_NS) { read = NO; break; }
        if (entry->fts_info == FTS_DP) continue;
        read = YES;
        mix(entry->fts_statp->st_ino);
        mix((uint64_t)entry->fts_statp->st_size);
        mix((uint64_t)entry->fts_statp->st_mtimespec.tv_sec * 1000000000ULL + (uint64_t)entry->fts_statp->st_mtimespec.tv_nsec);
    }
    fts_close(walk);
    return read ? state : 0;
}

/// Follows a termination until nothing has happened for long enough. False when it can't tell.
static BOOL BOMWaitUntilSaved(const char *worlds, std::atomic<bool> *ended) {
    uint64_t files = BOMFolderState(worlds);
    int64_t time = BOMSavingTime();
    for (int quiet = 0; quiet < kQuietTenths;) {
        usleep(100000);
        if (*ended) return NO;
        uint64_t newFiles = BOMFolderState(worlds);
        int64_t newTime = BOMSavingTime();
        if (!newFiles || newTime == -1) return NO;   // no worlds folder, or a version without such a thread
        // A thread that waits with a timeout uses a little time to look.
        BOOL idle = newFiles == files && time >= 0 && newTime >= 0 && newTime - time < 2000000;
        quiet = idle ? quiet + 1 : 0;
        files = newFiles; time = newTime;
    }
    return !*ended;
}

static std::atomic<bool> gTerminated;   // the game's own termination has ended

__attribute__((constructor)) static void BOMEndStuckQuits(void) {
    const char *setting = getenv("BOM_STUCK_QUIT");
    if (setting && strcmp(setting, "0") == 0) return;
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidFinishLaunchingNotification object:nil queue:nil
                                                usingBlock:^(__unused NSNotification *note) {
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            Class cls = [UIApplication.sharedApplication.delegate class];
            SEL terminate = @selector(applicationWillTerminate:);
            Method method = cls ? class_getInstanceMethod(cls, terminate) : NULL;
            if (!method) return;
            IMP original = method_getImplementation(method);
            method_setImplementation(method, imp_implementationWithBlock(^(id self, UIApplication *application) {
                static std::string worlds;
                worlds = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents/games/com.mojang/minecraftWorlds"].fileSystemRepresentation;
                // A thread of its own: the main one is what waits.
                pthread_t thread;
                pthread_create(&thread, NULL, [](void *) -> void * {
                    if (!BOMWaitUntilSaved(worlds.c_str(), &gTerminated)) return NULL;
                    PearLog(@"[Blockintosh][exit] the game saved and then waited for its paused server: ending it");
                    BOMCleanExit(0);
                }, NULL);
                ((void (*)(id, SEL, UIApplication *))original)(self, terminate, application);
                gTerminated = true;
            }));
        });
    }];
}
