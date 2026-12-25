// Runs native/ios_runtime/BlockintoshCleanExit.mm's wait for the game's saves, with threads that stand in for the game's
// (tests/test_ios_input.py).
#include "../native/ios_runtime/BlockintoshCleanExit.mm"
#include <chrono>
#include <thread>

extern "C" void PearLog(__unused NSString *format, ...) {}

static int gFailures;
#define CHECK(condition) do { if (!(condition)) { gFailures++; printf("line %d: %s\n", __LINE__, #condition); } } while (0)

static double seconds(BOOL *saved, const char *worlds, std::atomic<bool> *ended) {
    auto start = std::chrono::steady_clock::now();
    *saved = BOMWaitUntilSaved(worlds, ended);
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

int main(void) {
    NSString *folder = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSString *database = [folder stringByAppendingPathComponent:@"world/db"];
    [NSFileManager.defaultManager createDirectoryAtPath:database withIntermediateDirectories:YES attributes:nil error:nil];
    std::string worlds = folder.fileSystemRepresentation, log = std::string(database.fileSystemRepresentation) + "/000001.log";
    std::atomic<bool> ended{false};
    BOOL saved;

    // Without a server's thread it can't tell, and leaves the quit alone.
    seconds(&saved, worlds.c_str(), &ended);
    CHECK(!saved);

    enum { Paused, Busy, Writing, Leave };
    static std::atomic<int> work{Paused};
    std::thread server([] { pthread_setname_np("MC_SERVER"); while (work != Leave) { if (work != Busy) usleep(20000); } });
    std::thread disk([&] {
        while (work != Leave) {
            if (work == Writing) { FILE *file = fopen(log.c_str(), "a"); fputs("x", file); fclose(file); }
            usleep(300000);
        }
    });
    usleep(100000);

    // Paused, with nothing written: after a second.
    double took = seconds(&saved, worlds.c_str(), &ended);
    CHECK(saved && took > 0.9 && took < 2.5);
    // While the server works, or a file grows now and then, it waits; a second after the last of it, it goes on.
    for (int kind : { Busy, Writing }) {
        work = kind;
        std::thread stop([] { usleep(2500000); work = Paused; });
        took = seconds(&saved, worlds.c_str(), &ended);
        stop.join();
        CHECK(saved && took > 3.0 && took < 5.0);
    }
    // The worlds can't be read, or the game's termination ended by itself.
    seconds(&saved, (worlds + "/missing").c_str(), &ended);
    CHECK(!saved);
    ended = true;
    seconds(&saved, worlds.c_str(), &ended);
    CHECK(!saved);

    work = Leave;
    server.join(); disk.join();
    [NSFileManager.defaultManager removeItemAtPath:folder error:nil];
    printf("%s\n", gFailures ? "FAILED" : "passed");
    fflush(stdout);
    return gFailures != 0;
}
