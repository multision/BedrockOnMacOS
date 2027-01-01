/* A swapchain that presents as D3DMetal does, for native/metal_newest_frame.m. It needs a display and a GPU, no game.
 *
 *   clang -fobjc-arc tests/metal_newest_frame_probe.m -framework Cocoa -framework Metal -framework QuartzCore -o probe
 *   DYLD_INSERT_LIBRARIES=<Blockintosh app>/Contents/Resources/backend/artifacts/libBlockintoshMetal.dylib BOM_GRAPHICS_BACKEND=d3dmetal BOM_METAL_VSYNC=0
 *       BOM_METAL_MAX_FPS=0 BOM_METAL_NEWEST_FRAME=1 ./probe <3|4: Metal version> <seconds> [resize] [check]
 *
 * Prints the frames drawn a second. resize changes the drawable size twice a second. check reads each frame back
 * after drawing it, and fails when it isn't the colour that was drawn. */
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
@interface WineMetalLayer : CAMetalLayer
@end
@implementation WineMetalLayer
@end
#define PASSES 40
static int metal, resize, check;
static double seconds;

static MTLClearColor color(int n) { return MTLClearColorMake((n % 200) / 255., 0.4, 0.2, 1); }

static int run(CAMetalLayer *layer, double *fps)
{
    id<MTLDevice> device = layer.device;
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTL4CommandQueue> queue4 = metal == 4 ? [device newMTL4CommandQueue] : nil;
    id<MTL4CommandBuffer> buffer4 = metal == 4 ? [device newCommandBuffer] : nil;
    id<MTL4CommandAllocator> allocators[4];
    for (int i = 0; i < 4; i++) allocators[i] = metal == 4 ? [device newCommandAllocator] : nil;
    id<MTLSharedEvent> done = [device newSharedEvent];
    if (queue4) [queue4 addResidencySet:layer.residencySet];
    id<MTLBuffer> pixel = [device newBufferWithLength:256 options:MTLResourceStorageModeShared];
    double start = CACurrentMediaTime(), sized = start;
    int n = 0, wrong = 0;
    for (; CACurrentMediaTime() - start < seconds; n++) @autoreleasepool {
        if (resize && CACurrentMediaTime() - sized > 0.5) {
            sized = CACurrentMediaTime();
            layer.drawableSize = layer.drawableSize.width > 1000 ? CGSizeMake(800, 600) : CGSizeMake(1280, 720);
        }
        if (n > 3 && ![done waitUntilSignaledValue:n - 3 timeoutMS:2000]) { fprintf(stderr, "a frame never finished\n"); return 1; }
        id<CAMetalDrawable> drawable = [layer nextDrawable];
        if (!drawable) { n--; continue; }
        if (metal == 4) {
            [allocators[n % 4] reset];
            [buffer4 beginCommandBufferWithAllocator:allocators[n % 4]];
            for (int i = 0; i < PASSES; i++) {
                MTL4RenderPassDescriptor *pass = [MTL4RenderPassDescriptor new];
                pass.colorAttachments[0].texture = drawable.texture;
                pass.colorAttachments[0].loadAction = MTLLoadActionClear;
                pass.colorAttachments[0].storeAction = MTLStoreActionStore;
                pass.colorAttachments[0].clearColor = color(n);
                [[buffer4 renderCommandEncoderWithDescriptor:pass] endEncoding];
            }
            [buffer4 endCommandBuffer];
            [queue4 waitForDrawable:drawable];
            [queue4 commit:&buffer4 count:1];
            [queue4 signalEvent:done value:n + 1];
            [queue4 signalDrawable:drawable];
        } else {
            id<MTLCommandBuffer> buffer = [queue commandBuffer];
            for (int i = 0; i < PASSES; i++) {
                MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor new];
                pass.colorAttachments[0].texture = drawable.texture;
                pass.colorAttachments[0].loadAction = MTLLoadActionClear;
                pass.colorAttachments[0].storeAction = MTLStoreActionStore;
                pass.colorAttachments[0].clearColor = color(n);
                [[buffer renderCommandEncoderWithDescriptor:pass] endEncoding];
            }
            [buffer encodeSignalEvent:done value:n + 1];
            [buffer presentDrawable:drawable];
            [buffer commit];
        }
        if (check) {
            if (![done waitUntilSignaledValue:n + 1 timeoutMS:2000]) { fprintf(stderr, "a frame never finished\n"); return 1; }
            id<MTLCommandBuffer> read = [queue commandBuffer];
            id<MTLBlitCommandEncoder> blit = [read blitCommandEncoder];
            [blit copyFromTexture:drawable.texture sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(5, 5, 0)
                       sourceSize:MTLSizeMake(1, 1, 1) toBuffer:pixel destinationOffset:0 destinationBytesPerRow:256
         destinationBytesPerImage:256];
            [blit endEncoding];
            [read commit];
            [read waitUntilCompleted];
            const unsigned char *bgra = pixel.contents;
            if (abs(bgra[2] - n % 200) > 1 || abs(bgra[1] - 102) > 1) wrong++;
        }
        if (metal == 4) [drawable present];
    }
    *fps = n / (CACurrentMediaTime() - start);
    if (wrong) fprintf(stderr, "%d of %d frames had the wrong colour\n", wrong, n);
    return wrong > 0;
}

int main(int argc, const char **argv)
{
    @autoreleasepool {
        metal = argc > 1 ? atoi(argv[1]) : 4;
        seconds = argc > 2 ? atof(argv[2]) : 2;
        for (int i = 3; i < argc; i++) { resize |= !strcmp(argv[i], "resize"); check |= !strcmp(argv[i], "check"); }
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(80, 120, 1280, 720)
                                                       styleMask:NSWindowStyleMaskTitled
                                                         backing:NSBackingStoreBuffered defer:NO];
        CAMetalLayer *layer = [WineMetalLayer layer];
        layer.device = MTLCreateSystemDefaultDevice();
        layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
        layer.drawableSize = CGSizeMake(1280, 720);
        layer.displaySyncEnabled = NO;
        layer.framebufferOnly = NO;
        window.contentView.wantsLayer = YES;
        window.contentView.layer = layer;
        [window orderFrontRegardless];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 2), dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0), ^{
            double fps = 0;
            int failed = run(layer, &fps);
            printf("metal=%d fps=%.0f %s\n", metal, fps, failed ? "FAILED" : "ok");
            fflush(stdout);
            _exit(failed);
        });
        [app run];
    }
}
