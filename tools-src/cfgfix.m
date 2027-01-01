// cfgfix: in-place (inode-preserving) macOS user record, loginwindow, kcpassword & SetupAssistant config.
// Never calls sysadminctl/dscl/Authorization APIs that spawn SecurityAgent prompts.
#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <errno.h>
#include <sqlite3.h>
#include <notify.h>
#include <string.h>

static NSData *hexData(NSString *hex) {
    const char *s = [hex UTF8String];
    NSUInteger n = strlen(s);
    NSMutableData *d = [NSMutableData dataWithCapacity:n / 2];
    for (NSUInteger i = 0; i + 1 < n; i += 2) {
        char b[3] = {s[i], s[i+1], 0};
        unsigned int v = (unsigned int)strtoul(b, NULL, 16);
        uint8_t byte = (uint8_t)v;
        [d appendBytes:&byte length:1];
    }
    return d;
}

static BOOL writeInPlace(NSString *path, NSData *data, mode_t mode, uid_t uid, gid_t gid) {
    const char *p = [path fileSystemRepresentation];
    struct stat st0;
    ino_t inoBefore = 0;
    BOOL existed = (stat(p, &st0) == 0);
    if (existed) inoBefore = st0.st_ino;

    int fd = open(p, O_WRONLY | O_CREAT | O_TRUNC, mode);
    if (fd < 0) {
        printf("CFGFIX_OPEN_FAIL %s errno=%d\n", p, errno); fflush(stdout);
        return NO;
    }
    const uint8_t *buf = (const uint8_t *)[data bytes];
    size_t left = [data length], off = 0;
    while (left > 0) {
        ssize_t w = write(fd, buf + off, left);
        if (w <= 0) {
            int e = errno; close(fd);
            printf("CFGFIX_WRITE_FAIL %s errno=%d\n", p, e); fflush(stdout);
            return NO;
        }
        off += (size_t)w; left -= (size_t)w;
    }
    fsync(fd);
    close(fd);
    chown(p, uid, gid);
    chmod(p, mode);

    struct stat st1;
    stat(p, &st1);
    BOOL same = (!existed) || (inoBefore == st1.st_ino);
    printf("CFGFIX_WROTE %s size=%lu inode_same=%d mode=%o\n", p, (unsigned long)[data length], same ? 1 : 0, (unsigned)(st1.st_mode & 07777));
    fflush(stdout);
    return same;
}

static NSDictionary *readDict(NSString *path) {
    NSDictionary *d = [NSDictionary dictionaryWithContentsOfFile:path];
    return d ?: @{};
}

static NSData *plistBin(id obj) {
    return [NSPropertyListSerialization dataWithPropertyList:obj format:NSPropertyListBinaryFormat_v1_0 options:0 error:nil];
}

static NSString *firstStr(id v) {
    if ([v isKindOfClass:[NSArray class]] && [v count] > 0) return [v objectAtIndex:0];
    if ([v isKindOfClass:[NSString class]]) return v;
    return nil;
}


static NSString *firstExistingPath(NSArray *paths) {
    NSFileManager *fm = [NSFileManager defaultManager];
    for (NSString *p in paths) {
        BOOL isDir = NO;
        if ([fm fileExistsAtPath:p isDirectory:&isDir]) return p;
    }
    return nil;
}

static void mergeWritePlist(NSString *path, NSDictionary *kv, mode_t mode, uid_t uid, gid_t gid) {
    NSMutableDictionary *m = [readDict(path) mutableCopy];
    [m addEntriesFromDictionary:kv];
    writeInPlace(path, plistBin(m), mode, uid, gid);
}

static void writeCleanDock(void) {
    NSArray *cands = @[
        @[@"Safari", @[ @"/Applications/Safari.app", @"/System/Applications/Safari.app", @"/System/Cryptexes/App/System/Applications/Safari.app" ]],
        @[@"软件中心", @[ @"/Applications/PadInstaller.app" ]],
        @[@"信息", @[ @"/System/Applications/Messages.app", @"/Applications/Messages.app" ]],
        @[@"邮件", @[ @"/System/Applications/Mail.app", @"/Applications/Mail.app" ]],
        @[@"日历", @[ @"/System/Applications/Calendar.app", @"/Applications/Calendar.app" ]],
        @[@"备忘录", @[ @"/System/Applications/Notes.app", @"/Applications/Notes.app" ]],
        @[@"照片", @[ @"/System/Applications/Photos.app", @"/Applications/Photos.app" ]],
        @[@"音乐", @[ @"/System/Applications/Music.app", @"/Applications/Music.app" ]],
        @[@"App Store", @[ @"/System/Applications/App Store.app", @"/Applications/App Store.app" ]],
        @[@"系统设置", @[ @"/System/Applications/System Settings.app", @"/Applications/System Settings.app" ]],
        @[@"计算器", @[ @"/System/Applications/Calculator.app", @"/Applications/Calculator.app" ]],
        @[@"控制台", @[ @"/Applications/PadMonitor.app" ]],
    ];
    NSMutableArray *tiles = [NSMutableArray array];
    for (NSArray *c in cands) {
        NSString *label = c[0];
        NSString *p = firstExistingPath(c[1]);
        if (!p) {
            printf("CFGDock_SKIP_NOT_FOUND label=%s\n", [label UTF8String]); fflush(stdout);
            continue;
        }
        NSString *urlStr = [[NSURL fileURLWithPath:p isDirectory:YES] absoluteString];
        NSDictionary *tile = @{
            @"tile-type": @"file-tile",
            @"tile-data": @{
                @"file-data": @{ @"_CFURLString": urlStr, @"_CFURLStringType": @15 },
                @"file-label": label
            }
        };
        [tiles addObject:tile];
        printf("CFGDock_ADD label=%s url=%s\n", [label UTF8String], [urlStr UTF8String]); fflush(stdout);
    }
    NSDictionary *dock = @{
        @"persistent-apps": tiles,
        @"persistent-others": @[],
        @"autohide": @NO,
        @"tilesize": @52,
        @"largesize": @78,
        @"show-recents": @NO,
        @"magnification": @YES,
        @"launchanim": @YES,
        @"minimize-to-application": @YES,
        @"orientation": @"bottom",
    };
    writeInPlace(@"/Users/unixnu/Library/Preferences/com.apple.dock.plist", plistBin(dock), 0600, 501, 20);
}

static void writeHIToolbox(void) {
    NSString *p = @"/Users/unixnu/Library/Preferences/com.apple.HIToolbox.plist";
    NSMutableDictionary *m = [readDict(p) mutableCopy];
    NSDictionary *abc = @{@"InputSourceKind": @"Keyboard Layout", @"KeyboardLayout ID": @252, @"KeyboardLayout Name": @"ABC"};
    NSDictionary *pinyin = @{@"InputSourceKind": @"Input Mode", @"Bundle ID": @"com.apple.inputmethod.SCIM", @"Input Mode": @"com.apple.inputmethod.SCIM.ITABC"};
    NSMutableArray *enabled = [[m[@"AppleEnabledInputSources"] isKindOfClass:[NSArray class]] ? m[@"AppleEnabledInputSources"] : @[] mutableCopy];
    BOOL hasABC = NO, hasPy = NO;
    for (id e in enabled) {
        if (![e isKindOfClass:[NSDictionary class]]) continue;
        NSDictionary *d = e;
        NSString *bn = d[@"Bundle ID"];
        NSString *im = d[@"Input Mode"];
        NSString *kn = d[@"KeyboardLayout Name"];
        if ([bn isEqualToString:@"com.apple.inputmethod.SCIM"] || (im && [im containsString:@"ITABC"])) hasPy = YES;
        if ([kn isEqualToString:@"ABC"] || [kn isEqualToString:@"U.S."]) hasABC = YES;
    }
    if (!hasABC) [enabled insertObject:abc atIndex:0];
    if (!hasPy) [enabled addObject:pinyin];
    m[@"AppleEnabledInputSources"] = enabled;
    m[@"AppleSelectedInputSources"] = @[abc];
    m[@"AppleCurrentKeyboardLayoutInputSourceID"] = @"com.apple.keylayout.ABC";
    writeInPlace(p, plistBin(m), 0600, 501, 20);
}

static void tccInsert(sqlite3 *db, NSString *svc, NSString *client, int ctype, int *okCount) {
    const char *sql = "INSERT OR REPLACE INTO access (service, client, client_type, auth_value, auth_reason, auth_version) VALUES (?,?,?,2,3,1);";
    sqlite3_stmt *st = NULL;
    if (sqlite3_prepare_v2(db, sql, -1, &st, NULL) != SQLITE_OK) return;
    sqlite3_bind_text(st, 1, [svc UTF8String], -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(st, 2, [client UTF8String], -1, SQLITE_TRANSIENT);
    sqlite3_bind_int(st, 3, ctype);
    if (sqlite3_step(st) == SQLITE_DONE) (*okCount)++;
    sqlite3_finalize(st);
}

static void writeTccGrants(void) {
    NSArray *dbs = @[
        @"/Library/Application Support/com.apple.TCC/TCC.db",
        @"/Users/unixnu/Library/Application Support/com.apple.TCC/TCC.db",
    ];
    for (NSString *p in dbs) {
        if (![[NSFileManager defaultManager] fileExistsAtPath:p]) continue;
        chmod([p fileSystemRepresentation], 0644);
        sqlite3 *db = NULL;
        int rc = sqlite3_open_v2([p fileSystemRepresentation], &db, SQLITE_OPEN_READWRITE, NULL);
        if (rc != SQLITE_OK) {
            printf("CFGFIX_TCC_OPEN_FAIL %s rc=%d\n", [p UTF8String], rc); fflush(stdout);
            if (db) sqlite3_close(db);
            continue;
        }
        sqlite3_busy_timeout(db, 4000);
        int okCount = 0;
        for (NSString *svc in @[@"kTCCServiceBluetoothAlways", @"kTCCServiceBluetooth", @"kTCCServiceBluetoothPeripheral"]) {
            for (NSString *c in @[@"com.unixnu.btctl", @"com.apple.systemsettings", @"com.apple.SystemSettings", @"com.apple.preferences.Bluetooth", @"com.apple.BluetoothSetupAssistant"]) {
                tccInsert(db, svc, c, 0, &okCount);
            }
            for (NSString *c in @[@"/private/var/ngpu/bin/btctl", @"/System/Applications/System Settings.app", @"/System/Applications/System Settings.app/Contents/MacOS/System Settings", @"/System/Library/ExtensionKit/Extensions/Bluetooth.appex", @"/System/Library/ExtensionKit/Extensions/Bluetooth.appex/Contents/MacOS/Bluetooth"]) {
                tccInsert(db, svc, c, 1, &okCount);
            }
            for (NSString *c in @[@"com.apple.Bluetooth", @"com.apple.BluetoothSettings", @"com.apple.bluetooth.BluetoothSettings", @"com.apple.systempreferences.Bluetooth"]) {
                tccInsert(db, svc, c, 0, &okCount);
            }
        }
        for (NSString *svc in @[@"kTCCServiceAccessibility", @"kTCCServiceListenEvent"]) {
            for (NSString *c in @[@"com.unixnu.padkeyboard", @"com.unixnu.padmonitor"]) tccInsert(db, svc, c, 0, &okCount);
            for (NSString *c in @[@"/Applications/PadKeyboard.app", @"/Applications/PadKeyboard.app/Contents/MacOS/PadKeyboard", @"/Applications/PadMonitor.app", @"/Applications/PadMonitor.app/Contents/MacOS/PadMonitor"]) {
                tccInsert(db, svc, c, 1, &okCount);
            }
        }
        printf("CFGFIX_TCC_DONE %s ok=%d\n", [p UTF8String], okCount); fflush(stdout);
        sqlite3_close(db);
    }
}


static void writeWeatherNanjing(void) {
    NSDictionary *nanjing = @{
        @"Name": @"南京",
        @"PreciseName": @"南京市",
        @"Country": @"中国",
        @"Lat": @32.0603,
        @"Lon": @118.7969,
        @"TimeZone": @"Asia/Shanghai",
        @"SecondsFromGMT": @28800,
        @"CitySearchTitle": @"南京",
        @"UpateTime": [NSDate date],
        @"CityTimeZoneUpdateDateKey": @1798700000.0,
    };
    NSArray *dests = @[
        @"/Users/unixnu/Library/Group Containers/group.com.apple.weather/Library/Preferences/group.com.apple.weather.plist",
        @"/Users/unixnu/Library/Preferences/group.com.apple.weather.plist",
    ];
    NSFileManager *fm = [NSFileManager defaultManager];
    for (NSString *dp in dests) {
        NSString *dir = [dp stringByDeletingLastPathComponent];
        [fm createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
        NSMutableDictionary *m = [readDict(dp) mutableCopy];
        NSMutableArray *cities = [NSMutableArray array];
        [cities addObject:nanjing];
        NSArray *oldC = [m[@"Cities"] isKindOfClass:[NSArray class]] ? m[@"Cities"] : @[];
        for (id c in oldC) {
            if ([c isKindOfClass:[NSDictionary class]]) {
                NSString *nm = ((NSDictionary *)c)[@"Name"];
                if (nm && ![nm isEqualToString:@"南京"] && ![nm containsString:@"上海"]) [cities addObject:c];
            }
        }
        m[@"Cities"] = cities;
        m[@"LocalWeather"] = nanjing;
        m[@"PrefsVersion"] = @"2.1";
        m[@"LastUpdated"] = [NSDate date];
        writeInPlace(dp, plistBin(m), 0600, 501, 20);
        // Also chown parent group container dirs so group container sandbox can read them
        chown([dir fileSystemRepresentation], 501, 20);
    }
    printf("WEATHER_NANJING_WRITTEN\n"); fflush(stdout);
}

static void writeExtraPlists(void) {
    NSDictionary *gd = @{
        @"AppleLanguages": @[@"zh-Hans", @"en"],
        @"AppleLocale": @"zh_CN",
        @"AppleMeasurementUnits": @"Centimeters",
        @"AppleMetricUnits": @YES,
        @"NSAutomaticWindowAnimationsEnabled": @YES,
        @"NSWindowResizeTime": @0.12,
        @"NSQuitAlwaysKeepsWindows": @NO,
    };
    mergeWritePlist(@"/Users/unixnu/Library/Preferences/.GlobalPreferences.plist", gd, 0600, 501, 20);
    mergeWritePlist(@"/Library/Preferences/.GlobalPreferences.plist", gd, 0644, 0, 0);
    mergeWritePlist(@"/var/root/Library/Preferences/.GlobalPreferences.plist", gd, 0644, 0, 0);

    NSDictionary *ua = @{ @"reduceTransparency": @NO };
    writeInPlace(@"/Users/unixnu/Library/Preferences/com.apple.universalaccess.plist", plistBin(ua), 0600, 501, 20);
    mergeWritePlist(@"/Library/Preferences/com.apple.universalaccess.plist", ua, 0644, 0, 0);
    mergeWritePlist(@"/var/root/Library/Preferences/com.apple.universalaccess.plist", ua, 0644, 0, 0);

    NSDictionary *wm = @{ @"GloballyEnabled": @NO, @"StandardHideWidgets": @NO, @"StageManagerHideWidgets": @NO };
    writeInPlace(@"/Users/unixnu/Library/Preferences/com.apple.WindowManager.plist", plistBin(wm), 0600, 501, 20);
    mergeWritePlist(@"/Library/Preferences/com.apple.WindowManager.plist", wm, 0644, 0, 0);

    NSDictionary *pmOld = readDict(@"/Users/unixnu/Library/Preferences/com.unixnu.padmonitor.plist");
    NSMutableDictionary *pm = [pmOld mutableCopy];
    pm[@"IcelandPerfMode"] = @1;
    pm[@"IcelandRefreshHz"] = @120;
    pm[@"CompactMenuBar"] = @YES;
    pm[@"WidgetPinned"] = @YES;
    pm[@"AutoPowerProfile"] = @NO;
    pm[@"AutoHideCursorNoMouse"] = @YES;
    [pm removeObjectForKey:@"WidgetPosX"];
    [pm removeObjectForKey:@"WidgetPosY"];
    writeInPlace(@"/Users/unixnu/Library/Preferences/com.unixnu.padmonitor.plist", plistBin(pm), 0600, 501, 20);

    writeCleanDock();
    writeWeatherNanjing();
    notify_post("com.apple.timezone.changed");
    notify_post("com.apple.defaults.changed");
    writeHIToolbox();
    writeTccGrants();
}


int main(void) {
    @autoreleasepool {
        NSString *saltHex = @"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
        NSString *entHex = @"11e28b7ab91b94d34e81a4c5f20e9707a1e6ccd90ce68947b3023cec6b58e2b2005f5c1b3c230985e4ceb60104e26c02265f5aee325f7740c618bf6454ceda8679d97c874f36295b562aaf8dc62450fcecfc84e664e3fb888c8d5d198bc33273ebbf6134f70a964b0bd07373fc30fd9e288a84c93f7968ff7841d4dc65a7c0fe";
        NSString *kcHex = @"0de82150a5d7af8ea3b91f7d";
        NSData *salt = hexData(saltHex);
        NSData *entropy = hexData(entHex);
        NSData *kc = hexData(kcHex);
        if ([salt length] != 32 || [entropy length] != 128 || [kc length] != 12) {
            printf("CFGFIX_BAD_PARAMS\n"); fflush(stdout); return 2;
        }

        NSDictionary *shadowDict = @{@"SALTED-SHA512-PBKDF2": @{@"entropy": entropy, @"iterations": @50000, @"salt": salt}};
        NSData *shadowBytes = plistBin(shadowDict);

        // 1. User record
        NSString *usersDir = @"/private/var/db/dslocal/nodes/Default/users";
        NSString *uPath = [usersDir stringByAppendingPathComponent:@"unixnu.plist"];
        NSMutableDictionary *u = [readDict(uPath) mutableCopy];
        NSString *guid = firstStr(u[@"generateduid"]);
        if (!guid || ![guid length]) guid = @"7F3A9C21-4D5B-4E6A-8C1D-2B3A4C5D6E7F";

        u[@"ShadowHashData"] = @[shadowBytes];
        u[@"authentication_authority"] = @[@";ShadowHash;HASHLIST:<SALTED-SHA512-PBKDF2>"];
        u[@"unlockOptions"] = @[@"0"];
        u[@"record_daemon_version"] = @[@"9040000"];
        u[@"passwd"] = @[@"********"];
        u[@"generateduid"] = @[guid];
        u[@"uid"] = @[@"501"];
        u[@"gid"] = @[@"20"];
        u[@"name"] = @[@"unixnu"];
        u[@"home"] = @[@"/Users/unixnu"];
        u[@"shell"] = @[@"/bin/zsh"];
        u[@"_writers_passwd"] = @[@"unixnu"];
        u[@"_writers_hint"] = @[@"unixnu"];
        u[@"_writers_realname"] = @[@"unixnu"];
        u[@"_writers_UserCertificate"] = @[@"unixnu"];
        [u removeObjectForKey:@"accountPolicyData"];
        [u removeObjectForKey:@"failedLoginCount"];

        // Delete unixauto record file in place removal (pure file unlink, no sysadminctl)
        NSString *uaPath = [usersDir stringByAppendingPathComponent:@"unixauto.plist"];
        if (unlink([uaPath fileSystemRepresentation]) == 0 || errno == ENOENT) {
            printf("CFGFIX_UA_UNLINK_OK\n");
        } else {
            printf("CFGFIX_UA_UNLINK_ERR errno=%d\n", errno);
        }

        BOOL okU = writeInPlace(uPath, plistBin(u), 0600, 0, 0);

        // 2. Groups admin & staff
        for (NSString *gname in @[@"admin", @"staff"]) {
            NSString *gp = [NSString stringWithFormat:@"/private/var/db/dslocal/nodes/Default/groups/%@.plist", gname];
            struct stat gs;
            mode_t gm = (stat([gp fileSystemRepresentation], &gs) == 0) ? (gs.st_mode & 0777) : 0640;
            uid_t gu = (stat([gp fileSystemRepresentation], &gs) == 0) ? gs.st_uid : 0;
            gid_t gg = (stat([gp fileSystemRepresentation], &gs) == 0) ? gs.st_gid : 80;
            NSMutableDictionary *g = [readDict(gp) mutableCopy];
            NSMutableArray *usersArr = [[g[@"users"] isKindOfClass:[NSArray class]] ? g[@"users"] : @[] mutableCopy];
            NSMutableArray *memArr = [[g[@"groupmembers"] isKindOfClass:[NSArray class]] ? g[@"groupmembers"] : @[] mutableCopy];
            if (![usersArr containsObject:@"unixnu"]) [usersArr addObject:@"unixnu"];
            if (![memArr containsObject:guid]) [memArr addObject:guid];
            [g setObject:usersArr forKey:@"users"];
            [g setObject:memArr forKey:@"groupmembers"];
            writeInPlace(gp, plistBin(g), gm, gu, gg);
        }

        // 3. loginwindow prefs (in-place, exact lume keys)
        NSString *lwPath = @"/Library/Preferences/com.apple.loginwindow.plist";
        NSMutableDictionary *lw = [readDict(lwPath) mutableCopy];
        NSMutableDictionary *ai = [[lw[@"AccountInfo"] isKindOfClass:[NSDictionary class]] ? lw[@"AccountInfo"] : @{} mutableCopy];
        [ai removeObjectForKey:@"FirstLogins"];
        ai[@"MaximumUsers"] = @1;
        if (!ai[@"OnConsole"]) ai[@"OnConsole"] = @{};
        lw[@"AccountInfo"] = ai;
        lw[@"autoLoginUser"] = @"unixnu";
        lw[@"autoLoginUserScreenLocked"] = @NO;
        lw[@"GuestEnabled"] = @NO;
        lw[@"lastUser"] = @"loggedIn";
        lw[@"lastUserName"] = @"unixnu";
        lw[@"RecentUsers"] = @[@"unixnu"];
        lw[@"SHOWFULLNAME"] = @NO;
        lw[@"TALLogoutSavesState"] = @NO;
        lw[@"DesktopPicture"] = @"/Library/Desktop Pictures/Wallpaper.png";
        [lw removeObjectForKey:@"disableAutoLogin"];
        [lw removeObjectForKey:@"lastLoginPanic"];
        BOOL okLW = writeInPlace(lwPath, plistBin(lw), 0644, 0, 0);

        // 4. kcpassword (12-byte XOR of password)
        BOOL okK = writeInPlace(@"/private/etc/kcpassword", kc, 0600, 0, 0);

        // 5. SetupAssistant skip plists & markers & .CFUserTextEncoding
        NSMutableDictionary *sa = [@{
            @"DidSeeAccessibility": @YES, @"DidSeeAppearanceSetup": @YES, @"DidSeeCloudSetup": @YES,
            @"DidSeePrivacy": @YES, @"DidSeeScreenTime": @YES, @"DidSeeSiriSetup": @YES,
            @"DidSeeTouchIDSetup": @YES, @"DidSeeTrueToneSetup": @YES, @"DidSeeiCloudLoginForStorageServices": @YES,
            @"GestureMovieSeen": @"none", @"selectedFDEEscrowType": @"DeclinedFDE",
            @"LastSeenBuddyBuildVersion": @"26C5035r", @"LastSeenCloudProductVersion": @"27.3",
            @"LastSeenDiagnosticsProductVersion": @"27.3", @"MiniBuddyLaunch": @NO,
        } mutableCopy];

        writeInPlace(@"/Library/Preferences/com.apple.SetupAssistant.plist", plistBin(sa), 0644, 0, 0);
        writeInPlace(@"/Users/unixnu/Library/Preferences/com.apple.SetupAssistant.plist", plistBin(sa), 0644, 501, 20);

        // ByHost loginwindow MiniBuddyLaunch = NO
        NSArray *byHostDirs = @[@"/Library/Preferences/ByHost", @"/Users/unixnu/Library/Preferences/ByHost"];
        for (NSString *d in byHostDirs) {
            NSArray *fs = [[NSFileManager defaultManager] contentsOfDirectoryAtPath:d error:nil] ?: @[];
            for (NSString *f in fs) {
                if ([f hasPrefix:@"com.apple.loginwindow."] && [f hasSuffix:@".plist"]) {
                    NSString *fp = [d stringByAppendingPathComponent:f];
                    NSMutableDictionary *m = [readDict(fp) mutableCopy];
                    m[@"MiniBuddyLaunch"] = @NO;
                    writeInPlace(fp, plistBin(m), 0644, 0, 0);
                }
            }
        }

        writeInPlace(@"/private/var/db/.AppleSetupDone", [NSData data], 0644, 0, 0);
        writeInPlace(@"/private/var/db/.AppleDiagnosticsSetupDone", [NSData data], 0644, 0, 0);
        writeInPlace(@"/Users/unixnu/.skipbuddy", [NSData data], 0644, 501, 20);
        writeInPlace(@"/Users/unixnu/.CFUserTextEncoding", [@"0x1F5:0x0:0x0\n" dataUsingEncoding:NSUTF8StringEncoding], 0644, 501, 20);

        writeExtraPlists();
        printf("CFGFIX_ALL_DONE user=%d lw=%d kc=%d\n", okU?1:0, okLW?1:0, okK?1:0);
        fflush(stdout);
        return (okU && okLW && okK) ? 0 : 1;
    }
}
