// Blockintosh Native: Minecraft for iOS's keyboard and mouse on a Mac.
//
// The game reads the keyboard and mouse through the GameController framework (GCKeyboard, GCMouse), not through
// UIKit's key presses. On the Mac every key press also travels the UIKit responder chain, finds no one to handle it
// and returns to AppKit, which beeps, and which leaves full screen on Esc. In the game's window this marks every key
// press as handled, so nothing beeps and Esc stays in the game. Text fields come first in the responder chain and
// still get their keys, and menu shortcuts (Cmd+Q) are AppKit's before any of this.
//
// The game asks to lock the pointer in play (-prefersPointerLocked), which Mac Catalyst doesn't grant in a window.
// While the game asks for it and its window is the key window of the active app, this hides the cursor, holds it in
// the middle of the game's window and detaches it from the mouse; the game keeps reading the mouse's movement from
// GCMouse. It lets go as soon as the game stops asking (a menu, the inventory, Esc) or the window loses focus. Every key
// and click checks again right after the game has handled it, so opening the inventory frees the cursor at once.
// Some trackpads and mice move the cursor without GCMouse reporting them, and with the cursor held the camera would stand
// still. While GCMouse is silent, the game's own movement handler gets AppKit's movement instead (after PearRuntime's
// virtual gamepad, modules/input/VirtualGamepadShim.mm, MIT).
//
// The game marks its buttons as pointer regions (-pointerInteraction:regionForRequest:defaultRegion:) without a pointer
// style, so UIKit gives them its automatic effect, which on the Mac snaps the cursor onto each button like an iPad's.
// This gives the game's view controller a style for its regions: the plain system pointer, which doesn't snap.
//
// The game takes the scroll wheel from the x value of GCMouse's scroll input and ignores y. A Mac's vertical scrolling is
// on y, so the game saw every scroll as none. Its scroll handler is kept here and called with whole notches made from
// AppKit's scroll events instead, which follow the player's scroll direction setting and tell a wheel from a trackpad.
//
// The chat and command keys open the chat screen with its text box selected but not being typed in, as on an iPad, where
// that would bring up the on-screen keyboard. Enter starts typing in a selected text box, so once the chat key is up
// and the game has left play for the chat screen, this gives the game's own key handler an Enter.
//
// The game recalls sent messages with Up and Down only while the chat's text box is selected, not while it is being typed
// in, where the player now always is. In the chat, an arrow leaves typing as Esc does and then reaches the game.
//
// Left and Right do nothing in the game's text boxes: the game draws the caret of a UITextView it keeps without a size,
// where UIKit doesn't move it for an arrow. This moves it, and the game follows.
//
// A newer Minecraft may do any of this differently. Scrolls are given on x and y, so a game that reads y scrolls too.
// The chat's parts check that each key they send did what they need, and after a few misses in a row turn themselves
// off until the next launch and say so in the log: the game is then as it would be without them.
//
// On by default; BOM_QUIET_KEYS=0, BOM_POINTER_LOCK=0, BOM_SYSTEM_POINTER=0, BOM_SCROLL=0 and BOM_CHAT_FOCUS=0 turn the
// five parts off.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <GameController/GameController.h>
#import <dlfcn.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import "BlockintoshGame.h"
#import "PearRuntime.h"

static BOOL BOMIsGameWindow(UIWindow *window) {
    Class controller = BOMGameControllerClass();
    return controller && [window.rootViewController isKindOfClass:controller];
}

#pragma mark Keys

static void BOMQuietKeys(void) {
    for (NSString *name in @[ @"pressesBegan:withEvent:", @"pressesChanged:withEvent:", @"pressesEnded:withEvent:",
                              @"pressesCancelled:withEvent:" ]) {
        SEL selector = NSSelectorFromString(name);
        Method method = class_getInstanceMethod(UIWindow.class, selector);
        if (!method) continue;
        // UIWindow inherits these from UIResponder: add them to UIWindow alone, so every other responder keeps UIKit's.
        IMP original = method_getImplementation(method);
        IMP replacement = imp_implementationWithBlock(^(id self, NSSet *presses, UIPressesEvent *event) {
            if ([self isKindOfClass:UIWindow.class] && BOMIsGameWindow(self)) return;   // handled: the game reads GCKeyboard
            ((void (*)(id, SEL, NSSet *, UIPressesEvent *))original)(self, selector, presses, event);
        });
        if (!class_addMethod(UIWindow.class, selector, replacement, method_getTypeEncoding(method)))
            method_setImplementation(method, replacement);
    }
}

#pragma mark Pointer lock

typedef CGError (*BOMAssociate)(boolean_t);
typedef CGError (*BOMWarp)(CGPoint);
static BOMAssociate gAssociate;
static BOMWarp gWarp;
static BOOL gLocked;

static id BOMAppKitApplication(void) {
    Class cls = NSClassFromString(@"NSApplication");
    return [cls respondsToSelector:@selector(sharedApplication)] ? ((id (*)(id, SEL))objc_msgSend)(cls, @selector(sharedApplication)) : nil;
}

/// The game's AppKit window, when it is the key window of the active app.
static id BOMKeyGameWindow(void) {
    id app = BOMAppKitApplication();
    if (!app || !((BOOL (*)(id, SEL))objc_msgSend)(app, NSSelectorFromString(@"isActive"))) return nil;
    id window = ((id (*)(id, SEL))objc_msgSend)(app, NSSelectorFromString(@"keyWindow"));
    if (!window) return nil;
    for (Class cls = [window class]; cls; cls = class_getSuperclass(cls)) {
        if (strcmp(class_getName(cls), "UINSWindow") == 0) return window;
    }
    return nil;
}

/// The middle of an AppKit window, in the global display coordinates CGWarpMouseCursorPosition takes (top left).
static CGPoint BOMWindowCenter(id window) {
    CGRect frame = ((CGRect (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"frame"));
    Class screen = NSClassFromString(@"NSScreen");
    NSArray *screens = ((NSArray *(*)(id, SEL))objc_msgSend)(screen, NSSelectorFromString(@"screens"));
    CGFloat height = screens.count ? ((CGRect (*)(id, SEL))objc_msgSend)(screens.firstObject, NSSelectorFromString(@"frame")).size.height : 0;
    return CGPointMake(CGRectGetMidX(frame), height - CGRectGetMidY(frame));
}

static void BOMSetLocked(BOOL locked, id window) {
    if (locked == gLocked) return;
    gLocked = locked;
    Class cursor = NSClassFromString(@"NSCursor");
    if (locked) {
        gWarp(BOMWindowCenter(window));
        gAssociate(false);
        ((void (*)(id, SEL))objc_msgSend)(cursor, NSSelectorFromString(@"hide"));
    } else {
        gAssociate(true);
        ((void (*)(id, SEL))objc_msgSend)(cursor, NSSelectorFromString(@"unhide"));
    }
    PearLog(@"[Blockintosh][input] pointer %@", locked ? @"locked" : @"released");
}

/// The game's own window's view controller.
static UIViewController *BOMGameController(void) {
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (![scene isKindOfClass:UIWindowScene.class]) continue;
        for (UIWindow *candidate in ((UIWindowScene *)scene).windows)
            if (BOMIsGameWindow(candidate)) return candidate.rootViewController;
    }
    return nil;
}

static BOOL gQuitting;

/// Whether the game asks to lock the pointer: it does in play, and not on any screen or menu. Never asked once the game
/// quits: its answer reads its platform object, which its own termination has destroyed while UIKit still waits for its
/// background tasks, and the crash left the game hanging without a window.
static BOOL BOMGameAsksForPointer(void) {
    UIViewController *controller = BOMGameController();
    if (gQuitting) return NO;
    SEL platform = NSSelectorFromString(@"platform");
    if ([controller respondsToSelector:platform] && !((void *(*)(id, SEL))objc_msgSend)(controller, platform)) return NO;
    return [controller respondsToSelector:@selector(prefersPointerLocked)] && controller.prefersPointerLocked;
}

/// Holds the hidden cursor in the middle of the window for the game's clicks. Only when it isn't there already (the window
/// moved): macOS holds back mouse events for a moment after each warp.
static void BOMHoldPointer(id window) {
    CGPoint center = BOMWindowCenter(window);
    CGEventRef now = CGEventCreate(NULL);
    CGPoint at = now ? CGEventGetLocation(now) : CGPointMake(-1e6, -1e6);
    if (now) CFRelease(now);
    if (fabs(at.x - center.x) > 1 || fabs(at.y - center.y) > 1) gWarp(center);
}

static void BOMUpdatePointerLock(void) {
    id window = BOMKeyGameWindow();
    BOOL asked = BOMGameAsksForPointer();
    static int lastAsked = -1;
    if (asked != lastAsked) {
        PearLog(@"[Blockintosh][input] the game %@ the pointer (window %@)", asked ? @"asks to lock" : @"releases",
                window ? @"key" : @"not key");
        lastAsked = asked;
    }
    BOOL wanted = window && asked;
    BOMSetLocked(wanted, window);
    if (gLocked) BOMHoldPointer(window);
}

/// Checks the lock again shortly after a key or click: the game handles it on its next frames.
static void BOMPointerLockSoon(void) {
    for (int milliseconds = 0; milliseconds <= 50; milliseconds += 25)
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, milliseconds * NSEC_PER_MSEC), dispatch_get_main_queue(),
                       ^{ BOMUpdatePointerLock(); });
}

#pragma mark Mouse movement without GCMouse

typedef void (^BOMMoveHandler)(GCMouseInput *mouse, float dx, float dy);
static BOMMoveHandler gGameMove;                          // the game's own handler, main thread only
static __weak GCMouseInput *gMoveMouse;
static double gUnreported;                                // when AppKit's movement without GCMouse's began, or 0
static int gUnreportedEvents;
static BOOL gMoveFallback;

/// GCMouse reported a movement: AppKit's isn't needed.
static void BOMMouseReported(void) {
    if (gMoveFallback) PearLog(@"[Blockintosh][input] GCMouse reports movement again");
    gUnreported = 0; gUnreportedEvents = 0; gMoveFallback = NO;
}

/// An AppKit movement while the pointer is locked. The game gets it only once GCMouse has stayed silent through a quarter
/// second and several events of movement, so no movement counts twice.
static void BOMMouseMoved(double dx, double dy, double now) {
    if (!gLocked || !gGameMove || (dx == 0 && dy == 0) || !isfinite(dx) || !isfinite(dy)) return;
    if (!gMoveFallback) {
        if (!gUnreported) gUnreported = now;
        if (++gUnreportedEvents < 5 || now - gUnreported < 0.25) return;
        gMoveFallback = YES;
        PearLog(@"[Blockintosh][input] GCMouse doesn't report this pointer: the camera follows AppKit's movement");
    }
    gGameMove(gMoveMouse, (float)dx, (float)-dy);   // AppKit's y grows downwards, GCMouse's upwards
}

static void BOMStartMouseMovement(void) {
    Class input = GCMouseInput.class, event = NSClassFromString(@"NSEvent");
    SEL set = @selector(setMouseMovedHandler:);
    SEL monitor = NSSelectorFromString(@"addLocalMonitorForEventsMatchingMask:handler:");
    Method method = class_getInstanceMethod(input, set);
    if (!method || ![event respondsToSelector:monitor]) return;
    IMP original = method_getImplementation(method);
    IMP replacement = imp_implementationWithBlock(^(GCMouseInput *self, BOMMoveHandler handler) {
        BOMMoveHandler kept = [handler copy];
        dispatch_async(dispatch_get_main_queue(), ^{ gGameMove = kept; gMoveMouse = self; });
        BOMMoveHandler wrapped = ^(GCMouseInput *mouse, float dx, float dy) {
            if (NSThread.isMainThread) BOMMouseReported();
            else dispatch_async(dispatch_get_main_queue(), ^{ BOMMouseReported(); });
            kept(mouse, dx, dy);
        };
        ((void (*)(id, SEL, id))original)(self, set, kept ? (id)wrapped : nil);
    });
    if (!class_addMethod(input, set, replacement, method_getTypeEncoding(method))) method_setImplementation(method, replacement);
    // NSEventMask: mouse moved, and dragged with the left, right or another button
    ((id (*)(id, SEL, unsigned long long, id))objc_msgSend)(event, monitor, 1ULL << 5 | 1ULL << 6 | 1ULL << 7 | 1ULL << 27, ^id(id moved) {
        if (gLocked) BOMMouseMoved(((CGFloat (*)(id, SEL))objc_msgSend)(moved, NSSelectorFromString(@"deltaX")),
                                   ((CGFloat (*)(id, SEL))objc_msgSend)(moved, NSSelectorFromString(@"deltaY")),
                                   NSProcessInfo.processInfo.systemUptime);
        return moved;
    });
}

static void BOMStartPointerLock(void) {
    gAssociate = (BOMAssociate)dlsym(RTLD_DEFAULT, "CGAssociateMouseAndMouseCursorPosition");
    gWarp = (BOMWarp)dlsym(RTLD_DEFAULT, "CGWarpMouseCursorPosition");
    if (!gAssociate || !gWarp) return;
    CFRunLoopTimerRef timer = CFRunLoopTimerCreateWithHandler(kCFAllocatorDefault, CFAbsoluteTimeGetCurrent() + 1, 0.1, 0, 0,
                                                              ^(__unused CFRunLoopTimerRef t) { BOMUpdatePointerLock(); });
    CFRunLoopAddTimer(CFRunLoopGetMain(), timer, kCFRunLoopCommonModes);
    // NSEventMask: left and right mouse up, key down and up, other mouse up
    Class event = NSClassFromString(@"NSEvent");
    SEL monitor = NSSelectorFromString(@"addLocalMonitorForEventsMatchingMask:handler:");
    if ([event respondsToSelector:monitor])
        ((id (*)(id, SEL, unsigned long long, id))objc_msgSend)(event, monitor, 1ULL << 2 | 1ULL << 4 | 1ULL << 10 | 1ULL << 11 | 1ULL << 26, ^id(id used) {
            BOMPointerLockSoon();
            return used;
        });
    BOMStartMouseMovement();
    // Let go of the mouse the moment the app goes to the background or another app is chosen.
    for (NSString *name in @[ @"NSApplicationWillResignActiveNotification", @"NSWindowDidResignKeyNotification" ]) {
        [NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
            usingBlock:^(__unused NSNotification *note) { BOMSetLocked(NO, nil); }];
    }
}

#pragma mark Pointer style

/// The plain system pointer for the game's pointer regions: no snapping onto its buttons.
static BOOL BOMSystemPointer(void) {
    Class controller = BOMGameControllerClass();
    SEL style = @selector(pointerInteraction:styleForRegion:);
    if (!controller || !UIPointerStyle.class || ![UIPointerStyle respondsToSelector:@selector(systemPointerStyle)]) return NO;
    if (class_getInstanceMethod(controller, style)) return NO;   // the game chooses its own style
    IMP implementation = imp_implementationWithBlock(^UIPointerStyle *(__unused id self, __unused UIPointerInteraction *interaction,
                                                                      __unused UIPointerRegion *region) {
        return UIPointerStyle.systemPointerStyle;
    });
    return class_addMethod(controller, style, implementation, "@@:@@");
}

#pragma mark Scroll wheel

typedef void (^BOMScrollHandler)(GCControllerDirectionPad *pad, float x, float y);
static BOMScrollHandler gGameScroll;                      // the game's own handler, main thread only
static __weak GCControllerDirectionPad *gScrollPad;
static CGFloat gScrolled;                                 // trackpad points not yet made into a notch
static const CGFloat BOMPointsPerNotch = 30;

/// One AppKit scroll event as notches for the game: up is positive, as on a Windows wheel.
static void BOMScroll(id event) {
    if (!gGameScroll) {
        static BOOL said;
        if (!said) PearLog(@"[Blockintosh][input] a scroll, but the game set no scroll handler this module knows");
        said = YES;
        return;
    }
    CGFloat delta = ((CGFloat (*)(id, SEL))objc_msgSend)(event, NSSelectorFromString(@"scrollingDeltaY"));
    BOOL precise = ((BOOL (*)(id, SEL))objc_msgSend)(event, NSSelectorFromString(@"hasPreciseScrollingDeltas"));
    if (delta == 0) return;
    int notches;
    if (precise) {
        // A trackpad's glide after the fingers lift would run on through the hotbar.
        if (((NSUInteger (*)(id, SEL))objc_msgSend)(event, NSSelectorFromString(@"momentumPhase"))) { gScrolled = 0; return; }
        if ((delta > 0) != (gScrolled > 0)) gScrolled = 0;
        gScrolled += delta;
        notches = (int)(gScrolled / BOMPointsPerNotch);
        gScrolled -= notches * BOMPointsPerNotch;
    } else {
        // macOS accelerates a wheel's lines, starting below one: an event is one notch, whatever its size.
        notches = delta > 0 ? 1 : -1;
    }
    GCControllerDirectionPad *pad = gScrollPad;
    float notch = notches > 0 ? 1 : -1;
    // The game reads x and ignores y (1.26.71); y is where a version that reads a Mac's scrolling itself would look.
    for (int index = 0; index < abs(notches); index++) gGameScroll(pad, notch, notch);
}

static BOOL BOMStartScroll(void) {
    Class cursor = NSClassFromString(@"GCDeviceCursor"), event = NSClassFromString(@"NSEvent");
    SEL set = @selector(setValueChangedHandler:);
    SEL monitor = NSSelectorFromString(@"addLocalMonitorForEventsMatchingMask:handler:");
    Method method = class_getInstanceMethod(cursor, set);
    if (!cursor || !method || ![event respondsToSelector:monitor]) return NO;
    // GCDeviceCursor may inherit this from GCControllerDirectionPad: add it to the cursor alone, so gamepads keep theirs.
    IMP original = method_getImplementation(method);
    IMP replacement = imp_implementationWithBlock(^(GCControllerDirectionPad *self, BOMScrollHandler handler) {
        BOOL scroll = NO;
        for (GCMouse *mouse in GCMouse.mice) scroll = scroll || mouse.mouseInput.scroll == (id)self;
        if (scroll) {
            BOMScrollHandler kept = [handler copy];
            dispatch_async(dispatch_get_main_queue(), ^{ gGameScroll = kept; gScrollPad = self; });
        }
        ((void (*)(id, SEL, id))original)(self, set, scroll ? nil : (id)handler);
    });
    if (!class_addMethod(cursor, set, replacement, method_getTypeEncoding(method))) method_setImplementation(method, replacement);
    ((id (*)(id, SEL, unsigned long long, id))objc_msgSend)(event, monitor, 1ULL << 22 /* NSEventMaskScrollWheel */, ^id(id scrolled) {
        if (BOMKeyGameWindow()) BOMScroll(scrolled);
        return scrolled;
    });
    return YES;
}

#pragma mark Chat focus

typedef void (^BOMKeyHandler)(GCKeyboardInput *keyboard, GCControllerButtonInput *key, GCKeyCode code, BOOL pressed);
static GCKeyCode gChatKey;   // the chat or command key pressed in play and not yet up, or 0
static BOOL gInChat;         // the chat key has left play for the chat screen
static BOMKeyHandler gGameKeys;                           // the game's own handler
static __weak GCKeyboardInput *gKeyboard;

/// Counts a part's misses in a row: when a key it sends no longer does what it needs, it stops sending it.
struct BOMSelfCheck {
    const char *part;
    int misses;
    BOOL off;
    void worked() { misses = 0; }
    void missed(const char *what) {
        if (off) return;
        off = ++misses >= 3;
        PearLog(@"[Blockintosh][input] %s: %s (%d in a row)%s", part, what, misses,
                off ? "; off until the next launch, this Minecraft may work differently" : "");
    }
};
static BOMSelfCheck gFocusCheck = { "chat focus" }, gRecallCheck = { "chat history" };
static NSUInteger gPlayerPresses;   // the player's own key presses, which explain a chat that closed

/// The key codes for a Windows virtual key, as the game's options name keys: the table the game itself uses (its key
/// handler in 1.26.71), all of it. It goes by a key's place on the keyboard and not by what is printed on it, so it is
/// the same for every keyboard layout. The game doesn't tell left and right modifiers or the two Enters apart.
static NSArray<NSNumber *> *BOMKeyCodes(int key) {
    if (key >= 'A' && key <= 'Z') return @[ @(GCKeyCodeKeyA + (key - 'A')) ];
    if (key >= '1' && key <= '9') return @[ @(GCKeyCodeOne + (key - '1')) ];
    if (key >= 0x61 && key <= 0x69) return @[ @(GCKeyCodeKeypad1 + (key - 0x61)) ];
    if (key >= 0x70 && key <= 0x7B) return @[ @(GCKeyCodeF1 + (key - 0x70)) ];
    switch (key) {
        case '0': return @[ @(GCKeyCodeZero) ];
        case 0x08: return @[ @(GCKeyCodeDeleteOrBackspace) ];
        case 0x09: return @[ @(GCKeyCodeTab) ];
        case 0x0D: return @[ @(GCKeyCodeReturnOrEnter), @(GCKeyCodeKeypadEnter) ];
        case 0x10: return @[ @(GCKeyCodeLeftShift), @(GCKeyCodeRightShift) ];
        case 0x11: return @[ @(GCKeyCodeLeftControl), @(GCKeyCodeRightControl) ];
        case 0x12: return @[ @(GCKeyCodeLeftAlt), @(GCKeyCodeRightAlt) ];
        case 0x13: return @[ @(GCKeyCodePause) ];
        case 0x14: return @[ @(GCKeyCodeCapsLock) ];
        case 0x1B: return @[ @(GCKeyCodeEscape) ];
        case 0x20: return @[ @(GCKeyCodeSpacebar) ];
        case 0x21: return @[ @(GCKeyCodePageUp) ];
        case 0x22: return @[ @(GCKeyCodePageDown) ];
        case 0x23: return @[ @(GCKeyCodeEnd) ];
        case 0x24: return @[ @(GCKeyCodeHome) ];
        case 0x25: return @[ @(GCKeyCodeLeftArrow) ];
        case 0x26: return @[ @(GCKeyCodeUpArrow) ];
        case 0x27: return @[ @(GCKeyCodeRightArrow) ];
        case 0x28: return @[ @(GCKeyCodeDownArrow) ];
        case 0x2D: return @[ @(GCKeyCodeInsert) ];
        case 0x2E: return @[ @(GCKeyCodeDeleteForward) ];
        case 0x60: return @[ @(GCKeyCodeKeypad0) ];
        case 0x6A: return @[ @(GCKeyCodeKeypadAsterisk) ];
        case 0x6B: return @[ @(GCKeyCodeKeypadPlus) ];
        case 0x6D: return @[ @(GCKeyCodeKeypadHyphen) ];
        case 0x6E: return @[ @(GCKeyCodeKeypadPeriod) ];
        case 0x6F: return @[ @(GCKeyCodeKeypadSlash) ];
        case 0x90: return @[ @(GCKeyCodeKeypadNumLock) ];
        case 0x91: return @[ @(GCKeyCodeScrollLock) ];
        case 0xBA: return @[ @(GCKeyCodeSemicolon) ];
        case 0xBB: return @[ @(GCKeyCodeEqualSign) ];
        case 0xBC: return @[ @(GCKeyCodeComma) ];
        case 0xBD: return @[ @(GCKeyCodeHyphen) ];
        case 0xBE: return @[ @(GCKeyCodePeriod) ];
        case 0xBF: return @[ @(GCKeyCodeSlash) ];
        case 0xC0: return @[ @(GCKeyCodeGraveAccentAndTilde) ];
        case 0xDB: return @[ @(GCKeyCodeOpenBracket) ];
        case 0xDC: return @[ @(GCKeyCodeBackslash) ];
        case 0xDD: return @[ @(GCKeyCodeCloseBracket) ];
        case 0xDE: return @[ @(GCKeyCodeQuote) ];
    }
    return @[];
}

/// The chat and command keys in the game's options, of the set of keys in use: the game keeps a second one for its Full
/// Keyboard Gameplay setting. T, Enter and /, as the game starts with, when the options don't list them readably.
static NSSet<NSNumber *> *BOMChatKeysIn(NSString *options) {
    NSArray<NSString *> *lines = [options componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet];
    NSString *set = [lines containsObject:@"ctrl_fullkeyboardgameplay:1"] ? @"keyboard_type_1_key." : @"keyboard_type_0_key.";
    NSMutableSet<NSNumber *> *found = [NSMutableSet set];
    BOOL listed = NO;
    for (NSString *line in lines) {
        for (NSString *action in @[ @"chat:", @"command:" ]) {
            NSString *name = [set stringByAppendingString:action];
            if (![line hasPrefix:name]) continue;
            for (NSString *key in [[line substringFromIndex:name.length] componentsSeparatedByString:@","]) {
                NSScanner *scanner = [NSScanner scannerWithString:key];
                int number;
                if (![scanner scanInt:&number] || !scanner.atEnd) continue;
                listed = YES;   // 0, no key, too
                [found addObjectsFromArray:BOMKeyCodes(number)];
            }
        }
    }
    if (listed) return found;
    if (options) PearLog(@"[Blockintosh][input] no chat keys found in the game's options: using T, Enter and /");
    return [NSSet setWithArray:@[ @(GCKeyCodeKeyT), @(GCKeyCodeReturnOrEnter), @(GCKeyCodeKeypadEnter), @(GCKeyCodeSlash) ]];
}

/// The player's chat and command keys, read again when the game saves its options.
static NSSet<NSNumber *> *BOMChatKeys(void) {
    static NSSet<NSNumber *> *keys;
    static NSDate *read;
    NSString *path = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents/games/com.mojang/minecraftpe/options.txt"];
    NSDate *changed = [NSFileManager.defaultManager attributesOfItemAtPath:path error:nil].fileModificationDate;
    if (keys && (changed == read || [changed isEqualToDate:read])) return keys;
    keys = BOMChatKeysIn([NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:nil]);
    read = changed;
    return keys;
}

/// The game's text view while the player types in it.
static UITextView *BOMTyping(UIView *view) {
    if ([view isKindOfClass:UITextView.class] && view.isFirstResponder) return (UITextView *)view;
    for (UIView *child in view.subviews) {
        UITextView *typing = BOMTyping(child);
        if (typing) return typing;
    }
    return nil;
}

static void BOMAfter(int milliseconds, dispatch_block_t block) {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, milliseconds * NSEC_PER_MSEC), dispatch_get_main_queue(), block);
}

/// Presses and releases a key for the game's own handler, then goes on.
static void BOMPressKey(GCKeyCode code, dispatch_block_t then) {
    GCKeyboardInput *keyboard = gKeyboard;
    GCControllerButtonInput *key = [keyboard buttonForKeyCode:code];
    BOMKeyHandler handler = gGameKeys;
    if (!key || !handler) { then(); return; }
    handler(keyboard, key, code, YES);
    BOMAfter(50, ^{
        handler(keyboard, key, code, NO);
        then();
    });
}

/// Whether the Enter sent to the chat started typing. A chat it closed instead, without a key from the player, is a miss
/// as well; one the player closed says nothing.
static void BOMCheckFocus(NSUInteger presses, int tries) {
    if (BOMTyping(BOMGameController().view)) { gFocusCheck.worked(); return; }
    if (gPlayerPresses != presses) return;
    if (BOMGameAsksForPointer()) { gFocusCheck.missed("Enter closed the chat"); return; }
    if (tries > 0) { BOMAfter(50, ^{ BOMCheckFocus(presses, tries - 1); }); return; }
    gFocusCheck.missed("Enter didn't start typing");
}

/// Waits for the game to leave play for the chat screen, then starts typing in its text box.
static void BOMFocusChat(BOMKeyHandler handler, GCKeyboardInput *keyboard, int tries) {
    BOOL open = !BOMGameAsksForPointer();
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (open ? 100 : 50) * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        if (!open) {
            if (tries > 0) BOMFocusChat(handler, keyboard, tries - 1);
            return;
        }
        // Closed again already, or the player clicked the text box or pressed Enter first.
        if (BOMGameAsksForPointer()) return;
        gInChat = YES;
        if (BOMTyping(BOMGameController().view)) return;
        GCControllerButtonInput *enter = [keyboard buttonForKeyCode:GCKeyCodeReturnOrEnter];
        if (!enter || enter.isPressed || gFocusCheck.off) return;
        NSUInteger presses = gPlayerPresses;
        handler(keyboard, enter, GCKeyCodeReturnOrEnter, YES);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            handler(keyboard, enter, GCKeyCodeReturnOrEnter, NO);
            BOMCheckFocus(presses, 20);
        });
    });
}

#pragma mark Chat history

static NSMutableArray<NSNumber *> *gRecalls;   // arrows not yet given to the game; the first is under way

static void BOMNextRecall(void);

static void BOMRecallDone(void) {
    if (gRecalls.count) [gRecalls removeObjectAtIndex:0];
    BOMNextRecall();
}

/// Waits until the player types again; the game does that itself when it recalls a message, and not when it has none.
static void BOMResumeTyping(int tries) {
    if (BOMGameAsksForPointer() || BOMTyping(BOMGameController().view)) { BOMRecallDone(); return; }
    if (tries > 0) { BOMAfter(25, ^{ BOMResumeTyping(tries - 1); }); return; }
    BOMPressKey(GCKeyCodeReturnOrEnter, ^{ BOMAfter(100, ^{ BOMRecallDone(); }); });
}

/// Once the game has left typing, gives it the arrow.
static void BOMSendRecall(NSUInteger presses, int tries) {
    if (BOMTyping(BOMGameController().view)) {
        if (tries > 0) { BOMAfter(25, ^{ BOMSendRecall(presses, tries - 1); }); return; }
        if (gPlayerPresses == presses) gRecallCheck.missed("Esc didn't leave typing");
        BOMRecallDone();
        return;
    }
    BOMAfter(50, ^{
        if (BOMGameAsksForPointer()) {
            if (gPlayerPresses == presses) gRecallCheck.missed("Esc closed the chat");
            BOMRecallDone();
            return;
        }
        gRecallCheck.worked();
        BOMPressKey(gRecalls.firstObject.integerValue, ^{ BOMResumeTyping(12); });
    });
}

static void BOMNextRecall(void) {
    if (gRecallCheck.off) [gRecalls removeAllObjects];
    if (!gRecalls.count) return;
    // Esc only ever while typing: otherwise it would close the chat.
    if (!BOMTyping(BOMGameController().view)) { [gRecalls removeAllObjects]; return; }
    NSUInteger presses = gPlayerPresses;
    BOMPressKey(GCKeyCodeEscape, ^{ BOMSendRecall(presses, 20); });
}

/// Whether the player is typing in the chat, and not in another text box or in the middle of an input method's word.
static BOOL BOMTypingInChat(void) {
    if (gInChat && BOMGameAsksForPointer()) gInChat = NO;
    if (!gInChat) return NO;
    UITextView *text = BOMTyping(BOMGameController().view);
    return text && !text.markedTextRange;
}

/// Moves the caret one character, or to that end of a selection.
static void BOMMoveCaret(UITextView *text, BOOL right) {
    NSRange selected = text.selectedRange;
    NSUInteger caret = right ? NSMaxRange(selected) : selected.location;
    if (!selected.length) {
        // By whole characters: an emoji is several units long.
        if (right && caret < text.text.length) caret = NSMaxRange([text.text rangeOfComposedCharacterSequenceAtIndex:caret]);
        if (!right && caret > 0) caret = [text.text rangeOfComposedCharacterSequenceAtIndex:caret - 1].location;
    }
    text.selectedRange = NSMakeRange(caret, 0);
}

static void BOMStartTextArrows(void) {
    Class event = NSClassFromString(@"NSEvent");
    SEL monitor = NSSelectorFromString(@"addLocalMonitorForEventsMatchingMask:handler:");
    if (![event respondsToSelector:monitor]) return;
    gRecalls = [NSMutableArray array];
    ((id (*)(id, SEL, unsigned long long, id))objc_msgSend)(event, monitor, 1ULL << 10 /* NSEventMaskKeyDown */, ^id(id pressed) {
        unsigned short code = ((unsigned short (*)(id, SEL))objc_msgSend)(pressed, NSSelectorFromString(@"keyCode"));
        if (code < 123 || code > 126) return pressed;   // left, right, down, up
        NSUInteger flags = ((NSUInteger (*)(id, SEL))objc_msgSend)(pressed, @selector(modifierFlags));
        if (flags & (0xFUL << 17)) return pressed;   // Shift, Control, Option or Command: the text box's own
        if (code <= 124) {
            UITextView *text = BOMKeyGameWindow() ? BOMTyping(BOMGameController().view) : nil;
            if (!text || text.markedTextRange) return pressed;
            BOMMoveCaret(text, code == 124);
            return nil;
        }
        if (gRecallCheck.off || !BOMKeyGameWindow() || (!gRecalls.count && !BOMTypingInChat())) return pressed;
        BOOL repeated = ((BOOL (*)(id, SEL))objc_msgSend)(pressed, NSSelectorFromString(@"isARepeat"));
        if (gRecalls.count >= (repeated ? 1 : 4)) return nil;
        [gRecalls addObject:@(code == 126 ? GCKeyCodeUpArrow : GCKeyCodeDownArrow)];
        if (gRecalls.count == 1) BOMNextRecall();
        return nil;
    });
}

static BOOL BOMStartChatFocus(void) {
    SEL set = @selector(setKeyChangedHandler:);
    Method method = class_getInstanceMethod(GCKeyboardInput.class, set);
    if (!method) return NO;
    BOMStartTextArrows();
    IMP original = method_getImplementation(method);
    method_setImplementation(method, imp_implementationWithBlock(^(GCKeyboardInput *self, BOMKeyHandler handler) {
        gGameKeys = [handler copy];
        gKeyboard = self;
        BOMKeyHandler wrapped = ^(GCKeyboardInput *keyboard, GCControllerButtonInput *key, GCKeyCode code, BOOL pressed) {
            // The player's own arrow would recall a second message while one is being recalled.
            if (pressed && (code == GCKeyCodeUpArrow || code == GCKeyCodeDownArrow) && gRecalls.count) return;
            if (pressed) gPlayerPresses++;
            // Before the game sees the press: it may leave play while handling it.
            if (pressed && !gChatKey && BOMGameAsksForPointer() && [BOMChatKeys() containsObject:@(code)]) gChatKey = code;
            handler(keyboard, key, code, pressed);
            if (!pressed && code == gChatKey) {
                // Only once the key is up, so holding it doesn't type it into the chat.
                gChatKey = 0;
                BOMFocusChat(handler, keyboard, 20);
            }
        };
        ((void (*)(id, SEL, id))original)(self, set, handler ? (id)wrapped : nil);
    }));
    return YES;
}

__attribute__((constructor)) static void BOMInputInit(void) {
    const char *keys = getenv("BOM_QUIET_KEYS"), *pointer = getenv("BOM_POINTER_LOCK"), *style = getenv("BOM_SYSTEM_POINTER"),
               *scroll = getenv("BOM_SCROLL"), *chat = getenv("BOM_CHAT_FOCUS");
    BOOL quietKeys = !(keys && strcmp(keys, "0") == 0), lockPointer = !(pointer && strcmp(pointer, "0") == 0);
    BOOL systemPointer = !(style && strcmp(style, "0") == 0);
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationWillTerminateNotification object:nil queue:nil
        usingBlock:^(__unused NSNotification *note) {
            gQuitting = YES;
            if (gAssociate && gWarp) BOMSetLocked(NO, nil);
        }];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (quietKeys) BOMQuietKeys();
        if (lockPointer) BOMStartPointerLock();
        BOOL plain = systemPointer && BOMSystemPointer();
        BOOL wheel = !(scroll && strcmp(scroll, "0") == 0) && BOMStartScroll();
        BOOL typing = !(chat && strcmp(chat, "0") == 0) && BOMStartChatFocus();
        PearLog(@"[Blockintosh][input] Minecraft %@, view controller %@", [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"],
                BOMGameControllerClass() ?: @"not found: its keys, pointer and chat are left as they are");
        PearLog(@"[Blockintosh][input] quiet keys %@, pointer lock %@, system pointer %@, scroll %@, chat focus %@", quietKeys ? @"on" : @"off",
                lockPointer && gAssociate ? @"on" : @"off", plain ? @"on" : @"off", wheel ? @"on" : @"off", typing ? @"on" : @"off");
    });
}
