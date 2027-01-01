// PadInstaller - "软件中心" (Domestic fast official CDN software store, no Apple ID needed).
#import <Cocoa/Cocoa.h>

@interface PKAppItem : NSObject
@property (copy) NSString *name;
@property (copy) NSString *shortIcon;
@property (assign) NSColor *brandColor;
@property (copy) NSString *desc;
@property (copy) NSString *cat;
@property (copy) NSString *url;        // direct URL, or official download URL for Safari mode
@property (copy) NSString *jsonConfig; // optional JSON config URL (QQ live config)
@property (copy) NSString *jsonKey;    // JSON key to extract (e.g. macOS.downloadUrl)
@property (copy) NSString *extHint;    // "dmg" or "zip"
@property (copy) NSString *siteURL;    // homepage button
@property (assign) NSInteger mode;     // 0 = auto download+install, 1 = Safari download + auto monitor install
@end
@implementation PKAppItem
@end

@interface PKIconView : NSView
@property (strong) NSColor *bgColor;
@property (copy) NSString *label;
@end
@implementation PKIconView
- (void)drawRect:(NSRect)r {
    (void)r;
    NSBezierPath *bp = [NSBezierPath bezierPathWithRoundedRect:self.bounds xRadius:13 yRadius:13];
    [(self.bgColor ?: [NSColor systemBlueColor]) setFill];
    [bp fill];
    NSDictionary *attr = @{
        NSFontAttributeName: [NSFont systemFontOfSize:(self.label.length > 1 ? 20.0 : 27.0) weight:NSFontWeightBold],
        NSForegroundColorAttributeName: [NSColor whiteColor]
    };
    NSSize sz = [self.label sizeWithAttributes:attr];
    [self.label drawAtPoint:NSMakePoint(NSMidX(self.bounds)-sz.width*0.5, NSMidY(self.bounds)-sz.height*0.5) withAttributes:attr];
}
@end

@interface PKCardView : NSView
@end
@implementation PKCardView
- (void)drawRect:(NSRect)r {
    (void)r;
    NSBezierPath *bp = [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(self.bounds, 1, 1) xRadius:14 yRadius:14];
    [[NSColor colorWithWhite:0.5 alpha:0.11] setFill];
    [bp fill];
}
@end

@interface PKController : NSObject <NSApplicationDelegate>
@property (strong) NSWindow *window;
@property (strong) NSView *cardsContainer;
@property (strong) NSScrollView *sv;
@property (strong) NSTextField *urlField;
@property (strong) NSTextView *logView;
@property (strong) NSTextField *statusLabel;
@property (strong) NSButton *installLinkBtn;
@property (strong) dispatch_queue_t workQueue;
@property (strong) NSArray *catalog;
@property (copy) NSString *selectedCat;
@end

static int runTask(NSString *launch, NSArray *args, NSString **outLog) {
    NSTask *t = [[NSTask alloc] init];
    t.launchPath = launch; t.arguments = args ?: @[];
    NSPipe *p = [NSPipe pipe];
    t.standardOutput = p; t.standardError = p;
    @try {
        [t launch];
        NSData *d = [p.fileHandleForReading readDataToEndOfFile];
        [t waitUntilExit];
        if (outLog) *outLog = [[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding] ?: @"";
        return t.terminationStatus;
    } @catch (NSException *ex) {
        if (outLog) *outLog = [ex description];
        return -1;
    }
}

static NSString *humanMB(unsigned long long b) {
    return [NSString stringWithFormat:@"%.1f MB", b / 1048576.0];
}

@implementation PKController

- (NSArray *)buildCatalog {
    NSMutableArray *a = [NSMutableArray array];
    void (^add)(NSString *, NSString *, NSColor *, NSString *, NSString *, NSString *, NSString *, NSString *, NSString *, NSString *, NSInteger) =
    ^(NSString *name, NSString *icon, NSColor *col, NSString *desc, NSString *cat, NSString *url, NSString *jc, NSString *jk, NSString *eh, NSString *site, NSInteger mode) {
        PKAppItem *it = [PKAppItem new];
        it.name=name; it.shortIcon=icon; it.brandColor=col; it.desc=desc; it.cat=cat;
        it.url=url; it.jsonConfig=jc; it.jsonKey=jk; it.extHint=eh; it.siteURL=site; it.mode=mode;
        [a addObject:it];
    };
    add(@"微信", @"微", [NSColor colorWithRed:0.09 green:0.78 blue:0.32 alpha:1], @"腾讯官方微信 Mac 版（Universal 原生支持 M 芯片，官方高速 CDN）", @"社交聊天", @"https://dldir1v6.qq.com/weixin/Universal/Mac/WeChatMac.dmg", nil, nil, @"dmg", @"https://mac.weixin.qq.com/", 0);
    add(@"QQ", @"Q", [NSColor colorWithRed:0.18 green:0.55 blue:0.98 alpha:1], @"腾讯官方 QQ（实时读取官网配置，自动获取最新版 Intel+Apple Silicon 通用包）", @"社交聊天", nil, @"https://qq-web.cdn-go.cn/im.qq.com_new/latest/rainbow/pcConfig.json", @"macOS.downloadUrl", @"dmg", @"https://im.qq.com/index/#/macos", 0);
    add(@"网易云音乐", @"云", [NSColor colorWithRed:0.88 green:0.15 blue:0.18 alpha:1], @"网易官方最新版（自动调起 Safari 高速下载并监控下载完成后自动安装）", @"音乐", @"https://music.163.com/api/osx/download/latest", nil, nil, @"dmg", @"https://music.163.com/download", 1);
    add(@"QQ音乐", @"Q音", [NSColor colorWithRed:0.15 green:0.75 blue:0.45 alpha:1], @"腾讯官方 QQ音乐（在打开的官网页面点 Mac 下载，下载完成后自动安装）", @"音乐", @"https://y.qq.com/download/index.html", nil, nil, @"dmg", @"https://y.qq.com/download/index.html", 1);
    add(@"抖音", @"音", [NSColor colorWithRed:0.12 green:0.13 blue:0.16 alpha:1], @"抖音官方 Mac 客户端（Universal 通用版，字节官方 CDN 高速下载）", @"视频娱乐", @"https://lf-douyin-pc-web.douyinstatic.com/obj/douyin-pc-web/douyin-pc-client/7044145585217083655/releases/593955887/8.8.1/darwin-universal/douyin-v8.8.1-darwin-universal.dmg", nil, nil, @"dmg", @"https://www.douyin.com/", 0);
    add(@"哔哩哔哩", @"B", [NSColor colorWithRed:0.95 green:0.35 blue:0.56 alpha:1], @"B站官方 Mac 客户端（官方固定最新版直链，高速下载）", @"视频娱乐", @"https://dl.hdslb.com/mobile/fixed/pc_electron_mac/bili_mac.dmg", nil, nil, @"dmg", @"https://app.bilibili.com/", 0);
    add(@"WPS Office", @"W", [NSColor colorWithRed:0.92 green:0.24 blue:0.18 alpha:1], @"金山 WPS 办公套件（官网下载 Mac 版后自动安装）", @"办公必备", @"https://www.wps.cn/product/wpsoffice", nil, nil, @"dmg", @"https://www.wps.cn/", 1);
    add(@"搜狗输入法", @"S", [NSColor colorWithRed:0.95 green:0.55 blue:0.10 alpha:1], @"搜狗拼音输入法官方版（官方 zip 安装包，下载后自动解压安装）", @"实用工具", @"https://ime.gtimg.com/pc/sogou_mac_625f_new_guanwang.zip", nil, nil, @"zip", @"https://shurufa.sogou.com/mac", 0);
    add(@"Google Chrome", @"C", [NSColor colorWithRed:0.20 green:0.50 blue:0.95 alpha:1], @"谷歌 Chrome 浏览器官方版（Universal 包含 arm64，下载网页/软件更方便）", @"实用工具", @"https://dl.google.com/chrome/mac/universal/stable/GGRO/googlechrome.dmg", nil, nil, @"dmg", @"https://www.google.cn/chrome/", 0);
    add(@"VS Code", @"VS", [NSColor colorWithRed:0.12 green:0.56 blue:0.90 alpha:1], @"微软 Visual Studio Code（官方最新 arm64 原生包自动下载安装）", @"实用工具", @"https://update.code.visualstudio.com/latest/darwin-arm64/stable", nil, nil, @"zip", @"https://code.visualstudio.com/", 0);
    add(@"Steam 游戏平台", @"S", [NSColor colorWithRed:0.16 green:0.26 blue:0.36 alpha:1], @"全球游戏平台 Steam 官方 Mac 安装器（安装后可下载 CS2/Dota2 等支持 Mac 的游戏）", @"游戏", @"https://media.cdn.queniuqe.com/client/installer/steam.dmg", nil, nil, @"dmg", @"https://store.steampowered.com/about/", 0);
    add(@"Minecraft 我的世界", @"M", [NSColor colorWithRed:0.35 green:0.62 blue:0.24 alpha:1], @"Minecraft 官网下载 Mac 启动器（下载完成后自动安装，优先选择原生 arm64 Java 运行更流畅）", @"游戏", @"https://www.minecraft.net/zh-hans/download", nil, nil, @"dmg", @"https://www.minecraft.net/zh-hans/download", 1);
    add(@"IINA 播放器", @"I", [NSColor colorWithRed:0.35 green:0.25 blue:0.75 alpha:1], @"开源现代视频播放器（GitHub 海外源，下载速度取决于网络）", @"视频娱乐", @"https://api.github.com/repos/iina/iina/releases/latest", @"GH", nil, @"dmg", @"https://iina.io/", 0);
    return a;
}

- (void)appendLog:(NSString *)msg {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!self.logView) return;
        NSString *line = [NSString stringWithFormat:@"%@\n", msg ?: @""];
        NSTextStorage *ts = self.logView.textStorage;
        [ts appendAttributedString:[[NSAttributedString alloc] initWithString:line attributes:@{
            NSFontAttributeName: [NSFont monospacedSystemFontOfSize:12.0 weight:NSFontWeightRegular],
            NSForegroundColorAttributeName: [NSColor labelColor]
        }]];
        [self.logView scrollRangeToVisible:NSMakeRange(ts.length, 0)];
    });
}

- (void)setStatus:(NSString *)s {
    dispatch_async(dispatch_get_main_queue(), ^{ self.statusLabel.stringValue = s ?: @"就绪"; });
}
- (void)setBusyUI:(BOOL)busy {
    dispatch_async(dispatch_get_main_queue(), ^{ self.installLinkBtn.enabled = !busy; });
}

- (NSString *)destAppFolder {
    NSFileManager *fm = [NSFileManager defaultManager];
    if ([fm isWritableFileAtPath:@"/Applications"]) return @"/Applications";
    NSString *uapps = @"/Users/unixnu/Applications";
    [fm createDirectoryAtPath:uapps withIntermediateDirectories:YES attributes:nil error:nil];
    return uapps;
}

- (void)runPkgInstaller:(NSString *)pkgPath {
    NSString *qdir = @"/private/var/tmp/pad_pkg_queue";
    [[NSFileManager defaultManager] createDirectoryAtPath:qdir withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions: @0777} error:nil];
    NSString *tok = [[NSUUID UUID] UUIDString];
    NSString *qpkg = [qdir stringByAppendingPathComponent:[NSString stringWithFormat:@"%@.pkg", tok]];
    NSString *qres = [qdir stringByAppendingPathComponent:[NSString stringWithFormat:@"%@.result", tok]];
    [[NSFileManager defaultManager] copyItemAtPath:pkgPath toPath:qpkg error:nil];
    if ([[NSFileManager defaultManager] fileExistsAtPath:qpkg]) {
        [self appendLog:@"已提交 .pkg 至系统后台安装队列（免密码安装）…"];
        for (int i = 0; i < 90; ++i) {
            if ([[NSFileManager defaultManager] fileExistsAtPath:qres]) {
                NSString *res = [NSString stringWithContentsOfFile:qres encoding:NSUTF8StringEncoding error:nil];
                [self appendLog:[NSString stringWithFormat:@"安装结果: %@", [res stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]]]];
                [[NSFileManager defaultManager] removeItemAtPath:qpkg error:nil];
                return;
            }
            [NSThread sleepForTimeInterval:1.0];
        }
    }
    NSString *log = nil;
    int rc = runTask(@"/usr/sbin/installer", @[@"-pkg", pkgPath, @"-target", @"/"], &log);
    [self appendLog:[NSString stringWithFormat:@"installer rc=%d: %@", rc, log]];
}

- (NSString *)findAppInDir:(NSString *)dir {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSArray *items = [fm contentsOfDirectoryAtPath:dir error:nil];
    for (NSString *n in items) if ([n hasSuffix:@".app"]) return [dir stringByAppendingPathComponent:n];
    for (NSString *n in items) {
        NSString *sub = [dir stringByAppendingPathComponent:n];
        BOOL isDir = NO;
        if (![n hasPrefix:@"."] && [fm fileExistsAtPath:sub isDirectory:&isDir] && isDir) {
            for (NSString *s in ([fm contentsOfDirectoryAtPath:sub error:nil] ?: @[])) {
                if ([s hasSuffix:@".app"]) return [sub stringByAppendingPathComponent:s];
            }
        }
    }
    return nil;
}

- (NSString *)copyAndFinalizeApp:(NSString *)srcApp {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *base = [srcApp lastPathComponent];
    NSString *dst = [[self destAppFolder] stringByAppendingPathComponent:base];
    [self appendLog:[NSString stringWithFormat:@"正在拷贝到 %@", dst]];
    if ([fm fileExistsAtPath:dst]) [fm removeItemAtPath:dst error:nil];
    NSString *log = nil;
    int rc = runTask(@"/usr/bin/ditto", @[srcApp, dst], &log);
    if (rc != 0) {
        NSString *uapps = @"/Users/unixnu/Applications";
        [fm createDirectoryAtPath:uapps withIntermediateDirectories:YES attributes:nil error:nil];
        dst = [uapps stringByAppendingPathComponent:base];
        if ([fm fileExistsAtPath:dst]) [fm removeItemAtPath:dst error:nil];
        rc = runTask(@"/usr/bin/ditto", @[srcApp, dst], &log);
        if (rc != 0) { [self appendLog:[NSString stringWithFormat:@"拷贝失败: %@", log]]; return nil; }
    }
    runTask(@"/usr/bin/xattr", @[@"-cr", dst], nil);
    int crc = runTask(@"/usr/bin/codesign", @[@"--verify", @"--deep", @"--strict", dst], &log);
    if (crc != 0) {
        runTask(@"/usr/bin/codesign", @[@"--force", @"--deep", @"--sign", @"-", @"--pagesize", @"4096", dst], nil);
    }
    NSString *lsreg = @"/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister";
    if ([fm fileExistsAtPath:lsreg]) runTask(lsreg, @[@"-f", dst], nil);
    return dst;
}

- (NSString *)installPackageSync:(NSString *)path name:(NSString *)name {
    NSString *low = [path lowercaseString];
    NSString *work = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"pki_%@", [[NSUUID UUID] UUIDString]]];
    [[NSFileManager defaultManager] createDirectoryAtPath:work withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *installedApp = nil;
    if ([low hasSuffix:@".dmg"]) {
        NSString *mnt = [work stringByAppendingPathComponent:@"mnt"];
        [[NSFileManager defaultManager] createDirectoryAtPath:mnt withIntermediateDirectories:YES attributes:nil error:nil];
        NSString *log = nil;
        int rc = runTask(@"/usr/bin/hdiutil", @[@"attach", @"-nobrowse", @"-noautoopen", @"-readonly", @"-mountpoint", mnt, path], &log);
        if (rc == 0) {
            NSString *app = [self findAppInDir:mnt];
            if (app) installedApp = [self copyAndFinalizeApp:app];
            else {
                for (NSString *n in ([[NSFileManager defaultManager] contentsOfDirectoryAtPath:mnt error:nil] ?: @[])) {
                    if ([n hasSuffix:@".pkg"]) [self runPkgInstaller:[mnt stringByAppendingPathComponent:n]];
                }
                if (!installedApp) installedApp = @"PKG_OK";
            }
            runTask(@"/usr/bin/hdiutil", @[@"detach", mnt, @"-force"], nil);
        } else {
            [self appendLog:[NSString stringWithFormat:@"挂载 DMG 失败: %@", log]];
        }
    } else if ([low hasSuffix:@".zip"]) {
        NSString *ex = [work stringByAppendingPathComponent:@"ex"];
        [[NSFileManager defaultManager] createDirectoryAtPath:ex withIntermediateDirectories:YES attributes:nil error:nil];
        int zrc = runTask(@"/usr/bin/ditto", @[@"-x", @"-k", path, ex], nil);
        if (zrc == 0) {
            NSString *app = [self findAppInDir:ex];
            if (app) installedApp = [self copyAndFinalizeApp:app];
            else {
                // Some zips (like Sogou input method) contain an installer .app or .pkg inside
                for (NSString *n in ([[NSFileManager defaultManager] contentsOfDirectoryAtPath:ex error:nil] ?: @[])) {
                    if ([n hasSuffix:@".pkg"]) [self runPkgInstaller:[ex stringByAppendingPathComponent:n]];
                }
            }
        } else {
            [self appendLog:@"ZIP 解压失败"];
        }
    } else if ([low hasSuffix:@".pkg"]) {
        [self runPkgInstaller:path];
        installedApp = @"PKG_OK";
    }
    [[NSFileManager defaultManager] removeItemAtPath:work error:nil];

    if (installedApp) {
        if ([installedApp isEqualToString:@"PKG_OK"]) {
            [self setStatus:[NSString stringWithFormat:@"%@ 安装完成", name]];
            [self appendLog:[NSString stringWithFormat:@"%@ 安装完成", name]];
        } else {
            [self setStatus:[NSString stringWithFormat:@"已安装 %@", [installedApp lastPathComponent]]];
            [self appendLog:[NSString stringWithFormat:@"安装完成：%@", installedApp]];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            NSAlert *al = [[NSAlert alloc] init];
            al.messageText = [NSString stringWithFormat:@"%@ 安装完成", name];
            al.informativeText = installedApp && ![installedApp isEqualToString:@"PKG_OK"] ? [NSString stringWithFormat:@"已安装到：\n%@", installedApp] : @"安装已完成，可在启动台或应用程序中找到。";
            [al addButtonWithTitle:@"立即打开"];
            [al addButtonWithTitle:@"好"];
            if ([al runModal] == NSAlertFirstButtonReturn && ![installedApp isEqualToString:@"PKG_OK"]) {
                [[NSWorkspace sharedWorkspace] openURL:[NSURL fileURLWithPath:installedApp]];
            }
        });
    } else {
        [self setStatus:[NSString stringWithFormat:@"%@ 安装未完成（查看日志）", name]];
        [self appendLog:[NSString stringWithFormat:@"%@ 安装未完成", name]];
    }
    return installedApp;
}

// Run curl with live MB progress updates on UI
- (BOOL)downloadWithProgress:(NSString *)url to:(NSString *)dest name:(NSString *)name {
    NSTask *t = [[NSTask alloc] init];
    t.launchPath = @"/usr/bin/curl";
    t.arguments = @[@"-fL", @"--connect-timeout", @"20", @"--retry", @"2",
                    @"-A", @"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
                    @"-o", dest, url];
    t.standardError = [NSFileHandle fileHandleWithNullDevice];
    t.standardOutput = [NSFileHandle fileHandleWithNullDevice];
    @try { [t launch]; } @catch (NSException *ex) { [self appendLog:[ex description]]; return NO; }

    NSFileManager *fm = [NSFileManager defaultManager];
    NSDate *start = [NSDate date];
    while ([t isRunning]) {
        [NSThread sleepForTimeInterval:1.5];
        NSDictionary *attr = [fm attributesOfItemAtPath:dest error:nil];
        unsigned long long sz = attr ? [attr[NSFileSize] unsignedLongLongValue] : 0;
        NSTimeInterval dt = -[start timeIntervalSinceNow];
        double spd = dt > 0.5 ? (sz / 1048576.0 / dt) : 0;
        [self setStatus:[NSString stringWithFormat:@"下载 %@：%@（%.1f MB/s）", name, humanMB(sz), spd]];
        if (dt > 600) { [t terminate]; break; }
    }
    [t waitUntilExit];
    return t.terminationStatus == 0 && [fm fileExistsAtPath:dest];
}

- (void)installExistingFileAsync:(NSString *)path name:(NSString *)name {
    [self setBusyUI:YES];
    [self setStatus:[NSString stringWithFormat:@"正在安装 %@…", name]];
    dispatch_async(self.workQueue, ^{
        [self installPackageSync:path name:name];
        [self setBusyUI:NO];
    });
}

- (void)onCatalogInstall:(NSButton *)sender {
    NSInteger idx = sender.tag;
    if (idx < 0 || (NSUInteger)idx >= self.catalog.count) return;
    PKAppItem *it = self.catalog[idx];
    [self setBusyUI:YES];

    if (it.mode == 1) {
        // Safari download + automatic monitor install
        [self setStatus:[NSString stringWithFormat:@"已打开 Safari 下载 %@，下载完成后将自动安装", it.name]];
        [self appendLog:[NSString stringWithFormat:@"正在通过 Safari 打开官方下载：%@\n（请在弹出的 Safari 页面点下载 Mac 版（若未自动开始），下载完成后软件中心会自动安装）", it.name]];
        NSURL *u = [NSURL URLWithString:it.url];
        dispatch_async(dispatch_get_main_queue(), ^{
            [[NSWorkspace sharedWorkspace] openURL:u];
        });

        NSString *dlDir = @"/Users/unixnu/Downloads";
        NSDate *t0 = [NSDate date];
        dispatch_async(self.workQueue, ^{
            // Snapshot initial files
            NSFileManager *fm = [NSFileManager defaultManager];
            NSMutableSet *before = [NSMutableSet setWithArray:([fm contentsOfDirectoryAtPath:dlDir error:nil] ?: @[])];
            NSString *foundPkg = nil;
            unsigned long long lastSize = 0;
            int stableRounds = 0;

            for (int round = 0; round < 180; ++round) { // up to 6 minutes
                [NSThread sleepForTimeInterval:2.0];
                NSArray *files = [fm contentsOfDirectoryAtPath:dlDir error:nil] ?: @[];
                for (NSString *fn in files) {
                    NSString *low = [fn lowercaseString];
                    if (!([low hasSuffix:@".dmg"] || [low hasSuffix:@".zip"] || [low hasSuffix:@".pkg"])) continue;
                    if ([before containsObject:fn]) continue;
                    // Check not currently downloading via .download folder
                    NSString *dlPkgDir = [dlDir stringByAppendingPathComponent:[fn stringByAppendingString:@".download"]];
                    if ([fm fileExistsAtPath:dlPkgDir]) continue;
                    NSString *fp = [dlDir stringByAppendingPathComponent:fn];
                    NSDictionary *attr = [fm attributesOfItemAtPath:fp error:nil];
                    NSDate *mod = attr[NSFileModificationDate];
                    if (mod && [mod timeIntervalSinceDate:t0] < -15.0) continue;
                    unsigned long long sz = [attr[NSFileSize] unsignedLongLongValue];
                    if (sz < 1024*1024) continue; // must be at least 1MB (skip tiny html/temp)
                    if (sz == lastSize) stableRounds++; else { stableRounds = 0; lastSize = sz; }
                    if (stableRounds >= 2) {
                        foundPkg = fp;
                        break;
                    }
                }
                if (foundPkg) break;
                if (round % 5 == 0) [self setStatus:[NSString stringWithFormat:@"等待 Safari 下载完成 %@…（已等待 %d 秒）", it.name, (round+1)*2]];
            }

            if (foundPkg) {
                [self setStatus:[NSString stringWithFormat:@"检测到 %@ 下载完成，开始自动安装…", it.name]];
                [self appendLog:[NSString stringWithFormat:@"检测到下载完成文件：%@，开始自动安装", foundPkg]];
                [self installPackageSync:foundPkg name:it.name];
            } else {
                [self setStatus:@"未检测到下载完成的安装包（下载后也可点下方“安装下载文件夹里的安装包”）"];
            }
            [self setBusyUI:NO];
        });
        return;
    }

    // mode 0: direct or live JSON config
    dispatch_async(self.workQueue, ^{
        NSString *dlURL = it.url;
        if (it.jsonConfig.length) {
            [self setStatus:[NSString stringWithFormat:@"正在获取 %@ 最新版本地址…", it.name]];
            NSString *jout = nil;
            int rc = runTask(@"/usr/bin/curl", @[@"-sSL", @"--max-time", @"20", it.jsonConfig], &jout);
            NSDictionary *j = (rc == 0) ? [NSJSONSerialization JSONObjectWithData:[jout dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil] : nil;
            if ([it.jsonConfig containsString:@"pcConfig.json"]) {
                NSDictionary *m = [j isKindOfClass:[NSDictionary class]] ? j[@"macOS"] : nil;
                if ([m isKindOfClass:[NSDictionary class]]) dlURL = m[@"downloadUrl"];
            }
        } else if (dlURL && [dlURL containsString:@"api.github.com"]) {
            // IINA github release fallback
            NSString *jout = nil;
            runTask(@"/usr/bin/curl", @[@"-sSL", @"--max-time", @"20", @"-H", @"User-Agent: PadInstaller", dlURL], &jout);
            NSDictionary *j = [NSJSONSerialization JSONObjectWithData:[jout dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
            NSArray *assets = [j isKindOfClass:[NSDictionary class]] ? j[@"assets"] : nil;
            for (NSDictionary *a in assets ?: @[]) {
                NSString *nm = [a[@"name"] lowercaseString];
                if ([nm hasSuffix:@".dmg"]) { dlURL = a[@"browser_download_url"]; break; }
            }
        }
        if (!dlURL.length) {
            [self setStatus:@"未获取到下载链接，可点“官网”下载"];
            [self setBusyUI:NO];
            return;
        }

        NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"pkd_%@", [[NSUUID UUID] UUIDString]]];
        [[NSFileManager defaultManager] createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
        NSString *ext = it.extHint ?: @"dmg";
        if ([dlURL hasSuffix:@".zip"]) ext = @"zip";
        NSString *dest = [dir stringByAppendingPathComponent:[NSString stringWithFormat:@"pkg.%@", ext]];
        [self appendLog:[NSString stringWithFormat:@"开始下载 %@（官方源）", it.name]];

        BOOL ok = [self downloadWithProgress:dlURL to:dest name:it.name];
        if (ok) {
            NSDictionary *attr = [[NSFileManager defaultManager] attributesOfItemAtPath:dest error:nil];
            [self appendLog:[NSString stringWithFormat:@"下载完成（%@），开始安装…", humanMB([attr[NSFileSize] unsignedLongLongValue])]];
            [self installPackageSync:dest name:it.name];
        } else {
            [self appendLog:@"自动下载失败，已尝试官方源仍不通时可点“官网”用 Safari 下载"];
            [self setStatus:@"下载失败，请点“官网”重试"];
        }
        [[NSFileManager defaultManager] removeItemAtPath:dir error:nil];
        [self setBusyUI:NO];
    });
}

- (void)onOpenSite:(NSButton *)sender {
    NSInteger idx = sender.tag;
    if (idx < 0 || (NSUInteger)idx >= self.catalog.count) return;
    NSURL *u = [NSURL URLWithString:((PKAppItem *)self.catalog[idx]).siteURL];
    if (u) [[NSWorkspace sharedWorkspace] openURL:u];
}

- (void)onInstallCustomLink {
    NSString *u = [self.urlField.stringValue stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (!u.length) { [self setStatus:@"请输入下载链接"]; return; }
    [self setBusyUI:YES];
    [self setStatus:@"开始下载自定义软件包…"];
    dispatch_async(self.workQueue, ^{
        NSString *low = u.lowercaseString;
        NSString *ext = ([low containsString:@".zip"] || [low containsString:@"arm64/stable"]) ? @"zip" : ([low containsString:@".pkg"] ? @"pkg" : @"dmg");
        NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"pkd_%@", [[NSUUID UUID] UUIDString]]];
        [[NSFileManager defaultManager] createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
        NSString *dest = [dir stringByAppendingPathComponent:[NSString stringWithFormat:@"pkg.%@", ext]];
        if ([self downloadWithProgress:u to:dest name:@"自定义软件"]) {
            [self installPackageSync:dest name:@"自定义软件"];
        } else {
            [self setStatus:@"下载失败"];
        }
        [[NSFileManager defaultManager] removeItemAtPath:dir error:nil];
        [self setBusyUI:NO];
    });
}

- (void)onPickLocalFile {
    NSOpenPanel *op = [NSOpenPanel openPanel];
    op.allowedFileTypes = @[@"dmg", @"zip", @"pkg"];
    op.canChooseFiles = YES; op.canChooseDirectories = NO;
    NSURL *dl = [NSURL fileURLWithPath:@"/Users/unixnu/Downloads" isDirectory:YES];
    op.directoryURL = dl;
    op.prompt = @"立即安装";
    if ([op runModal] == NSModalResponseOK) {
        NSString *p = op.URL.path;
        [self installExistingFileAsync:p name:[op.URL.lastPathComponent stringByDeletingPathExtension]];
    }
}

- (void)onOpenApps {
    [[NSWorkspace sharedWorkspace] openURL:[NSURL fileURLWithPath:[self destAppFolder] isDirectory:YES]];
}

- (void)onCatButton:(NSButton *)sender {
    self.selectedCat = sender.identifier ?: @"全部";
    [self reloadCards];
}

- (NSView *)makeCatalogCard:(PKAppItem *)it index:(NSInteger)idx width:(CGFloat)w {
    PKCardView *card = [[PKCardView alloc] initWithFrame:NSMakeRect(0, 0, w, 68)];
    card.wantsLayer = NO;

    PKIconView *iv = [[PKIconView alloc] initWithFrame:NSMakeRect(14, 9, 50, 50)];
    iv.bgColor = it.brandColor; iv.label = it.shortIcon;
    [card addSubview:iv];

    NSTextField *t = [NSTextField labelWithString:it.name];
    t.frame = NSMakeRect(76, 37, 300, 23);
    t.font = [NSFont systemFontOfSize:15.5 weight:NSFontWeightSemibold];
    [card addSubview:t];

    NSTextField *d = [NSTextField labelWithString:it.desc];
    d.frame = NSMakeRect(76, 13, w - 300, 22);
    d.font = [NSFont systemFontOfSize:12.0 weight:NSFontWeightRegular];
    d.textColor = [NSColor secondaryLabelColor];
    d.lineBreakMode = NSLineBreakByTruncatingTail;
    [card addSubview:d];

    NSButton *siteBtn = [NSButton buttonWithTitle:@"官网" target:self action:@selector(onOpenSite:)];
    siteBtn.tag = idx; siteBtn.frame = NSMakeRect(w - 196, 19, 72, 30);
    siteBtn.bezelStyle = NSBezelStyleRounded;
    [card addSubview:siteBtn];

    NSButton *instBtn = [NSButton buttonWithTitle:@"下载安装" target:self action:@selector(onCatalogInstall:)];
    instBtn.tag = idx; instBtn.frame = NSMakeRect(w - 116, 18, 102, 32);
    instBtn.bezelStyle = NSBezelStyleRounded;
    instBtn.font = [NSFont systemFontOfSize:13.5 weight:NSFontWeightMedium];
    [card addSubview:instBtn];
    return card;
}

- (void)reloadCards {
    if (!self.cardsContainer) return;
    for (NSView *v in [self.cardsContainer.subviews copy]) [v removeFromSuperview];
    NSMutableArray *filtered = [NSMutableArray array];
    for (PKAppItem *it in self.catalog) {
        if ([self.selectedCat isEqualToString:@"全部"] || [it.cat isEqualToString:self.selectedCat]) [filtered addObject:it];
    }
    CGFloat w = self.sv.contentSize.width - 14;
    CGFloat rowPitch = 76.0;
    CGFloat totalH = filtered.count * rowPitch + 12.0;
    NSRect sf = self.sv.contentView.bounds;
    self.cardsContainer.frame = NSMakeRect(0, 0, w, MAX(totalH, NSHeight(sf)));
    for (NSUInteger i = 0; i < filtered.count; ++i) {
        NSInteger origIdx = [self.catalog indexOfObjectIdenticalTo:filtered[i]];
        NSView *card = [self makeCatalogCard:filtered[i] index:origIdx width:w];
        NSRect r = card.frame;
        r.origin = NSMakePoint(2, totalH - (CGFloat)(i+1)*rowPitch + 4);
        card.frame = r;
        [self.cardsContainer addSubview:card];
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    self.workQueue = dispatch_queue_create("com.unixnu.padinstaller.work", DISPATCH_QUEUE_SERIAL);
    self.catalog = [self buildCatalog];
    self.selectedCat = @"全部";

    NSRect wf = NSMakeRect(120, 90, 1120, 760);
    self.window = [[NSWindow alloc] initWithContentRect:wf styleMask:(NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable|NSWindowStyleMaskResizable) backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"软件中心";
    self.window.minSize = NSMakeSize(1000, 680);
    self.window.releasedWhenClosed = NO;
    self.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameAqua];
    [self.window center];

    NSView *cv = self.window.contentView;
    CGFloat W = cv.bounds.size.width, H = cv.bounds.size.height;

    NSTextField *title = [NSTextField labelWithString:@"软件中心"];
    title.frame = NSMakeRect(22, H - 46, 180, 30);
    title.font = [NSFont systemFontOfSize:22 weight:NSFontWeightBold];
    [cv addSubview:title];

    NSTextField *sub = [NSTextField labelWithString:@"国内官方高速源 · 一键下载自动安装 · 无需 Apple ID"];
    sub.frame = NSMakeRect(122, H - 43, 430, 24);
    sub.font = [NSFont systemFontOfSize:12.5 weight:NSFontWeightRegular];
    sub.textColor = [NSColor secondaryLabelColor];
    [cv addSubview:sub];

    NSButton *pickBtn = [NSButton buttonWithTitle:@"安装下载文件夹里的安装包" target:self action:@selector(onPickLocalFile)];
    pickBtn.frame = NSMakeRect(W - 340, H - 47, 210, 32);
    pickBtn.bezelStyle = NSBezelStyleRounded;
    pickBtn.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
    [cv addSubview:pickBtn];

    NSButton *appsBtn = [NSButton buttonWithTitle:@"打开应用程序" target:self action:@selector(onOpenApps)];
    appsBtn.frame = NSMakeRect(W - 124, H - 47, 106, 32);
    appsBtn.bezelStyle = NSBezelStyleRounded;
    [cv addSubview:appsBtn];

    // Category bar
    NSArray *cats = @[@"全部", @"社交聊天", @"音乐", @"视频娱乐", @"游戏", @"办公必备", @"实用工具"];
    CGFloat cx = 22.0;
    for (NSString *c in cats) {
        NSButton *b = [NSButton buttonWithTitle:c target:self action:@selector(onCatButton:)];
        b.identifier = c;
        b.bezelStyle = NSBezelStyleRounded;
        b.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
        b.frame = NSMakeRect(cx, H - 88, (c.length > 2 ? 92.0 : 64.0), 30);
        [cv addSubview:b];
        cx += b.frame.size.width + 10.0;
    }

    self.statusLabel = [NSTextField labelWithString:@"就绪（点软件右侧“下载安装”即可）"];
    self.statusLabel.frame = NSMakeRect(22, H - 115, W - 44, 20);
    self.statusLabel.font = [NSFont systemFontOfSize:12.5 weight:NSFontWeightSemibold];
    self.statusLabel.textColor = [NSColor systemBlueColor];
    [cv addSubview:self.statusLabel];

    // Bottom custom URL area + log
    CGFloat bottomAreaH = 186;
    CGFloat catH = (H - 120) - bottomAreaH;
    self.sv = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, bottomAreaH, W - 40, catH)];
    self.sv.hasVerticalScroller = YES;
    self.sv.autohidesScrollers = YES;
    self.sv.drawsBackground = NO;
    self.sv.borderType = NSNoBorder;
    self.cardsContainer = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, self.sv.contentSize.width, 100)];
    self.sv.documentView = self.cardsContainer;
    [cv addSubview:self.sv];

    NSBox *sep = [[NSBox alloc] initWithFrame:NSMakeRect(20, bottomAreaH - 2, W - 40, 1)];
    sep.boxType = NSBoxSeparator;
    [cv addSubview:sep];

    self.urlField = [[NSTextField alloc] initWithFrame:NSMakeRect(22, bottomAreaH - 40, W - 268, 28)];
    self.urlField.placeholderString = @"粘贴任意软件安装包链接 (.dmg / .zip / .pkg)，回车或点右侧按钮自动下载安装";
    self.urlField.target = self; self.urlField.action = @selector(onInstallCustomLink);
    [cv addSubview:self.urlField];

    self.installLinkBtn = [NSButton buttonWithTitle:@"下载链接并安装" target:self action:@selector(onInstallCustomLink)];
    self.installLinkBtn.frame = NSMakeRect(W - 236, bottomAreaH - 40, 214, 30);
    self.installLinkBtn.bezelStyle = NSBezelStyleRounded;
    [cv addSubview:self.installLinkBtn];

    NSScrollView *lsv = [[NSScrollView alloc] initWithFrame:NSMakeRect(22, 12, W - 44, 120)];
    lsv.hasVerticalScroller = YES; lsv.borderType = NSBezelBorder;
    self.logView = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, lsv.contentSize.width, lsv.contentSize.height)];
    self.logView.editable = NO;
    self.logView.font = [NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular];
    self.logView.string = @"使用提示：\n1. 微信、QQ、抖音、B站、搜狗输入法、Chrome、VS Code：直接点右侧“下载安装”，软件自动下载并安装到应用程序。\n2. 网易云音乐 / QQ音乐：点击后自动打开浏览器下载官方安装包，软件中心会自动检测下载完成并帮您安装。\n3. 若通过其他方式下载了安装包，点击右上角“安装下载文件夹里的安装包”选择即可一键安装。\n";
    lsv.documentView = self.logView;
    [cv addSubview:lsv];

    [self reloadCards];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    printf("PADINSTALLER_STORE_V2_LAUNCHED\n"); fflush(stdout);
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { (void)sender; return NO; }
- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)flag {
    (void)sender; if (!flag) [self.window makeKeyAndOrderFront:nil]; return YES;
}
@end

int main(int argc, const char *argv[]) {
    (void)argc; (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        PKController *c = [[PKController alloc] init];
        app.delegate = c;
        [app run];
    }
    return 0;
}
