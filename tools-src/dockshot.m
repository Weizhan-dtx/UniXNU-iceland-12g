// dockshot: CLI helper for clean user-domain Dock import and direct CGDisplay screenshot.
// Usage:
//   dockshot dock <clean_dock.plist>   -> imports com.apple.dock via uid=501 defaults + posts reload notifications
//   dockshot shot <out.png>            -> captures main display via CGDisplayCreateImage (fallback CGWindowList)
#import <Cocoa/Cocoa.h>
#import <ApplicationServices/ApplicationServices.h>
#import <ImageIO/ImageIO.h>
#import <CoreAudio/CoreAudio.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <dlfcn.h>

#include <sys/wait.h>
#include <unistd.h>
#include <notify.h>
#include <zlib.h>
#include <sys/stat.h>


static int runAsUser501(NSString *path, NSArray *args) {
    pid_t pid = fork();
    if (pid == 0) {
        setgid(20);
        setuid(501);
        chdir("/Users/unixnu");
        NSMutableArray *a = [NSMutableArray arrayWithArray:args];
        const char **argv = (const char **)calloc(a.count + 2, sizeof(char *));
        argv[0] = [path fileSystemRepresentation];
        for (NSUInteger i = 0; i < a.count; ++i) argv[i + 1] = [a[i] UTF8String];
        argv[a.count + 1] = NULL;
        execv(argv[0], (char *const *)argv);
        exit(127);
    }
    if (pid < 0) return -1;
    int st = 0;
    waitpid(pid, &st, 0);
    return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}


static uint32_t rd32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1]<<8) | ((uint32_t)p[2]<<16) | ((uint32_t)p[3]<<24); }
static uint64_t rd64(const uint8_t *p) { return (uint64_t)rd32(p) | ((uint64_t)rd32(p+4)<<32); }
static size_t align8(size_t n) { return (n + 7u) & ~7u; }

static int extractGpuBundle(NSString *pkgPath, NSString *outDir) {
    NSData *d = [NSData dataWithContentsOfFile:pkgPath];
    if (!d || d.length < 24) { printf("NGPU_READ_FAIL\n"); return 1; }
    const uint8_t *b = (const uint8_t *)d.bytes;
    size_t len = d.length;
    if (memcmp(b, "NGPUADD2", 8) != 0) { printf("NGPU_MAGIC_BAD\n"); return 2; }
    uint32_t count = rd32(b + 8);
    uint64_t total = rd64(b + 16);
    if (total != len || count > 512) { printf("NGPU_SIZE_BAD len=%zu total=%llu count=%u\n", len, (unsigned long long)total, count); return 3; }
    size_t pos = 24;
    int extracted = 0;
    for (uint32_t i = 0; i < count; ++i) {
        if (pos + 24 > len) break;
        uint32_t nlen = rd32(b + pos);
        uint64_t usize = rd64(b + pos + 8);
        uint64_t csize = rd64(b + pos + 16);
        size_t nend = pos + 24 + nlen;
        if (nlen == 0 || nlen > 160 || nend > len) break;
        size_t ds = pos + 24 + align8(nlen);
        size_t next = ds + align8(csize);
        if (ds + csize > len) break;
        NSString *name = [[NSString alloc] initWithBytes:b + pos + 24 length:strlen((const char *)(b + pos + 24)) encoding:NSUTF8StringEncoding];
        if ([name hasPrefix:@"GPUBundles/NativeAdrenoMetal.bundle/"] && usize > 0 && usize < (64ULL*1024*1024)) {
            NSString *rel = [name substringFromIndex:[@"GPUBundles/" length]];
            NSString *dst = [outDir stringByAppendingPathComponent:rel];
            NSString *parent = [dst stringByDeletingLastPathComponent];
            [[NSFileManager defaultManager] createDirectoryAtPath:parent withIntermediateDirectories:YES attributes:nil error:nil];
            uint8_t *dstBuf = (uint8_t *)malloc((size_t)usize);
            if (dstBuf) {
                unsigned long dstLen = (unsigned long)usize;
                int zrc = uncompress(dstBuf, &dstLen, b + ds, (unsigned long)csize);
                if (zrc == Z_OK && dstLen == usize) {
                    NSData *outData = [NSData dataWithBytes:dstBuf length:(NSUInteger)usize];
                    BOOL ok = [outData writeToFile:dst atomically:YES];
                    chmod([dst fileSystemRepresentation], [rel hasSuffix:@"NMAdrenoMetal"] ? 0755 : 0644);
                    printf("EXTRACTED_GPUBUNDLE %s ok=%d size=%llu\n", [rel UTF8String], ok?1:0, (unsigned long long)usize);
                    fflush(stdout);
                    if (ok) extracted++;
                } else {
                    printf("ZLIB_FAIL %s zrc=%d\n", [name UTF8String], zrc);
                }
                free(dstBuf);
            }
        }
        pos = next;
    }
    printf("GPU_EXTRACT_DONE count=%d\n", extracted);
    fflush(stdout);
    return extracted > 0 ? 0 : 4;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 2) { fprintf(stderr, "usage\n"); return 2; }
        NSString *mode = [NSString stringWithUTF8String:argv[1]];
        NSString *arg = argc >= 3 ? [NSString stringWithUTF8String:argv[2]] : @"";
        if ([mode isEqualToString:@"vol"]) {
            int pct = [arg intValue]; if (pct < 0) pct = 0; if (pct > 100) pct = 100;
            Float32 scalar = (Float32)pct / 100.0f;
            AudioDeviceID dev = kAudioObjectUnknown;
            UInt32 sz = sizeof(dev);
            AudioObjectPropertyAddress addr = { kAudioHardwarePropertyDefaultOutputDevice, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain };
            OSStatus st = AudioObjectGetPropertyData(kAudioObjectSystemObject, &addr, 0, NULL, &sz, &dev);
            if (st == noErr && dev != kAudioObjectUnknown) {
                AudioObjectPropertyAddress va = { kAudioDevicePropertyVolumeScalar, kAudioDevicePropertyScopeOutput, kAudioObjectPropertyElementMain };
                AudioObjectSetPropertyData(dev, &va, 0, NULL, sizeof(scalar), &scalar);
                // Also set master element 0 fallback
                AudioObjectPropertyAddress va0 = { kAudioDevicePropertyVolumeScalar, kAudioDevicePropertyScopeOutput, 0 };
                AudioObjectSetPropertyData(dev, &va0, 0, NULL, sizeof(scalar), &scalar);
            }
            printf("VOL_SET=%d st=%d\n", pct, (int)st);
            return (st == noErr) ? 0 : 1;
        }
        if ([mode isEqualToString:@"extract_gpu"]) { if (argc < 4) return 2; return extractGpuBundle(arg, [NSString stringWithUTF8String:argv[3]]); }
        if ([mode isEqualToString:@"sethz"]) {
            uint32_t hz = (uint32_t)[arg intValue];
            if (hz != 60u && hz != 90u && hz != 120u && hz != 144u) { printf("SETHZ_BAD_HZ=%u\n", hz); return 2; }
            void *ioh = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_LAZY);
            typedef CFMutableDictionaryRef (*MatchFn)(const char *);
            typedef uint32_t (*GetSvcFn)(uint32_t, CFMutableDictionaryRef);
            typedef int32_t (*SetPropsFn)(uint32_t, CFTypeRef);
            MatchFn matchFn = ioh ? (MatchFn)dlsym(ioh, "IOServiceMatching") : NULL;
            GetSvcFn getSvcFn = ioh ? (GetSvcFn)dlsym(ioh, "IOServiceGetMatchingService") : NULL;
            SetPropsFn setPropsFn = ioh ? (SetPropsFn)dlsym(ioh, "IORegistryEntrySetCFProperties") : NULL;
            if (!matchFn || !getSvcFn || !setPropsFn) { printf("SETHZ_SYMS_FAIL\n"); return 1; }
            uint32_t svc = getSvcFn(0, matchFn("AppleARMBacklight"));
            if (!svc) { printf("SETHZ_NO_SVC\n"); return 3; }
            NSDictionary *req = @{@"dpu-dfps-set": [NSNumber numberWithUnsignedInt:hz]};
            int32_t rc = setPropsFn(svc, (__bridge CFTypeRef)req);
            printf("SETHZ_SET_HZ=%u rc=%d\n", hz, (int)rc);
            fflush(stdout);
            return (rc == 0) ? 0 : 4;
        }
        if ([mode isEqualToString:@"sckshot"]) {
            __block CGImageRef captured = NULL;
            __block BOOL doneFlag = NO;
            __block NSString *errMsg = @"timeout";
            [SCShareableContent getShareableContentWithCompletionHandler:^(SCShareableContent * _Nullable content, NSError * _Nullable error) {
                if (error || !content || content.displays.count == 0) {
                    errMsg = error ? [error description] : @"no display";
                    doneFlag = YES;
                    return;
                }
                SCDisplay *disp = content.displays.firstObject;
                SCContentFilter *filt = [[SCContentFilter alloc] initWithDisplay:disp excludingWindows:@[]];
                SCStreamConfiguration *cfg = [[SCStreamConfiguration alloc] init];
                CGFloat scale = filt.pointPixelScale;
                if (scale < 1.0) scale = 2.0;
                cfg.width = (size_t)(filt.contentRect.size.width * scale);
                cfg.height = (size_t)(filt.contentRect.size.height * scale);
                [SCScreenshotManager captureImageWithFilter:filt configuration:cfg completionHandler:^(CGImageRef _Nullable image, NSError * _Nullable error2) {
                    if (image) { CGImageRetain(image); captured = image; }
                    else errMsg = error2 ? [error2 description] : @"capture nil";
                    doneFlag = YES;
                }];
            }];
            NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:15.0];
            while (!doneFlag && [[NSDate date] compare:deadline] == NSOrderedAscending) {
                [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
            }
            if (!captured) { printf("SCK_SHOT_FAIL %s\n", [errMsg UTF8String] ?: "unknown"); fflush(stdout); return 1; }
            NSURL *u = [NSURL fileURLWithPath:arg];
            CGImageDestinationRef dest = CGImageDestinationCreateWithURL((__bridge CFURLRef)u, CFSTR("public.png"), 1, NULL);
            if (!dest) { CGImageRelease(captured); printf("SCK_DEST_FAIL\n"); return 2; }
            CGImageDestinationAddImage(dest, captured, NULL);
            BOOL ok = CGImageDestinationFinalize(dest);
            size_t iw = (size_t)CGImageGetWidth(captured), ih = (size_t)CGImageGetHeight(captured);
            CFRelease(dest); CGImageRelease(captured);
            printf("SCK_SHOT_OK=%d size=%zux%zu\n", ok ? 1 : 0, iw, ih);
            return ok ? 0 : 3;
        }
        if ([mode isEqualToString:@"dfps"]) {
            void *ioh = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_LAZY);
            if (!ioh) { printf("DFPS_IOKIT_DLOPEN_FAIL\n"); return 1; }
            typedef CFMutableDictionaryRef (*MatchFn)(const char *);
            typedef uint32_t (*GetSvcFn)(uint32_t, CFMutableDictionaryRef);
            typedef int32_t (*SetPropsFn)(uint32_t, CFTypeRef);
            typedef CFTypeRef (*GetPropFn)(uint32_t, CFStringRef, CFTypeRef, uint32_t);
            MatchFn matchFn = (MatchFn)dlsym(ioh, "IOServiceMatching");
            GetSvcFn getSvcFn = (GetSvcFn)dlsym(ioh, "IOServiceGetMatchingService");
            SetPropsFn setPropsFn = (SetPropsFn)dlsym(ioh, "IORegistryEntrySetCFProperties");
            GetPropFn getPropFn = (GetPropFn)dlsym(ioh, "IORegistryEntryCreateCFProperty");
            if (!matchFn || !getSvcFn || !setPropsFn || !getPropFn) { printf("DFPS_SYMS_MISSING\n"); return 1; }
            uint32_t svc = getSvcFn(0, matchFn("AppleARMBacklight"));
            if (!svc) { printf("DFPS_NO_BACKLIGHT_SVC\n"); return 2; }
            for (int i = 0; i < 3; ++i) {
                NSDictionary *req = @{@"dpu-dfps-stat": @1};
                int32_t rc = setPropsFn(svc, (__bridge CFTypeRef)req);
                CFTypeRef pr = getPropFn(svc, CFSTR("dpu-dfps-res"), NULL, 0);
                NSString *s = pr ? [(__bridge NSString *)pr copy] : @"";
                if (pr) CFRelease(pr);
                int f0 = 0, f1 = 0, chz = 0;
                if (s.length) {
                    for (NSString *p in [s componentsSeparatedByString:@" "]) {
                        if ([p hasPrefix:@"c="]) chz = [[p substringFromIndex:2] intValue];
                        if ([p hasPrefix:@"f="]) {
                            NSArray *sl = [[p substringFromIndex:2] componentsSeparatedByString:@"/"];
                            f0 = [[sl objectAtIndex:0] intValue];
                            if (sl.count > 1) f1 = [[sl objectAtIndex:1] intValue];
                        }
                    }
                }
                printf("DFPS_SAMPLE_%d rc=%d c=%d f=%d/%d estHz=%d/%d raw=%s\n", i, (int)rc, chz, f0, f1, f0*5, f1*5, [s UTF8String] ?: "");
                fflush(stdout);
                if (i < 2) usleep(400000);
            }
            return 0;
        }
        if ([mode isEqualToString:@"wins"]) {
            void *cgh = dlopen("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics", RTLD_LAZY);
            typedef CFArrayRef (*ListWinFn)(uint32_t, uint32_t);
            ListWinFn listFn = cgh ? (ListWinFn)dlsym(cgh, "CGWindowListCopyWindowInfo") : NULL;
            if (!listFn) { printf("WINS_SYM_FAIL\n"); return 1; }
            CFArrayRef raw = listFn(1 /*kCGWindowListOptionOnScreenOnly*/, 0 /*kCGNullWindowID*/);
            NSArray *list = (__bridge_transfer NSArray *)raw;
            int cnt0 = 0;
            for (id obj in list) {
                if (![obj isKindOfClass:[NSDictionary class]]) continue;
                NSDictionary *w = (NSDictionary *)obj;
                NSNumber *lay = w[(__bridge NSString *)kCGWindowLayer];
                NSNumber *alp = w[(__bridge NSString *)kCGWindowAlpha];
                NSString *owner = w[(__bridge NSString *)kCGWindowOwnerName] ?: @"?";
                NSString *wn = w[(__bridge NSString *)kCGWindowName] ?: @"";
                NSDictionary *bd = w[(__bridge NSString *)kCGWindowBounds];
                CGRect r = CGRectZero;
                if (bd) CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)bd, &r);
                if ([lay intValue] == 0 && [alp floatValue] > 0.01f && r.size.width > 80 && r.size.height > 80) cnt0++;
                if (cnt0 <= 35) {
                    printf("WIN layer=%d alpha=%.2f w=%.0f h=%.0f x=%.0f y=%.0f owner=%s name=%s\n",
                           [lay intValue], [alp doubleValue], r.size.width, r.size.height, r.origin.x, r.origin.y,
                           [owner UTF8String] ?: "?", [wn UTF8String] ?: "");
                }
            }
            printf("ONSCREEN_WINDOWS_TOTAL=%lu LAYER0_APPS=%d\n", (unsigned long)list.count, cnt0);
            fflush(stdout);
            return 0;
        }
        if ([mode isEqualToString:@"shot"]) {
            typedef CGImageRef (*DispShotFn)(CGDirectDisplayID);
            typedef CGImageRef (*WinShotFn)(CGRect, uint32_t, uint32_t, uint32_t);
            DispShotFn fn1 = (DispShotFn)dlsym(RTLD_DEFAULT, "CGDisplayCreateImage");
            WinShotFn fn2 = (WinShotFn)dlsym(RTLD_DEFAULT, "CGWindowListCreateImage");
            CGImageRef img = fn1 ? fn1(CGMainDisplayID()) : NULL;
            if (!img && fn2) img = fn2(CGRectInfinite, 1 /*kCGWindowListOptionOnScreenOnly*/, 0, 0);
            if (!img) { printf("CG_SHOT_NULL\n"); return 1; }
            NSURL *u = [NSURL fileURLWithPath:arg];
            CGImageDestinationRef dest = CGImageDestinationCreateWithURL((__bridge CFURLRef)u, CFSTR("public.png"), 1, NULL);
            if (!dest) { CGImageRelease(img); printf("CG_DEST_FAIL\n"); return 2; }
            CGImageDestinationAddImage(dest, img, NULL);
            BOOL ok = CGImageDestinationFinalize(dest);
            size_t iw = (size_t)CGImageGetWidth(img), ih = (size_t)CGImageGetHeight(img);
            CFRelease(dest); CGImageRelease(img);
            printf("CG_SHOT_OK=%d size=%zux%zu\n", ok ? 1 : 0, iw, ih);
            return ok ? 0 : 3;
        }
        if ([mode isEqualToString:@"dock"]) {
            int rc = runAsUser501(@"/usr/bin/defaults", @[@"import", @"com.apple.dock", arg]);
            printf("DOCK_IMPORT_RC=%d\n", rc); fflush(stdout);
            notify_post("com.apple.dock.prefs");
            notify_post("com.apple.dock");
            notify_post("com.apple.preferences.changed");
            usleep(500000);
            // Verify via uid501 defaults read whether Creator Studio persists in cfprefsd
            printf("DOCK_NOTIFY_POSTED=1\n");
            return rc;
        }
        return 2;
    }
}
