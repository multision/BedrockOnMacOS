// Blockintosh Native: Minecraft for iOS follows its window's size.
//
// On iOS the game's screen only changes size when the device rotates, so the engine is told its size once: the view
// controller's -initView passes -width and -height to two of its IMinecraftGame's virtual methods (the rendering size
// and the UI size). Vibrant Visuals draws through MetalKit and follows a window resize anyway, but every other
// graphics mode (Fancy) keeps rendering, and laying out its UI, at the size from launch, boxed or stretched in the
// window. After the game's view lays out at a new size, this calls those two methods with the new size, as -initView
// did; the engine then resets its renderer and lays its UI out again.
//
// The methods are found in -initView itself, not hard-coded, by what they are given: following its registers, a call on
// _minecraftGame through its vtable whose arguments are what -width and -height just returned (vtable slots 0x300 and
// 0x310 in 1.26.71). A version where no such call is found is left alone: it keeps the size and the scale it starts with.
//
// The size -initView gave can be out of date before the first frame: when macOS restores the window of a game that was
// quit normally, the game starts at Mac Catalyst's 77% scale, 1.3 times as many points, and only then does
// BlockintoshNativeScale.mm make it 1:1. So that size is kept, and a first layout at another one is told like any other.
// Missed, the picture still fills the window (its shape is the same) but the pointer is 1.3 times off in it.
//
// The view controller's -width and -height, which the engine also asks for itself, read the screen's size: it can still be
// the old one when the view is laid out, and they give its longer and shorter side, as on a device held sideways, so a
// window taller than wide was drawn sideways. Here they, and -nativeWidth and -nativeHeight, give the view's own size.
//
// On by default; BOM_ENGINE_RESIZE=0 turns it off for comparison.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import <mach/mach.h>
#import "BlockintoshGame.h"
#import "PearRuntime.h"

@interface NSObject (BOMGameSize)   // the game's view controller's
- (int)width;
- (int)height;
- (int)nativeWidth;
- (int)nativeHeight;
@end

static ptrdiff_t gGameOffset;    // the view controller's _minecraftGame (unique_ptr<IMinecraftGame>)
static size_t gSetters[4];       // vtable byte offsets of the methods -initView gives the size to
static int gSetterCount;
BOOL BOMGameKeepsItsLaunchSize;
static int gWidth, gHeight;      // the size the engine was last told
static CGSize gView;             // the game's view as last laid out, in points
static BOOL gPending;

// What a register holds, as far as finding the size setters needs to know.
enum BOMHeld { BOMUnknown, BOMAddress, BOMSelf, BOMGameIvarOffset, BOMGameIvar, BOMGame, BOMTable, BOMSetter,
               BOMWidthSelector, BOMHeightSelector, BOMWidth, BOMHeight };
struct BOMRegister { BOMHeld held; uint64_t value; };   // value: an address, or a setter's vtable offset

/// Reads the game's memory without trusting the address.
template <typename T> static BOOL BOMPeek(uint64_t address, T *value) {
    vm_size_t size = 0;
    return vm_read_overwrite(mach_task_self(), address, sizeof(T), (vm_address_t)value, &size) == KERN_SUCCESS && size == sizeof(T);
}

/// Follows one instruction that isn't a branch.
static void BOMFollow(const uint32_t *at, uint32_t code, BOMRegister *x) {
    uint32_t d = code & 31, n = code >> 5 & 31, m = code >> 16 & 31;
    uint64_t immediate = code >> 10 & 0xfff;
    BOMRegister result = { BOMUnknown, 0 };
    if ((code & 0x9f000000) == 0x90000000) {                                  // adrp xd, page
        int64_t pages = (int64_t)((uint64_t)((code >> 5 & 0x7ffff) << 2 | (code >> 29 & 3)) << 43) >> 43;
        result = { BOMAddress, ((uint64_t)at & ~0xfffULL) + (uint64_t)(pages * 4096) };
    } else if ((code & 0xffc00000) == 0x91000000 && x[n].held == BOMAddress) {   // add xd, xn, #imm
        result = { BOMAddress, x[n].value + immediate };
    } else if ((code & 0xffc00000) == 0x91000000 && !immediate) {               // mov xd, sp and the like
        result = n == 31 ? result : x[n];
    } else if ((code & 0xffe0fc00) == 0x8b000000 && ((x[n].held == BOMSelf && x[m].held == BOMGameIvarOffset) ||
                                                     (x[m].held == BOMSelf && x[n].held == BOMGameIvarOffset))) {
        result.held = BOMGameIvar;                                             // add xd, self, offset
    } else if ((code & 0x7fe0ffe0) == 0x2a0003e0) {                             // mov xd, xm or mov wd, wm
        if (m != 31) result = x[m];
    } else if ((code & 0xffc00000) == 0xb9800000 || (code & 0xffc00000) == 0xb9400000) {   // ldrsw xd or ldr wd, [xn, #imm]
        int32_t offset;
        if (x[n].held == BOMAddress && BOMPeek(x[n].value + immediate * 4, &offset) && offset == gGameOffset)
            result.held = BOMGameIvarOffset;
    } else if ((code & 0xffc00000) == 0xf9400000) {                             // ldr xd, [xn, #imm]
        uint64_t offset = immediate * 8, pointer;
        if (x[n].held == BOMAddress && BOMPeek(x[n].value + offset, &pointer)) {
            if (pointer == (uint64_t)(void *)@selector(width)) result.held = BOMWidthSelector;
            else if (pointer == (uint64_t)(void *)@selector(height)) result.held = BOMHeightSelector;
            else if (pointer == (uint64_t)gGameOffset) result.held = BOMGameIvarOffset;
        } else if (x[n].held == BOMSelf && offset == (uint64_t)gGameOffset) result.held = BOMGame;
        else if (x[n].held == BOMGameIvar && !offset) result.held = BOMGame;
        else if (x[n].held == BOMGame && !offset) result.held = BOMTable;
        else if (x[n].held == BOMTable) result = { BOMSetter, offset };
    } else if ((code & 0xffe0fc00) == 0xf8606800) {                             // ldr xd, [xn, xm]
        if (x[n].held == BOMSelf && x[m].held == BOMGameIvarOffset) result.held = BOMGame;
    } else if ((code & 0x0a000000) == 0x08000000) {                             // any other load or store
        if ((code & 0x3a000000) == 0x28000000) {                               // of a pair: a load writes the second too
            if (code >> 22 & 1 && !(code >> 26 & 1) && (code >> 10 & 31) != 31) x[code >> 10 & 31] = result;
            if (!(code >> 22 & 1)) return;
        } else if ((code & 0x3f000000) == 0x08000000) {                         // exclusive: also a status register
            if (m != 31) x[m] = result;
        } else if ((code & 0x38000000) == 0x38000000 && !(code >> 22 & 3)) return;   // a plain store writes none
        if (code >> 26 & 1) return;                                            // a vector register
    }
    if (d != 31) x[d] = result;
}

/// The methods -initView gives the view controller's width and height to, following it to its first return.
static BOOL BOMFindSizeSetters(IMP initView) {
    const uint32_t *code = (const uint32_t *)(void *)initView;
    BOMRegister x[32] = {};
    x[0].held = BOMSelf;
    gSetterCount = 0;
    for (int i = 0; i < 4096; i++) {
        uint32_t instruction = code[i];
        if (instruction == 0xd65f03c0) break;                                   // ret
        BOOL call = (instruction & 0xfc000000) == 0x94000000, methodCall = (instruction & 0xfffffc1f) == 0xd63f0000;
        if (!call && !methodCall) {
            if ((instruction & 0x1c000000) != 0x14000000) BOMFollow(code + i, instruction, x);   // else a branch
            continue;
        }
        BOMRegister method = methodCall ? x[instruction >> 5 & 31] : BOMRegister{};
        if (method.held == BOMSetter && x[0].held == BOMGame && x[1].held == BOMWidth && x[2].held == BOMHeight) {
            BOOL known = NO;
            for (int index = 0; index < gSetterCount; index++) known = known || gSetters[index] == method.value;
            if (!known && gSetterCount == 4) return NO;   // not a version to guess about
            if (!known) gSetters[gSetterCount++] = method.value;
        }
        if (call) {
            // The compiler's stub for a message loads its selector, and the linker may reach the stub by a branch.
            const uint32_t *target = code + i;
            uint32_t branch = instruction;
            for (int hop = 0; hop < 4 && (branch & 0x7c000000) == 0x14000000; hop++) {
                target += (int32_t)(branch << 6) >> 6;
                if (!BOMPeek((uint64_t)target, &branch)) { branch = 0; break; }
            }
            for (int step = 0; step < 2 && branch; step++) {
                if ((branch & 0x1c000000) == 0x14000000) break;
                if ((branch & 31) != 1) break;   // only x1, the selector
                BOMFollow(target, branch, x);
                if (!BOMPeek((uint64_t)++target, &branch)) break;
            }
        }
        BOMRegister result = {};
        if (x[0].held == BOMSelf && x[1].held == BOMWidthSelector) result.held = BOMWidth;
        if (x[0].held == BOMSelf && x[1].held == BOMHeightSelector) result.held = BOMHeight;
        for (int index = 0; index <= 18; index++) x[index] = {};   // a call keeps only x19 and up
        x[30] = {};
        x[0] = result;
    }
    return gSetterCount > 0;
}

/// Whether a method takes nothing and returns an int, as this version's compiler recorded it.
static BOOL BOMReturnsInt(Class controller, SEL selector) {
    Method method = class_getInstanceMethod(controller, selector);
    if (!method || method_getNumberOfArguments(method) != 2) return NO;
    char type[8] = {};
    method_getReturnType(method, type, sizeof type);
    return !strcmp(type, @encode(int)) || !strcmp(type, @encode(unsigned));
}

static int BOMIntMessage(id target, SEL selector) {
    return ((int (*)(id, SEL))objc_msgSend)(target, selector);
}

/// Makes one of the view controller's size methods give the view's width or height, at the scale it uses itself.
static void BOMGiveViewSize(Class controller, SEL side, SEL longerSide, BOOL wide) {
    Method method = class_getInstanceMethod(controller, side), longerMethod = class_getInstanceMethod(controller, longerSide);
    if (!method || !longerMethod || !BOMReturnsInt(controller, side) || !BOMReturnsInt(controller, longerSide)) return;
    IMP original = method_getImplementation(method);
    static NSMutableDictionary *longerSides;   // the game's own, before they are replaced here
    if (!longerSides) longerSides = [NSMutableDictionary dictionary];
    NSString *name = NSStringFromSelector(longerSide);
    if (!longerSides[name]) longerSides[name] = [NSValue valueWithPointer:(void *)method_getImplementation(longerMethod)];
    int (*longer)(id, SEL) = (int (*)(id, SEL))[longerSides[name] pointerValue];
    method_setImplementation(method, imp_implementationWithBlock(^int(id self) {
        CGSize view = gView, screen = UIScreen.mainScreen.bounds.size;
        CGFloat points = MAX(screen.width, screen.height);
        if (view.width <= 0 || view.height <= 0 || points <= 0) return ((int (*)(id, SEL))original)(self, side);
        CGFloat scale = round(longer(self, longerSide) / points * 100) / 100;
        return (int)((wide ? view.width : view.height) * scale);
    }));
}

/// Tells the engine the view controller's current size, if it changed.
static void BOMApplySize(UIViewController *controller) {
    void *game = *(void **)((char *)(__bridge void *)controller + gGameOffset);
    if (!game) return;   // the game isn't created yet: -initView tells it
    int width = BOMIntMessage(controller, @selector(width)), height = BOMIntMessage(controller, @selector(height));
    if (width <= 0 || height <= 0) return;
    if (!gWidth) return;   // -initView hasn't told the engine a size yet
    if (width == gWidth && height == gHeight) return;
    void **table = *(void ***)game;
    for (int index = 0; index < gSetterCount; index++)
        ((void (*)(void *, int, int))table[gSetters[index] / sizeof(void *)])(game, width, height);
    static BOOL told;   // the first is worth a line in every log: it is usually the launch's own correction
    if (!told || getenv("BOM_DIAGNOSTICS"))
        PearLog(@"[Blockintosh][resize] told the game its size: %dx%d (was %dx%d)", width, height, gWidth, gHeight);
    told = YES;
    gWidth = width; gHeight = height;
}

/// Looks at the size once per run-loop pass: a drag lays the view out many times.
static void BOMApplySizeSoon(UIViewController *controller) {
    if (gPending) return;
    gPending = YES;
    __weak UIViewController *weakController = controller;
    dispatch_async(dispatch_get_main_queue(), ^{
        gPending = NO;
        UIViewController *strongController = weakController;
        if (strongController) BOMApplySize(strongController);
    });
}

__attribute__((constructor)) static void BOMEngineResizeInit(void) {
    const char *setting = getenv("BOM_ENGINE_RESIZE");
    if (setting && strcmp(setting, "0") == 0) return;
    Class controller = BOMGameControllerClass();
    Ivar game = controller ? class_getInstanceVariable(controller, "_minecraftGame") : NULL;
    Method initView = controller ? class_getInstanceMethod(controller, NSSelectorFromString(@"initView")) : NULL;
    Method layout = controller ? class_getInstanceMethod(controller, @selector(viewDidLayoutSubviews)) : NULL;
    BOOL known = game && initView && layout && method_getNumberOfArguments(initView) == 2 &&
                 BOMReturnsInt(controller, @selector(width)) && BOMReturnsInt(controller, @selector(height));
    if (known) gGameOffset = ivar_getOffset(game);
    if (!known || !BOMFindSizeSetters(method_getImplementation(initView))) {
        BOMGameKeepsItsLaunchSize = YES;
        PearLog(@"[Blockintosh][resize] this Minecraft sets its size in a way this module doesn't know (%s): it keeps the size it "
                @"starts with", known ? "no size setters" : controller ? "another view controller" : "no view controller");
        return;
    }
    IMP original = method_getImplementation(layout);
    BOMGiveViewSize(controller, @selector(width), @selector(width), YES);
    BOMGiveViewSize(controller, @selector(height), @selector(width), NO);
    BOMGiveViewSize(controller, @selector(nativeWidth), @selector(nativeWidth), YES);
    BOMGiveViewSize(controller, @selector(nativeHeight), @selector(nativeWidth), NO);
    method_setImplementation(layout, imp_implementationWithBlock(^(UIViewController *self) {
        gView = self.view.bounds.size;
        ((void (*)(id, SEL))original)(self, @selector(viewDidLayoutSubviews));
        BOMApplySizeSoon(self);
    }));
    IMP originalInit = method_getImplementation(initView);
    method_setImplementation(initView, imp_implementationWithBlock(^BOOL(UIViewController *self) {
        BOOL result = ((BOOL (*)(id, SEL))originalInit)(self, NSSelectorFromString(@"initView"));
        // After it: -initView is also what gives -width and -height the display's scale.
        gWidth = BOMIntMessage(self, @selector(width)); gHeight = BOMIntMessage(self, @selector(height));
        BOMApplySizeSoon(self);
        return result;
    }));
    NSMutableArray *slots = [NSMutableArray array];
    for (int index = 0; index < gSetterCount; index++) [slots addObject:[NSString stringWithFormat:@"+%#zx", gSetters[index]]];
    PearLog(@"[Blockintosh][resize] the game follows window resizes (size setters at vtable %@)", [slots componentsJoinedByString:@", "]);
}
