// dockshot: CLI helper for clean user-domain Dock import and direct CGDisplay screenshot.
// Usage:
//   dockshot dock <clean_dock.plist>   -> imports com.apple.dock via uid=501 defaults + posts reload notifications
//   dockshot shot <out.png>            -> captures main display via CGDisplayCreateImage (fallback CGWindowList)
#import <Cocoa/Cocoa.h>
#import <ApplicationServices/ApplicationServices.h>
#import <ImageIO/ImageIO.h>
#include <dlfcn.h>

#include <sys/wait.h>
#include <unistd.h>
#include <notify.h>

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

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 3) { fprintf(stderr, "usage: dockshot dock <plist> | dockshot shot <png>\n"); return 2; }
        NSString *mode = [NSString stringWithUTF8String:argv[1]];
        NSString *arg = [NSString stringWithUTF8String:argv[2]];
        if ([mode isEqualToString:@"shot"]) {
            typedef CGImageRef (*DispShotFn)(CGDirectDisplayID);
            typedef CGImageRef (*WinShotFn)(CGRect, uint32_t, uint32_t, uint32_t);
            DispShotFn fn1 = (DispShotFn)dlsym(RTLD_DEFAULT, "CGDisplayCreateImage");
            WinShotFn fn2 = (WinShotFn)dlsym(RTLD_DEFAULT, "CGWindowListCreateImage");
            CGImageRef img = fn1 ? fn1(CGMainDisplayID()) : NULL;
            if (!img && fn2) img = fn2(CGRectInfinite, 0 /*onScreenOnly*/, 0, 0);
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
