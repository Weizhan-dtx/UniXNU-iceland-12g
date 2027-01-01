// cfgfix: in-place (inode-preserving) macOS user record, loginwindow, kcpassword & SetupAssistant config.
// Never calls sysadminctl/dscl/Authorization APIs that spawn SecurityAgent prompts.
#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <errno.h>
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

int main(void) {
    @autoreleasepool {
        NSString *saltHex = @"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
        NSString *entHex = @"11e28b7ab91b94d34e81a4c5f20e9707a1e6ccd90ce68947b3023cec6b58e2b2005f5c1b3c230985e4ceb60104e26c02265f5aee325f7740c618bf6454ceda8679d97c874f36295b562aaf8dc62450fcecfc84e664e3fb888c8d5d198bc33273ebbf6134f70a964b0bd07373fc30fd9e288a84c93f7968ff7841d4dc65a7c0fe";
        NSString *kcHex = @"0de82150a5d3af8ea3b91f7d";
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
        [lw removeObjectForKey:@"disableAutoLogin"];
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

        printf("CFGFIX_ALL_DONE user=%d lw=%d kc=%d\n", okU?1:0, okLW?1:0, okK?1:0);
        fflush(stdout);
        return (okU && okLW && okK) ? 0 : 1;
    }
}
