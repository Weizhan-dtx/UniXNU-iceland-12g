// PadInstaller - "软件中心": Self-service software downloader & installer (no Apple ID required).
// Downloads official release packages (.dmg/.zip) or user-provided links, installs into /Applications
// (fallback ~/Applications), clears quarantine attributes and ad-hoc re-signs when needed.
#import <Cocoa/Cocoa.h>

@interface PKAppItem : NSObject
@property (copy) NSString *name;
@property (copy) NSString *desc;
@property (copy) NSString *repo;     // GitHub owner/repo or nil
@property (copy) NSString *directURL; // Fixed official direct URL or nil
@property (copy) NSString *extHint;  // "dmg" or "zip"
@property (copy) NSString *siteURL;  // Homepage for Safari
@end
@implementation PKAppItem
@end

@interface PKController : NSObject <NSApplicationDelegate>
@property (strong) NSWindow *window;
@property (strong) NSTextField *urlField;
@property (strong) NSTextView *logView;
@property (strong) NSTextField *statusLabel;
@property (strong) NSButton *installLinkBtn;
@property (strong) dispatch_queue_t workQueue;
@property (strong) NSArray *catalog;
@end

static int runTask(NSString *launch, NSArray *args, NSString **outLog) {
    NSTask *t = [[NSTask alloc] init];
    t.launchPath = launch;
    t.arguments = args ?: @[];
    NSPipe *p = [NSPipe pipe];
    t.standardOutput = p;
    t.standardError = p;
    @try {
        [t launch];
        NSData *d = [p.fileHandleForReading readDataToEndOfFile];
        [t waitUntilExit];
        if (outLog) {
            NSString *s = [[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding] ?: @"";
            *outLog = s;
        }
        return t.terminationStatus;
    } @catch (NSException *ex) {
        if (outLog) *outLog = [ex description];
        return -1;
    }
}

@implementation PKController

- (void)appendLog:(NSString *)msg {
    dispatch_async(dispatch_get_main_queue(), ^{
        NSString *stamp = [NSDateFormatter localizedStringFromDate:[NSDate date] dateStyle:NSDateFormatterNoStyle timeStyle:NSDateFormatterMediumStyle];
        NSString *line = [NSString stringWithFormat:@"[%@] %@\n", stamp, msg ?: @""];
        if (self.logView) {
            NSTextStorage *ts = self.logView.textStorage;
            [ts appendAttributedString:[[NSAttributedString alloc] initWithString:line attributes:@{
                NSFontAttributeName: [NSFont monospacedSystemFontOfSize:12.0 weight:NSFontWeightRegular],
                NSForegroundColorAttributeName: [NSColor labelColor]
            }]];
            [self.logView scrollRangeToVisible:NSMakeRange(ts.length, 0)];
        }
    });
}

- (void)setStatus:(NSString *)s {
    dispatch_async(dispatch_get_main_queue(), ^{
        self.statusLabel.stringValue = s ?: @"就绪";
        self.statusLabel.toolTip = s;
    });
}

- (void)setBusyUI:(BOOL)busy {
    dispatch_async(dispatch_get_main_queue(), ^{
        self.installLinkBtn.enabled = !busy;
    });
}

- (NSArray *)catalogData {
    NSMutableArray *arr = [NSMutableArray array];
    void (^add)(NSString *, NSString *, NSString *, NSString *, NSString *, NSString *, NSString *) =
    ^(NSString *n, NSString *d, NSString *r, NSString *u, NSString *eh, NSString *site) {
        PKAppItem *it = [PKAppItem new];
        it.name = n; it.desc = d; it.repo = r; it.directURL = u; it.extHint = eh; it.siteURL = site;
        [arr addObject:it];
    };
    add(@"Visual Studio Code", @"微软官方代码编辑器（自动获取官方最新 arm64 原生包）", nil, @"https://code.visualstudio.com/sha/download?build=stable&os=darwin-arm64", @"zip", @"https://code.visualstudio.com/");
    add(@"IINA", @"macOS 现代化视频播放器，界面美观、支持多种格式", @"iina/iina", nil, @"dmg", @"https://iina.io/");
    add(@"Rectangle", @"窗口拖拽分屏与快捷键布局工具（外接显示器神器）", @"rxhanson/Rectangle", nil, @"dmg", @"https://rectangleapp.com/");
    add(@"AltTab", @"Windows 风格的窗口缩略图切换器", @"lwouis/alt-tab-macos", nil, @"zip", @"https://alt-tab.app/");
    add(@"Maccy", @"轻量快速的剪贴板历史记录工具", @"p0deje/Maccy", nil, @"zip", @"https://maccy.app/");
    add(@"Stats", @"菜单栏实时 CPU / GPU / 内存 / 温度 / 网速监控", @"exelban/stats", nil, @"dmg", @"https://github.com/exelban/stats");
    add(@"MonitorControl", @"外接 DP / Type-C 显示器的亮度与音量控制", @"MonitorControl/MonitorControl", nil, @"dmg", @"https://github.com/MonitorControl/MonitorControl");
    add(@"Mos", @"鼠标滚轮平滑滚动增强", @"Caldis/Mos", nil, @"dmg", @"https://mos.caldis.me/");
    return arr;
}

- (NSString *)findLatestAssetURL:(PKAppItem *)item {
    if (item.directURL.length) return item.directURL;
    NSString *api = [NSString stringWithFormat:@"https://api.github.com/repos/%@/releases/latest", item.repo];
    NSString *log = nil;
    int rc = runTask(@"/usr/bin/curl", @[@"-sSL", @"--connect-timeout", @"20", @"-H", @"User-Agent: PadInstaller", api], &log);
    if (rc != 0 || !log) {
        [self appendLog:[NSString stringWithFormat:@"获取 %@ 最新版本信息失败 (rc=%d)，可尝试点击“官网”手动下载", item.name, rc]];
        return nil;
    }
    NSData *data = [log dataUsingEncoding:NSUTF8StringEncoding];
    NSDictionary *j = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    NSArray *assets = [j isKindOfClass:[NSDictionary class]] ? j[@"assets"] : nil;
    if (![assets isKindOfClass:[NSArray class]] || assets.count == 0) {
        [self appendLog:[NSString stringWithFormat:@"未找到 %@ 的下载附件，请点“官网”下载", item.name]];
        return nil;
    }
    NSString *wantExt = item.extHint ?: @"dmg";
    NSString *bestURL = nil;
    NSInteger bestScore = -1000;
    for (NSDictionary *a in assets) {
        if (![a isKindOfClass:[NSDictionary class]]) continue;
        NSString *nm = a[@"name"] ?: @"";
        NSString *url = a[@"browser_download_url"] ?: @"";
        NSString *low = [nm lowercaseString];
        if (!url.length) continue;
        NSInteger score = -1000;
        if ([low hasSuffix:@".dmg"] && [wantExt isEqualToString:@"dmg"]) score = 50;
        else if ([low hasSuffix:@".zip"] && [wantExt isEqualToString:@"zip"]) score = 50;
        else if ([low hasSuffix:@".dmg"]) score = 25;
        else if ([low hasSuffix:@".zip"]) score = 25;
        if (score < 0) continue;
        if ([low containsString:@"arm64"] || [low containsString:@"aarch64"]) score += 30;
        else if ([low containsString:@"universal"]) score += 25;
        else if ([low containsString:@"x86_64"] || [low containsString:@"intel"] || [low containsString:@"x64"]) score -= 40;
        if ([low containsString:@"sha256"] || [low containsString:@"checksum"] || [low containsString:@"sig"]) score -= 500;
        if (score > bestScore) { bestScore = score; bestURL = url; }
    }
    if (bestURL) {
        NSString *pickName = [[bestURL componentsSeparatedByString:@"/"] lastObject];
        [self appendLog:[NSString stringWithFormat:@"%@ 最新安装包: %@", item.name, pickName]];
    } else {
        [self appendLog:[NSString stringWithFormat:@"未匹配到 arm64 适用的 dmg/zip 包，请点“官网”选择"]];
    }
    return bestURL;
}

- (NSString *)destAppFolder {
    NSFileManager *fm = [NSFileManager defaultManager];
    if ([fm isWritableFileAtPath:@"/Applications"]) return @"/Applications";
    NSString *uapps = @"/Users/unixnu/Applications";
    [fm createDirectoryAtPath:uapps withIntermediateDirectories:YES attributes:nil error:nil];
    return uapps;
}

- (void)copyAndFinalizeApp:(NSString *)srcApp appNameOut:(NSString **)outName {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *base = [srcApp lastPathComponent];
    NSString *destDir = [self destAppFolder];
    NSString *dst = [destDir stringByAppendingPathComponent:base];
    [self appendLog:[NSString stringWithFormat:@"正在安装到 %@", dst]];
    if ([fm fileExistsAtPath:dst]) {
        [fm removeItemAtPath:dst error:nil];
    }
    NSString *dlog = nil;
    int rc = runTask(@"/usr/bin/ditto", @[srcApp, dst], &dlog);
    if (rc != 0) {
        // Fallback to user Applications
        NSString *uapps = @"/Users/unixnu/Applications";
        [fm createDirectoryAtPath:uapps withIntermediateDirectories:YES attributes:nil error:nil];
        dst = [uapps stringByAppendingPathComponent:base];
        if ([fm fileExistsAtPath:dst]) [fm removeItemAtPath:dst error:nil];
        rc = runTask(@"/usr/bin/ditto", @[srcApp, dst], &dlog);
        if (rc != 0) {
            [self appendLog:[NSString stringWithFormat:@"复制 App 失败: %@", dlog]];
            return;
        }
    }
    // Remove quarantine to prevent "damaged" Gatekeeper prompts (SIP is off on our port)
    runTask(@"/usr/bin/xattr", @[@"-cr", dst], nil);
    NSString *cslog = nil;
    int crc = runTask(@"/usr/bin/codesign", @[@"--verify", @"--deep", @"--strict", dst], &cslog);
    if (crc != 0) {
        runTask(@"/usr/bin/codesign", @[@"--force", @"--deep", @"--sign", @"-", @"--pagesize", @"4096", dst], nil);
        [self appendLog:@"已对签名异常应用补做本地 ad-hoc 签名"];
    }
    // Register with LaunchServices so it appears in Launchpad / search
    NSString *lsreg = @"/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister";
    if ([fm fileExistsAtPath:lsreg]) runTask(lsreg, @[@"-f", dst], nil);
    if (outName) *outName = dst;
}

- (NSString *)findAppInDir:(NSString *)dir {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSArray *items = [fm contentsOfDirectoryAtPath:dir error:nil];
    for (NSString *n in items) {
        if ([n hasSuffix:@".app"]) return [dir stringByAppendingPathComponent:n];
    }
    for (NSString *n in items) {
        NSString *sub = [dir stringByAppendingPathComponent:n];
        BOOL isDir = NO;
        if ([fm fileExistsAtPath:sub isDirectory:&isDir] && isDir && ![n hasPrefix:@"."]) {
            NSArray *s2 = [fm contentsOfDirectoryAtPath:sub error:nil];
            for (NSString *s in s2) {
                if ([s hasSuffix:@".app"]) return [sub stringByAppendingPathComponent:s];
            }
        }
    }
    return nil;
}

- (void)installLocalPackage:(NSString *)path displayName:(NSString *)name {
    [self setBusyUI:YES];
    [self setStatus:[NSString stringWithFormat:@"正在安装 %@…", name]];
    dispatch_async(self.workQueue, ^{
        NSString *low = [path lowercaseString];
        NSString *work = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"pki_%@", [[NSUUID UUID] UUIDString]]];
        [[NSFileManager defaultManager] createDirectoryAtPath:work withIntermediateDirectories:YES attributes:nil error:nil];
        NSString *installedApp = nil;
        if ([low hasSuffix:@".dmg"]) {
            NSString *mnt = [work stringByAppendingPathComponent:@"mnt"];
            [[NSFileManager defaultManager] createDirectoryAtPath:mnt withIntermediateDirectories:YES attributes:nil error:nil];
            NSString *log = nil;
            int rc = runTask(@"/usr/bin/hdiutil", @[@"attach", @"-nobrowse", @"-readonly", @"-mountpoint", mnt, path], &log);
            if (rc != 0) {
                [self appendLog:[NSString stringWithFormat:@"挂载 DMG 失败: %@", [log stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]]]];
            } else {
                NSString *app = [self findAppInDir:mnt];
                if (app) {
                    [self copyAndFinalizeApp:app appNameOut:&installedApp];
                } else {
                    [self appendLog:@"DMG 内未找到 .app（若是安装器 pkg 请在窗口内手动运行）"];
                    // Also support PKG inside DMG!
                    NSArray *all = [[NSFileManager defaultManager] contentsOfDirectoryAtPath:mnt error:nil];
                    for (NSString *n in all) {
                        if ([n hasSuffix:@".pkg"]) {
                            [self runPkgInstaller:[mnt stringByAppendingPathComponent:n]];
                        }
                    }
                }
                runTask(@"/usr/bin/hdiutil", @[@"detach", mnt, @"-force"], nil);
            }
        } else if ([low hasSuffix:@".zip"]) {
            NSString *ex = [work stringByAppendingPathComponent:@"ex"];
            [[NSFileManager defaultManager] createDirectoryAtPath:ex withIntermediateDirectories:YES attributes:nil error:nil];
            NSString *log = nil;
            int rc = runTask(@"/usr/bin/ditto", @[@"-x", @"-k", path, ex], &log);
            if (rc != 0) {
                [self appendLog:[NSString stringWithFormat:@"解压 ZIP 失败: %@", log]];
            } else {
                NSString *app = [self findAppInDir:ex];
                if (app) [self copyAndFinalizeApp:app appNameOut:&installedApp];
                else [self appendLog:@"ZIP 内未找到 .app"];
            }
        } else if ([low hasSuffix:@".pkg"]) {
            [self runPkgInstaller:path];
        } else {
            [self appendLog:@"暂不支持的文件类型（支持 .dmg / .zip / .pkg）"];
        }

        [[NSFileManager defaultManager] removeItemAtPath:work error:nil];

        if (installedApp) {
            [self setStatus:[NSString stringWithFormat:@"已安装 %@", [installedApp lastPathComponent]]];
            [self appendLog:[NSString stringWithFormat:@"安装完成：%@", installedApp]];
            dispatch_async(dispatch_get_main_queue(), ^{
                NSAlert *al = [[NSAlert alloc] init];
                al.messageText = @"安装完成";
                al.informativeText = [NSString stringWithFormat:@"%@ 已安装到：\n%@", name, installedApp];
                [al addButtonWithTitle:@"立即打开"];
                [al addButtonWithTitle:@"好"];
                NSInteger r = [al runModal];
                if (r == NSAlertFirstButtonReturn) {
                    [[NSWorkspace sharedWorkspace] openURL:[NSURL fileURLWithPath:installedApp]];
                }
            });
        } else {
            [self setStatus:@"安装未完成（查看下方日志）"];
        }
        [self setBusyUI:NO];
    });
}

// Run PKG installer: try direct (root), else hand off to root queue watcher if available.
- (void)runPkgInstaller:(NSString *)pkgPath {
    if (geteuid() == 0) {
        NSString *log = nil;
        int rc = runTask(@"/usr/sbin/installer", @[@"-pkg", pkgPath, @"-target", @"/"], &log);
        [self appendLog:[NSString stringWithFormat:@"installer rc=%d: %@", rc, log]];
        return;
    }
    NSString *qdir = @"/private/var/tmp/pad_pkg_queue";
    [[NSFileManager defaultManager] createDirectoryAtPath:qdir withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions: @0777} error:nil];
    NSString *tok = [[NSUUID UUID] UUIDString];
    NSString *qpkg = [qdir stringByAppendingPathComponent:[NSString stringWithFormat:@"%@.pkg", tok]];
    NSString *qres = [qdir stringByAppendingPathComponent:[NSString stringWithFormat:@"%@.result", tok]];
    [[NSFileManager defaultManager] copyItemAtPath:pkgPath toPath:qpkg error:nil];
    if ([[NSFileManager defaultManager] fileExistsAtPath:qpkg]) {
        [self appendLog:@"已提交 .pkg 到系统安装队列，正在以管理员权限安装…"];
        for (int i = 0; i < 90; ++i) {
            if ([[NSFileManager defaultManager] fileExistsAtPath:qres]) {
                NSString *res = [NSString stringWithContentsOfFile:qres encoding:NSUTF8StringEncoding error:nil];
                [self appendLog:[NSString stringWithFormat:@"pkg 安装结果: %@", [res stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]]]];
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

- (void)downloadAndInstallURL:(NSString *)urlStr name:(NSString *)name extHint:(NSString *)extHint {
    NSString *u = [urlStr stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    if (!u.length) { [self setStatus:@"请输入下载链接"]; return; }
    if (![u hasPrefix:@"http://"] && ![u hasPrefix:@"https://"]) u = [@"https://" stringByAppendingString:u];
    [self setBusyUI:YES];
    [self setStatus:[NSString stringWithFormat:@"正在下载 %@…", name]];
    dispatch_async(self.workQueue, ^{
        NSString *low = [u lowercaseString];
        NSString *ext = extHint;
        if (!ext.length) {
            NSString *tail = [low substringFromIndex:MAX(0, (NSInteger)low.length - 40)];
            if ([tail containsString:@".zip"] || [tail containsString:@"darwin-arm64"]) ext = @"zip";
            else if ([tail containsString:@".pkg"]) ext = @"pkg";
            else ext = @"dmg";
        }
        NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"pkd_%@", [[NSUUID UUID] UUIDString]]];
        [[NSFileManager defaultManager] createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
        NSString *dest = [dir stringByAppendingPathComponent:[NSString stringWithFormat:@"package.%@", ext]];
        [self appendLog:[NSString stringWithFormat:@"开始下载 %@: %@", name, u]];
        NSString *log = nil;
        int rc = runTask(@"/usr/bin/curl", @[@"-fL", @"--connect-timeout", @"25", @"--retry", @"2", @"-o", dest, u], &log);
        if (rc != 0) {
            [self appendLog:[NSString stringWithFormat:@"下载失败 (curl rc=%d)。可点击“官网”用 Safari 下载后，再点“选择本地安装包”安装", rc]];
            [self setStatus:@"下载失败"];
            [self setBusyUI:NO];
            return;
        }
        NSDictionary *attr = [[NSFileManager defaultManager] attributesOfItemAtPath:dest error:nil];
        unsigned long long sz = [attr[NSFileSize] unsignedLongLongValue];
        [self appendLog:[NSString stringWithFormat:@"下载完成（%.1f MB），开始安装…", sz / 1048576.0]];
        dispatch_async(dispatch_get_main_queue(), ^{});
        // Install synchronously inside this background queue to keep serial order
        NSString *work = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"pki_%@", [[NSUUID UUID] UUIDString]]];
        [[NSFileManager defaultManager] createDirectoryAtPath:work withIntermediateDirectories:YES attributes:nil error:nil];
        __block NSString *installedApp = nil;
        if ([ext isEqualToString:@"dmg"]) {
            NSString *mnt = [work stringByAppendingPathComponent:@"mnt"];
            [[NSFileManager defaultManager] createDirectoryAtPath:mnt withIntermediateDirectories:YES attributes:nil error:nil];
            int hrc = runTask(@"/usr/bin/hdiutil", @[@"attach", @"-nobrowse", @"-readonly", @"-mountpoint", mnt, dest], &log);
            if (hrc == 0) {
                NSString *app = [self findAppInDir:mnt];
                if (app) [self copyAndFinalizeApp:app appNameOut:&installedApp];
                else {
                    NSArray *all = [[NSFileManager defaultManager] contentsOfDirectoryAtPath:mnt error:nil];
                    for (NSString *n in all) {
                        if ([n hasSuffix:@".pkg"]) [self runPkgInstaller:[mnt stringByAppendingPathComponent:n]];
                    }
                    if (!installedApp) installedApp = @"PKG_INSTALLED";
                }
                runTask(@"/usr/bin/hdiutil", @[@"detach", mnt, @"-force"], nil);
            } else {
                [self appendLog:[NSString stringWithFormat:@"DMG 挂载失败: %@", log]];
            }
        } else if ([ext isEqualToString:@"zip"]) {
            NSString *ex = [work stringByAppendingPathComponent:@"ex"];
            [[NSFileManager defaultManager] createDirectoryAtPath:ex withIntermediateDirectories:YES attributes:nil error:nil];
            int zrc = runTask(@"/usr/bin/ditto", @[@"-x", @"-k", dest, ex], &log);
            if (zrc == 0) {
                NSString *app = [self findAppInDir:ex];
                if (app) [self copyAndFinalizeApp:app appNameOut:&installedApp];
                else [self appendLog:@"解压完成但未找到 .app"];
            } else {
                [self appendLog:[NSString stringWithFormat:@"ZIP 解压失败: %@", log]];
            }
        } else if ([ext isEqualToString:@"pkg"]) {
            [self runPkgInstaller:dest];
            installedApp = @"PKG_INSTALLED";
        }
        [[NSFileManager defaultManager] removeItemAtPath:dir error:nil];
        [[NSFileManager defaultManager] removeItemAtPath:work error:nil];

        if (installedApp && ![installedApp isEqualToString:@"PKG_INSTALLED"]) {
            [self setStatus:[NSString stringWithFormat:@"已安装 %@", [installedApp lastPathComponent]]];
            [self appendLog:[NSString stringWithFormat:@"✅ 安装完成：%@", installedApp]];
            dispatch_async(dispatch_get_main_queue(), ^{
                NSAlert *al = [[NSAlert alloc] init];
                al.messageText = @"安装完成";
                al.informativeText = [NSString stringWithFormat:@"%@ 已安装到：\n%@", name, installedApp];
                [al addButtonWithTitle:@"立即打开"];
                [al addButtonWithTitle:@"好"];
                if ([al runModal] == NSAlertFirstButtonReturn) {
                    [[NSWorkspace sharedWorkspace] openURL:[NSURL fileURLWithPath:installedApp]];
                }
            });
        } else if (installedApp) {
            [self setStatus:[NSString stringWithFormat:@"%@ 安装完成", name]];
            [self appendLog:[NSString stringWithFormat:@"✅ %@ 安装流程完成", name]];
        } else {
            [self setStatus:@"安装失败（查看日志）"];
        }
        [self setBusyUI:NO];
    });
}

- (void)onCatalogInstall:(NSButton *)sender {
    NSInteger idx = sender.tag;
    if (idx < 0 || (NSUInteger)idx >= self.catalog.count) return;
    PKAppItem *it = self.catalog[idx];
    if (self.statusLabel) self.statusLabel.stringValue = [NSString stringWithFormat:@"正在查找 %@ 最新版本…", it.name];
    dispatch_async(self.workQueue, ^{
        NSString *url = [self findLatestAssetURL:it];
        if (!url.length) { [self setStatus:@"未找到自动安装链接，请点官网"]; return; }
        [self downloadAndInstallURL:url name:it.name extHint:it.extHint];
    });
}

- (void)onOpenSite:(NSButton *)sender {
    NSInteger idx = sender.tag;
    if (idx < 0 || (NSUInteger)idx >= self.catalog.count) return;
    PKAppItem *it = self.catalog[idx];
    NSURL *u = [NSURL URLWithString:it.siteURL];
    if (u) [[NSWorkspace sharedWorkspace] openURL:u];
}

- (void)onInstallCustomLink {
    [self downloadAndInstallURL:self.urlField.stringValue name:@"自定义软件" extHint:nil];
}

- (void)onPickLocalFile {
    NSOpenPanel *op = [NSOpenPanel openPanel];
    op.allowedFileTypes = @[@"dmg", @"zip", @"pkg"];
    op.canChooseFiles = YES;
    op.canChooseDirectories = NO;
    op.allowsMultipleSelection = NO;
    NSURL *dl = [NSURL fileURLWithPath:@"/Users/unixnu/Downloads" isDirectory:YES];
    op.directoryURL = dl;
    if ([op runModal] == NSModalResponseOK) {
        NSURL *u = op.URL;
        [self installLocalPackage:u.path displayName:[u.lastPathComponent stringByDeletingPathExtension]];
    }
}

- (void)onOpenApps {
    [[NSWorkspace sharedWorkspace] openURL:[NSURL fileURLWithPath:[self destAppFolder] isDirectory:YES]];
}

- (NSView *)makeCatalogCard:(PKAppItem *)it index:(NSInteger)idx width:(CGFloat)w {
    NSView *card = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, w, 58)];
    card.wantsLayer = YES;
    card.layer.backgroundColor = [NSColor colorWithWhite:0.5 alpha:0.10].CGColor;
    card.layer.cornerRadius = 10.0;

    NSTextField *t = [NSTextField labelWithString:it.name];
    t.frame = NSMakeRect(14, 29, 320, 22);
    t.font = [NSFont systemFontOfSize:14.5 weight:NSFontWeightSemibold];
    [card addSubview:t];

    NSTextField *d = [NSTextField labelWithString:it.desc];
    d.frame = NSMakeRect(14, 9, 680, 19);
    d.font = [NSFont systemFontOfSize:12.0 weight:NSFontWeightRegular];
    d.textColor = [NSColor secondaryLabelColor];
    [card addSubview:d];

    NSButton *siteBtn = [NSButton buttonWithTitle:@"官网" target:self action:@selector(onOpenSite:)];
    siteBtn.tag = idx;
    siteBtn.frame = NSMakeRect(w - 200, 15, 74, 28);
    siteBtn.bezelStyle = NSBezelStyleRounded;
    [card addSubview:siteBtn];

    NSButton *instBtn = [NSButton buttonWithTitle:@"一键下载安装" target:self action:@selector(onCatalogInstall:)];
    instBtn.tag = idx;
    instBtn.frame = NSMakeRect(w - 118, 14, 104, 30);
    instBtn.bezelStyle = NSBezelStyleRounded;
    instBtn.keyEquivalent = @"";
    [card addSubview:instBtn];
    return card;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    self.workQueue = dispatch_queue_create("com.unixnu.padinstaller.work", DISPATCH_QUEUE_SERIAL);
    self.catalog = [self catalogData];

    NSRect wf = NSMakeRect(160, 120, 1060, 720);
    NSWindowStyleMask sm = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:wf styleMask:sm backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"软件中心";
    self.window.minSize = NSMakeSize(980, 640);
    self.window.releasedWhenClosed = NO;
    self.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameAqua];
    [self.window center];

    NSView *cv = self.window.contentView;
    cv.wantsLayer = YES;
    CGFloat W = cv.bounds.size.width;
    CGFloat H = cv.bounds.size.height;

    NSTextField *title = [NSTextField labelWithString:@"软件中心 · 自选下载安装"];
    title.frame = NSMakeRect(22, H - 44, 500, 28);
    title.font = [NSFont systemFontOfSize:20 weight:NSFontWeightBold];
    [cv addSubview:title];

    self.statusLabel = [NSTextField labelWithString:@"就绪（无需 Apple ID）"];
    self.statusLabel.frame = NSMakeRect(W - 390, H - 40, 368, 22);
    self.statusLabel.alignment = NSTextAlignmentRight;
    self.statusLabel.font = [NSFont systemFontOfSize:12 weight:NSFontWeightMedium];
    self.statusLabel.textColor = [NSColor secondaryLabelColor];
    [cv addSubview:self.statusLabel];

    // Catalog scroll view
    CGFloat catTop = H - 58;
    CGFloat bottomAreaH = 222;
    CGFloat catH = catTop - bottomAreaH;
    NSScrollView *sv = [[NSScrollView alloc] initWithFrame:NSMakeRect(20, bottomAreaH, W - 40, catH)];
    sv.hasVerticalScroller = YES;
    sv.autohidesScrollers = YES;
    sv.borderType = NSBezelBorder;
    sv.drawsBackground = NO;

    NSView *doc = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, sv.contentSize.width, 10)];
    CGFloat cw = sv.contentSize.width - 20;
    CGFloat y = 8;
    for (NSInteger i = self.catalog.count - 1; i >= 0; --i) {
        // place top-down: build in reverse y
    }
    CGFloat totalH = self.catalog.count * 68.0 + 16.0;
    doc.frame = NSMakeRect(0, 0, sv.contentSize.width, totalH);
    for (NSUInteger i = 0; i < self.catalog.count; ++i) {
        NSView *card = [self makeCatalogCard:self.catalog[i] index:(NSInteger)i width:cw];
        CGFloat cy = totalH - (CGFloat)(i + 1) * 68.0 + 2.0;
        NSRect r = card.frame; r.origin.y = cy; card.frame = r;
        [doc addSubview:card];
    }
    (void)y;
    sv.documentView = doc;
    [cv addSubview:sv];

    // Bottom panel
    NSBox *sep = [[NSBox alloc] initWithFrame:NSMakeRect(20, bottomAreaH - 2, W - 40, 1)];
    sep.boxType = NSBoxSeparator;
    [cv addSubview:sep];

    NSTextField *lbl1 = [NSTextField labelWithString:@"自定义下载链接 (.dmg / .zip / .pkg)："];
    lbl1.frame = NSMakeRect(24, bottomAreaH - 32, 290, 20);
    lbl1.font = [NSFont systemFontOfSize:12.5 weight:NSFontWeightMedium];
    [cv addSubview:lbl1];

    self.urlField = [[NSTextField alloc] initWithFrame:NSMakeRect(300, bottomAreaH - 36, W - 560, 28)];
    self.urlField.placeholderString = @"粘贴官网或直链地址，回车自动下载安装";
    [cv addSubview:self.urlField];

    self.installLinkBtn = [NSButton buttonWithTitle:@"下载并安装" target:self action:@selector(onInstallCustomLink)];
    self.installLinkBtn.frame = NSMakeRect(W - 240, bottomAreaH - 36, 216, 30);
    self.installLinkBtn.bezelStyle = NSBezelStyleRounded;
    [cv addSubview:self.installLinkBtn];

    NSButton *pickBtn = [NSButton buttonWithTitle:@"选择本地安装包 (.dmg/.zip/.pkg)…" target:self action:@selector(onPickLocalFile)];
    pickBtn.frame = NSMakeRect(24, bottomAreaH - 72, 290, 28);
    pickBtn.bezelStyle = NSBezelStyleRounded;
    [cv addSubview:pickBtn];

    NSButton *appsBtn = [NSButton buttonWithTitle:@"打开应用程序文件夹" target:self action:@selector(onOpenApps)];
    appsBtn.frame = NSMakeRect(324, bottomAreaH - 72, 180, 28);
    appsBtn.bezelStyle = NSBezelStyleRounded;
    [cv addSubview:appsBtn];

    NSScrollView *lsv = [[NSScrollView alloc] initWithFrame:NSMakeRect(24, 12, W - 48, 120)];
    lsv.hasVerticalScroller = YES;
    lsv.borderType = NSBezelBorder;
    self.logView = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, lsv.contentSize.width, lsv.contentSize.height)];
    self.logView.editable = NO;
    self.logView.font = [NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular];
    self.logView.string = @"欢迎使用软件中心！你可以直接点击上方软件“一键下载安装”，或在下方粘贴任意安装包下载链接，也可以选择浏览器已下载好的安装包。\n";
    lsv.documentView = self.logView;
    [cv addSubview:lsv];

    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    printf("PADINSTALLER_LAUNCHED\n"); fflush(stdout);
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    (void)sender;
    return NO;
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)flag {
    (void)sender;
    if (!flag) [self.window makeKeyAndOrderFront:nil];
    return YES;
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
