// Runs native/ios_runtime/BlockintoshInput.mm's key table, options reading, scrolling and self-checks against a stand-in
// for the game (tests/test_ios_input.py). The stand-in's answers to Enter and Esc can be those of 1.26.71 or changed ones.
#include "../native/ios_runtime/BlockintoshInput.mm"
#include <stdarg.h>

static NSMutableString *gLog;
extern "C" void PearLog(NSString *format, ...) {
    va_list arguments;
    va_start(arguments, format);
    [gLog appendFormat:@"%@\n", [[NSString alloc] initWithFormat:format arguments:arguments]];
    va_end(arguments);
}

static void *gPlatform = &gPlatform;
static BOOL gPlaying, gTyping, gEnterTypes = YES, gEnterCloses, gEscCloses;
static int gEnters, gEscapes, gArrows, gFailures;

@interface minecraftpeViewControllerBase : NSObject
@end
@implementation minecraftpeViewControllerBase
- (BOOL)prefersPointerLocked { if (!gPlatform) abort(); return gPlaying; }   // as the game: it reads its platform unchecked
- (void *)platform { return gPlatform; }
- (id)view { return self; }
- (NSArray *)subviews { return @[]; }
- (BOOL)isFirstResponder { return gTyping; }
- (BOOL)isKindOfClass:(Class)cls { return cls == UITextView.class || [super isKindOfClass:cls]; }
@end
@interface StandIn : NSObject   // the app, its scene, its window, the keyboard and each of its keys
@end
@implementation StandIn
- (BOOL)isKindOfClass:(Class)cls { return cls == UIWindowScene.class || [super isKindOfClass:cls]; }
- (NSSet *)connectedScenes { return [NSSet setWithObject:self]; }
- (NSArray *)windows { return @[ self ]; }
- (id)rootViewController { static id controller = [minecraftpeViewControllerBase new]; return controller; }
- (id)buttonForKeyCode:(__unused GCKeyCode)code { return self; }
- (BOOL)isPressed { return NO; }
@end
@interface ScrollEvent : NSObject
@property CGFloat scrollingDeltaY;
@property BOOL hasPreciseScrollingDeltas;
@property NSUInteger momentumPhase;
@end
@implementation ScrollEvent
@end

#define CHECK(condition) do { if (!(condition)) { gFailures++; printf("line %d: %s\n", __LINE__, #condition); } } while (0)

static void Run(double seconds) { CFRunLoopRunInMode(kCFRunLoopDefaultMode, seconds, false); }
static BOOL Logged(NSString *text) { return [gLog containsString:text]; }
static void Scroll(CGFloat delta, BOOL precise, NSUInteger momentum) {
    ScrollEvent *event = [ScrollEvent new];
    event.scrollingDeltaY = delta; event.hasPreciseScrollingDeltas = precise; event.momentumPhase = momentum;
    BOMScroll(event);
}

int main(void) {
    @autoreleasepool {
        gLog = [NSMutableString string];
        StandIn *standIn = [StandIn new];
        method_setImplementation(class_getClassMethod(UIApplication.class, @selector(sharedApplication)),
                                 imp_implementationWithBlock(^(__unused id self) { return standIn; }));

        // Keys: every one in the game's table, once.
        NSMutableArray *codes = [NSMutableArray array];
        for (int key = 0; key < 256; key++) [codes addObjectsFromArray:BOMKeyCodes(key)];
        CHECK(codes.count == 100 && [NSSet setWithArray:codes].count == 100);
        CHECK([BOMKeyCodes(0x7B) isEqual:@[ @(GCKeyCodeF12) ]] && [BOMKeyCodes(0x69) isEqual:@[ @(GCKeyCodeKeypad9) ]]);
        CHECK([BOMKeyCodes('Z') isEqual:@[ @(GCKeyCodeKeyZ) ]] && [BOMKeyCodes('9') isEqual:@[ @(GCKeyCodeNine) ]]);
        for (int key = 0; key < 256; key++) for (NSNumber *code in BOMKeyCodes(key)) printf("key %ld %d\n", code.longValue, key);

        // Options.
        NSSet *starting = [NSSet setWithArray:@[ @(GCKeyCodeKeyT), @(GCKeyCodeReturnOrEnter), @(GCKeyCodeKeypadEnter), @(GCKeyCodeSlash) ]];
        NSString *both = @"keyboard_type_0_key.chat:112\nkeyboard_type_0_key.command:0\nkeyboard_type_1_key.chat:9\n";
        CHECK([BOMChatKeysIn(nil) isEqual:starting]);
        CHECK([BOMChatKeysIn(@"keyboard_type_0_key.chat:84,13\r\nkeyboard_type_0_key.command:191\r\n") isEqual:starting]);
        CHECK([BOMChatKeysIn(both) isEqual:[NSSet setWithObject:@(GCKeyCodeF1)]]);
        CHECK([BOMChatKeysIn([both stringByAppendingString:@"ctrl_fullkeyboardgameplay:1"]) isEqual:[NSSet setWithObject:@(GCKeyCodeTab)]]);
        CHECK(BOMChatKeysIn(@"keyboard_type_0_key.chat:0\nkeyboard_type_0_key.command:0").count == 0);
        CHECK([BOMChatKeysIn(@"keyboard_type_0_key.chat:key.t") isEqual:starting] && Logged(@"no chat keys found"));

        // Scrolling.
        __block float x = 0, y = 0;
        Scroll(1, NO, 0);
        CHECK(Logged(@"set no scroll handler"));
        gGameScroll = ^(__unused GCControllerDirectionPad *pad, float dx, float dy) { x += dx; y += dy; };
        Scroll(0.1, NO, 0); CHECK(x == 1 && y == 1);
        Scroll(-9, NO, 0); CHECK(x == 0 && y == 0);
        Scroll(20, YES, 0); CHECK(x == 0);
        Scroll(45, YES, 0); CHECK(x == 2 && y == 2);
        Scroll(300, YES, 1); CHECK(x == 2);

        // Movement GCMouse doesn't report: only while locked, only after it stayed silent, and never twice.
        __block float mx = 0, my = 0;
        gGameMove = ^(__unused GCMouseInput *mouse, float dx, float dy) { mx += dx; my += dy; };
        for (int index = 0; index < 10; index++) BOMMouseMoved(1, 1, 100 + index);
        CHECK(mx == 0 && !gMoveFallback);   // not locked
        gLocked = YES;
        for (int index = 0; index < 20; index++) { BOMMouseMoved(1, 1, 200 + index * 0.1); BOMMouseReported(); }
        CHECK(mx == 0 && !gMoveFallback);   // a reported mouse
        for (int index = 0; index < 20; index++) BOMMouseMoved(1, 1, 300 + index * 0.01);
        CHECK(mx == 0);                     // silent for less than a quarter second
        BOMMouseMoved(3, 2, 300.3);
        CHECK(mx == 3 && my == -2 && Logged(@"camera follows AppKit's movement"));
        BOMMouseMoved(1, -1, 300.31); CHECK(mx == 4 && my == -1);
        BOMMouseReported();
        BOMMouseMoved(1, 1, 300.32);
        CHECK(mx == 4 && !gMoveFallback && Logged(@"reports movement again"));
        gLocked = NO;

        // Chat focus.
        BOMKeyHandler game = ^(__unused GCKeyboardInput *keyboard, __unused GCControllerButtonInput *key, GCKeyCode code, BOOL pressed) {
            if (!pressed) return;
            if (code == GCKeyCodeReturnOrEnter) { gEnters++; gTyping = gEnterTypes; gPlaying = gEnterCloses; }
            if (code == GCKeyCodeEscape) { gEscapes++; gTyping = NO; gPlaying = gEscCloses; }
            if (code == GCKeyCodeUpArrow) { gArrows++; gTyping = YES; }
        };
        GCKeyboardInput *keyboard = (GCKeyboardInput *)(id)standIn;
        gGameKeys = game; gKeyboard = keyboard; gRecalls = [NSMutableArray array];
        void (^open)(void) = ^{ gPlaying = gTyping = NO; BOMFocusChat(game, keyboard, 20); };
        open(); Run(0.4);
        CHECK(gEnters == 1 && gTyping && !gFocusCheck.misses);
        gEnterTypes = NO;
        open(); Run(1.5);
        CHECK(gFocusCheck.misses == 1 && !gFocusCheck.off);
        gEnterTypes = YES; open(); Run(0.4);
        CHECK(!gFocusCheck.misses);   // in a row only
        gEnterTypes = NO; gEnterCloses = YES;
        open(); Run(0.12); gPlayerPresses++; Run(0.4);
        CHECK(!gFocusCheck.misses);   // the player may have closed it
        for (int index = 0; index < 3; index++) { open(); Run(0.4); }
        CHECK(gFocusCheck.off && Logged(@"Enter closed the chat (3 in a row); off until"));
        int enters = gEnters;
        open(); Run(0.4);
        CHECK(gEnters == enters && gInChat);

        // Chat history.
        void (^recall)(void) = ^{ gPlaying = NO; gTyping = YES; [gRecalls addObject:@(GCKeyCodeUpArrow)]; BOMNextRecall(); Run(0.4); };
        recall();
        CHECK(gEscapes == 1 && gArrows == 1 && gTyping && !gRecalls.count && !gRecallCheck.misses);
        gEscCloses = YES;
        for (int index = 0; index < 3; index++) recall();
        CHECK(gRecallCheck.off && gArrows == 1 && Logged(@"Esc closed the chat (3 in a row)"));
        int escapes = gEscapes;
        recall();
        CHECK(gEscapes == escapes && !gRecalls.count);

        // Quitting: the game isn't asked once its platform is gone, nor after the notification while it still looks there.
        gPlaying = YES; CHECK(BOMGameAsksForPointer());
        gPlatform = NULL; CHECK(!BOMGameAsksForPointer());
        gPlatform = &gPlatform;
        Run(0.1);
        [NSNotificationCenter.defaultCenter postNotificationName:UIApplicationWillTerminateNotification object:nil];
        CHECK(!BOMGameAsksForPointer());
        printf("%s\n", gFailures ? "FAILED" : "passed");
    }
    return gFailures != 0;
}
