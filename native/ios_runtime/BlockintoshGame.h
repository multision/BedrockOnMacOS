// Blockintosh Native: what the runtime's modules need to know about the game itself, whatever its version.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <mach-o/dyld.h>
#import <mach-o/loader.h>
#import <objc/runtime.h>

/// The game's view controller class: by its name, or in a version that renamed it, the one view controller class of the
/// game's own that brings in both -initView and -width. Nil when that is none or several.
static inline Class BOMGameControllerClass(void) {
    static Class found;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        found = NSClassFromString(@"minecraftpeViewControllerBase");
        if (found) return;
        unsigned count = 0;
        const char **names = NULL;
        for (uint32_t image = 0; image < _dyld_image_count() && !names; image++) {   // inserted libraries come before the app's
            if (_dyld_get_image_header(image)->filetype == MH_EXECUTE)
                names = objc_copyClassNamesForImage(_dyld_get_image_name(image), &count);
        }
        SEL initView = NSSelectorFromString(@"initView"), width = NSSelectorFromString(@"width");
        int matches = 0;
        for (unsigned index = 0; index < count; index++) {
            Class cls = objc_getClass(names[index]), parent = cls;
            while (parent && parent != UIViewController.class) parent = class_getSuperclass(parent);
            if (!parent || cls == UIViewController.class) continue;
            Class super = class_getSuperclass(cls);
            if (!class_getInstanceMethod(cls, initView) || !class_getInstanceMethod(cls, width)) continue;
            if (class_getInstanceMethod(super, initView) && class_getInstanceMethod(super, width)) continue;
            found = cls;
            matches++;
        }
        free(names);
        if (matches != 1) found = Nil;
    });
    return found;
}

/// Set when BlockintoshEngineResize.mm can't tell this version of the game its size again after launch. The display's
/// scale then has to stay as the game was started with, or the pointer is off (BlockintoshNativeScale.mm).
extern BOOL BOMGameKeepsItsLaunchSize;
