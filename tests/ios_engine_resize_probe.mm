// Runs native/ios_runtime/BlockintoshEngineResize.mm's search for the size setters over -initView's instructions, as
// different versions' compilers could write them (tests/test_ios_input.py).
#include "../native/ios_runtime/BlockintoshEngineResize.mm"
#include <string>

extern "C" void PearLog(__unused NSString *format, ...) {}

static int gFailures;
#define CHECK(condition) do { if (!(condition)) { gFailures++; printf("line %d: %s\n", __LINE__, #condition); } } while (0)

// What the game's code reads: an ivar's offset and two selectors, on a page of their own.
struct Page { int32_t offset, pad; SEL width, height, other; };
alignas(16384) static Page gPage;
alignas(16384) static uint32_t gCode[4096];
static int gAt;

static void put(std::initializer_list<uint32_t> code) { for (uint32_t word : code) gCode[gAt++] = word; }
static void page(int into) {   // adrp x<into>, gPage
    int64_t pages = ((int64_t)&gPage >> 12) - ((int64_t)&gCode[gAt] >> 12);
    put({ 0x90000000 | (uint32_t)(pages & 3) << 29 | (uint32_t)(pages >> 2 & 0x7ffff) << 5 | (uint32_t)into });
}
static void load(int into, int from, size_t offset) { put({ 0xf9400000 | (uint32_t)(offset / 8) << 10 | (uint32_t)from << 5 | (uint32_t)into }); }
static void move(int into, int from) { put({ 0xaa0003e0 | (uint32_t)from << 16 | (uint32_t)into }); }
static void call(int method) { put({ 0xd63f0000 | (uint32_t)method << 5 }); }
static void bl(int target) { put({ 0x94000000 | ((uint32_t)(target - gAt) & 0x3ffffff) }); }

enum { Width = 2000, Height = 2010, Other = 2020, Send = 2030, FarWidth = 2040 };   // where the message stubs are

static void begin(void) {
    static const size_t selectors[] = { offsetof(Page, width), offsetof(Page, height), offsetof(Page, other) };
    for (int stub = 0; stub < 3; stub++) { gAt = Width + stub * 10; page(1); load(1, 1, selectors[stub]); put({ 0xd61f0200 }); }
    gAt = Send; put({ 0xd61f0200 });
    gAt = FarWidth; put({ 0x14000000 | ((uint32_t)(Width - FarWidth) & 0x3ffffff) });   // the linker's way to a far stub
    gAt = 0;
    move(19, 0);                                   // self
    page(8); put({ 0xb9800000 | 8 << 5 | 22 });     // ldrsw x22, [x8]: the ivar's offset
}
static void game(void) { put({ 0xf8766a74 }); }    // ldr x20, [x19, x22]
static void ask(int stub) { move(0, 19); bl(stub); }
/// x20's setter at `slot`, given x21 and x2.
static void set(size_t slot) { load(8, 20, 0); load(8, 8, slot); move(0, 20); move(1, 21); call(8); }
static void pair(size_t slot) { game(); ask(Width); move(21, 0); ask(Height); move(2, 0); set(slot); }
static BOOL find(void) { put({ 0x52800020, 0xd65f03c0 }); return BOMFindSizeSetters((IMP)(void *)gCode); }
static BOOL found(std::initializer_list<size_t> slots) {
    if (!find() || gSetterCount != (int)slots.size()) return NO;
    int index = 0;
    for (size_t slot : slots) if (gSetters[index++] != slot) return NO;
    return YES;
}

// A version whose view controller has another name, with the subclass the game has, and a class that isn't one.
@interface RenamedGame : UIViewController @end
@implementation RenamedGame
- (BOOL)initView { return YES; }
- (int)width { return 1; }
@end
@interface RenamedGameChild : RenamedGame @end
@implementation RenamedGameChild @end
@interface NotAController : NSObject @end
@implementation NotAController
- (BOOL)initView { return YES; }
- (int)width { return 1; }
@end

int main(void) {
    CHECK(BOMGameControllerClass() == RenamedGame.class);
    gPage = { 0x7c0, 0, @selector(width), @selector(height), @selector(description) };
    gGameOffset = 0x7c0;

    // As in 1.26.71, after another of the game's methods; then slots that moved, and one method or three.
    begin(); game(); set(0x18); pair(0x300); pair(0x310); CHECK(found({ 0x300, 0x310 }));
    begin(); pair(0x2f8); pair(0x340); CHECK(found({ 0x2f8, 0x340 }));
    begin(); pair(0x300); CHECK(found({ 0x300 }));
    begin(); pair(0x300); pair(0x310); pair(0x320); CHECK(found({ 0x300, 0x310, 0x320 }));
    // The stub reached by a branch, and the method loaded before the arguments are in place.
    begin(); game(); ask(FarWidth); move(21, 0); ask(Height); load(9, 20, 0); load(9, 9, 0x308); put({ 0x2a1503e1, 0x2a0003e2 }); move(0, 20); call(9);
    CHECK(found({ 0x308 }));
    // An older compiler: the selector loaded in place and one objc_msgSend, the ivar at a fixed offset.
    begin(); page(23); load(20, 19, 0x7c0); load(1, 23, offsetof(Page, width)); ask(Send); move(21, 0);
    load(1, 23, offsetof(Page, height)); ask(Send); move(2, 0); set(0x300); CHECK(found({ 0x300 }));

    // None of these are the setters: another object's method, other arguments, the two the wrong way round, a height
    // changed on the way, and a method loaded before a call that doesn't keep it.
    begin(); put({ 0xf8776a74 }); ask(Width); move(21, 0); ask(Height); move(2, 0); set(0x300); CHECK(!find());
    begin(); game(); ask(Other); move(21, 0); ask(Height); move(2, 0); set(0x300); CHECK(!find());
    begin(); game(); ask(Height); move(21, 0); ask(Width); move(2, 0); set(0x300); CHECK(!find());
    begin(); game(); ask(Width); move(21, 0); ask(Height); put({ 0x0b000002 }); set(0x300); CHECK(!find());
    begin(); game(); load(8, 20, 0); load(8, 8, 0x300); ask(Width); move(21, 0); ask(Height); move(2, 0); move(0, 20); move(1, 21); call(8);
    CHECK(!find());
    begin(); game(); set(0x300); CHECK(!find());
    begin(); for (int slot = 0; slot < 5; slot++) pair(0x300 + slot * 8); CHECK(!find());
    printf("%s\n", gFailures ? "FAILED" : "passed");
    return gFailures != 0;
}
