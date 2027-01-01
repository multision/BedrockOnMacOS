/* Newest-frame presentation, for games started from Blockintosh with VSync off and no frame limit.
 *
 * The renderer draws into a texture of ours, and a thread keeps one of the layer's drawables ready. A finished frame is
 * copied into it and shown if it is there, otherwise the next frame takes its place. Nothing tears.
 *
 * Apple's D3DMetal presents in two ways, and both are covered: presentDrawable: on a command buffer (Metal 3), and
 * waitForDrawable:, signalDrawable: and present (Metal 4). At most three frames are queued on the GPU, as before.
 * The Metal HUD counts the frames that are shown.
 *
 * BOM_METAL_NEWEST_FRAME=0 turns it off; BOM_METAL_NEWEST_FRAME_TRACE=1 logs rendered and shown frames each second. */
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <stdatomic.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define RING 6
#define QUEUED 3

BOOL bom_is_wine_layer(CAMetalLayer *layer);

/* Is this file part of Blockintosh's own app? Goes by the ID of the app around it, not by the environment, which any
 * program can set. Debug and development builds have the launcher's ID with a suffix. */
static BOOL in_blockintosh(void)
{
    static const char anchor;
    Dl_info info;
    char path[PATH_MAX];
    if (!dladdr(&anchor, &info) || !info.dli_fname || !realpath(info.dli_fname, path)) return NO;
    NSString *app = [NSFileManager.defaultManager stringWithFileSystemRepresentation:path length:strlen(path)];
    while (app.length > 1 && ![app.pathExtension isEqualToString:@"app"]) app = app.stringByDeletingLastPathComponent;
    if (app.length <= 1) return NO;
    NSURL *plist = [NSURL fileURLWithPath:[app stringByAppendingPathComponent:@"Contents/Info.plist"]];
    id identifier = [NSDictionary dictionaryWithContentsOfURL:plist error:NULL][@"CFBundleIdentifier"];
    return [identifier isKindOfClass:NSString.class]
        && ([identifier isEqualToString:@"dev.bedrockonmacos.launcher"] || [identifier hasPrefix:@"dev.bedrockonmacos.launcher."]);
}

/* Set once: a renderer that was handed our textures' residency set can't go back to the layer's own. */
BOOL bom_newest_frame_enabled(void)
{
    static BOOL on;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *(^value)(const char *) = ^(const char *name) { const char *v = getenv(name); return v ? v : ""; };
        /* Only D3DMetal's two ways of presenting are known to be safe here; Mullion and the Vulkan renderers keep theirs. */
        const char *backend = value("BOM_GRAPHICS_BACKEND");
        BOOL d3dmetal = !strcmp(backend, "d3dmetal") || !strcmp(backend, "fex-d3dmetal");
        /* MetalFX spatial upscaling and sharpening hand out drawables of their own (metal_spatial_upscale.m). */
        BOOL scaled = getenv("BOM_METALFX_SPATIAL_FACTOR") || !strcmp(value("BOM_METALFX_SHARPEN_ONLY"), "1");
        BOOL unlimited = !strcmp(value("BOM_METAL_VSYNC"), "0") && !strcmp(value("BOM_METAL_MAX_FPS"), "0");
        on = d3dmetal && unlimited && !scaled && strcmp(value("BOM_METAL_NEWEST_FRAME"), "0") != 0 && in_blockintosh();
    });
    return on;
}

static BOOL tracing(void)
{
    static int on = -1;
    if (on < 0) { const char *v = getenv("BOM_METAL_NEWEST_FRAME_TRACE"); on = v && !strcmp(v, "1"); }
    return on;
}

@interface BOMNewestFrames : NSObject {
@public
    _Atomic(void *) ready;
    _Atomic unsigned shown, rendered, busy[RING];
    _Atomic uint64_t frame;
}
@property(weak) CAMetalLayer *layer;
@property(strong) NSArray<id<MTLTexture>> *textures, *previous;
@property(strong) id residency; /* MTLResidencySet, macOS 15 and later */
@property(strong) id<MTLSharedEvent> event;
@property(strong) MTLSharedEventListener *listener;
@property(strong) id<MTLCommandQueue> queue;
@property(strong) dispatch_semaphore_t want, gate;
@property(strong) NSMutableString *intervals;
@property NSUInteger next, width, height;
@property uint64_t resized;
@property MTLPixelFormat format;
@property double last, second;
@end
@implementation BOMNewestFrames
- (void)dealloc
{
    void *o = atomic_exchange(&ready, NULL);
    if (o) CFRelease(o);
    dispatch_semaphore_signal(_want); /* the thread finds its layer gone and ends */
}
@end

@interface BOMNewestDrawable : NSObject <CAMetalDrawable> {
@public
    _Atomic int finished, signalled;
}
@property(strong) BOMNewestFrames *box;
@property(strong) id<MTLTexture> texture;
@property NSUInteger slot;
@property(nonatomic) NSUInteger drawableID;
@property uint64_t value;
@property(strong) NSMutableArray *handlers;
@end

/* The real drawable that is ready, if there is one of this frame's size; another is asked for. */
static id<CAMetalDrawable> take(BOMNewestFrames *box, id<MTLTexture> t)
{
    void *o = atomic_exchange(&box->ready, NULL);
    if (!o) return nil;
    id<CAMetalDrawable> real = CFBridgingRelease(o);
    dispatch_semaphore_signal(box.want);
    /* one from before a resize is dropped; the next has the new size */
    id<MTLTexture> surface = real.texture;
    return surface.width == t.width && surface.height == t.height && surface.pixelFormat == t.pixelFormat ? real : nil;
}

@implementation BOMNewestDrawable
- (CAMetalLayer *)layer { return self.box.layer; }
- (CFTimeInterval)presentedTime { return 0; }
- (void)addPresentedHandler:(MTLDrawablePresentedHandler)block
{
    @synchronized(self) {
        if (!self.handlers) self.handlers = [NSMutableArray array];
        [self.handlers addObject:[block copy]];
    }
}
/* The renderer's own work on this frame is done: let it queue another. */
- (void)finish
{
    if (atomic_exchange(&finished, 1)) return;
    NSArray *calls;
    @synchronized(self) {
        calls = self.handlers;
        self.handlers = nil;
    }
    for (MTLDrawablePresentedHandler call in calls) call(self);
    dispatch_semaphore_signal(self.box.gate);
}
/* Nothing holds this any more, the copy into a real drawable included: its texture can be drawn into again. */
- (void)dealloc
{
    if (!_box) return;
    /* never presented: let another frame be queued in its place */
    if (!atomic_exchange(&finished, 1)) dispatch_semaphore_signal(_box.gate);
    atomic_fetch_sub(&_box->busy[_slot], 1);
}
/* A frame is copied only once its drawing is done, in a queue of ours: a copy waits for the display on the GPU, and in
 * the renderer's own queue it would hold up every frame behind it. */
- (void)drawn
{
    BOMNewestFrames *box = self.box;
    [self finish];
    id<CAMetalDrawable> real = take(box, self.texture);
    if (!real) return;
    id<MTLCommandBuffer> buffer = [box.queue commandBuffer];
    id<MTLBlitCommandEncoder> blit = [buffer blitCommandEncoder];
    [blit copyFromTexture:self.texture toTexture:real.texture];
    [blit endEncoding];
    [buffer presentDrawable:real];
    /* keeps this frame's texture until the copy is done */
    [buffer addCompletedHandler:^(id<MTLCommandBuffer> done) { (void)done; (void)self.slot; }];
    [buffer commit];
    atomic_fetch_add(&box->shown, 1);
}
/* Metal 3: presented by the command buffer that draws it */
- (void)presentAfter:(id<MTLCommandBuffer>)buffer
{
    [buffer addCompletedHandler:^(id<MTLCommandBuffer> done) { (void)done; [self drawn]; }];
}
/* Metal 4: presented after the queue signalled it */
- (void)present
{
    if (!atomic_load(&signalled)) { [self drawn]; return; }
    BOMNewestFrames *box = self.box;
    [box.event notifyListener:box.listener atValue:self.value block:^(id<MTLSharedEvent> e, uint64_t v) {
        (void)e; (void)v;
        [self drawn];
    }];
}
- (void)presentAtTime:(CFTimeInterval)time { (void)time; [self present]; }
- (void)presentAfterMinimumDuration:(CFTimeInterval)duration { (void)duration; [self present]; }
@end

static BOOL ours(id drawable) { return object_getClass(drawable) == [BOMNewestDrawable class]; }

/* make gets the method's present implementation and returns the block that replaces it. */
static void swap(Class class, SEL selector, id (^make)(IMP original))
{
    Method method = class_getInstanceMethod(class, selector);
    if (!method) { fprintf(stderr, "BOM_METAL_NEWEST_FRAME no %s on %s\n", sel_getName(selector), class_getName(class)); return; }
    IMP replacement = imp_implementationWithBlock(make(method_getImplementation(method)));
    if (!class_addMethod(class, selector, replacement, method_getTypeEncoding(method))) method_setImplementation(method, replacement);
}

static void hook(id<MTLDevice> device)
{
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        Class buffer = [[[device newCommandQueue] commandBuffer] class];
        swap(buffer, @selector(presentDrawable:), ^id(IMP o) { return ^(id s, id d) {
            if (ours(d)) [(BOMNewestDrawable *)d presentAfter:s]; else ((void (*)(id, SEL, id))o)(s, @selector(presentDrawable:), d); }; });
        swap(buffer, @selector(presentDrawable:atTime:), ^id(IMP o) { return ^(id s, id d, double t) {
            if (ours(d)) [(BOMNewestDrawable *)d presentAfter:s]; else ((void (*)(id, SEL, id, double))o)(s, @selector(presentDrawable:atTime:), d, t); }; });
        swap(buffer, @selector(presentDrawable:afterMinimumDuration:), ^id(IMP o) { return ^(id s, id d, double t) {
            if (ours(d)) [(BOMNewestDrawable *)d presentAfter:s]; else ((void (*)(id, SEL, id, double))o)(s, @selector(presentDrawable:afterMinimumDuration:), d, t); }; });
        if (@available(macOS 26.0, *)) {
            id<MTL4CommandQueue> queue = [device newMTL4CommandQueue];
            if (!queue) return;
            Class four = [(id)queue class];
            swap(four, @selector(waitForDrawable:), ^id(IMP o) { return ^(id s, id d) {
                if (!ours(d)) { ((void (*)(id, SEL, id))o)(s, @selector(waitForDrawable:), d); return; }
                /* Metal 4 needs residency stated: once for each queue and layer */
                static char key;
                id set = [(BOMNewestDrawable *)d box].residency;
                if (set && objc_getAssociatedObject(s, &key) != set) {
                    [(id<MTL4CommandQueue>)s addResidencySet:set];
                    objc_setAssociatedObject(s, &key, set, OBJC_ASSOCIATION_RETAIN);
                } }; });
            swap(four, @selector(signalDrawable:), ^id(IMP o) { return ^(id s, id d) {
                if (!ours(d)) { ((void (*)(id, SEL, id))o)(s, @selector(signalDrawable:), d); return; }
                BOMNewestDrawable *mine = d;
                [(id<MTL4CommandQueue>)s signalEvent:mine.box.event value:mine.value];
                atomic_store(&mine->signalled, 1); }; });
        }
    });
}

/* One set per layer for its frames. The renderer gets it in place of the layer's own set: that one names the real
 * drawables, and a Metal 4 queue that holds it waits for the display before any drawing. */
static id bom_newest_frame_residency(CAMetalLayer *layer)
{
    static char key;
    @synchronized(layer) {
        id set = objc_getAssociatedObject(layer, &key);
        if (@available(macOS 15.0, *)) {
            if (!set && layer.device) {
                set = [layer.device newResidencySetWithDescriptor:[MTLResidencySetDescriptor new] error:nil];
                objc_setAssociatedObject(layer, &key, set, OBJC_ASSOCIATION_RETAIN);
            }
        }
        return set;
    }
}

@interface CAMetalLayer (BlockintoshNewestFrame)
- (id)bom_newest_residencySet;
@end
@implementation CAMetalLayer (BlockintoshNewestFrame)
+ (void)load
{
    /* -residencySet came with macOS 15 */
    Method own = class_getInstanceMethod(self, NSSelectorFromString(@"residencySet"));
    if (own && bom_newest_frame_enabled())
        method_exchangeImplementations(own, class_getInstanceMethod(self, @selector(bom_newest_residencySet)));
}
- (id)bom_newest_residencySet
{
    return (bom_is_wine_layer(self) ? bom_newest_frame_residency(self) : nil) ?: [self bom_newest_residencySet];
}
@end

/* The renderer's next drawable. acquire asks the layer for a real one and may wait; it runs on a thread of its own. */
id<CAMetalDrawable> bom_newest_frame_drawable(CAMetalLayer *layer, id<CAMetalDrawable> (^acquire)(CAMetalLayer *))
{
    static char key;
    BOMNewestFrames *box;
    id<MTLDevice> device = layer.device;
    if (!device) return nil;
    @synchronized(layer) {
        box = objc_getAssociatedObject(layer, &key);
        if (!box) {
            hook(device);
            box = [BOMNewestFrames new];
            box.layer = layer;
            box.queue = [device newCommandQueue];
            box.event = [device newSharedEvent];
            /* filled by signalling: a semaphore may not be freed below the count it was made with */
            box.want = dispatch_semaphore_create(0);
            dispatch_semaphore_signal(box.want);
            box.gate = dispatch_semaphore_create(0);
            for (int i = 0; i < QUEUED; i++) dispatch_semaphore_signal(box.gate);
            box.intervals = [NSMutableString string];
            dispatch_queue_attr_t urgent = dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INTERACTIVE, 0);
            box.listener = [[MTLSharedEventListener alloc] initWithDispatchQueue:dispatch_queue_create("blockintosh.newest-frame", urgent)];
            objc_setAssociatedObject(layer, &key, box, OBJC_ASSOCIATION_RETAIN);
            fprintf(stderr, "BOM_METAL_NEWEST_FRAME on\n");
            __weak BOMNewestFrames *weak = box;
            dispatch_semaphore_t want = box.want;
            NSThread *thread = [[NSThread alloc] initWithBlock:^{
                for (;;) {
                    dispatch_semaphore_wait(want, DISPATCH_TIME_FOREVER);
                    for (BOOL got = NO; !got;) { @autoreleasepool {
                        BOMNewestFrames *mine = weak;
                        CAMetalLayer *surface = mine.layer;
                        if (!surface) return;
                        id<CAMetalDrawable> real = acquire(surface);
                        if (real) {
                            atomic_store(&mine->ready, (void *)CFBridgingRetain(real));
                            got = YES;
                        } else usleep(2000);
                    } }
                }
            }];
            thread.name = @"Blockintosh drawable";
            thread.qualityOfService = NSQualityOfServiceUserInteractive;
            [thread start];
        }
        if (layer.framebufferOnly) layer.framebufferOnly = NO;
        CGSize size = layer.drawableSize;
        NSUInteger width = MAX(1, size.width), height = MAX(1, size.height);
        if (!box.textures || box.width != width || box.height != height || box.format != layer.pixelFormat) {
            MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:layer.pixelFormat
                                                                                         width:width
                                                                                        height:height
                                                                                     mipmapped:NO];
            d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
            d.storageMode = MTLStorageModePrivate;
            NSMutableArray *made = [NSMutableArray array];
            for (int i = 0; i < RING; i++) {
                id<MTLTexture> t = [device newTextureWithDescriptor:d];
                if (!t) return nil;
                t.label = @"Blockintosh frame";
                [made addObject:t];
            }
            /* the last size's frames stay resident for now: the GPU may still be drawing one */
            box.previous = box.textures;
            box.resized = atomic_load(&box->frame);
            box.textures = made;
            box.width = width;
            box.height = height;
            box.format = layer.pixelFormat;
            if (@available(macOS 15.0, *)) {
                id<MTLResidencySet> set = bom_newest_frame_residency(layer);
                [set removeAllAllocations];
                for (id<MTLTexture> t in box.previous) [set addAllocation:t];
                for (id<MTLTexture> t in made) [set addAllocation:t];
                [set commit];
                [set requestResidency];
                box.residency = set;
            }
        } else if (box.previous && atomic_load(&box->frame) > box.resized + 4 * QUEUED) {
            if (@available(macOS 15.0, *)) {
                id<MTLResidencySet> set = box.residency;
                for (id<MTLTexture> t in box.previous) [set removeAllocation:t];
                [set commit];
            }
            box.previous = nil;
        }
    }
    /* at most QUEUED frames on the GPU; a second without one finishing means it is stuck, so don't add to that */
    dispatch_semaphore_wait(box.gate, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC));
    BOMNewestDrawable *mine = [BOMNewestDrawable new];
    @synchronized(box) {
        NSUInteger slot = box.next;
        for (int i = 0; i < RING && atomic_load(&box->busy[slot]); i++) slot = (slot + 1) % RING;
        box.next = (slot + 1) % RING;
        atomic_fetch_add(&box->busy[slot], 1);
        mine.box = box;
        mine.slot = slot;
        mine.texture = box.textures[slot];
        mine.value = atomic_fetch_add(&box->frame, 1) + 1;
        mine.drawableID = (NSUInteger)mine.value;
        if (tracing()) {
            /* One line a second: each interval between frames the renderer started, and how many were shown */
            double now = CACurrentMediaTime();
            if (box.last) [box.intervals appendFormat:@",%.2f", 1000 * (now - box.last)];
            box.last = now;
            atomic_fetch_add(&box->rendered, 1);
            if (!box.second) box.second = now;
            if (now - box.second >= 1) {
                fprintf(stderr, "BOM_METAL_NEWEST_FRAME time=%.3f rendered=%u shown=%u intervals%s\n",
                        CFAbsoluteTimeGetCurrent() + kCFAbsoluteTimeIntervalSince1970, atomic_exchange(&box->rendered, 0),
                        atomic_exchange(&box->shown, 0), box.intervals.UTF8String);
                [box.intervals setString:@""];
                box.second = now;
            }
        }
    }
    return mine;
}
